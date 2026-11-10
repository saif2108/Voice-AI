"""HTTP application adapter for the existing AgentRuntime text-turn pipeline."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import lru_cache
from threading import Lock
from typing import cast
from uuid import UUID, uuid4

from sqlalchemy.orm import Session as SqlSession

from xymphony_api.claims.runtime_adapter import RuntimeClaimAdapter
from xymphony_api.config import get_settings
from xymphony_api.context_manifest import PostgresContextManifestRecorder
from xymphony_api.db import get_session_factory
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.mapping import session_to_contract, version_to_contract
from xymphony_api.memory_store import PostgresMemoryStore
from xymphony_api.models import AgentVersionRow, WorkflowVersionRow
from xymphony_api.observability import PostgresOperationRecorder
from xymphony_api.persistence.scoped import Guard, ScopedConversationRepository
from xymphony_api.provider_admission import admitted
from xymphony_api.repositories import (
    AgentVersionKnowledgeBaseRepository,
    AgentVersionRepository,
    AgentVersionToolRepository,
    DocumentChunkRepository,
    SessionRepository,
)
from xymphony_api.retrieval import DatabaseRetriever, ScoredChunkRepository
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_api.workflow_store import PostgresWorkflowRunStore
from xymphony_contracts import AgentToolBinding
from xymphony_contracts.enums import AgentVersionStatus, EventType, SessionStatus
from xymphony_contracts.intelligence import RetrievalFilters
from xymphony_contracts.provider import ProviderError
from xymphony_contracts.providers import LLMBinding
from xymphony_contracts.workflow import WorkflowGraph, WorkflowVersionStatus
from xymphony_providers.registry import create_llm_provider, normalize_llm_provider_key
from xymphony_rag.embeddings import LocalEmbeddingProvider
from xymphony_rag.retrieval import RetrievalResult
from xymphony_runtime import AgentRuntime, LLMRuntimeConfig, RuntimeContext
from xymphony_runtime.channels import TextChannelAdapter
from xymphony_runtime.memory_config import MemoryRuntimeConfig
from xymphony_runtime.rag_config import RAGRuntimeConfig, Retriever
from xymphony_tools import ToolRegistry, build_agent_tool_registry
from xymphony_tools.builtins import create_default_tool_registry
from xymphony_tools.errors import ToolError
from xymphony_tools.handlers.catalog import register_builtin_tools

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _cached_embedding_provider() -> LocalEmbeddingProvider:
    settings = get_settings()
    return LocalEmbeddingProvider(settings.embedding_model, revision=settings.embedding_revision)


_embedding_lock = Lock()


def _embedding_provider() -> LocalEmbeddingProvider:
    with _embedding_lock:
        return _cached_embedding_provider()


class _SessionIsolatedRetriever:
    """Give the runtime's worker-thread retrieval its own SQLAlchemy session."""

    def __init__(
        self,
        *,
        session_factory: Callable[[], SqlSession],
        agent_version_id: UUID,
        filters: RetrievalFilters | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._agent_version_id = agent_version_id
        self._filters = filters

    async def retrieve(self, *, query: str, limit: int = 5) -> list[RetrievalResult]:
        from xymphony_api.bounded_work import bounded_retrieval

        return await bounded_retrieval(lambda: self._retrieve_sync(query=query, limit=limit))

    def _retrieve_sync(self, *, query: str, limit: int) -> list[RetrievalResult]:
        with self._session_factory() as retrieval_session:
            retriever = DatabaseRetriever(
                repository=cast(ScoredChunkRepository, DocumentChunkRepository(retrieval_session)),
                embedding_provider=_embedding_provider(),
                agent_version_id=self._agent_version_id,
                filters=self._filters,
            )
            return retriever.retrieve(query=query, limit=limit)


def _runtime_llm_config(
    version: AgentVersionRow, *, binding: LLMBinding | None = None
) -> LLMRuntimeConfig:
    snapshot = version_to_contract(version)
    binding = binding or snapshot.response_llm()
    params = binding.params

    def integer_param(name: str) -> int | None:
        value = params.get(name)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be an integer >= 1")
        return value

    def float_param(name: str, *, maximum: float) -> float | None:
        value = params.get(name)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{name} must be numeric")
        result = float(value)
        if result < 0 or result > maximum:
            raise ValueError(f"{name} is outside its supported range")
        return result

    output_keys = ("max_output_tokens", "max_completion_tokens", "max_tokens")
    output_values = [integer_param(key) for key in output_keys if key in params]
    if len(set(output_values)) > 1:
        raise ValueError("conflicting output token limits")
    output_tokens = output_values[0] if output_values else None
    return LLMRuntimeConfig(
        provider_key=normalize_llm_provider_key(binding.provider_key),
        model=binding.model,
        context_policy=snapshot.intelligence.context if snapshot.intelligence else None,
        system_instructions=snapshot.compiled_system_prompt(),
        params=params,
        max_input_tokens=min(integer_param("max_input_tokens") or 8192, 64000),
        temperature=float_param("temperature", maximum=2.0),
        max_output_tokens=min(output_tokens or 4096, 8192),
        top_p=float_param("top_p", maximum=1.0),
    )


def _tool_registry(
    sql: SqlSession, version: AgentVersionRow, claim_adapter: RuntimeClaimAdapter | None = None
) -> ToolRegistry | None:
    bindings_by_name = {
        binding.tool_name: binding for binding in version_to_contract(version).tools
    }
    associations = AgentVersionToolRepository(sql).list_for_version(agent_version_id=version.id)
    for association in associations:
        definition = association.tool_definition
        if (
            definition.project_id != version.project_id
            or definition.organization_id != version.organization_id
        ):
            raise ToolError("The published version references a tool outside its project")
        if association.enabled and definition.enabled and definition.name not in bindings_by_name:
            bindings_by_name[definition.name] = AgentToolBinding(
                tool_name=definition.name, enabled=True
            )
    bindings = list(bindings_by_name.values())
    if not bindings:
        return None
    catalog = create_default_tool_registry()
    # Also include the existing customer/weather built-ins. Both catalogs are
    # explicit allow-lists; arbitrary dashboard-defined functions are never executed.
    register_builtin_tools(catalog)
    from xymphony_api.dataset_tool import register_dataset_tool

    register_dataset_tool(catalog)
    from xymphony_api.claims.runtime_adapter import register_claim_tool

    register_claim_tool(catalog, claim_adapter)
    return build_agent_tool_registry(catalog, bindings, strict=True)


async def run_text_turn(
    sql: SqlSession,
    *,
    project_id: UUID,
    session_id: UUID,
    content: str,
    trace_id: str | None = None,
    request_id: str | None = None,
    idempotency_key: str | None = None,
    guard: Guard | None = None,
    execution_guard: Callable[[], Awaitable[None]] | None = None,
) -> str:
    session_repo = SessionRepository(sql)
    session_row = session_repo.get(session_id, project_id=project_id)
    if session_row is None:
        raise NotFoundError("Session not found")
    if session_row.status == SessionStatus.PAUSED.value:
        raise AppError(
            code="session_paused",
            message="Resume this session before sending a message",
            status_code=409,
        )
    if session_row.status in {
        SessionStatus.COMPLETED.value,
        SessionStatus.FAILED.value,
        SessionStatus.TERMINATED.value,
    }:
        raise AppError(
            code="session_ended",
            message="This session cannot accept messages",
            status_code=409,
        )

    version_row = AgentVersionRepository(sql).get_for_agent(
        agent_id=session_row.agent_id,
        organization_id=session_row.organization_id,
        project_id=project_id,
        version_id=session_row.agent_version_id,
    )
    if version_row is None:
        raise NotFoundError("Agent version not found")
    if version_row.status != AgentVersionStatus.PUBLISHED.value:
        raise AppError(
            code="agent_version_unavailable",
            message="The session is not bound to a published agent version",
            status_code=409,
        )
    if session_row.config_hash != version_row.config_hash:
        raise AppError(
            code="agent_version_mismatch",
            message="The session configuration does not match its agent version",
            status_code=409,
        )

    version = version_to_contract(version_row)
    if idempotency_key is not None and (
        not 1 <= len(idempotency_key) <= 128 or idempotency_key.startswith("voice:")
    ):
        raise AppError(
            code="invalid_idempotency_key", message="Invalid request key", status_code=422
        )
    boundary = PostgresTurnBoundary(
        get_session_factory(get_settings()),
        session_id=session_id,
        project_id=project_id,
        request_key=idempotency_key,
        content=content,
        guard=guard,
    )
    sql.commit()
    cached = await asyncio.to_thread(boundary.completed_response)
    if cached is not None:
        return cached
    workflow_graph: WorkflowGraph | None = None
    workflow_store: PostgresWorkflowRunStore | None = None
    if session_row.workflow_version_id is not None:
        workflow_row = sql.get(WorkflowVersionRow, session_row.workflow_version_id)
        if (
            workflow_row is None
            or workflow_row.project_id != project_id
            or workflow_row.organization_id != session_row.organization_id
            or workflow_row.status != WorkflowVersionStatus.PUBLISHED.value
        ):
            raise AppError(
                code="workflow_version_unavailable",
                message="The session's published workflow is unavailable",
                status_code=409,
            )
        workflow_graph = WorkflowGraph.model_validate(workflow_row.graph)
        workflow_store = PostgresWorkflowRunStore(
            get_session_factory(get_settings()),
            organization_id=session_row.organization_id,
            project_id=project_id,
            guard=guard,
        )
    llm_config = _runtime_llm_config(version_row)
    try:
        llm_provider = admitted(
            create_llm_provider(llm_config.provider_key, model=llm_config.model)
        )
        from xymphony_api.claims.runtime_adapter import bound_adapter

        claim_adapter = bound_adapter(
            sql, get_session_factory(get_settings()), project_id, session_id, guard
        )
        tools = _tool_registry(sql, version_row, claim_adapter)
    except (ProviderError, ToolError, LookupError, ValueError) as exc:
        logger.warning(
            "text_turn_configuration_failed",
            extra={"project_id": str(project_id), "session_id": str(session_id)},
            exc_info=True,
        )
        raise AppError(
            code="runtime_configuration_error",
            message="The published agent configuration cannot run",
            status_code=409,
        ) from exc

    conversation = ScopedConversationRepository(
        get_session_factory(get_settings()), guard=guard, complete=boundary.complete
    )
    retriever = None
    has_knowledge = bool(
        AgentVersionKnowledgeBaseRepository(sql).list_for_version(agent_version_id=version.id)
    )
    sql.commit()
    if has_knowledge:
        try:
            await asyncio.wait_for(asyncio.to_thread(_embedding_provider), timeout=60)
        except Exception as exc:
            raise AppError(
                code="embedding_unavailable",
                status_code=503,
                message="Knowledge retrieval cannot start: the embedding model is unavailable. "
                "Check the API embedding environment and model cache.",
            ) from exc
        retriever = _SessionIsolatedRetriever(
            session_factory=get_session_factory(get_settings()),
            agent_version_id=version.id,
            filters=version.intelligence.grounding.filters if version.intelligence else None,
        )
    context = RuntimeContext(
        session_id=session_row.id,
        organization_id=session_row.organization_id,
        project_id=session_row.project_id,
        agent_id=session_row.agent_id,
        subject_id=session_row.subject_id,
        dashboard_actor_id=session_row.created_by,
        agent_version_id=session_row.agent_version_id,
        config_hash=session_row.config_hash,
        deployment_id=session_row.deployment_id,
        trace_id=trace_id or uuid4().hex,
        request_id=request_id,
        channel=session_to_contract(session_row).channel,
        session_status=SessionStatus.ACTIVE,
    )
    from xymphony_api.persistence.scoped import ScopedSummaryRepository

    policy = version.intelligence
    memory_policy = policy.memory if policy else None
    from xymphony_api.execution_control import PostgresExecutionControl
    from xymphony_api.grounding import PostgresGroundingRepository
    from xymphony_api.plan_store import PostgresPlanRepository

    control = (
        PostgresExecutionControl(get_session_factory(get_settings()), context, policy, guard)
        if policy
        else None
    )

    summary_config = None
    summary_provider = None
    if policy and policy.models.summary:
        summary_config = _runtime_llm_config(version_row, binding=policy.models.summary)
        summary_provider = admitted(
            create_llm_provider(summary_config.provider_key, model=summary_config.model)
        )
    fallback_llm = None
    if policy and policy.models.fallbacks:
        fallback_config = _runtime_llm_config(version_row, binding=policy.models.fallbacks[0])
        fallback_llm = (
            admitted(
                create_llm_provider(fallback_config.provider_key, model=fallback_config.model)
            ),
            fallback_config,
        )
    runtime = AgentRuntime(
        context,
        llm_provider=llm_provider,
        llm_config=llm_config,
        summary_llm_provider=summary_provider,
        summary_llm_config=summary_config,
        fallback_llm=fallback_llm,
        conversation_repository=conversation,
        summary_repository=ScopedSummaryRepository(get_session_factory(get_settings()), guard),
        context_manifest_recorder=PostgresContextManifestRecorder(
            get_session_factory(get_settings()), guard
        ),
        memory_store=PostgresMemoryStore(get_session_factory(get_settings()), memory_policy)
        if memory_policy and memory_policy.enabled
        else None,
        memory_config=MemoryRuntimeConfig(
            enabled=bool(memory_policy and memory_policy.enabled),
            recall_limit=memory_policy.recall_limit if memory_policy else 10,
        ),
        retriever=cast(Retriever, retriever) if retriever is not None else None,
        rag_config=RAGRuntimeConfig(timeout_seconds=15.0, required=version.require_knowledge),
        tool_registry=tools,
        workflow_graph=workflow_graph,
        workflow_version_id=session_row.workflow_version_id,
        workflow_run_store=workflow_store,
        operation_recorder=PostgresOperationRecorder(get_session_factory(get_settings())),
        turn_boundary=boundary,
        execution_guard=execution_guard,
        domain_context=claim_adapter.context if claim_adapter else None,
        execution_control=control,
        execution_policy=policy.execution if policy else None,
        planning_policy=policy.planning if policy else None,
        plan_repository=PostgresPlanRepository(control) if control else None,
        grounding_policy=policy.grounding if policy else None,
        grounding_repository=PostgresGroundingRepository(get_session_factory(get_settings()), guard)
        if policy
        else None,
    )
    channel_adapter = TextChannelAdapter(runtime)
    try:
        await asyncio.wait_for(channel_adapter.send(content), timeout=90)
    except TimeoutError as exc:
        await runtime.stop(reason="worker_draining")
        sql.rollback()
        raise AppError(
            code="runtime_timeout", message="The agent did not respond in time", status_code=504
        ) from exc
    except ProviderError as exc:
        logger.warning(
            "text_turn_provider_failed",
            extra={"project_id": str(project_id), "session_id": str(session_id)},
            exc_info=True,
        )
        sql.rollback()
        raise AppError(
            code="provider_unavailable",
            message="The configured language model is unavailable",
            status_code=502,
        ) from exc

    finally:
        await runtime.aclose()

    response = next(
        (
            event.payload.text
            for event in reversed(runtime.admitted_events)
            if event.type == EventType.LLM_RESPONSE and hasattr(event.payload, "text")
        ),
        None,
    )
    turn = runtime.turns[-1] if runtime.turns else None
    if not response or (
        turn is not None and turn.state.is_terminal and turn.state.value != "completed"
    ):
        if turn is not None and turn.error_code == "rate_limit":
            sql.rollback()
            raise AppError(
                code="provider_rate_limited",
                message=(
                    "The LLM provider rate limit was reached. Wait for account quota "
                    "and cooldown to recover before sending a new turn."
                ),
                status_code=429,
            )
        if turn is not None and turn.error_code == "context_budget_exceeded":
            sql.rollback()
            raise AppError(
                code="context_budget_exceeded",
                message=(
                    "Context or summary cannot fit this turn; "
                    "shorten input or publish larger context limits"
                ),
                status_code=409,
            )
        if turn is not None and turn.error_code == "execution_control_rejected":
            detail = next(
                (
                    getattr(event.payload, "message", "Execution policy rejected this turn")
                    for event in reversed(runtime.admitted_events)
                    if event.type == EventType.ERROR
                    and getattr(event.payload, "code", None) == "execution_control_rejected"
                ),
                "Execution policy rejected this turn",
            )
            sql.rollback()
            raise AppError(code="execution_control_rejected", message=detail, status_code=409)
        if turn is not None and turn.error_code == "knowledge_unavailable":
            sql.rollback()
            raise AppError(
                code="knowledge_unavailable",
                message="Required knowledge is unavailable; no grounded answer was generated",
                status_code=503,
            )
        interrupted_input = next(
            (
                event.payload
                for event in reversed(runtime.admitted_events)
                if event.type == EventType.ERROR
                and getattr(event.payload, "code", None) == "workflow_resume_input_mismatch"
            ),
            None,
        )
        if interrupted_input is not None:
            sql.rollback()
            raise AppError(
                code="workflow_resume_input_mismatch",
                message="Retry the interrupted input before sending a new message",
                status_code=409,
            )
        logger.warning(
            "text_turn_failed",
            extra={"project_id": str(project_id), "session_id": str(session_id)},
        )
        sql.rollback()
        raise AppError(
            code="agent_turn_failed",
            message="The agent could not complete this turn",
            status_code=502,
        )

    sql.refresh(session_row, with_for_update=True)
    if session_row.status == SessionStatus.INITIALIZING.value:
        session_row.status = SessionStatus.ACTIVE.value
    sql.commit()
    logger.info(
        "text_turn_completed",
        extra={
            "project_id": str(project_id),
            "session_id": str(session_id),
            "agent_version_id": str(version.id),
            "retrieval_enabled": runtime.rag_enabled,
        },
    )
    return response
