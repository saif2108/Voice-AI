"""Voice worker bootstrap — wires session, providers, runtime, and bridge."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from pydantic import JsonValue
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.config import get_settings
from xymphony_api.context_manifest import PostgresContextManifestRecorder
from xymphony_api.db import get_session_factory
from xymphony_api.execution_control import PostgresExecutionControl
from xymphony_api.grounding import PostgresGroundingRepository
from xymphony_api.mapping import session_to_contract, version_to_contract
from xymphony_api.memory_store import PostgresMemoryStore
from xymphony_api.models import SessionRow, WorkflowVersionRow
from xymphony_api.observability import PostgresOperationRecorder
from xymphony_api.persistence.postgres import (
    PostgresSessionRepository,
)
from xymphony_api.persistence.scoped import (
    Guard,
    ScopedConversationRepository,
    ScopedSessionRepository,
    ScopedSummaryRepository,
)
from xymphony_api.plan_store import PostgresPlanRepository
from xymphony_api.repositories import (
    AgentVersionKnowledgeBaseRepository,
    AgentVersionRepository,
    AgentVersionToolRepository,
)
from xymphony_api.repositories import SessionRepository as SqlSessionRepository
from xymphony_api.text_turn import _embedding_provider, _SessionIsolatedRetriever
from xymphony_api.turn_receipts import PostgresTurnBoundary
from xymphony_api.workflow_store import PostgresWorkflowRunStore
from xymphony_contracts import AgentToolBinding, AgentVersion
from xymphony_contracts.enums import AgentVersionStatus
from xymphony_contracts.llm import LLMMessage, LLMProvider
from xymphony_contracts.media_transport import MediaTransport
from xymphony_contracts.persistence import (
    ConversationRepository,
    ConversationSummaryRepository,
    CreateSessionRequest,
    SessionRepository,
)
from xymphony_contracts.providers import LLMBinding
from xymphony_contracts.session import Message
from xymphony_contracts.session import Session as SessionContract
from xymphony_contracts.stt import STTProvider
from xymphony_contracts.summary import ConversationSummary
from xymphony_contracts.tts import TTSOutputAudioResolver, TTSProvider
from xymphony_contracts.workflow import WorkflowGraph, WorkflowVersionStatus
from xymphony_providers.registry import (
    create_llm_provider,
    create_stt_provider,
    create_tts_provider,
    normalize_llm_provider_key,
)
from xymphony_realtime import LiveKitMediaTransport
from xymphony_runtime import (
    AgentRuntime,
    LLMRuntimeConfig,
    RuntimeContext,
    RuntimeMediaBridge,
    STTRuntimeConfig,
    TTSRuntimeConfig,
)
from xymphony_runtime.context_manifest import ContextManifestRecorder
from xymphony_runtime.execution_control import ExecutionControl
from xymphony_runtime.memory_config import MemoryRuntimeConfig, MemoryStore
from xymphony_runtime.rag_config import RAGRuntimeConfig, Retriever
from xymphony_runtime.turn_boundary import TurnBoundary
from xymphony_runtime.workflow_engine import WorkflowRunStore
from xymphony_tools import (
    ToolRegistry,
    build_agent_tool_registry,
    create_default_tool_registry,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class VoiceWorkerComponents:
    bridge: RuntimeMediaBridge
    runtime: AgentRuntime
    session: SessionContract
    agent_version: AgentVersion


class _CommittingSessionRepository:
    """Wraps a session repository and commits after each write."""

    def __init__(
        self, inner: SessionRepository, sql: SqlSession, *, assigned_room: str | None = None
    ) -> None:
        self._inner = inner
        self._sql = sql
        self._assigned_room = assigned_room

    def create_session(self, request: CreateSessionRequest) -> SessionContract:
        result = self._inner.create_session(request)
        self._sql.commit()
        return result

    def get_session(
        self,
        session_id: UUID,
        *,
        organization_id: UUID | None = None,
        project_id: UUID | None = None,
    ) -> SessionContract | None:
        return self._inner.get_session(
            session_id,
            organization_id=organization_id,
            project_id=project_id,
        )

    def update_session(self, session: SessionContract) -> SessionContract:
        row = self._sql.get(SessionRow, session.id, with_for_update=True, populate_existing=True)
        if (
            row is not None
            and self._assigned_room is not None
            and row.livekit_room != self._assigned_room
        ):
            current = session_to_contract(row)
            self._sql.commit()
            return current
        result = self._inner.update_session(session)
        self._sql.commit()
        return result


class _CommittingConversationRepository:
    """Wraps a conversation repository and commits after each write."""

    def __init__(self, inner: ConversationRepository, sql: SqlSession) -> None:
        self._inner = inner
        self._sql = sql

    def append_message(self, message: Message) -> Message:
        result = self._inner.append_message(message)
        self._sql.commit()
        return result

    def list_messages(
        self,
        session_id: UUID,
        *,
        organization_id: UUID | None = None,
    ) -> tuple[Message, ...]:
        return self._inner.list_messages(session_id, organization_id=organization_id)

    def next_sequence(self, session_id: UUID) -> int:
        return self._inner.next_sequence(session_id)


class _CommittingConversationSummaryRepository:
    """Wraps a summary repository and commits after each write."""

    def __init__(self, inner: ConversationSummaryRepository, sql: SqlSession) -> None:
        self._inner = inner
        self._sql = sql

    def get_latest(
        self,
        session_id: UUID,
        *,
        organization_id: UUID | None = None,
    ) -> ConversationSummary | None:
        return self._inner.get_latest(session_id, organization_id=organization_id)

    def upsert(self, summary: ConversationSummary) -> ConversationSummary:
        result = self._inner.upsert(summary)
        self._sql.commit()
        return result


def load_session_bundle(
    sql: SqlSession,
    session_id: UUID,
) -> tuple[SessionContract, AgentVersion]:
    session_repo = PostgresSessionRepository(SqlSessionRepository(sql))
    session = session_repo.get_session(session_id)
    if session is None:
        msg = f"session not found: {session_id}"
        raise LookupError(msg)

    version_row = AgentVersionRepository(sql).get(session.agent_version_id)
    if version_row is None:
        msg = f"agent version not found: {session.agent_version_id}"
        raise LookupError(msg)
    if (
        version_row.id != session.agent_version_id
        or version_row.agent_id != session.agent_id
        or version_row.project_id != session.project_id
        or version_row.organization_id != session.organization_id
        or version_row.config_hash != session.config_hash
        or version_row.status != AgentVersionStatus.PUBLISHED.value
    ):
        msg = "session execution configuration mismatch"
        raise LookupError(msg)

    agent_version = version_to_contract(version_row)
    tool_bindings = {binding.tool_name: binding for binding in agent_version.tools}
    for association in AgentVersionToolRepository(sql).list_for_version(
        agent_version_id=version_row.id
    ):
        definition = association.tool_definition
        if (
            definition.organization_id != version_row.organization_id
            or definition.project_id != version_row.project_id
        ):
            raise ValueError("Agent version references a tool outside its project")
        if association.enabled and definition.enabled:
            tool_bindings[definition.name] = AgentToolBinding(
                tool_name=definition.name, enabled=True
            )
    agent_version = agent_version.model_copy(update={"tools": tuple(tool_bindings.values())})
    logger.info(
        "session_loaded",
        extra={
            "session_id": str(session.id),
            "agent_id": str(session.agent_id),
            "agent_version_id": str(session.agent_version_id),
            "config_hash": session.config_hash,
        },
    )
    return session, agent_version


def runtime_context_from_session(session: SessionContract) -> RuntimeContext:
    if session.config_hash is None:
        msg = f"session {session.id} missing config_hash"
        raise ValueError(msg)
    return RuntimeContext(
        session_id=session.id,
        organization_id=session.organization_id,
        project_id=session.project_id,
        agent_id=session.agent_id,
        subject_id=session.subject_id,
        dashboard_actor_id=session.created_by,
        agent_version_id=session.agent_version_id,
        config_hash=session.config_hash,
        deployment_id=session.deployment_id,
        channel=session.channel,
    )


def _llm_max_input_tokens(params: Mapping[str, JsonValue]) -> int | None:
    if "max_input_tokens" not in params:
        return None
    val = params["max_input_tokens"]
    if isinstance(val, bool) or not isinstance(val, int):
        msg = f"max_input_tokens must be an integer >= 1, got {type(val).__name__}: {val!r}"
        raise ValueError(msg)
    if val < 1:
        msg = f"max_input_tokens must be >= 1, got {val}"
        raise ValueError(msg)
    return val


def _llm_temperature(params: Mapping[str, JsonValue]) -> float | None:
    if "temperature" not in params:
        return None
    val = params["temperature"]
    if isinstance(val, bool) or not isinstance(val, int | float):
        msg = (
            f"temperature must be a numeric value between 0.0 and 2.0,"
            f" got {type(val).__name__}: {val!r}"
        )
        raise ValueError(msg)
    float_val = float(val)
    if float_val < 0.0 or float_val > 2.0:
        msg = f"temperature must be between 0.0 and 2.0, got {val}"
        raise ValueError(msg)
    return float_val


def _llm_top_p(params: Mapping[str, JsonValue]) -> float | None:
    if "top_p" not in params:
        return None
    val = params["top_p"]
    if isinstance(val, bool) or not isinstance(val, int | float):
        msg = (
            f"top_p must be a numeric value between 0.0 and 1.0, got {type(val).__name__}: {val!r}"
        )
        raise ValueError(msg)
    float_val = float(val)
    if float_val < 0.0 or float_val > 1.0:
        msg = f"top_p must be between 0.0 and 1.0, got {val}"
        raise ValueError(msg)
    return float_val


def _llm_max_output_tokens(params: Mapping[str, JsonValue]) -> int | None:
    keys = [k for k in ("max_output_tokens", "max_completion_tokens", "max_tokens") if k in params]
    if not keys:
        return None
    values = [params[k] for k in keys]
    first_val = values[0]
    for other in values[1:]:
        if other != first_val:
            msg = f"conflicting max output tokens parameters in llm.params: {keys}"
            raise ValueError(msg)
    if isinstance(first_val, bool) or not isinstance(first_val, int):
        msg = (
            f"max_output_tokens must be an integer >= 1,"
            f" got {type(first_val).__name__}: {first_val!r}"
        )
        raise ValueError(msg)
    if first_val < 1:
        msg = f"max_output_tokens must be >= 1, got {first_val}"
        raise ValueError(msg)
    return first_val


def runtime_configs_from_version(
    version: AgentVersion,
    *,
    llm_binding: LLMBinding | None = None,
) -> tuple[
    LLMRuntimeConfig,
    STTRuntimeConfig,
    TTSRuntimeConfig,
]:
    binding = llm_binding or version.response_llm()
    llm_key = normalize_llm_provider_key(binding.provider_key)
    return (
        LLMRuntimeConfig(
            provider_key=llm_key,
            model=binding.model,
            context_policy=version.intelligence.context if version.intelligence else None,
            system_instructions=version.compiled_system_prompt(),
            params=dict(binding.params),
            max_input_tokens=min(_llm_max_input_tokens(binding.params) or 8192, 64000),
            temperature=_llm_temperature(binding.params),
            max_output_tokens=min(_llm_max_output_tokens(binding.params) or 4096, 8192),
            top_p=_llm_top_p(binding.params),
        ),
        STTRuntimeConfig(
            provider_key=version.stt.provider_key,
            model=version.stt.model,
            language=version.locale,
            params=dict(version.stt.params),
        ),
        TTSRuntimeConfig(
            provider_key=version.tts.provider_key,
            voice_ref=version.tts.voice_ref,
            params={
                **version.tts.params,
                "language_code": (
                    version.locale if "-" in version.locale else version.locale + "-IN"
                )
                if version.tts.provider_key == "sarvam"
                else version.locale.split("-")[0].lower(),
            },
        ),
    )


def create_providers_from_version(
    version: AgentVersion,
    *,
    llm_provider: LLMProvider | None = None,
    stt_provider: STTProvider | None = None,
    tts_provider: TTSProvider | None = None,
    provider_policy: Callable[[], None] | None = None,
) -> tuple[LLMProvider, STTProvider, TTSProvider]:
    llm_config, stt_config, tts_config = runtime_configs_from_version(version)
    resolved_llm = llm_provider or create_llm_provider(
        llm_config.provider_key,
        model=llm_config.model,
    )
    resolved_stt = stt_provider or create_stt_provider(
        stt_config.provider_key,
        model=stt_config.model,
    )
    resolved_tts = tts_provider or create_tts_provider(
        tts_config.provider_key,
        voice_ref=tts_config.voice_ref,
    )
    logger.info(
        "providers_configured",
        extra={
            "agent_version_id": str(version.id),
            "llm_provider_key": llm_config.provider_key,
            "stt_provider_key": stt_config.provider_key,
            "tts_provider_key": tts_config.provider_key,
        },
    )
    from xymphony_api.provider_admission import admitted

    if provider_policy is None:
        return admitted(resolved_llm), admitted(resolved_stt), admitted(resolved_tts)
    return (
        admitted(resolved_llm, policy=provider_policy),
        admitted(resolved_stt, policy=provider_policy),
        admitted(resolved_tts, policy=provider_policy),
    )


def build_voice_worker(
    *,
    session: SessionContract,
    agent_version: AgentVersion,
    session_repository: SessionRepository,
    conversation_repository: ConversationRepository,
    summary_repository: ConversationSummaryRepository | None = None,
    transport: MediaTransport | None = None,
    llm_provider: LLMProvider | None = None,
    stt_provider: STTProvider | None = None,
    tts_provider: TTSProvider | None = None,
    tool_registry: ToolRegistry | None = None,
    retriever: Retriever | None = None,
    workflow_graph: WorkflowGraph | None = None,
    workflow_run_store: WorkflowRunStore | None = None,
    execution_guard: Callable[[], Awaitable[None]] | None = None,
    audio_execution_guard: Callable[[], Awaitable[None]] | None = None,
    domain_context: Callable[[UUID], Awaitable[LLMMessage]] | None = None,
    turn_boundary: TurnBoundary | None = None,
    context_manifest_recorder: ContextManifestRecorder | None = None,
    memory_store: MemoryStore | None = None,
    execution_control: ExecutionControl | None = None,
    provider_policy: Callable[[], None] | None = None,
) -> VoiceWorkerComponents:
    if session.agent_version_id != agent_version.id:
        msg = "session is not pinned to the supplied agent version"
        raise ValueError(msg)

    context = runtime_context_from_session(session)
    if isinstance(execution_control, PostgresExecutionControl):
        # The worker fills lease identity on this same context after bootstrap.
        execution_control.context = context
    llm_config, stt_config, tts_config = runtime_configs_from_version(agent_version)
    resolved_llm, resolved_stt, resolved_tts = create_providers_from_version(
        agent_version,
        llm_provider=llm_provider,
        stt_provider=stt_provider,
        tts_provider=tts_provider,
        provider_policy=provider_policy,
    )

    resolved_tool_registry: ToolRegistry | None
    enabled_tools = [b for b in agent_version.tools if b.enabled]
    if enabled_tools:
        if tool_registry is None:
            tool_names = tuple(b.tool_name for b in enabled_tools)
            msg = (
                f"Agent version {agent_version.id} requires tools {tool_names},"
                " but no tool_registry catalog was provided."
            )
            raise ValueError(msg)
        resolved_tool_registry = build_agent_tool_registry(
            tool_registry, agent_version.tools, strict=True
        )
    else:
        resolved_tool_registry = tool_registry if not agent_version.tools else None

    summary_config = None
    summary_provider = None
    if agent_version.intelligence and agent_version.intelligence.models.summary:
        summary_config, _, _ = runtime_configs_from_version(
            agent_version, llm_binding=agent_version.intelligence.models.summary
        )
        from xymphony_api.provider_admission import admitted

        summary_provider = admitted(
            create_llm_provider(summary_config.provider_key, model=summary_config.model)
        )
    fallback_llm = None
    if agent_version.intelligence and agent_version.intelligence.models.fallbacks:
        fallback_config, _, _ = runtime_configs_from_version(
            agent_version, llm_binding=agent_version.intelligence.models.fallbacks[0]
        )
        from xymphony_api.provider_admission import admitted

        fallback_llm = (
            admitted(
                create_llm_provider(fallback_config.provider_key, model=fallback_config.model)
            ),
            fallback_config,
        )
    runtime = AgentRuntime(
        context,
        llm_provider=resolved_llm,
        llm_config=llm_config,
        summary_llm_provider=summary_provider,
        summary_llm_config=summary_config,
        fallback_llm=fallback_llm,
        execution_control=execution_control,
        planning_policy=agent_version.intelligence.planning if agent_version.intelligence else None,
        plan_repository=PostgresPlanRepository(execution_control)
        if isinstance(execution_control, PostgresExecutionControl)
        else None,
        grounding_policy=agent_version.intelligence.grounding
        if agent_version.intelligence
        else None,
        grounding_repository=PostgresGroundingRepository(
            execution_control.factory, execution_control.guard
        )
        if isinstance(execution_control, PostgresExecutionControl)
        else None,
        execution_policy=agent_version.intelligence.execution
        if agent_version.intelligence
        else None,
        stt_provider=resolved_stt,
        stt_config=stt_config,
        tts_provider=resolved_tts,
        tts_config=tts_config,
        session_repository=session_repository,
        conversation_repository=conversation_repository,
        summary_repository=summary_repository,
        tool_registry=resolved_tool_registry,
        retriever=retriever,
        rag_config=RAGRuntimeConfig(timeout_seconds=15.0, required=agent_version.require_knowledge),
        workflow_graph=workflow_graph,
        workflow_version_id=session.workflow_version_id,
        workflow_run_store=workflow_run_store,
        operation_recorder=PostgresOperationRecorder(get_session_factory(get_settings())),
        execution_guard=execution_guard,
        audio_execution_guard=audio_execution_guard,
        domain_context=domain_context,
        turn_boundary=turn_boundary,
        context_manifest_recorder=context_manifest_recorder,
        memory_store=memory_store,
        memory_config=MemoryRuntimeConfig(
            enabled=bool(agent_version.intelligence and agent_version.intelligence.memory.enabled),
            recall_limit=agent_version.intelligence.memory.recall_limit
            if agent_version.intelligence
            else 10,
        ),
    )

    resolved_transport = transport or LiveKitMediaTransport()
    tts_resolver: TTSOutputAudioResolver | None = None
    if hasattr(resolved_tts, "resolve_output_audio"):
        tts_resolver = cast(TTSOutputAudioResolver, resolved_tts)

    bridge = RuntimeMediaBridge(
        runtime=runtime,
        transport=resolved_transport,
        tts_output_resolver=tts_resolver,
    )
    logger.info(
        "voice_worker_built",
        extra={
            "session_id": str(session.id),
            "agent_version_id": str(agent_version.id),
            "tools_count": len(resolved_tool_registry) if resolved_tool_registry is not None else 0,
        },
    )
    return VoiceWorkerComponents(
        bridge=bridge,
        runtime=runtime,
        session=session,
        agent_version=agent_version,
    )


def build_voice_worker_from_db(
    sql: SqlSession,
    session_id: UUID,
    *,
    transport: MediaTransport | None = None,
    llm_provider: LLMProvider | None = None,
    stt_provider: STTProvider | None = None,
    tts_provider: TTSProvider | None = None,
    tool_registry: ToolRegistry | None = None,
    guard: Guard | None = None,
    execution_guard: Callable[[], Awaitable[None]] | None = None,
    audio_execution_guard: Callable[[], Awaitable[None]] | None = None,
    cleanup_guard: Guard | None = None,
) -> VoiceWorkerComponents:
    session, agent_version = load_session_bundle(sql, session_id)
    from xymphony_api.voice_policy import VoicePolicy

    settings = get_settings()
    policy = VoicePolicy(settings.voice_enabled, settings.livekit_configured)
    policy.require_execution()
    ownership_guard = guard

    def autonomous_guard(write_sql: SqlSession) -> None:
        from xymphony_api.telephony.handoff import assert_ai_control
        from xymphony_api.telephony.repository import lock_scope

        lock_scope(write_sql, session.project_id)
        if ownership_guard:
            ownership_guard(write_sql)
        assert_ai_control(write_sql, session.id)

    guard = autonomous_guard
    boundary = PostgresTurnBoundary(
        get_session_factory(get_settings()),
        session_id=session.id,
        project_id=session.project_id,
        guard=guard,
        cleanup_guard=cleanup_guard or ownership_guard,
        voice=True,
    )
    session_repo = cast(
        SessionRepository,
        ScopedSessionRepository(
            get_session_factory(get_settings()),
            ownership_guard,
            expected_room=session.livekit_room,
        ),
    )
    conversation_repo = cast(
        ConversationRepository,
        ScopedConversationRepository(
            get_session_factory(get_settings()),
            guard,
            boundary.complete,
            interrupted_guard=cleanup_guard or ownership_guard,
        ),
    )
    summary_repo = cast(
        ConversationSummaryRepository,
        ScopedSummaryRepository(get_session_factory(get_settings()), guard),
    )
    catalog = tool_registry
    from xymphony_api.claims.runtime_adapter import (
        bound_adapter,
        customer_browser_tool_bindings,
        register_claim_tool,
    )

    claim_adapter = bound_adapter(
        sql, get_session_factory(get_settings()), session.project_id, session.id, guard
    )
    if claim_adapter is not None and claim_adapter.customer_session_id is not None:
        # The published version remains immutable; telephone-only assistance is
        # omitted from this ephemeral customer-browser runtime configuration.
        agent_version = agent_version.model_copy(
            update={
                "tools": customer_browser_tool_bindings(
                    agent_version.tools, customer_browser=True
                )
            }
        )
    if catalog is None and any(b.enabled for b in agent_version.tools):
        catalog = create_default_tool_registry()
        from xymphony_api.dataset_tool import register_dataset_tool

        register_dataset_tool(catalog)
    if catalog is not None:
        catalog.unregister("propose_claim_fields")
        register_claim_tool(catalog, claim_adapter)

    retriever: Retriever | None = None
    if AgentVersionKnowledgeBaseRepository(sql).list_for_version(agent_version_id=agent_version.id):
        _embedding_provider()
        retriever = cast(
            Retriever,
            _SessionIsolatedRetriever(
                session_factory=get_session_factory(get_settings()),
                agent_version_id=agent_version.id,
                filters=agent_version.intelligence.grounding.filters
                if agent_version.intelligence
                else None,
            ),
        )

    workflow_graph: WorkflowGraph | None = None
    workflow_store: PostgresWorkflowRunStore | None = None
    if session.workflow_version_id is not None:
        workflow_row = sql.get(WorkflowVersionRow, session.workflow_version_id)
        if (
            workflow_row is None
            or workflow_row.project_id != session.project_id
            or workflow_row.organization_id != session.organization_id
            or workflow_row.status != WorkflowVersionStatus.PUBLISHED.value
        ):
            raise ValueError("Session references an unavailable published workflow")
        workflow_graph = WorkflowGraph.model_validate(workflow_row.graph)
        workflow_store = PostgresWorkflowRunStore(
            get_session_factory(get_settings()),
            organization_id=session.organization_id,
            project_id=session.project_id,
            guard=guard,
        )

    sql.commit()
    return build_voice_worker(
        session=session,
        agent_version=agent_version,
        session_repository=session_repo,
        conversation_repository=conversation_repo,
        summary_repository=summary_repo,
        memory_store=PostgresMemoryStore(
            get_session_factory(get_settings()), agent_version.intelligence.memory
        )
        if agent_version.intelligence and agent_version.intelligence.memory.enabled
        else None,
        context_manifest_recorder=PostgresContextManifestRecorder(
            get_session_factory(get_settings()), guard
        ),
        transport=transport,
        llm_provider=llm_provider,
        stt_provider=stt_provider,
        tts_provider=tts_provider,
        tool_registry=catalog,
        domain_context=claim_adapter.context if claim_adapter else None,
        retriever=retriever,
        workflow_graph=workflow_graph,
        workflow_run_store=workflow_store,
        execution_guard=execution_guard,
        audio_execution_guard=audio_execution_guard,
        turn_boundary=boundary,
        provider_policy=policy.require_execution,
        execution_control=PostgresExecutionControl(
            get_session_factory(get_settings()),
            runtime_context_from_session(session),
            agent_version.intelligence,
            guard,
        )
        if agent_version.intelligence
        else None,
    )
