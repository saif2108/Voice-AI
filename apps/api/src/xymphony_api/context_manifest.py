"""Short, fenced transactions for redacted context selection evidence."""

from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.models import ContextSnapshotRow, SessionRow
from xymphony_api.persistence.scoped import Guard
from xymphony_contracts.intelligence import ContextManifest
from xymphony_runtime.context import RuntimeContext


class PostgresContextManifestRecorder:
    def __init__(self, factory: sessionmaker[Session], guard: Guard | None = None) -> None:
        self.factory = factory
        self.guard = guard

    def record(self, context: RuntimeContext, turn_id: UUID, manifest: ContextManifest) -> UUID:
        request_id = uuid4()
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            scoped = sql.scalar(
                select(SessionRow.id).where(
                    SessionRow.id == context.session_id,
                    SessionRow.project_id == context.project_id,
                    SessionRow.organization_id == context.organization_id,
                    SessionRow.agent_id == context.agent_id,
                    SessionRow.agent_version_id == context.agent_version_id,
                )
            )
            if scoped is None:
                raise ValueError("Context manifest does not match the pinned session")
            sql.add(
                ContextSnapshotRow(
                    id=request_id,
                    organization_id=context.organization_id,
                    project_id=context.project_id,
                    session_id=context.session_id,
                    agent_version_id=context.agent_version_id,
                    turn_id=turn_id,
                    manifest=manifest.model_dump(mode="json"),
                )
            )
        return request_id

    def fork(
        self,
        context: RuntimeContext,
        turn_id: UUID,
        previous_request_id: UUID,
        provider_key: str,
        model: str,
        reason: str,
    ) -> UUID:
        from xymphony_api.knowledge_models import GroundingManifestRow

        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            previous = sql.get(ContextSnapshotRow, previous_request_id)
            if (
                previous is None
                or previous.session_id != context.session_id
                or previous.project_id != context.project_id
                or previous.organization_id != context.organization_id
                or previous.agent_version_id != context.agent_version_id
                or previous.turn_id != turn_id
            ):
                raise ValueError("Fallback request scope mismatch")
            manifest = ContextManifest.model_validate(
                {
                    **previous.manifest,
                    "provider_key": provider_key,
                    "model": model,
                    "fallback_from_request_id": str(previous_request_id),
                    "fallback_reason": reason,
                }
            )
            request_id = uuid4()
            sql.add(
                ContextSnapshotRow(
                    id=request_id,
                    organization_id=context.organization_id,
                    project_id=context.project_id,
                    session_id=context.session_id,
                    agent_version_id=context.agent_version_id,
                    turn_id=turn_id,
                    manifest=manifest.model_dump(mode="json"),
                )
            )
            sql.flush()
            grounding = sql.get(GroundingManifestRow, previous_request_id)
            if grounding is not None:
                sql.add(
                    GroundingManifestRow(request_id=request_id, manifest=dict(grounding.manifest))
                )
            return request_id
