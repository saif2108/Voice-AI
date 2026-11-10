from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from uuid import uuid4

import pytest

from tests.manual.approved_voice_fixture import stable_fixture_jwt


def settings(**updates):
    return SimpleNamespace(
        **{
            "xymphony_env": "test",
            "database_url": "postgresql+psycopg://localhost:5433/xymphony_test_claims_jwt",
            **updates,
        }
    )


def test_stable_private_config_survives_parallel_launch_and_staff_token_restart(tmp_path):
    from starlette.requests import Request

    from xymphony_api.auth import current_user_id, issue_token
    from xymphony_api.config import Settings

    with ThreadPoolExecutor(max_workers=4) as executor:
        keys = list(executor.map(lambda _: stable_fixture_jwt(settings(), tmp_path), range(4)))
    assert len(set(keys)) == 1
    first = Settings(_env_file=None, auth_jwt_secret=keys[0])
    actor = uuid4()
    token = issue_token(actor, first)
    restarted = first.model_copy(
        update={"auth_jwt_secret": stable_fixture_jwt(settings(), tmp_path)}
    )
    request = Request(
        {"type": "http", "headers": [(b"authorization", ("Bearer " + token).encode())]}
    )
    assert current_user_id(request, restarted) == actor
    other = stable_fixture_jwt(
        settings(database_url="postgresql://localhost:5433/xymphony_test_claims_other"), tmp_path
    )
    assert other != keys[0]


@pytest.mark.parametrize(
    "updates",
    [
        {"xymphony_env": "production"},
        {"database_url": "postgresql://remote:5433/xymphony_test_claims_jwt"},
        {"database_url": "postgresql://localhost:5432/xymphony_test_claims_jwt"},
        {"database_url": "postgresql://localhost:5433/production"},
    ],
)
def test_unsafe_jwt_scope_refused_without_creating_config(tmp_path, updates):
    with pytest.raises(ValueError, match="isolated"):
        stable_fixture_jwt(settings(**updates), tmp_path)
    assert not list(tmp_path.iterdir())


def test_corrupt_config_never_silently_rotates(tmp_path):
    stable_fixture_jwt(settings(), tmp_path)
    config = next(tmp_path.glob("*.json"))
    config.write_text('{"scope":"wrong","jwt_secret":"bad"}')
    with pytest.raises(ValueError, match="refusing to rotate"):
        stable_fixture_jwt(settings(), tmp_path)
    assert config.read_text() == '{"scope":"wrong","jwt_secret":"bad"}'
