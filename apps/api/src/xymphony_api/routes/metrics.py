"""Prometheus exposition, disabled unless an operator token is configured."""

from hmac import compare_digest

from fastapi import APIRouter, Request
from sqlalchemy import text
from starlette.responses import PlainTextResponse

from xymphony_api.config import get_settings
from xymphony_api.db import get_engine, get_session_factory
from xymphony_api.errors import AppError
from xymphony_api.metrics_state import admission_exposition, exposition
from xymphony_api.telemetry import counters

router = APIRouter(tags=["operations"])


@router.get("/v1/metrics", response_class=PlainTextResponse)
def metrics(request: Request) -> PlainTextResponse:
    settings = get_settings()
    if not settings.metrics_token:
        raise AppError(code="not_found", message="Not found", status_code=404)
    if not compare_digest(
        request.headers.get("authorization", ""), "Bearer " + settings.metrics_token
    ):
        raise AppError(code="unauthorized", message="Unauthorized", status_code=401)
    lines = [f"xymphony_telemetry_{key}_total {value}" for key, value in counters().items()]
    lines.extend(exposition())
    lines.extend(admission_exposition())
    pool = get_engine(settings).pool
    if hasattr(pool, "checkedout"):
        lines.append(f"xymphony_db_connections_checked_out {pool.checkedout()}")
    with get_session_factory(settings)() as sql:
        for status, count in sql.execute(
            text("SELECT status, count(*) FROM background_jobs GROUP BY status")
        ):
            if status in {"queued", "running", "completed", "failed", "cancelled"}:
                lines.append(f'xymphony_jobs{{status="{status}"}} {count}')
        expired = sql.scalar(
            text(
                "SELECT count(*) FROM worker_assignments "
                "WHERE lease_expires_at <= clock_timestamp()"
            )
        )
        lines.append(f"xymphony_expired_assignments {expired}")
        processes = sql.scalar(
            text(
                "SELECT count(*) FROM worker_processes WHERE "
                "lease_expires_at > clock_timestamp() AND status = 'active'"
            )
        )
        lines.append(f"xymphony_worker_processes_active {processes}")
        active_voice = sql.scalar(
            text(
                "SELECT count(*) FROM sessions WHERE livekit_room IS NOT NULL AND "
                "status IN ('initializing','active')"
            )
        )
        lines.append(f"xymphony_voice_sessions_active {active_voice}")
        capacity = sql.scalar(
            text(
                "SELECT coalesce(sum(capacity),0) FROM worker_processes WHERE status "
                "= 'active' AND lease_expires_at > clock_timestamp()"
            )
        )
        lines.append(f"xymphony_worker_capacity {capacity}")
        draining = sql.scalar(
            text(
                "SELECT count(*) FROM worker_processes WHERE status = 'draining' AND "
                "lease_expires_at > clock_timestamp()"
            )
        )
        lines.append(f"xymphony_workers_draining {draining}")
        claims, recoveries = sql.execute(
            text(
                "SELECT coalesce(sum(generation),0), "
                "coalesce(sum(greatest(generation-1,0)),0) FROM worker_assignments"
            )
        ).one()
        lines.append(f"xymphony_assignment_claims {claims}")
        lines.append(f"xymphony_assignment_recoveries {recoveries}")
        age = sql.scalar(
            text(
                "SELECT coalesce(max(extract(epoch FROM "
                "clock_timestamp()-created_at)),0) FROM background_jobs WHERE status "
                "= 'queued'"
            )
        )
        lines.append(f"xymphony_job_oldest_queued_seconds {age}")
        slots = sql.scalar(
            text(
                "SELECT count(*) FROM provider_slots WHERE expires_at > clock_timestamp() "
                "AND account NOT LIKE 's%'"
            )
        )
        lines.append(f"xymphony_provider_slots_active {slots}")
        starts = sql.scalar(
            text(
                "SELECT count(*) FROM provider_slots WHERE expires_at > clock_timestamp() "
                "AND account LIKE 's%'"
            )
        )
        lines.append(f"xymphony_provider_session_starts_window {starts}")
        for kind, seconds, count in sql.execute(
            text(
                "SELECT kind, coalesce(sum(extract(epoch FROM "
                "finished_at-started_at)),0), count(*) FROM background_jobs WHERE "
                "finished_at IS NOT NULL AND started_at IS NOT NULL GROUP BY kind"
            )
        ):
            if kind in {"document_index", "evaluation"}:
                lines.append(f'xymphony_job_seconds_sum{{kind="{kind}"}} {seconds}')
                lines.append(f'xymphony_job_seconds_count{{kind="{kind}"}} {count}')
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
