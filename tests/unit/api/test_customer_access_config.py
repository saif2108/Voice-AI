from types import SimpleNamespace

import pytest

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.errors import AppError


@pytest.mark.parametrize(
    "origin,secure,environment,allowed",
    [
        ("http://localhost:3002", False, "development", True),
        ("https://claims.example", True, "production", True),
        ("http://claims.example", False, "development", False),
        ("https://claims.example", False, "production", False),
        ("http://localhost:3002", False, "production", False),
        ("https://user:password@claims.example", True, "production", False),
        ("https://claims.example?redirect=attacker", True, "production", False),
        ("//claims.example", True, "development", False),
    ],
)
def test_customer_origin_and_production_cookie_policy(
    monkeypatch, origin, secure, environment, allowed
):
    monkeypatch.delenv("CUSTOMER_VOICE_VERSIONS", raising=False)
    monkeypatch.setattr(
        "xymphony_api.config.get_settings", lambda: SimpleNamespace(xymphony_env=environment)
    )
    # The project .env is intentionally operator-configured; policy unit cases
    # must exercise only the values supplied by this parametrized test.
    settings = AccessSettings(
        customer_public_origin=origin, customer_cookie_secure=secure, _env_file=None
    )
    if allowed:
        settings.require()
    else:
        with pytest.raises(AppError) as error:
            settings.require()
        assert error.value.status_code == 503
