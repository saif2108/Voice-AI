"""Acceptance launcher isolation guards; no database, provider, or file writes."""

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy.engine import make_url

SOURCE = Path(__file__).resolve().parents[2] / "scripts/acceptance-20261019.py"
SPEC = importlib.util.spec_from_file_location("acceptance_20261019", SOURCE)
assert SPEC and SPEC.loader
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)


@pytest.mark.parametrize("host,port", [("remote.invalid", 5433), ("127.0.0.1", 5432)])
def test_prepare_rejects_unverified_endpoint(monkeypatch, host, port):
    monkeypatch.setattr(launcher, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(launcher.os, "chdir", lambda _: None)
    monkeypatch.setenv("DATABASE_URL", f"postgresql+psycopg://test@{host}:{port}/normal")
    with pytest.raises(RuntimeError, match="endpoint"):
        launcher.prepare()


def test_prepare_only_retargets_child_environment_and_disables_external_actions(monkeypatch):
    monkeypatch.setattr(launcher, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(launcher.os, "chdir", lambda _: None)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test@127.0.0.1:5433/normal")
    for name in ("VOICE_ENABLED", "TELEPHONY_ENABLED", "MESSAGING_ENABLED", "HANDOFF_ENABLED"):
        monkeypatch.setenv(name, "true")
    launcher.prepare()
    target = make_url(launcher.os.environ["DATABASE_URL"])
    assert target.database == launcher.TARGET
    assert target.host == "127.0.0.1" and target.port == 5433
    for name in ("VOICE_ENABLED", "TELEPHONY_ENABLED", "MESSAGING_ENABLED", "HANDOFF_ENABLED"):
        assert launcher.os.environ[name] == "false"


@pytest.mark.parametrize("database,port", [("normal", 5432), (launcher.TARGET, 5433)])
def test_inspect_checks_actual_server_identity(monkeypatch, database, port):
    engine = MagicMock()
    sql = engine.connect.return_value.__enter__.return_value
    sql.execute.return_value.one.return_value = (database, port)
    monkeypatch.setattr(launcher, "create_engine", lambda *a, **k: engine)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://test@127.0.0.1:5433/normal")
    with pytest.raises(RuntimeError, match="identity"):
        launcher.inspect()
    engine.dispose.assert_called_once()


def test_migrate_refuses_nonempty_unversioned_database(monkeypatch):
    monkeypatch.setattr(launcher, "inspect", lambda: (None, 1))
    with pytest.raises(RuntimeError, match="nonempty"):
        launcher.migrate()
