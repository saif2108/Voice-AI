from types import SimpleNamespace

import pytest
from sqlalchemy.engine import make_url

from tests.acceptance.test_post_call_persistence import test_settings as acceptance_settings_fixture
from tests.integration.claims.conftest import test_settings as claims_settings_fixture


@pytest.mark.parametrize("fixture", [claims_settings_fixture, acceptance_settings_fixture])
def test_claim_fixture_ignores_local_environment_file(tmp_path, monkeypatch, fixture):
    monkeypatch.chdir(tmp_path)
    # create_app loads dotenv into process variables during module import too.
    monkeypatch.setenv("VOICE_ENABLED", "false")
    monkeypatch.setenv("CORS_ORIGINS", '["http://localhost:3002"]')
    (tmp_path / ".env").write_text("VOICE_ENABLED=false\n", encoding="utf-8")
    url = make_url("postgresql+psycopg://localhost:5433/xymphony_test_claims_synthetic")
    settings = fixture.__wrapped__(SimpleNamespace(url=url, engine=SimpleNamespace(url=url)))
    assert settings.voice_enabled is True
    assert settings.database_url == url.render_as_string(hide_password=False)
    assert settings.auth_jwt_secret == "isolated-claims-test-signing-key-not-for-production"
    if fixture is claims_settings_fixture:
        assert "http://localhost:3001" in settings.cors_origins


@pytest.mark.parametrize("wrong_scope", [False, True])
def test_acceptance_link_policy_is_synthetic_only_and_never_enables_sends(
    tmp_path, monkeypatch, wrong_scope
):
    import json
    import os

    import sqlalchemy

    from tests.manual import approved_voice_fixture as fixture
    from xymphony_api import config

    monkeypatch.setattr(fixture, "load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.setenv("XYMPHONY_ENV", "test")
    monkeypatch.setenv("XYMPHONY_ACCEPTANCE_UNTIL_STOPPED", "1")
    # The manual fixture writes this mapping directly to os.environ. Seed it
    # through monkeypatch so its synthetic project scope is restored at teardown.
    monkeypatch.setenv("CUSTOMER_VOICE_VERSIONS", "{}")
    monkeypatch.setenv(
        "DATABASE_URL", "postgresql+psycopg://localhost:5433/xymphony_test_claims_88f97a4087264903"
    )
    monkeypatch.setenv("MESSAGING_DESTINATIONS", '{"+12025550111":"US"}')
    monkeypatch.setenv("MESSAGING_ENABLED", "true")
    monkeypatch.setattr(sqlalchemy, "create_engine", lambda *args, **kwargs: None)

    def settings():
        return config.Settings(_env_file=None)

    settings.cache_clear = lambda: None
    monkeypatch.setattr(config, "get_settings", settings)
    state = {
        "until_stopped": True,
        "database": "xymphony_test_claims_4eb5621f8c4746b2",
        "claim_id": "wrong-claim" if wrong_scope else "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c",
        "project_id": "synthetic-project",
        "agent_version_id": "synthetic-version",
    }
    path = tmp_path / "state.json"
    path.write_text(json.dumps(state), encoding="utf8")
    if wrong_scope:
        with pytest.raises(ValueError, match="isolated synthetic scope"):
            fixture.environment(path)
        assert json.loads(os.environ["MESSAGING_DESTINATIONS"]) == {"+12025550111": "US"}
    else:
        fixture.environment(path)
        assert json.loads(os.environ["MESSAGING_DESTINATIONS"]) == {"+14155550128": "US"}
        assert json.loads(os.environ["MESSAGING_ALLOWED_COUNTRIES"]) == ["US"]
        assert json.loads(os.environ["MESSAGING_CHANNEL_BUDGET_MICROUNITS"]) == {"sms": 100}
    assert os.environ["MESSAGING_ENABLED"] == "false"
    assert os.environ["VOICE_ENABLED"] == "false"
    assert os.environ["TELEPHONY_ENABLED"] == "false"
