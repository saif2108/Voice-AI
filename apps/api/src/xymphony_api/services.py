from __future__ import annotations

import os
from datetime import UTC, datetime
from uuid import UUID, uuid4, uuid5

from openai import APIError
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from xymphony_api.claim_tool_policy import validate_claim_tool_policy
from xymphony_api.errors import AppError, ConflictError, NotFoundError
from xymphony_api.logging import get_logger
from xymphony_api.mapping import (
    agent_to_contract,
    message_to_contract,
    session_to_contract,
    tool_definition_to_contract,
    version_to_contract,
)
from xymphony_api.models import (
    AgentRow,
    AgentVersionKnowledgeBaseRow,
    AgentVersionRow,
    AgentVersionToolRow,
    CallerSubjectRow,
    DeploymentRow,
    DocumentRow,
    KnowledgeBaseRow,
    ProjectRow,
    SessionRow,
    ToolDefinitionRow,
    WorkflowVersionRow,
)
from xymphony_api.repositories import (
    AgentRepository,
    AgentVersionKnowledgeBaseRepository,
    AgentVersionRepository,
    AgentVersionToolRepository,
    ConversationRepository,
    DocumentChunkRepository,
    DocumentRepository,
    KnowledgeBaseRepository,
    SessionRepository,
    TenantRepository,
    ToolDefinitionRepository,
)
from xymphony_api.schemas import (
    AgentCreateRequest,
    AgentUpdateRequest,
    AgentVersionCreateRequest,
    AgentVersionUpdateRequest,
    DocumentCreateRequest,
    KnowledgeBaseCreateRequest,
    SessionCreateRequest,
    ToolCreateRequest,
    ToolUpdateRequest,
)
from xymphony_contracts import (
    Agent,
    AgentVersion,
    AgentVersionStatus,
    Channel,
    Message,
    SessionStatus,
    ToolDefinition,
)
from xymphony_contracts.sarvam import validate_sarvam
from xymphony_contracts.session import Session as SessionContract
from xymphony_contracts.workflow import WorkflowGraph, WorkflowNodeType
from xymphony_providers.groq_llm import groq_model_available
from xymphony_providers.registry import normalize_llm_provider_key

logger = get_logger(__name__)


class AgentService:
    @staticmethod
    def _validate_claim_tool_policy(version: AgentVersion) -> None:
        validate_claim_tool_policy(version)

    def __init__(self, session: Session) -> None:
        self._session = session
        self._tenants = TenantRepository(session)
        self._agents = AgentRepository(session)
        self._versions = AgentVersionRepository(session)
        self._version_tools = AgentVersionToolRepository(session)
        self._version_knowledge = AgentVersionKnowledgeBaseRepository(session)

    def require_project(self, project_id: UUID) -> ProjectRow:
        project = self._tenants.get_project(project_id)
        if project is None:
            raise NotFoundError("Project not found")
        return project

    def create_agent(self, project_id: UUID, body: AgentCreateRequest) -> Agent:
        project = self.require_project(project_id)
        now = datetime.now(tz=UTC)
        row = AgentRow(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=project.id,
            name=body.name,
            description=body.description,
            status=body.status.value,
            tags=list(body.tags),
            created_at=now,
            updated_at=now,
        )
        self._agents.add(row)
        if body.initial_version is not None:
            self.create_version(project_id, row.id, body.initial_version)
        logger.info(
            "agent_created",
            extra={"agent_id": str(row.id), "project_id": str(project.id)},
        )
        return agent_to_contract(row)

    def list_agents(
        self, project_id: UUID, *, limit: int, cursor: UUID | None
    ) -> tuple[list[Agent], str | None]:
        project = self.require_project(project_id)
        rows = self._agents.list_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            limit=limit + 1,
            cursor=cursor,
        )
        next_cursor: str | None = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = str(rows[-1].id)
        return [agent_to_contract(row) for row in rows], next_cursor

    def get_agent(self, project_id: UUID, agent_id: UUID) -> Agent:
        project = self.require_project(project_id)
        row = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if row is None:
            raise NotFoundError("Agent not found")
        return agent_to_contract(row)

    def update_agent(self, project_id: UUID, agent_id: UUID, body: AgentUpdateRequest) -> Agent:
        project = self.require_project(project_id)
        row = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if row is None:
            raise NotFoundError("Agent not found")
        if body.name is not None:
            row.name = body.name
        if body.description is not None:
            row.description = body.description
        if body.status is not None:
            row.status = body.status.value
        if body.tags is not None:
            row.tags = list(body.tags)
        row.updated_at = datetime.now(tz=UTC)
        self._session.flush()
        return agent_to_contract(row)

    def delete_agent(self, project_id: UUID, agent_id: UUID) -> None:
        project = self.require_project(project_id)
        row = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if row is None:
            raise NotFoundError("Agent not found")
        self._agents.delete(row)

    def create_version(
        self, project_id: UUID, agent_id: UUID, body: AgentVersionCreateRequest
    ) -> AgentVersion:
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        now = datetime.now(tz=UTC)
        version_n = self._versions.next_version_n(agent.id)
        previous = self._versions.get_latest_published_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
        )
        intelligence = body.intelligence
        if "intelligence" not in body.model_fields_set and previous is not None:
            intelligence = version_to_contract(previous).intelligence
        if body.tts.provider_key == "sarvam":
            try:
                validate_sarvam(body.tts.voice_ref, body.tts.params, locale=body.locale)
            except ValueError as exc:
                raise AppError(
                    code="invalid_tts_configuration", message=str(exc), status_code=422
                ) from None
        snapshot = AgentVersion(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=project.id,
            agent_id=agent.id,
            version_n=version_n,
            status=AgentVersionStatus.DRAFT,
            instructions=body.instructions,
            personality=body.personality,
            require_knowledge=body.require_knowledge,
            intelligence=intelligence,
            locale=body.locale,
            llm=body.llm,
            stt=body.stt,
            tts=body.tts,
            tools=tuple(body.tools),
            created_at=now,
        ).with_config_hash()
        self._validate_claim_tool_policy(snapshot)
        assert snapshot.config_hash is not None
        row = AgentVersionRow(
            id=snapshot.id,
            organization_id=snapshot.organization_id,
            project_id=snapshot.project_id,
            agent_id=snapshot.agent_id,
            version_n=snapshot.version_n,
            status=snapshot.status.value,
            instructions=snapshot.instructions,
            personality=snapshot.personality,
            require_knowledge=snapshot.require_knowledge,
            intelligence=snapshot.intelligence.configuration_snapshot()
            if snapshot.intelligence
            else None,
            locale=snapshot.locale,
            llm=snapshot.llm.model_dump(mode="json"),
            stt=snapshot.stt.model_dump(mode="json"),
            tts=snapshot.tts.model_dump(mode="json"),
            tools=[t.model_dump(mode="json") for t in snapshot.tools],
            config_hash=snapshot.config_hash,
            created_at=snapshot.created_at,
            published_at=None,
        )
        self._versions.add(row)
        if previous is not None:
            for association in self._version_tools.list_for_version(agent_version_id=previous.id):
                self._version_tools.attach(
                    agent_version_id=row.id,
                    tool_definition_id=association.tool_definition_id,
                    enabled=association.enabled,
                )
            for knowledge_association in self._version_knowledge.list_for_version(
                agent_version_id=previous.id
            ):
                self._version_knowledge.attach(
                    agent_version_id=row.id,
                    knowledge_base_id=knowledge_association.knowledge_base_id,
                )
        logger.info("agent_version_created", extra={"agent_id": str(agent.id)})
        return version_to_contract(row)

    def list_versions(
        self, project_id: UUID, agent_id: UUID, *, limit: int, offset: int = 0
    ) -> list[AgentVersion]:
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        rows = self._versions.list_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            limit=limit,
            offset=offset,
        )
        return [version_to_contract(row) for row in rows]

    def get_version(self, project_id: UUID, agent_id: UUID, version_id: UUID) -> AgentVersion:
        project = self.require_project(project_id)
        row = self._versions.get_for_agent(
            agent_id=agent_id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if row is None:
            raise NotFoundError("Agent version not found")
        return version_to_contract(row)

    def update_version(
        self,
        project_id: UUID,
        agent_id: UUID,
        version_id: UUID,
        body: AgentVersionUpdateRequest,
    ) -> AgentVersion:
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        project = self.require_project(project_id)
        row = self._versions.get_for_agent(
            agent_id=agent_id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if row is None:
            raise NotFoundError("Agent version not found")
        self._session.refresh(row, with_for_update=True)
        if row.status != AgentVersionStatus.DRAFT.value:
            raise ConflictError(
                "conflict_published_immutable",
                "Published AgentVersion cannot be mutated; create a new version",
            )
        current = version_to_contract(row)
        updated = current.model_copy(
            update={
                key: value
                for key, value in {
                    "instructions": body.instructions,
                    "personality": body.personality,
                    "require_knowledge": body.require_knowledge,
                    "intelligence": body.intelligence,
                    "locale": body.locale,
                    "llm": body.llm,
                    "stt": body.stt,
                    "tts": body.tts,
                    "tools": tuple(body.tools) if body.tools is not None else None,
                }.items()
                if value is not None
            }
        ).with_config_hash()
        self._validate_claim_tool_policy(updated)
        assert updated.config_hash is not None
        if updated.tts.provider_key == "sarvam":
            try:
                validate_sarvam(updated.tts.voice_ref, updated.tts.params, locale=updated.locale)
            except ValueError as exc:
                raise AppError(
                    code="invalid_tts_configuration", message=str(exc), status_code=422
                ) from None
        row.instructions = updated.instructions
        row.personality = updated.personality
        row.require_knowledge = updated.require_knowledge
        row.intelligence = (
            updated.intelligence.configuration_snapshot() if updated.intelligence else None
        )
        row.locale = updated.locale
        row.llm = updated.llm.model_dump(mode="json")
        row.stt = updated.stt.model_dump(mode="json")
        row.tts = updated.tts.model_dump(mode="json")
        row.tools = [t.model_dump(mode="json") for t in updated.tools]
        row.config_hash = updated.config_hash
        self._session.flush()
        return version_to_contract(row)

    def _validate_groq_model(self, *, model: str, api_key: str, version: AgentVersion) -> bool:
        return groq_model_available(model=model, api_key=api_key)

    def publish_version(self, project_id: UUID, agent_id: UUID, version_id: UUID) -> AgentVersion:
        project = self.require_project(project_id)
        row = self._versions.get_for_agent(
            agent_id=agent_id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if row is None:
            raise NotFoundError("Agent version not found")
        snapshot = version_to_contract(row)
        self._validate_claim_tool_policy(snapshot)
        if row.status == AgentVersionStatus.PUBLISHED.value:
            return snapshot
        if (
            snapshot.intelligence
            and snapshot.intelligence.execution.budget.estimated_cost_microunits is not None
        ):
            raise ConflictError(
                "pricing_unavailable",
                "Cost limits require validated pricing; remove the cost limit before publishing",
            )
        strategy = snapshot.intelligence.models if snapshot.intelligence else None
        from xymphony_api.model_capabilities import openai_model_available, validate_strategy

        bindings = validate_strategy(snapshot)
        from xymphony_api.config import get_settings

        settings = get_settings()
        enabled = {normalize_llm_provider_key(key) for key in settings.enabled_llm_providers}
        if settings.xymphony_env == "production" and any(
            normalize_llm_provider_key(b.provider_key) not in enabled for b in bindings
        ):
            raise ConflictError(
                "provider_disabled",
                "Enable the configured LLM provider before publishing this version",
            )
        if strategy and any(
            normalize_llm_provider_key(b.provider_key) not in enabled for b in strategy.fallbacks
        ):
            raise ConflictError(
                "provider_disabled", "Fallback provider is not enabled by server policy"
            )
        expected_hash = row.config_hash
        groq_models = {
            b.model for b in bindings if normalize_llm_provider_key(b.provider_key) == "groq"
        }
        if groq_models:
            self._session.commit()
            for model in sorted(groq_models):
                try:
                    available = self._validate_groq_model(
                        model=model, api_key=os.getenv("GROQ_API_KEY", ""), version=snapshot
                    )
                except APIError as exc:
                    raise AppError(
                        code="provider_validation_unavailable",
                        message="Groq model availability could not be verified; retry publishing",
                        status_code=503,
                    ) from exc
                if not available:
                    raise ConflictError(
                        "groq_model_unavailable",
                        "A configured Groq model is unavailable to this account",
                    )
        if strategy and any(
            (
                strategy.primary,
                strategy.summary,
                strategy.extraction,
                strategy.fallbacks,
                strategy.required_capabilities,
            )
        ):
            openai_models = {
                b.model for b in bindings if normalize_llm_provider_key(b.provider_key) == "openai"
            }
            if openai_models:
                self._session.commit()
                for model in sorted(openai_models):
                    try:
                        available = openai_model_available(model, os.getenv("OPENAI_API_KEY", ""))
                    except APIError as exc:
                        raise AppError(
                            code="provider_validation_unavailable",
                            message="OpenAI model access cannot be verified; retry publishing",
                            status_code=503,
                        ) from exc
                    if not available:
                        raise ConflictError(
                            "model_unavailable", "A selected OpenAI model is unavailable"
                        )
        # No network calls while holding publication locks. Re-check membership
        # after the provider validation transaction gap before mutating anything.
        from xymphony_api.auth import revalidate_write_authorization

        revalidate_write_authorization(self._session)
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        self._session.refresh(row, with_for_update=True)
        if row.status == AgentVersionStatus.PUBLISHED.value:
            return version_to_contract(row)
        if row.status != AgentVersionStatus.DRAFT.value or row.config_hash != expected_hash:
            raise ConflictError("version_changed", "Draft changed during validation; publish again")
        from xymphony_api.job_models import VersionIndexGenerationRow

        generations = self._session.scalars(
            select(DocumentRow.active_generation_id)
            .join(
                AgentVersionKnowledgeBaseRow,
                AgentVersionKnowledgeBaseRow.knowledge_base_id == DocumentRow.knowledge_base_id,
            )
            .where(AgentVersionKnowledgeBaseRow.agent_version_id == row.id)
        ).all()
        if any(generation is None for generation in generations):
            raise ConflictError(
                "knowledge_not_indexed", "Wait for attached documents to finish indexing"
            )
        if (
            row.require_knowledge
            or (snapshot.intelligence and snapshot.intelligence.grounding.citations_required)
        ) and not generations:
            raise ConflictError(
                "knowledge_required", "Attach and index knowledge before publishing this version"
            )
        self._session.add_all(
            [
                VersionIndexGenerationRow(agent_version_id=row.id, generation_id=generation)
                for generation in generations
                if generation is not None
            ]
        )
        row.status = AgentVersionStatus.PUBLISHED.value
        row.published_at = datetime.now(tz=UTC)
        self._session.flush()
        return version_to_contract(row)


class SessionService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._tenants = TenantRepository(session)
        self._agents = AgentRepository(session)
        self._versions = AgentVersionRepository(session)
        self._sessions = SessionRepository(session)
        self._conversation = ConversationRepository(session)

    def require_project(self, project_id: UUID) -> ProjectRow:
        project = self._tenants.get_project(project_id)
        if project is None:
            raise NotFoundError("Project not found")
        return project

    def create_session(
        self,
        project_id: UUID,
        body: SessionCreateRequest,
        *,
        created_by: UUID | None = None,
    ) -> SessionContract:
        project = self.require_project(project_id)
        session_identity = uuid4()
        if body.client_request_id is not None:
            session_identity = uuid5(project_id, f"{created_by}:{body.client_request_id}")
            self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": "session-create:" + session_identity.hex},
            )
            existing = self._sessions.get(
                session_identity, organization_id=project.organization_id, project_id=project_id
            )
            if existing is not None:
                if (
                    existing.created_by != created_by
                    or existing.channel != body.channel.value
                    or (body.agent_id is not None and existing.agent_id != body.agent_id)
                    or (
                        body.agent_version_id is not None
                        and existing.agent_version_id != body.agent_version_id
                    )
                    or existing.workflow_version_id != body.workflow_version_id
                    or existing.deployment_id != body.deployment_id
                ):
                    raise ConflictError(
                        "idempotency_conflict", "Request key was used for another configuration"
                    )
                return session_to_contract(existing)
        if (body.channel == Channel.TELEPHONY and created_by is not None) or (
            body.livekit_room
            and body.livekit_room.startswith("claim-call-")
            and body.channel != Channel.TELEPHONY
        ):
            raise ConflictError("telephone_room_private", "Use the authorized claim call API")
        deployment = None
        if body.deployment_id is not None:
            deployment = self._session.scalar(
                select(DeploymentRow).where(
                    DeploymentRow.id == body.deployment_id,
                    DeploymentRow.project_id == project.id,
                    DeploymentRow.organization_id == project.organization_id,
                )
            )
            if deployment is None:
                raise NotFoundError("Deployment not found")
            if deployment.status != "active":
                raise ConflictError("deployment_inactive", "Deployment is not active")
            if body.agent_id is not None and body.agent_id != deployment.agent_id:
                raise ConflictError("deployment_agent_mismatch", "Agent does not match deployment")
            if body.agent_version_id is not None:
                raise ConflictError(
                    "deployment_version_conflict", "Deployment selects the agent version"
                )
        agent_id = deployment.agent_id if deployment is not None else body.agent_id
        if agent_id is None:
            raise ConflictError("agent_required", "Provide an agent or active deployment")
        agent = self._agents.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            agent_id=agent_id,
        )
        if agent is None:
            raise NotFoundError("Agent not found")

        version_row: AgentVersionRow | None
        if deployment is not None:
            version_row = self._versions.get_for_agent(
                agent_id=agent.id,
                organization_id=project.organization_id,
                project_id=project.id,
                version_id=deployment.agent_version_id,
            )
            if version_row is None or version_row.status != AgentVersionStatus.PUBLISHED.value:
                raise ConflictError(
                    "deployment_version_unavailable", "Deployment version is unavailable"
                )
        elif body.agent_version_id is not None:
            version_row = self._versions.get_for_agent(
                agent_id=agent.id,
                organization_id=project.organization_id,
                project_id=project.id,
                version_id=body.agent_version_id,
            )
            if version_row is None:
                raise NotFoundError("Agent version not found")
            if version_row.status != AgentVersionStatus.PUBLISHED.value:
                raise ConflictError(
                    "version_not_published",
                    "Sessions can only use a published AgentVersion",
                )
        else:
            version_row = self._versions.get_latest_published_for_agent(
                agent_id=agent.id,
                organization_id=project.organization_id,
                project_id=project.id,
            )
            if version_row is None:
                raise ConflictError(
                    "no_published_version",
                    "Agent has no published version; publish a version or specify agent_version_id",
                )

        if body.workflow_version_id is not None:
            workflow_version = self._session.scalar(
                select(WorkflowVersionRow).where(
                    WorkflowVersionRow.id == body.workflow_version_id,
                    WorkflowVersionRow.project_id == project.id,
                    WorkflowVersionRow.organization_id == project.organization_id,
                )
            )
            if workflow_version is None:
                raise NotFoundError("Workflow version not found")
            if workflow_version.status != "published":
                raise ConflictError(
                    "workflow_not_published", "Sessions require a published workflow version"
                )
            graph = WorkflowGraph.model_validate(workflow_version.graph)
            node_types = {node.type for node in graph.nodes}
            if WorkflowNodeType.TOOL in node_types:
                bound_names = {
                    binding.tool_name
                    for binding in version_to_contract(version_row).tools
                    if binding.enabled
                }
                associations = AgentVersionToolRepository(self._session).list_for_version(
                    agent_version_id=version_row.id
                )
                for association in associations:
                    definition = association.tool_definition
                    if (
                        association.enabled
                        and definition.enabled
                        and definition.project_id == project.id
                        and definition.organization_id == project.organization_id
                    ):
                        bound_names.add(definition.name)
                missing = {
                    str(node.config["tool_name"])
                    for node in graph.nodes
                    if node.type == WorkflowNodeType.TOOL
                    and str(node.config["tool_name"]) not in bound_names
                }
                if missing:
                    raise ConflictError(
                        "workflow_tool_unavailable",
                        "The published agent version is missing workflow tools: "
                        + ", ".join(sorted(missing)),
                    )
            if WorkflowNodeType.RAG in node_types and not AgentVersionKnowledgeBaseRepository(
                self._session
            ).list_for_version(agent_version_id=version_row.id):
                raise ConflictError(
                    "workflow_knowledge_unavailable",
                    "The published agent version needs an attached knowledge base",
                )

        now = datetime.now(tz=UTC)
        subject_id = None
        identity_authority = "anonymous"
        if created_by is not None and body.channel == Channel.PLAYGROUND:
            # Only the authenticated route supplies created_by; client subject IDs
            # are intentionally absent from SessionCreateRequest.
            subject_id = self._session.scalar(
                insert(CallerSubjectRow)
                .values(
                    id=uuid4(),
                    organization_id=project.organization_id,
                    project_id=project.id,
                    dashboard_actor_id=created_by,
                )
                .on_conflict_do_update(
                    constraint="uq_subject_project_actor",
                    set_={"dashboard_actor_id": created_by},
                )
                .returning(CallerSubjectRow.id)
            )
            identity_authority = "authenticated_dashboard"
        row = SessionRow(
            subject_id=subject_id,
            identity_authority=identity_authority,
            id=session_identity,
            organization_id=project.organization_id,
            project_id=project.id,
            agent_id=agent.id,
            agent_version_id=version_row.id,
            created_by=created_by,
            workflow_version_id=body.workflow_version_id,
            deployment_id=deployment.id if deployment is not None else None,
            status=SessionStatus.INITIALIZING.value,
            channel=body.channel.value,
            livekit_room=body.livekit_room,
            config_hash=version_row.config_hash,
            started_at=now,
            updated_at=now,
        )
        self._sessions.create(row)
        logger.info(
            "session_created",
            extra={
                "session_id": str(row.id),
                "agent_id": str(agent.id),
                "agent_version_id": str(version_row.id),
            },
        )
        return session_to_contract(row)

    def get_session(self, project_id: UUID, session_id: UUID) -> SessionContract:
        project = self.require_project(project_id)
        row = self._sessions.get(
            session_id,
            organization_id=project.organization_id,
            project_id=project.id,
        )
        if row is None:
            raise NotFoundError("Session not found")
        return session_to_contract(row)

    def _locked_session(self, project_id: UUID, session_id: UUID) -> SessionRow:
        project = self.require_project(project_id)
        row = self._sessions.get(
            session_id,
            organization_id=project.organization_id,
            project_id=project.id,
            for_update=True,
        )
        if row is None:
            raise NotFoundError("Session not found")
        return row

    def stop_session(
        self, project_id: UUID, session_id: UUID, *, expected_room: str | None = None
    ) -> SessionContract:
        row = self._locked_session(project_id, session_id)
        if expected_room is not None and row.livekit_room != expected_room:
            # Idempotent stale Stop must never pause a newer browser attempt.
            return session_to_contract(row)
        if row.status in {
            SessionStatus.COMPLETED.value,
            SessionStatus.FAILED.value,
            SessionStatus.TERMINATED.value,
        }:
            raise ConflictError("session_ended", "This session cannot be stopped")
        if row.status != SessionStatus.PAUSED.value:
            row.status = SessionStatus.PAUSED.value
            row.livekit_room = None
            row.updated_at = datetime.now(tz=UTC)
            self._sessions.update(row)
            logger.info(
                "session_paused",
                extra={"project_id": str(project_id), "session_id": str(session_id)},
            )
        return session_to_contract(row)

    def resume_session(self, project_id: UUID, session_id: UUID) -> SessionContract:
        row = self._locked_session(project_id, session_id)
        if row.status in {
            SessionStatus.COMPLETED.value,
            SessionStatus.FAILED.value,
            SessionStatus.TERMINATED.value,
        }:
            raise ConflictError("session_ended", "This session cannot be resumed")
        if row.status == SessionStatus.PAUSED.value:
            row.status = SessionStatus.INITIALIZING.value
            row.livekit_room = None
            row.error_code = None
            row.updated_at = datetime.now(tz=UTC)
            self._sessions.update(row)
            logger.info(
                "session_resumed",
                extra={"project_id": str(project_id), "session_id": str(session_id)},
            )
        return session_to_contract(row)

    def complete_session(self, project_id: UUID, session_id: UUID) -> SessionContract:
        row = self._locked_session(project_id, session_id)
        if row.status in {SessionStatus.FAILED.value, SessionStatus.TERMINATED.value}:
            raise ConflictError("session_ended", "This session has already ended")
        if row.status != SessionStatus.COMPLETED.value:
            row.status = SessionStatus.COMPLETED.value
            row.ended_at = datetime.now(tz=UTC)
            row.end_reason = "user_stop"
            row.livekit_room = None
            row.error_code = None
            row.updated_at = row.ended_at
            self._sessions.update(row)
            logger.info(
                "session_completed",
                extra={"project_id": str(project_id), "session_id": str(session_id)},
            )
        return session_to_contract(row)

    def prepare_voice_session(
        self, project_id: UUID, session_id: UUID, *, connection_id: UUID | None = None
    ) -> str:
        """Assign a room scoped to an authorized, live session."""
        row = self._locked_session(project_id, session_id)
        if row.channel == "telephony" or (row.livekit_room or "").startswith("claim-call-"):
            raise ConflictError(
                "telephone_room_private", "Telephone rooms are managed by call orchestration"
            )
        if row.status in {
            SessionStatus.COMPLETED.value,
            SessionStatus.FAILED.value,
            SessionStatus.TERMINATED.value,
        }:
            raise ConflictError("session_ended", "This session has ended; create a new session")
        if row.status == SessionStatus.PAUSED.value:
            row.status = SessionStatus.INITIALIZING.value
            row.livekit_room = None
            row.error_code = None
        from xymphony_api.voice_policy import browser_identity, pending_expired

        server_now = float(
            self._session.execute(
                select(func.extract("epoch", func.clock_timestamp()))
            ).scalar_one()
        )
        connection_id = connection_id or uuid4()
        identity = f"browser-{connection_id.hex}"
        if row.livekit_room is not None:
            if browser_identity(row.livekit_room) == identity:
                if row.status == SessionStatus.INITIALIZING.value and pending_expired(
                    row.livekit_room, server_now
                ):
                    raise ConflictError(
                        "voice_connection_expired", "Voice startup expired; try again"
                    )
                return row.livekit_room
            if not (
                row.status == SessionStatus.INITIALIZING.value
                and pending_expired(row.livekit_room, server_now)
            ):
                raise ConflictError(
                    "voice_connection_owned", "Voice is active in another connection; stop it first"
                )
        if row.livekit_room is None or browser_identity(row.livekit_room) != identity:
            stamp = int(server_now)
            row.livekit_room = f"xymphony-voice-{row.id.hex}-{connection_id.hex}-{stamp}"
            row.updated_at = datetime.now(tz=UTC)
            self._sessions.update(row)
        return row.livekit_room

    def list_sessions(
        self, project_id: UUID, *, limit: int = 50, offset: int = 0
    ) -> list[SessionContract]:
        project = self.require_project(project_id)
        rows = self._sessions.list_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            limit=limit,
            offset=offset,
        )
        return [session_to_contract(row) for row in rows]

    def update_session_status(
        self, project_id: UUID, session_id: UUID, status: SessionStatus
    ) -> SessionContract:
        project = self.require_project(project_id)
        row = self._sessions.get(
            session_id,
            organization_id=project.organization_id,
            project_id=project.id,
        )
        if row is None:
            raise NotFoundError("Session not found")
        row.status = status.value
        row.updated_at = datetime.now(tz=UTC)
        self._sessions.update(row)
        return session_to_contract(row)

    def list_messages(
        self, project_id: UUID, session_id: UUID, *, limit: int = 200, offset: int = 0
    ) -> list[Message]:
        project = self.require_project(project_id)
        row = self._sessions.get(
            session_id,
            organization_id=project.organization_id,
            project_id=project.id,
        )
        if row is None:
            raise NotFoundError("Session not found")
        rows = self._conversation.list_for_session(
            session_id,
            organization_id=project.organization_id,
            limit=limit,
            offset=offset,
            recent=False,
        )
        return [message_to_contract(item) for item in rows]


class ToolService:
    """Control-plane CRUD for tool definitions and version-tool associations."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._tenants = TenantRepository(session)
        self._tools = ToolDefinitionRepository(session)
        self._agents = AgentRepository(session)
        self._versions = AgentVersionRepository(session)
        self._version_tools = AgentVersionToolRepository(session)

    def require_project(self, project_id: UUID) -> ProjectRow:
        project = self._tenants.get_project(project_id)
        if project is None:
            raise NotFoundError("Project not found")
        return project

    # --- Tool Definition CRUD ---

    def create_tool(self, project_id: UUID, body: ToolCreateRequest) -> ToolDefinition:
        project = self.require_project(project_id)
        # Unique-name check within project
        existing = self._tools.get_by_name_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            name=body.name,
        )
        if existing is not None:
            raise ConflictError(
                "tool_name_exists",
                f"A tool named '{body.name}' already exists in this project",
            )
        now = datetime.now(tz=UTC)
        row = ToolDefinitionRow(
            id=uuid4(),
            organization_id=project.organization_id,
            project_id=project.id,
            name=body.name,
            description=body.description,
            tool_type=body.tool_type.value,
            parameters=dict(body.parameters),
            config=dict(body.config),
            enabled=body.enabled,
            created_at=now,
            updated_at=now,
        )
        self._tools.add(row)
        logger.info(
            "tool_created",
            extra={"tool_id": str(row.id), "project_id": str(project.id)},
        )
        return tool_definition_to_contract(row)

    def list_tools(
        self, project_id: UUID, *, limit: int, cursor: UUID | None
    ) -> tuple[list[ToolDefinition], str | None]:
        project = self.require_project(project_id)
        rows = self._tools.list_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            limit=limit + 1,
            cursor=cursor,
        )
        next_cursor: str | None = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = str(rows[-1].id)
        return [tool_definition_to_contract(row) for row in rows], next_cursor

    def get_tool(self, project_id: UUID, tool_id: UUID) -> ToolDefinition:
        project = self.require_project(project_id)
        row = self._tools.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            tool_id=tool_id,
        )
        if row is None:
            raise NotFoundError("Tool not found")
        return tool_definition_to_contract(row)

    def update_tool(
        self, project_id: UUID, tool_id: UUID, body: ToolUpdateRequest
    ) -> ToolDefinition:
        self._assert_tool_mutable(project_id, tool_id)
        project = self.require_project(project_id)
        row = self._tools.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            tool_id=tool_id,
        )
        if row is None:
            raise NotFoundError("Tool not found")
        # Unique-name check if renaming
        if body.name is not None and body.name != row.name:
            conflict = self._tools.get_by_name_in_project(
                project_id=project.id,
                organization_id=project.organization_id,
                name=body.name,
            )
            if conflict is not None:
                raise ConflictError(
                    "tool_name_exists",
                    f"A tool named '{body.name}' already exists in this project",
                )
            row.name = body.name
        if body.description is not None:
            row.description = body.description
        if body.tool_type is not None:
            row.tool_type = body.tool_type.value
        if body.parameters is not None:
            row.parameters = dict(body.parameters)
        if body.config is not None:
            row.config = dict(body.config)
        if body.enabled is not None:
            row.enabled = body.enabled
        row.updated_at = datetime.now(tz=UTC)
        self._session.flush()
        return tool_definition_to_contract(row)

    def delete_tool(self, project_id: UUID, tool_id: UUID) -> None:
        self._assert_tool_mutable(project_id, tool_id)
        project = self.require_project(project_id)
        row = self._tools.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            tool_id=tool_id,
        )
        if row is None:
            raise NotFoundError("Tool not found")
        self._tools.delete(row)

    def _assert_tool_mutable(self, project_id: UUID, tool_id: UUID) -> None:
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        published_reference = self._session.scalar(
            select(AgentVersionToolRow.agent_version_id)
            .join(AgentVersionRow, AgentVersionRow.id == AgentVersionToolRow.agent_version_id)
            .where(
                AgentVersionToolRow.tool_definition_id == tool_id,
                AgentVersionRow.project_id == project_id,
                AgentVersionRow.status != AgentVersionStatus.DRAFT.value,
            )
            .limit(1)
        )
        if published_reference is not None:
            raise ConflictError(
                "published_tool_immutable", "Tool is used by a published version; create a new tool"
            )

    # --- Agent Version ↔ Tool associations ---

    def _require_draft_version(
        self, project_id: UUID, agent_id: UUID, version_id: UUID
    ) -> AgentVersionRow:
        """Resolve and return the version, raising on not-found or published."""
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            agent_id=agent_id,
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        version_row = self._versions.get_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if version_row is None:
            raise NotFoundError("Agent version not found")
        self._session.refresh(version_row, with_for_update=True)
        if version_row.status != AgentVersionStatus.DRAFT.value:
            raise ConflictError(
                "conflict_published_immutable",
                "Published AgentVersion is immutable; cannot modify tool associations",
            )
        return version_row

    def attach_tool(
        self,
        project_id: UUID,
        agent_id: UUID,
        version_id: UUID,
        tool_id: UUID,
    ) -> ToolDefinition:
        version_row = self._require_draft_version(project_id, agent_id, version_id)
        project = self.require_project(project_id)
        tool_row = self._tools.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            tool_id=tool_id,
        )
        if tool_row is None:
            raise NotFoundError("Tool not found")
        self._version_tools.attach(
            agent_version_id=version_row.id,
            tool_definition_id=tool_row.id,
        )
        logger.info(
            "tool_attached",
            extra={"version_id": str(version_row.id), "tool_id": str(tool_row.id)},
        )
        return tool_definition_to_contract(tool_row)

    def detach_tool(
        self,
        project_id: UUID,
        agent_id: UUID,
        version_id: UUID,
        tool_id: UUID,
    ) -> None:
        version_row = self._require_draft_version(project_id, agent_id, version_id)
        removed = self._version_tools.detach(
            agent_version_id=version_row.id,
            tool_definition_id=tool_id,
        )
        if not removed:
            raise NotFoundError("Tool is not attached to this version")

    def list_version_tools(
        self,
        project_id: UUID,
        agent_id: UUID,
        version_id: UUID,
    ) -> list[ToolDefinition]:
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            agent_id=agent_id,
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        version_row = self._versions.get_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if version_row is None:
            raise NotFoundError("Agent version not found")
        assocs = self._version_tools.list_for_version(
            agent_version_id=version_row.id,
        )
        return [tool_definition_to_contract(a.tool_definition) for a in assocs]


class KnowledgeBaseService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._tenants = TenantRepository(session)
        self._knowledge_bases = KnowledgeBaseRepository(session)
        self._agents = AgentRepository(session)
        self._versions = AgentVersionRepository(session)
        self._associations = AgentVersionKnowledgeBaseRepository(session)

    def require_project(self, project_id: UUID) -> ProjectRow:
        project = self._tenants.get_project(project_id)
        if project is None:
            raise NotFoundError("Project not found")
        return project

    def create_knowledge_base(
        self,
        project_id: UUID,
        body: KnowledgeBaseCreateRequest,
    ) -> KnowledgeBaseRow:
        project = self.require_project(project_id)

        row = self._knowledge_bases.create(
            organization_id=project.organization_id,
            project_id=project.id,
            name=body.name,
            description=body.description,
        )

        logger.info(
            "knowledge_base_created",
            extra={
                "knowledge_base_id": str(row.id),
                "project_id": str(project.id),
            },
        )
        return row

    def list_knowledge_bases(
        self,
        project_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[KnowledgeBaseRow]:
        project = self.require_project(project_id)

        return self._knowledge_bases.list_in_project(
            project_id=project.id,
            organization_id=project.organization_id,
            limit=limit,
            offset=offset,
        )

    def attach_to_version(
        self, project_id: UUID, agent_id: UUID, version_id: UUID, knowledge_base_id: UUID
    ) -> KnowledgeBaseRow:
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        version = self._versions.get_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if version is None:
            raise NotFoundError("Agent version not found")
        if version.status != AgentVersionStatus.DRAFT.value:
            raise ConflictError(
                "conflict_published_immutable", "Published AgentVersion is immutable"
            )
        knowledge_base = self._knowledge_bases.get(knowledge_base_id)
        if (
            knowledge_base is None
            or knowledge_base.project_id != project.id
            or knowledge_base.organization_id != project.organization_id
        ):
            raise NotFoundError("Knowledge base not found")
        self._associations.attach(
            agent_version_id=version.id,
            knowledge_base_id=knowledge_base.id,
        )
        return knowledge_base

    def delete_knowledge_base(self, project_id: UUID, knowledge_base_id: UUID) -> None:
        # The same transaction lock is held by attachment and publication;
        # a concurrent draft publication cannot race this integrity check.
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        project = self.require_project(project_id)
        row = self._session.scalar(
            select(KnowledgeBaseRow)
            .where(
                KnowledgeBaseRow.id == knowledge_base_id,
                KnowledgeBaseRow.project_id == project.id,
                KnowledgeBaseRow.organization_id == project.organization_id,
            )
            .with_for_update()
        )
        if row is None:
            raise NotFoundError("Knowledge base not found")
        immutable_reference = self._session.scalar(
            select(AgentVersionRow.id)
            .join(
                AgentVersionKnowledgeBaseRow,
                AgentVersionKnowledgeBaseRow.agent_version_id == AgentVersionRow.id,
            )
            .where(
                AgentVersionKnowledgeBaseRow.knowledge_base_id == row.id,
                AgentVersionRow.status != AgentVersionStatus.DRAFT.value,
            )
            .limit(1)
        )
        if immutable_reference is not None:
            raise ConflictError(
                "knowledge_base_in_use",
                "This knowledge base is used by an immutable published version and cannot "
                "be deleted. Its knowledge must remain available to pinned sessions.",
            )
        self._session.delete(row)
        self._session.flush()
        logger.info(
            "knowledge_base_deleted",
            extra={
                "knowledge_base_id": str(knowledge_base_id),
                "project_id": str(project.id),
            },
        )

    def list_version_knowledge_bases(
        self, project_id: UUID, agent_id: UUID, version_id: UUID
    ) -> list[KnowledgeBaseRow]:
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        version = self._versions.get_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if version is None:
            raise NotFoundError("Agent version not found")
        associations = self._session.scalars(
            select(AgentVersionKnowledgeBaseRow)
            .where(AgentVersionKnowledgeBaseRow.agent_version_id == version.id)
            .order_by(AgentVersionKnowledgeBaseRow.created_at.asc())
        ).all()
        return [
            association.knowledge_base
            for association in associations
            if association.knowledge_base.project_id == project.id
            and association.knowledge_base.organization_id == project.organization_id
        ]

    def detach_from_version(
        self, project_id: UUID, agent_id: UUID, version_id: UUID, knowledge_base_id: UUID
    ) -> None:
        self._session.execute(
            select(ProjectRow.id).where(ProjectRow.id == project_id).with_for_update()
        )
        project = self.require_project(project_id)
        agent = self._agents.get_in_project(
            project_id=project.id, organization_id=project.organization_id, agent_id=agent_id
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        version = self._versions.get_for_agent(
            agent_id=agent.id,
            organization_id=project.organization_id,
            project_id=project.id,
            version_id=version_id,
        )
        if version is None:
            raise NotFoundError("Agent version not found")
        if version.status != AgentVersionStatus.DRAFT.value:
            raise ConflictError(
                "conflict_published_immutable", "Published AgentVersion is immutable"
            )
        if not self._associations.detach(
            agent_version_id=version.id,
            knowledge_base_id=knowledge_base_id,
        ):
            raise NotFoundError("Knowledge base is not attached to this version")


class DocumentService:
    """Control-plane document management for knowledge bases."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._knowledge_bases = KnowledgeBaseRepository(session)
        self._documents = DocumentRepository(session)
        self._ingestion = DocumentIngestionService(session)

    def require_knowledge_base(self, knowledge_base_id: UUID) -> KnowledgeBaseRow:
        knowledge_base = self._knowledge_bases.get(knowledge_base_id)
        if knowledge_base is None:
            raise NotFoundError("Knowledge base not found")
        return knowledge_base

    def create_document(
        self,
        knowledge_base_id: UUID,
        body: DocumentCreateRequest,
    ) -> DocumentRow:
        knowledge_base = self.require_knowledge_base(knowledge_base_id)

        from pathlib import Path

        from xymphony_api.structured_data import parse_dataset

        extension = Path(body.name).suffix.lower()
        if extension in {".csv", ".json"}:
            try:
                parse_dataset(body.content, extension)
            except ValueError:
                raise AppError(
                    code="invalid_dataset",
                    message="Dataset must contain bounded, consistently typed flat records",
                    status_code=422,
                ) from None

        from xymphony_api.config import get_settings

        settings = get_settings()
        self._session.execute(
            select(ProjectRow.id)
            .where(ProjectRow.id == knowledge_base.project_id)
            .with_for_update()
        )
        count, stored = self._session.execute(
            select(
                func.count(DocumentRow.id),
                func.coalesce(func.sum(func.octet_length(DocumentRow.content)), 0),
            )
            .join(KnowledgeBaseRow, KnowledgeBaseRow.id == DocumentRow.knowledge_base_id)
            .where(KnowledgeBaseRow.project_id == knowledge_base.project_id)
        ).one()
        if (
            count >= settings.project_document_limit
            or stored + len(body.content.encode()) > settings.project_knowledge_bytes
        ):
            raise AppError(
                code="knowledge_quota_exceeded",
                message="Project knowledge limit reached",
                status_code=429,
            )
        document = self._documents.create(
            knowledge_base_id=knowledge_base.id,
            name=body.name,
            content=body.content,
        )

        self._ingestion.ingest_document(document_id=document.id)

        logger.info(
            "document_created",
            extra={
                "document_id": str(document.id),
                "knowledge_base_id": str(knowledge_base.id),
            },
        )

        return document

    def list_documents(
        self,
        knowledge_base_id: UUID,
    ) -> list[DocumentRow]:
        knowledge_base = self.require_knowledge_base(knowledge_base_id)

        return self._documents.list_in_knowledge_base(
            knowledge_base_id=knowledge_base.id,
        )


class DocumentIngestionService:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._documents = DocumentRepository(session)
        self._chunks = DocumentChunkRepository(session)

    def ingest_document(
        self,
        *,
        document_id: UUID,
    ) -> DocumentRow:
        document = self._documents.get(document_id)
        if document is None:
            raise NotFoundError("Document not found")

        from xymphony_api.index_jobs import enqueue_index

        enqueue_index(self._session, document)
        return document
