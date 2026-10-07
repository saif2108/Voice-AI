from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError
from xymphony_api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/v1/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", database="not_checked")


@router.get("/v1/ready", response_model=HealthResponse)
def ready(session: Session = Depends(get_db_session)) -> HealthResponse:
    """Report readiness only after the application can reach PostgreSQL."""
    try:
        session.execute(text("SELECT 1"))
        revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
        vector = session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
        if revision != "0021_operation_worker_context" or vector.scalar() != 1:
            raise AppError(
                code="not_ready", message="Database schema is not ready", status_code=503
            )
    except SQLAlchemyError as exc:
        session.rollback()
        raise AppError(
            code="not_ready", message="Database is unavailable", status_code=503
        ) from exc
    return HealthResponse(status="ok", database="connected")
