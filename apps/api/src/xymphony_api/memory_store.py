"""Scoped relational memory lifecycle and bounded production recall."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql import Select

from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.mapping import version_to_contract
from xymphony_api.memory_models import (
    MemoryItemRow,
    MemoryLifecycleRow,
    MemoryRevisionRow,
    MemoryScopeGenerationRow,
    MemorySourceRow,
)
from xymphony_api.models import (
    AgentRow,
    AgentVersionRow,
    ConversationMessageRow,
    ConversationSummaryRow,
    SessionRow,
)
from xymphony_contracts.intelligence import MemoryPolicy
from xymphony_contracts.memory import (
    MemoryCorrect,
    MemoryCreate,
    MemoryDetail,
    MemoryRevisionView,
    MemorySourceView,
    MemoryTransition,
    MemoryView,
)
from xymphony_runtime.memory_config import MemoryEntry, MemoryIdentityContext


def lock_memory_project(sql: Session, project_id: UUID) -> None:
    sql.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"memory:{project_id}", 0)))
    )


def memory_scope_generation(
    sql: Session, agent_id: UUID, scope: str, scope_id: UUID
) -> MemoryScopeGenerationRow:
    row = sql.get(MemoryScopeGenerationRow, (agent_id, scope, scope_id), with_for_update=True)
    if row is None:
        row = MemoryScopeGenerationRow(
            agent_id=agent_id, scope=scope, scope_id=scope_id, generation=0
        )
        sql.add(row)
        sql.flush()
    return row


def memory_view(row: MemoryItemRow) -> MemoryView:
    return MemoryView.model_validate(row, from_attributes=True)


class MemoryService:
    def __init__(self, sql: Session, project_id: UUID, agent_id: UUID, actor_id: UUID) -> None:
        self.sql = sql
        self.project_id, self.agent_id, self.actor_id = project_id, agent_id, actor_id
        agent = sql.scalar(
            select(AgentRow).where(AgentRow.id == agent_id, AgentRow.project_id == project_id)
        )
        if agent is None:
            raise NotFoundError("Agent not found")
        self.organization_id = agent.organization_id

    def _query(self) -> Select[tuple[MemoryItemRow]]:
        return select(MemoryItemRow).where(
            MemoryItemRow.project_id == self.project_id,
            MemoryItemRow.organization_id == self.organization_id,
            MemoryItemRow.agent_id == self.agent_id,
            MemoryItemRow.created_by == self.actor_id,
        )

    def _row(self, memory_id: UUID) -> MemoryItemRow:
        lock_memory_project(self.sql, self.project_id)
        row = self.sql.scalar(self._query().where(MemoryItemRow.id == memory_id).with_for_update())
        if row is None:
            raise NotFoundError("Memory not found")
        if row.status not in {
            "forgotten",
            "rejected",
            "superseded",
            "expired",
        } and row.expires_at <= datetime.now(UTC):
            row.status = "expired"
            self._event(row, "expired")
        return row

    def _event(self, row: MemoryItemRow, action: str) -> None:
        self.sql.add(
            MemoryLifecycleRow(
                memory_id=row.id, action=action, revision=row.revision, actor_id=self.actor_id
            )
        )
        row.updated_at = datetime.now(UTC)

    def _revision(self, row: MemoryItemRow, message_ids: tuple[UUID, ...] = ()) -> None:
        revision = MemoryRevisionRow(
            memory_id=row.id, revision=row.revision, content=row.content, origin=row.origin
        )
        self.sql.add(revision)
        self.sql.flush()
        if message_ids:
            self.sql.add_all(
                [
                    MemorySourceRow(revision_id=revision.id, kind="message", message_id=value)
                    for value in message_ids
                ]
            )
        else:
            self.sql.add(MemorySourceRow(revision_id=revision.id, kind="explicit"))

    def _invalidate_summaries(self, row: MemoryItemRow) -> None:
        memory_scope_generation(self.sql, row.agent_id, row.scope, row.scope_id).generation += 1
        sessions = select(SessionRow.id).where(
            SessionRow.project_id == self.project_id,
            SessionRow.agent_id == self.agent_id,
            SessionRow.subject_id == row.subject_id
            if row.scope == "subject"
            else SessionRow.id == row.session_id,
        )
        self.sql.execute(
            delete(ConversationSummaryRow).where(ConversationSummaryRow.session_id.in_(sessions))
        )

    def create(self, body: MemoryCreate) -> MemoryView:
        # Serialize quota and unique-key checks without a network call in this transaction.
        lock_memory_project(self.sql, self.project_id)
        self.sql.scalar(select(AgentRow).where(AgentRow.id == self.agent_id).with_for_update())
        session = self.sql.scalar(
            select(SessionRow).where(
                SessionRow.id == body.session_id,
                SessionRow.project_id == self.project_id,
                SessionRow.organization_id == self.organization_id,
                SessionRow.agent_id == self.agent_id,
                SessionRow.created_by == self.actor_id,
            )
        )
        if session is None:
            raise NotFoundError("Session not found")
        if body.scope == "subject" and session.subject_id is None:
            raise ConflictError(
                "memory_conflict",
                "This session has no verified persistent subject; use session scope",
            )
        scope_id = session.subject_id if body.scope == "subject" else session.id
        existing = self.sql.scalar(
            self._query().where(
                MemoryItemRow.scope == body.scope,
                MemoryItemRow.scope_id == scope_id,
                MemoryItemRow.key == body.key,
            )
        )
        if existing is not None:
            raise ConflictError(
                "memory_conflict",
                "Memory key already exists, including any forgetting tombstone; "
                "inspect or correct it",
            )
        total = (
            self.sql.scalar(
                select(func.count())
                .select_from(MemoryItemRow)
                .where(MemoryItemRow.project_id == self.project_id)
            )
            or 0
        )
        if total >= 1000:
            raise ConflictError("memory_conflict", "Project memory capacity reached")
        if body.source_message_ids:
            matched = set(
                self.sql.scalars(
                    select(ConversationMessageRow.id).where(
                        ConversationMessageRow.id.in_(body.source_message_ids),
                        ConversationMessageRow.session_id == session.id,
                        ConversationMessageRow.organization_id == self.organization_id,
                        ConversationMessageRow.status == "committed",
                    )
                )
            )
            if matched != set(body.source_message_ids):
                raise NotFoundError("Committed memory source not found in this session")
        version = self.sql.get(AgentVersionRow, session.agent_version_id)
        assert version is not None
        policy = version_to_contract(version).intelligence
        days = policy.memory.retention_days if policy else 30
        now = datetime.now(UTC)
        expires = body.expires_at or now + timedelta(days=days)
        if expires <= now or expires > now + timedelta(days=3650):
            raise ConflictError("memory_conflict", "Expiration must be within the next 3650 days")
        row = MemoryItemRow(
            organization_id=self.organization_id,
            project_id=self.project_id,
            agent_id=self.agent_id,
            created_by=self.actor_id,
            subject_id=session.subject_id if body.scope == "subject" else None,
            session_id=session.id if body.scope == "session" else None,
            scope=body.scope,
            scope_id=scope_id,
            category=body.category,
            key=body.key,
            content=body.content.strip(),
            origin="explicit",
            status="active",
            revision=1,
            expires_at=expires,
        )
        if not row.content:
            raise ConflictError("memory_conflict", "Memory content cannot be blank")
        self.sql.add(row)
        self.sql.flush()
        self._revision(row, body.source_message_ids)
        self._event(row, "created")
        memory_scope_generation(self.sql, row.agent_id, row.scope, row.scope_id).generation += 1
        self.sql.flush()
        return memory_view(row)

    def list(self, limit: int, offset: int) -> list[MemoryView]:
        rows = self.sql.scalars(
            self._query()
            .order_by(MemoryItemRow.updated_at.desc(), MemoryItemRow.id)
            .offset(offset)
            .limit(limit)
        )
        now = datetime.now(UTC)
        return [
            memory_view(row).model_copy(update={"status": "expired"})
            if row.status in {"active", "candidate", "conflicted"} and row.expires_at <= now
            else memory_view(row)
            for row in rows
        ]

    def inspect(self, memory_id: UUID, revision_offset: int = 0) -> MemoryDetail:
        row = self._row(memory_id)
        revisions = list(
            self.sql.scalars(
                select(MemoryRevisionRow)
                .where(MemoryRevisionRow.memory_id == row.id)
                .order_by(MemoryRevisionRow.revision.desc())
                .offset(revision_offset)
                .limit(101)
            )
        )
        more = len(revisions) > 100
        revisions = revisions[:100]
        sources = list(
            self.sql.scalars(
                select(MemorySourceRow)
                .where(MemorySourceRow.revision_id.in_([r.id for r in revisions]))
                .order_by(MemorySourceRow.id)
                .limit(1600)
            )
        )
        return MemoryDetail(
            item=memory_view(row),
            revisions=[
                MemoryRevisionView.model_validate(r, from_attributes=True) for r in revisions
            ],
            sources=[MemorySourceView.model_validate(s, from_attributes=True) for s in sources],
            next_revision_offset=revision_offset + 100 if more else None,
        )

    def correct(self, memory_id: UUID, body: MemoryCorrect) -> MemoryView:
        row = self._row(memory_id)
        if row.revision != body.expected_revision:
            raise ConflictError(
                "memory_conflict", "Memory revision changed; refresh before correcting"
            )
        if row.status == "forgotten":
            raise ConflictError("memory_conflict", "Forgotten memory cannot be resurrected")
        if not body.content.strip():
            raise ConflictError("memory_conflict", "Memory content cannot be blank")
        now = datetime.now(UTC)
        expires = body.expires_at or row.expires_at
        if expires <= now or expires > now + timedelta(days=3650):
            raise ConflictError("memory_conflict", "Choose a future expiration within 3650 days")
        row.revision += 1
        row.content, row.origin, row.status, row.expires_at = (
            body.content.strip(),
            "explicit",
            "active",
            expires,
        )
        self._revision(row)
        self._event(row, "corrected")
        self._invalidate_summaries(row)
        self.sql.flush()
        return memory_view(row)

    def transition(self, memory_id: UUID, body: MemoryTransition) -> MemoryView:
        row = self._row(memory_id)
        if row.revision != body.expected_revision:
            raise ConflictError(
                "memory_conflict", "Memory revision changed; refresh before changing status"
            )
        if row.status == "forgotten":
            raise ConflictError("memory_conflict", "Forgotten memory cannot be resurrected")
        if body.action == "activate" and (
            row.status not in {"candidate", "conflicted"} or row.expires_at <= datetime.now(UTC)
        ):
            raise ConflictError(
                "memory_conflict", "Only an unexpired candidate or conflict can be activated"
            )
        if body.action == "reject" and row.status not in {"candidate", "conflicted"}:
            raise ConflictError("memory_conflict", "Only a candidate or conflict can be rejected")
        if body.action == "supersede" and row.status != "active":
            raise ConflictError("memory_conflict", "Only active memory can be superseded")
        row.revision += 1
        row.status = {
            "activate": "active",
            "reject": "rejected",
            "supersede": "superseded",
            "forget": "forgotten",
        }[body.action]
        if body.action == "forget":
            row.content = None
            revisions = select(MemoryRevisionRow.id).where(MemoryRevisionRow.memory_id == row.id)
            self.sql.execute(
                delete(MemorySourceRow).where(MemorySourceRow.revision_id.in_(revisions))
            )
            self.sql.execute(
                update(MemoryRevisionRow)
                .where(MemoryRevisionRow.memory_id == row.id)
                .values(content=None)
            )
        self._revision(row)
        self._event(row, body.action)
        self._invalidate_summaries(row)
        self.sql.flush()
        return memory_view(row)


class PostgresMemoryStore:
    """No recall cache; every read rechecks session scope, status and expiration."""

    def __init__(self, factory: sessionmaker[Session], policy: MemoryPolicy) -> None:
        self.factory, self.policy = factory, policy

    def recall(
        self,
        *,
        agent_id: UUID,
        session_id: UUID,
        query: str,
        limit: int = 10,
        identity: MemoryIdentityContext | None = None,
    ) -> list[MemoryEntry]:
        if (
            not self.policy.enabled
            or identity is None
            or identity.project_id is None
            or identity.organization_id is None
        ):
            return []
        with self.factory.begin() as sql:
            sql.execute(text("SET LOCAL statement_timeout = '1000ms'"))
            session = sql.scalar(
                select(SessionRow).where(
                    SessionRow.id == session_id,
                    SessionRow.agent_id == agent_id,
                    SessionRow.project_id == identity.project_id,
                    SessionRow.organization_id == identity.organization_id,
                )
            )
            if (
                session is None
                or identity.subject_id != session.subject_id
                or identity.agent_id != agent_id
                or identity.session_id != session_id
                or identity.user_id != session.created_by
            ):
                return []
            version = sql.get(AgentVersionRow, session.agent_version_id)
            pinned = version_to_contract(version).intelligence if version else None
            if pinned is None or pinned.memory != self.policy:
                return []
            scope = (
                "subject" if self.policy.scope == "subject" and session.subject_id else "session"
            )
            scope_id = session.subject_id if scope == "subject" else session.id
            rows = sql.scalars(
                select(MemoryItemRow)
                .where(
                    MemoryItemRow.project_id == session.project_id,
                    MemoryItemRow.organization_id == session.organization_id,
                    MemoryItemRow.agent_id == agent_id,
                    MemoryItemRow.scope == scope,
                    MemoryItemRow.scope_id == scope_id,
                    MemoryItemRow.status == "active",
                    MemoryItemRow.category.in_(self.policy.categories),
                    MemoryItemRow.expires_at > datetime.now(UTC),
                )
                .order_by(
                    func.ts_rank(
                        func.to_tsvector("simple", MemoryItemRow.content),
                        func.plainto_tsquery("simple", query[:512]),
                    ).desc(),
                    MemoryItemRow.updated_at.desc(),
                    MemoryItemRow.id,
                )
                .limit(min(max(limit, 1), self.policy.recall_limit, 20))
            )
            return [
                MemoryEntry(content=row.content, memory_id=str(row.id), revision=row.revision)
                for row in rows
                if row.content
            ]
