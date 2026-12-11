from unittest.mock import Mock

import pytest
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from xymphony_api.config import Settings
from xymphony_api.errors import AppError
from xymphony_api.routes.health import health, ready
from xymphony_contracts.providers import LLMBinding


def production(**changes: object) -> Settings:
    values = dict(
        _env_file=None,
        xymphony_env="production",
        database_url="postgresql+psycopg://localhost/test",
        auth_jwt_secret="a" * 40,
        cors_origins=["https://dashboard.test"],
        voice_enabled=False,
        enabled_llm_providers=[],
    )
    values.update(changes)
    return Settings(**values)


def test_valid_production_disables_dev_routes() -> None:
    assert not production().development_routes_enabled


@pytest.mark.parametrize(
    "changes",
    [
        {"dev_routes_enabled": True},
        {"auth_jwt_secret": "short"},
        {"cors_origins": ["*"]},
        {"voice_enabled": True, "livekit_url": None},
        {"enabled_llm_providers": ["groq"], "groq_api_key": None},
        {"xymphony_env": "prodution"},
    ],
)
def test_invalid_production_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        production(**changes)


@pytest.mark.parametrize(
    "params",
    [
        {"nested": {"api_key": "sensitive"}},
        {"nested": [{"Authorization": "sensitive"}]},
        {"nested": {"more": {"private-key": "sensitive"}}},
    ],
)
def test_nested_credentials_rejected(params: dict) -> None:
    with pytest.raises(ValidationError):
        LLMBinding(provider_key="groq", model="model", params=params)


def test_liveness_does_not_use_database() -> None:
    assert health().model_dump() == {"status": "ok", "database": "not_checked"}


def test_readiness_database_failure_is_503() -> None:
    session = Mock()
    session.execute.side_effect = OperationalError("SELECT", {}, Exception("private"))
    with pytest.raises(AppError) as error:
        ready(session)
    assert error.value.status_code == 503
    assert "private" not in error.value.message
    session.rollback.assert_called_once()


def test_readiness_rejects_incompatible_schema() -> None:
    session = Mock()
    session.execute.return_value.scalar.return_value = "old"
    with pytest.raises(AppError) as error:
        ready(session)
    assert error.value.status_code == 503
