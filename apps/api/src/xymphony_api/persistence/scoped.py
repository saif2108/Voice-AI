"""Short database units of work; no session/connection survives a provider await."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as SqlSession
from sqlalchemy.orm import sessionmaker

from xymphony_api.mapping import message_to_contract
from xymphony_api.models import ConversationMessageRow, SessionRow
from xymphony_api.persistence.postgres import (
    PostgresConversationRepository,
    PostgresConversationSummaryRepository,
    PostgresSessionRepository,
)
from xymphony_api.repositories import ConversationRepository, ConversationSummaryRepository
from xymphony_api.repositories import SessionRepository as SqlSessionRepository
from xymphony_contracts.persistence import CreateSessionRequest
from xymphony_contracts.session import Message, Session
from xymphony_contracts.summary import ConversationSummary

Guard = Callable[[SqlSession], None]


class ScopedConversationRepository:
    def __init__(
        self,
        factory: sessionmaker[SqlSession],
        guard: Guard | None = None,
        complete: Callable[[SqlSession, Message], None] | None = None,
        interrupted_guard: Guard | None = None,
    ) -> None:
        self.factory = factory
        self.guard = guard
        self.complete = complete
        self.interrupted_guard = interrupted_guard or guard

    def append_exchange(self, messages: tuple[Message, ...]) -> None:
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            repository = PostgresConversationRepository(ConversationRepository(sql))
            for message in messages:
                repository.append_message(message)
            if self.complete is not None and len(messages) > 1:
                self.complete(sql, messages[-1])

    def append_message(self, message: Message) -> Message:
        self.append_exchange((message,))
        return message

    def append_interrupted_exchange(self, messages: tuple[Message, ...]) -> None:
        # Do not call complete(): delivery uncertainty is not business uncertainty,
        # nor a completed conversational turn. Existing transactional fences apply.
        with self.factory.begin() as sql:
            if self.interrupted_guard:
                self.interrupted_guard(sql)
            repository = PostgresConversationRepository(ConversationRepository(sql))
            for message in messages:
                repository.append_message(message)

    def list_messages(
        self, session_id: UUID, *, organization_id: UUID | None = None
    ) -> tuple[Message, ...]:
        with self.factory() as sql:
            query = (
                select(ConversationMessageRow)
                .where(ConversationMessageRow.session_id == session_id)
                .order_by(ConversationMessageRow.sequence.desc())
                .limit(200)
            )
            if organization_id is not None:
                query = query.where(ConversationMessageRow.organization_id == organization_id)
            rows = list(sql.scalars(query))
            return tuple(message_to_contract(row) for row in reversed(rows))

    def next_sequence(self, session_id: UUID) -> int:
        with self.factory.begin() as sql:
            return ConversationRepository(sql).next_sequence(session_id)


class ScopedSessionRepository:
    def __init__(
        self,
        factory: sessionmaker[SqlSession],
        guard: Guard | None = None,
        *,
        expected_room: str | None = None,
    ) -> None:
        self.factory = factory
        self.guard = guard
        self.expected_room = expected_room

    def create_session(self, request: CreateSessionRequest) -> Session:
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            return PostgresSessionRepository(SqlSessionRepository(sql)).create_session(request)

    def get_session(
        self,
        session_id: UUID,
        *,
        organization_id: UUID | None = None,
        project_id: UUID | None = None,
    ) -> Session | None:
        with self.factory() as sql:
            return PostgresSessionRepository(SqlSessionRepository(sql)).get_session(
                session_id, organization_id=organization_id, project_id=project_id
            )

    def update_session(self, session: Session) -> Session:
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            if self.expected_room is not None:
                row = sql.scalar(
                    select(SessionRow)
                    .where(
                        SessionRow.id == session.id,
                        SessionRow.organization_id == session.organization_id,
                        SessionRow.project_id == session.project_id,
                    )
                    .with_for_update()
                )
                if row is None or row.livekit_room != self.expected_room:
                    raise PermissionError("stale_voice_connection")
            return PostgresSessionRepository(SqlSessionRepository(sql)).update_session(session)


class ScopedSummaryRepository:
    def __init__(self, factory: sessionmaker[SqlSession], guard: Guard | None = None) -> None:
        self.factory = factory
        self.guard = guard

    def uncovered_before(
        self,
        session_id: UUID,
        *,
        organization_id: UUID,
        through: int,
        before: int,
    ) -> tuple[Message, ...]:
        """Bounded oldest uncovered page, independent of the recent-history window."""
        with self.factory() as sql:
            rows = sql.scalars(
                select(ConversationMessageRow)
                .where(
                    ConversationMessageRow.session_id == session_id,
                    ConversationMessageRow.organization_id == organization_id,
                    ConversationMessageRow.status == "committed",
                    ConversationMessageRow.sequence > through,
                    ConversationMessageRow.sequence < before,
                )
                .order_by(ConversationMessageRow.sequence)
                .limit(200)
            )
            return tuple(message_to_contract(row) for row in rows)

    def get_latest(
        self, session_id: UUID, *, organization_id: UUID | None = None
    ) -> ConversationSummary | None:
        with self.factory() as sql:
            return PostgresConversationSummaryRepository(
                ConversationSummaryRepository(sql)
            ).get_latest(session_id, organization_id=organization_id)

    def upsert(self, summary: ConversationSummary) -> ConversationSummary:
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            return PostgresConversationSummaryRepository(ConversationSummaryRepository(sql)).upsert(
                summary
            )
