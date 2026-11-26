"""PostgreSQL worker registry and atomic per-session leases."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as SqlSession
from sqlalchemy.orm import sessionmaker

from xymphony_api.models import (
    SessionRow,
    TurnReceiptRow,
    WorkerAssignmentRow,
    WorkerProcessRow,
    WorkerRow,
)
from xymphony_contracts.enums import SessionStatus

LEASE_SECONDS = 15


class WorkerCoordinator:
    def __init__(self, factory: sessionmaker[SqlSession]) -> None:
        self.factory = factory

    def register_process(self, *, identity: str, capacity: int) -> UUID:
        if capacity < 1:
            raise ValueError("worker capacity must be positive")
        with self.factory.begin() as sql:
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            row = WorkerProcessRow(
                identity=identity[:128],
                capacity=capacity,
                status="active",
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            )
            sql.add(row)
            sql.flush()
            return row.id

    def heartbeat_process(self, process_id: UUID, *, draining: bool = False) -> bool:
        with self.factory.begin() as sql:
            row = sql.get(WorkerProcessRow, process_id, with_for_update=True)
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            if row is None or row.lease_expires_at <= now or row.status == "stopped":
                return False
            row.status = "draining" if draining else "active"
            row.heartbeat_at = now
            row.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
            return True

    def stop_process(self, process_id: UUID) -> None:
        with self.factory.begin() as sql:
            sql.execute(
                update(WorkerProcessRow)
                .where(WorkerProcessRow.id == process_id)
                .values(status="stopped", lease_expires_at=func.clock_timestamp())
            )

    def generation(self, worker_id: UUID, session_id: UUID) -> int:
        with self.factory() as sql:
            row = sql.get(WorkerAssignmentRow, session_id)
            if row is None or row.worker_id != worker_id:
                raise RuntimeError("assignment ownership lost")
            return row.generation

    @staticmethod
    def assert_owner(sql: SqlSession, worker_id: UUID, session_id: UUID, generation: int) -> None:
        # Lock and validate in the SAME transaction as the protected write.
        row = sql.get(WorkerAssignmentRow, session_id, with_for_update=True, populate_existing=True)
        now = sql.execute(select(func.clock_timestamp())).scalar_one()
        if (
            row is None
            or row.worker_id != worker_id
            or row.generation != generation
            or row.lease_expires_at <= now
        ):
            raise RuntimeError("assignment ownership lost")
        session = sql.get(SessionRow, session_id, with_for_update=True, populate_existing=True)
        if (
            session is None
            or session.project_id != row.project_id
            or session.status
            in {
                SessionStatus.COMPLETED.value,
                SessionStatus.FAILED.value,
                SessionStatus.TERMINATED.value,
            }
        ):
            raise RuntimeError("session is terminal or outside the assignment scope")
        worker = sql.get(WorkerRow, worker_id, populate_existing=True)
        if worker is None or worker.status != "active" or worker.lease_expires_at <= now:
            raise RuntimeError("worker ownership lost")
        if worker.process_id is not None:
            process = sql.get(WorkerProcessRow, worker.process_id, populate_existing=True)
            if process is None or process.status == "stopped" or process.lease_expires_at <= now:
                raise RuntimeError("process ownership lost")

    def register(
        self,
        *,
        organization_id: UUID,
        project_id: UUID,
        identity: str,
        capacity: int = 1,
        process_id: UUID | None = None,
    ) -> UUID:
        if capacity < 1:
            raise ValueError("worker capacity must be positive")
        with self.factory.begin() as sql:
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            if process_id is not None:
                process = sql.get(WorkerProcessRow, process_id, with_for_update=True)
                now = sql.execute(select(func.clock_timestamp())).scalar_one()
                if process is None or process.status != "active" or process.lease_expires_at <= now:
                    raise RuntimeError("process ownership lost")
                existing = sql.scalar(
                    select(WorkerRow).where(
                        WorkerRow.process_id == process_id,
                        WorkerRow.project_id == project_id,
                    )
                )
                if existing is not None:
                    existing.status = "active"
                    existing.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
                    return existing.id
            row = WorkerRow(
                organization_id=organization_id,
                project_id=project_id,
                identity=identity[:128],
                process_id=process_id,
                status="active",
                capacity=capacity,
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            )
            sql.add(row)
            sql.flush()
            return row.id

    def claim(self, worker_id: UUID, session_id: UUID) -> bool:
        with self.factory.begin() as sql:
            worker = sql.get(WorkerRow, worker_id)
            if worker is not None and worker.process_id is not None:
                sql.get(WorkerProcessRow, worker.process_id, with_for_update=True)
            worker = sql.get(WorkerRow, worker_id, with_for_update=True, populate_existing=True)
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            expires = now + timedelta(seconds=LEASE_SECONDS)
            if worker is None or worker.status != "active" or worker.lease_expires_at <= now:
                return False
            if worker.process_id is not None:
                process = sql.get(WorkerProcessRow, worker.process_id, with_for_update=True)
                if process is None or process.status != "active" or process.lease_expires_at <= now:
                    return False
                occupied_process = sql.scalar(
                    select(func.count())
                    .select_from(WorkerAssignmentRow)
                    .join(WorkerRow, WorkerRow.id == WorkerAssignmentRow.worker_id)
                    .where(
                        WorkerRow.process_id == process.id,
                        WorkerAssignmentRow.lease_expires_at > now,
                    )
                )
                if int(occupied_process or 0) >= process.capacity:
                    return False
            # Serialize with terminalization/recovery before inspecting runtime
            # eligibility. A queued or replayed identifier must not resurrect a
            # terminal session, even if its old room/event is delivered late.
            sql.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": str(session_id)},
            )
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            expires = now + timedelta(seconds=LEASE_SECONDS)
            if worker.lease_expires_at <= now:
                return False
            if worker.process_id is not None:
                process = sql.get(
                    WorkerProcessRow,
                    worker.process_id,
                    with_for_update=True,
                    populate_existing=True,
                )
                if (
                    process is None
                    or process.status != "active"
                    or process.lease_expires_at <= now
                ):
                    return False
            session = sql.get(
                SessionRow, session_id, with_for_update=True, populate_existing=True
            )
            if (
                session is None
                or session.project_id != worker.project_id
                or session.organization_id != worker.organization_id
                or session.status
                in {
                    SessionStatus.COMPLETED.value,
                    SessionStatus.FAILED.value,
                    SessionStatus.TERMINATED.value,
                }
            ):
                return False
            occupied = sql.scalar(
                select(func.count())
                .select_from(WorkerAssignmentRow)
                .where(
                    WorkerAssignmentRow.worker_id == worker_id,
                    WorkerAssignmentRow.lease_expires_at > now,
                )
            )
            if int(occupied or 0) >= worker.capacity:
                return False
            statement = insert(WorkerAssignmentRow).values(
                session_id=session_id,
                worker_id=worker_id,
                project_id=worker.project_id,
                lease_expires_at=expires,
                generation=1,
            )
            upsert = statement.on_conflict_do_update(
                index_elements=[WorkerAssignmentRow.session_id],
                set_={
                    "worker_id": worker_id,
                    "project_id": worker.project_id,
                    "lease_expires_at": expires,
                    "generation": WorkerAssignmentRow.generation + 1,
                },
                where=WorkerAssignmentRow.lease_expires_at <= now,
            ).returning(WorkerAssignmentRow.session_id)
            claimed = sql.scalar(upsert) == session_id
            if claimed:
                # The assignment fence is held in this transaction. Recover only
                # reserved voice receipts; never expire an unrelated text turn or
                # replay an uncertain business invocation after worker loss.
                abandoned = sql.scalars(
                    select(TurnReceiptRow)
                    .where(
                        TurnReceiptRow.session_id == session_id,
                        TurnReceiptRow.project_id == worker.project_id,
                        TurnReceiptRow.request_key.startswith("voice:"),
                        TurnReceiptRow.status.in_(["accepted", "running"]),
                    )
                    .with_for_update()
                )
                for receipt in abandoned:
                    receipt.status = "uncertain" if receipt.status == "running" else "cancelled"
                    receipt.error_category = "voice_owner_replaced"
                    receipt.updated_at = now
            return bool(claimed)

    def heartbeat(self, worker_id: UUID, session_id: UUID, generation: int | None = None) -> bool:
        with self.factory.begin() as sql:
            now = sql.execute(select(func.clock_timestamp())).scalar_one()
            expires = now + timedelta(seconds=LEASE_SECONDS)
            worker = sql.get(WorkerRow, worker_id)
            if worker is None or worker.status != "active" or worker.lease_expires_at <= now:
                return False
            if worker.process_id is not None:
                process = sql.get(WorkerProcessRow, worker.process_id, populate_existing=True)
                if (
                    process is None
                    or process.status == "stopped"
                    or process.lease_expires_at <= now
                ):
                    return False
            updated = sql.scalar(
                update(WorkerAssignmentRow)
                .where(
                    WorkerAssignmentRow.session_id == session_id,
                    WorkerAssignmentRow.worker_id == worker_id,
                    WorkerAssignmentRow.project_id == worker.project_id,
                    WorkerAssignmentRow.lease_expires_at > now,
                    *(
                        [WorkerAssignmentRow.generation == generation]
                        if generation is not None
                        else []
                    ),
                )
                .values(lease_expires_at=expires)
                .returning(WorkerAssignmentRow.session_id)
            )
            if updated != session_id:
                return False
            worker.heartbeat_at = now
            worker.lease_expires_at = expires
            return True

    def release(self, worker_id: UUID, session_id: UUID, generation: int | None = None) -> None:
        with self.factory.begin() as sql:
            sql.execute(
                update(WorkerAssignmentRow)
                .where(
                    WorkerAssignmentRow.session_id == session_id,
                    WorkerAssignmentRow.worker_id == worker_id,
                    *(
                        [WorkerAssignmentRow.generation == generation]
                        if generation is not None
                        else []
                    ),
                )
                .values(lease_expires_at=func.clock_timestamp())
            )
            worker = sql.get(WorkerRow, worker_id)
            if worker is not None and worker.process_id is None:
                worker.status = "stopped"
                worker.lease_expires_at = sql.execute(select(func.clock_timestamp())).scalar_one()

    def owns(self, worker_id: UUID, session_id: UUID, generation: int | None = None) -> bool:
        with self.factory() as sql:
            row = sql.get(WorkerAssignmentRow, session_id)
            return bool(
                row is not None
                and row.worker_id == worker_id
                and (generation is None or row.generation == generation)
                and row.lease_expires_at > sql.execute(select(func.clock_timestamp())).scalar_one()
            )
