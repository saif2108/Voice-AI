import os
from functools import lru_cache
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError
from xymphony_api.schemas import HealthResponse

router = APIRouter(tags=["health"])


@lru_cache(maxsize=1)
def _migration_heads() -> frozenset[str]:
    """Resolve the schema revisions shipped with this API image."""
    configured_path = os.environ.get("XYMPHONY_ALEMBIC_CONFIG")
    api_ini = (
        Path(configured_path).resolve()
        if configured_path
        else Path(__file__).resolve().parents[3] / "alembic.ini"
    )
    configuration = Config(str(api_ini))
    configuration.set_main_option("script_location", str(api_ini.parent / "alembic"))
    return frozenset(ScriptDirectory.from_config(configuration).get_heads())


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
        if revision not in _migration_heads() or vector.scalar() != 1:
            raise AppError(
                code="not_ready", message="Database schema is not ready", status_code=503
            )
    except SQLAlchemyError as exc:
        session.rollback()
        raise AppError(
            code="not_ready", message="Database is unavailable", status_code=503
        ) from exc
    return HealthResponse(status="ok", database="connected")
