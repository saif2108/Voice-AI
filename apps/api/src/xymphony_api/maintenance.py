"""Explicit bounded operational retention; never delete knowledge or conversations."""

from typing import Any, cast

from sqlalchemy import text
from sqlalchemy.engine import CursorResult

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory


def run_batch(*, limit: int = 500) -> dict[str, int]:
    if not 1 <= limit <= 1000:
        raise ValueError("maintenance batch must be between 1 and 1000")
    settings = get_settings()
    deleted = {}
    with get_session_factory(settings).begin() as sql:
        for table, column, condition in (
            ("execution_operations", "started_at", "true"),
            ("background_jobs", "finished_at", "status IN ('completed','failed','cancelled')"),
            (
                "runtime_workers",
                "lease_expires_at",
                "NOT EXISTS (SELECT 1 FROM worker_assignments a WHERE a.worker_id = "
                "runtime_workers.id AND a.lease_expires_at > clock_timestamp())",
            ),
            (
                "worker_processes",
                "lease_expires_at",
                "NOT EXISTS (SELECT 1 FROM runtime_workers w JOIN worker_assignments "
                "a ON a.worker_id = w.id WHERE w.process_id = worker_processes.id AND"
                " a.lease_expires_at > clock_timestamp())",
            ),
        ):
            result = sql.execute(
                text(
                    f"DELETE FROM {table} WHERE id IN (SELECT id FROM {table} "
                    f"WHERE {condition} AND {column} < clock_timestamp() - "
                    ":days * interval '1 day' ORDER BY id LIMIT :limit)"
                ),
                {"days": settings.operational_retention_days, "limit": limit},
            )
            deleted[table] = cast(CursorResult[Any], result).rowcount
        if settings.evaluation_retention_days is not None:
            result = sql.execute(
                text(
                    "DELETE FROM evaluation_runs WHERE id IN (SELECT r.id FROM evaluation_runs r "
                    "WHERE r.status IN ('completed','failed','cancelled') AND r.ended_at < "
                    "clock_timestamp() - :days * interval '1 day' AND NOT EXISTS "
                    "(SELECT 1 FROM background_jobs j WHERE j.payload->>'run_id' = r.id::text "
                    "AND j.status IN ('queued','running')) ORDER BY r.id LIMIT :limit)"
                ),
                {"days": settings.evaluation_retention_days, "limit": limit},
            )
            deleted["evaluation_runs"] = cast(CursorResult[Any], result).rowcount
        if settings.deployment_revision_retention_days is not None:
            # Match promotion's deployment-row lock. Keep ten recent revisions,
            # the current version, and all versions used by persisted sessions.
            targets = sql.scalars(
                text(
                    "SELECT d.id FROM deployments d WHERE EXISTS (SELECT 1 "
                    "FROM deployment_revisions r WHERE r.deployment_id=d.id "
                    "AND r.revision < d.revision - 9 "
                    "AND r.agent_version_id <> d.agent_version_id AND r.created_at < "
                    "clock_timestamp() - :days * interval '1 day' AND NOT EXISTS "
                    "(SELECT 1 FROM sessions s WHERE s.deployment_id=d.id "
                    "AND s.agent_version_id=r.agent_version_id)) "
                    "ORDER BY d.id LIMIT :limit FOR UPDATE OF d"
                ),
                {"limit": limit, "days": settings.deployment_revision_retention_days},
            ).all()
            remaining = limit
            for target in targets:
                if remaining <= 0:
                    break
                result = sql.execute(
                    text(
                        "DELETE FROM deployment_revisions WHERE id IN (SELECT r.id "
                        "FROM deployment_revisions r JOIN deployments d ON d.id=r.deployment_id "
                        "WHERE d.id=:id AND r.revision < d.revision - 9 "
                        "AND r.agent_version_id <> d.agent_version_id AND r.created_at < "
                        "clock_timestamp() - :days * interval '1 day' AND NOT EXISTS "
                        "(SELECT 1 FROM sessions s WHERE s.deployment_id=d.id "
                        "AND s.agent_version_id=r.agent_version_id) "
                        "ORDER BY r.revision LIMIT :limit)"
                    ),
                    {
                        "id": target,
                        "days": settings.deployment_revision_retention_days,
                        "limit": remaining,
                    },
                )
                remaining -= cast(CursorResult[Any], result).rowcount
            deleted["deployment_revisions"] = limit - remaining
        sql.execute(
            text(
                "DELETE FROM auth_rate_buckets WHERE bucket IN (SELECT bucket FROM "
                "auth_rate_buckets WHERE window_start < clock_timestamp() - interval "
                "'1 day' LIMIT :limit)"
            ),
            {"limit": limit},
        )
        sql.execute(
            text(
                "DELETE FROM provider_slots WHERE id IN (SELECT id FROM "
                "provider_slots WHERE expires_at < clock_timestamp() LIMIT :limit)"
            ),
            {"limit": limit},
        )
        sql.execute(
            text(
                "DELETE FROM provider_cooldowns WHERE account IN (SELECT account FROM"
                " provider_cooldowns WHERE expires_at < clock_timestamp() LIMIT "
                ":limit)"
            ),
            {"limit": limit},
        )
        sql.execute(
            text(
                "UPDATE turn_receipts SET status = 'uncertain', error_category = "
                "'execution_lease_expired', updated_at = clock_timestamp() WHERE id "
                "IN (SELECT id FROM turn_receipts WHERE status IN "
                "('accepted','running') AND lease_expires_at <= clock_timestamp() "
                "LIMIT :limit)"
            ),
            {"limit": limit},
        )
    return deleted


if __name__ == "__main__":
    print(run_batch())
