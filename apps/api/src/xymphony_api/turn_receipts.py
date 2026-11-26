"""PostgreSQL turn admission; provider execution occurs outside all transactions."""

from datetime import timedelta
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.errors import ConflictError, NotFoundError
from xymphony_api.models import SessionRow, TurnReceiptRow
from xymphony_api.persistence.scoped import Guard
from xymphony_contracts.enums import SessionStatus
from xymphony_contracts.session import Message


def input_hash(text: str) -> str:
    return sha256(text.strip().encode()).hexdigest()


class PostgresTurnBoundary:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        session_id: UUID,
        project_id: UUID,
        request_key: str | None = None,
        content: str | None = None,
        guard: Guard | None = None,
        cleanup_guard: Guard | None = None,
        voice: bool = False,
    ) -> None:
        self.factory = factory
        self.session_id = session_id
        self.project_id = project_id
        self.request_key = request_key
        self.content = content
        self.guard = guard
        self.cleanup_guard = cleanup_guard or guard
        self.receipt_id: UUID | None = None
        self.voice = voice

    def completed_response(self) -> str | None:
        if self.request_key is None:
            return None
        expired = False
        with self.factory.begin() as sql:
            sql.get(SessionRow, self.session_id, with_for_update=True)
            row = sql.scalar(
                select(TurnReceiptRow).where(
                    TurnReceiptRow.session_id == self.session_id,
                    TurnReceiptRow.project_id == self.project_id,
                    TurnReceiptRow.request_key == self.request_key,
                )
            )
            if row is None:
                return None
            if row.input_hash != input_hash(self.content or ""):
                raise ConflictError(
                    "idempotency_conflict", "Request key was used for different input"
                )
            if row.status == "completed":
                return row.response
            status = row.status
            if (
                row.status in {"accepted", "running"}
                and row.lease_expires_at <= sql.execute(select(func.clock_timestamp())).scalar_one()
            ):
                row.status = status = "uncertain"
                row.error_category = "execution_lease_expired"
                expired = True
        if expired:
            raise ConflictError(
                "turn_uncertain", "The previous execution requires review; it was not replayed"
            )
        raise ConflictError("turn_" + status, "This request has already been accepted")

    def begin(self, turn_id: UUID) -> None:
        conflict = False
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            session = sql.get(SessionRow, self.session_id, with_for_update=True)
            if session is None or session.project_id != self.project_id:
                raise NotFoundError("Session not found")
            if session.status == SessionStatus.PAUSED.value:
                raise ConflictError(
                    "session_paused", "Resume this session before sending a message"
                )
            if session.status in {
                SessionStatus.COMPLETED.value,
                SessionStatus.FAILED.value,
                SessionStatus.TERMINATED.value,
            }:
                raise ConflictError("session_ended", "This session cannot accept messages")
            if session.status not in {
                SessionStatus.INITIALIZING.value,
                SessionStatus.ACTIVE.value,
            }:
                raise ConflictError("session_unavailable", "This session cannot accept messages")
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            active = sql.scalar(
                select(TurnReceiptRow)
                .where(
                    TurnReceiptRow.session_id == self.session_id,
                    TurnReceiptRow.status.in_(["accepted", "running"]),
                )
                .with_for_update()
            )
            if active is not None:
                if active.lease_expires_at <= now:
                    active.status = "uncertain"
                    active.error_category = "execution_lease_expired"
                    active.updated_at = now
                conflict = True
            else:
                key = self.request_key or ("voice:" + str(turn_id) if self.voice else str(turn_id))
                if sql.scalar(
                    select(TurnReceiptRow.id).where(
                        TurnReceiptRow.session_id == self.session_id,
                        TurnReceiptRow.request_key == key,
                    )
                ):
                    raise ConflictError("duplicate_turn", "This request has already been accepted")
                sql.add(
                    TurnReceiptRow(
                        id=turn_id,
                        session_id=session.id,
                        project_id=session.project_id,
                        organization_id=session.organization_id,
                        request_key=key,
                        input_hash=input_hash(self.content) if self.content is not None else None,
                        status="accepted",
                        lease_expires_at=now + timedelta(seconds=180),
                    )
                )
                self.receipt_id = turn_id
        if conflict:
            raise ConflictError(
                "session_turn_active", "Another turn is active or requires recovery"
            )

    def running(self, turn_id: UUID, text: str) -> None:
        with self.factory.begin() as sql:
            if self.guard:
                self.guard(sql)
            row = sql.get(TurnReceiptRow, turn_id, with_for_update=True)
            if row is None or row.status not in {"accepted", "running"}:
                raise ConflictError("turn_unavailable", "Turn cannot execute")
            row.input_hash = input_hash(text)
            row.status = "running"
            row.updated_at = sql.execute(select(func.clock_timestamp())).scalar_one()

    def complete(self, sql: Session, assistant: Message) -> None:
        row = sql.get(TurnReceiptRow, assistant.turn_id, with_for_update=True)
        now = sql.execute(select(func.clock_timestamp())).scalar_one()
        if row is None or row.status != "running" or row.lease_expires_at <= now:
            raise ConflictError("turn_ownership_lost", "Turn no longer owns its execution")
        row.status = "completed"
        row.response = " ".join(str(part.payload.get("text", "")) for part in assistant.parts)
        row.updated_at = now

        from xymphony_api.memory_extraction import enqueue_extraction

        sql.flush()
        enqueue_extraction(sql, assistant.turn_id)

    def finish_failure(
        self, turn_id: UUID, *, cancelled: bool, error_code: str | None = None
    ) -> None:
        with self.factory.begin() as sql:
            if self.cleanup_guard:
                self.cleanup_guard(sql)
            row = sql.get(TurnReceiptRow, turn_id, with_for_update=True)
            if (
                row is not None
                and row.session_id == self.session_id
                and row.project_id == self.project_id
                and row.status in {"accepted", "running"}
            ):
                # Provider dispatch may have occurred. No automatic external-effect replay.
                row.status = (
                    "uncertain"
                    if row.status == "running"
                    else ("cancelled" if cancelled else "failed")
                )
                # Preserve the runtime-owned reason, without changing uncertain/no-replay semantics.
                row.error_category = error_code[:64] if error_code else "interrupted_execution"
                row.updated_at = sql.execute(select(func.clock_timestamp())).scalar_one()
