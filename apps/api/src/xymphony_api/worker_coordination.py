"""PostgreSQL worker registry and atomic per-session leases."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as SqlSession
from sqlalchemy.orm import sessionmaker

from xymphony_api.models import SessionRow, WorkerAssignmentRow, WorkerRow

LEASE_SECONDS = 15


class WorkerCoordinator:
    def __init__(self, factory: sessionmaker[SqlSession]) -> None:
        self.factory = factory

    def register(
        self,
        *,
        organization_id: UUID,
        project_id: UUID,
        identity: str,
        capacity: int = 1,
    ) -> UUID:
        if capacity < 1:
            raise ValueError("worker capacity must be positive")
        now = datetime.now(UTC)
        with self.factory.begin() as sql:
            row = WorkerRow(
                organization_id=organization_id,
                project_id=project_id,
                identity=identity[:128],
                status="active",
                capacity=capacity,
                heartbeat_at=now,
                lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
            )
            sql.add(row)
            sql.flush()
            return row.id

    def claim(self, worker_id: UUID, session_id: UUID) -> bool:
        now = datetime.now(UTC)
        expires = now + timedelta(seconds=LEASE_SECONDS)
        with self.factory.begin() as sql:
            worker = sql.get(WorkerRow, worker_id, with_for_update=True)
            if worker is None or worker.status != "active" or worker.lease_expires_at <= now:
                return False
            session = sql.get(SessionRow, session_id)
            if session is None or session.project_id != worker.project_id:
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
            )
            upsert = statement.on_conflict_do_update(
                index_elements=[WorkerAssignmentRow.session_id],
                set_={
                    "worker_id": worker_id,
                    "project_id": worker.project_id,
                    "lease_expires_at": expires,
                },
                where=WorkerAssignmentRow.lease_expires_at <= now,
            ).returning(WorkerAssignmentRow.session_id)
            return bool(sql.scalar(upsert) == session_id)

    def heartbeat(self, worker_id: UUID, session_id: UUID) -> bool:
        now = datetime.now(UTC)
        expires = now + timedelta(seconds=LEASE_SECONDS)
        with self.factory.begin() as sql:
            worker = sql.get(WorkerRow, worker_id)
            if worker is None or worker.status != "active" or worker.lease_expires_at <= now:
                return False
            updated = sql.scalar(
                update(WorkerAssignmentRow)
                .where(
                    WorkerAssignmentRow.session_id == session_id,
                    WorkerAssignmentRow.worker_id == worker_id,
                    WorkerAssignmentRow.project_id == worker.project_id,
                    WorkerAssignmentRow.lease_expires_at > now,
                )
                .values(lease_expires_at=expires)
                .returning(WorkerAssignmentRow.session_id)
            )
            if updated != session_id:
                return False
            worker.heartbeat_at = now
            worker.lease_expires_at = expires
            return True

    def release(self, worker_id: UUID, session_id: UUID) -> None:
        with self.factory.begin() as sql:
            sql.execute(
                delete(WorkerAssignmentRow).where(
                    WorkerAssignmentRow.session_id == session_id,
                    WorkerAssignmentRow.worker_id == worker_id,
                )
            )
            worker = sql.get(WorkerRow, worker_id)
            if worker is not None:
                worker.status = "stopped"
                worker.lease_expires_at = datetime.now(UTC)

    def owns(self, worker_id: UUID, session_id: UUID) -> bool:
        with self.factory() as sql:
            row = sql.get(WorkerAssignmentRow, session_id)
            return bool(
                row is not None
                and row.worker_id == worker_id
                and row.lease_expires_at > datetime.now(UTC)
            )
