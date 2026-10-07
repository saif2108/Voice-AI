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
