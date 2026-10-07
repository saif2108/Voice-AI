import pytest
from pydantic import ValidationError

from xymphony_api.config import Settings


def test_invalid_production_configuration_does_not_print_secret_inputs():
    secret = "configuration-secret-that-must-not-appear"
    with pytest.raises(ValidationError) as caught:
        Settings(
            _env_file=None,
            xymphony_env="production",
            auth_jwt_secret=secret,
            groq_api_key=secret,
            database_url="postgresql+psycopg://user:" + secret + "@localhost/db",
            cors_origins=["http://invalid-production-origin.test"],
            voice_enabled=False,
        )
    assert secret not in str(caught.value)
