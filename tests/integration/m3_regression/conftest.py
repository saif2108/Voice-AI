"""Run existing platform suites only against a new retained isolated database."""

import pytest
from tests.integration.claims.conftest import client, test_engine, test_settings  # noqa: F401

from xymphony_api.config import get_settings
from xymphony_api.db import reset_engine


@pytest.fixture(autouse=True)
def isolated_configuration(test_engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("DATABASE_URL", test_engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("XYMPHONY_ISOLATED_TEST_DATABASE", test_engine.url.database)
    get_settings.cache_clear()
    reset_engine()
    yield
    get_settings.cache_clear()
    reset_engine()
