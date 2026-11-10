"""Customer access is separate from staff JWTs and disabled without an origin."""

from urllib.parse import urlsplit
from uuid import UUID

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from xymphony_api.errors import AppError


class AccessSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    customer_public_origin: str = ""
    customer_link_seconds: int = Field(default=3600, ge=60, le=86400)
    customer_session_seconds: int = Field(default=3600, ge=60, le=86400)
    customer_cookie_secure: bool = True
    # Operator-selected immutable published version per project; never client selected.
    customer_voice_versions: dict[str, UUID] = Field(default_factory=dict)
    claim_event_retention_seconds: int = Field(default=604800, ge=60, le=2592000)
    claim_stream_poll_seconds: float = Field(default=2, ge=0.1, le=30)
    claim_stream_seconds: int = Field(default=300, ge=1, le=900)
    claim_stream_connections: int = Field(default=3, ge=1, le=10)
    customer_requests_per_minute: int = Field(default=30, ge=1, le=100)
    customer_ip_requests_per_minute: int = Field(default=300, ge=1, le=10000)

    def require(self) -> None:
        from xymphony_api.config import get_settings

        url = urlsplit(self.customer_public_origin)
        local = url.hostname in {"localhost", "127.0.0.1"}
        if not self.customer_cookie_secure and (
            not local or get_settings().xymphony_env == "production"
        ):
            raise AppError(
                code="customer_access_unavailable",
                message="Secure customer cookies are required",
                status_code=503,
            )
        if not (
            url.netloc
            and not url.username
            and not url.password
            and not url.query
            and not url.fragment
            and url.path in {"", "/"}
            and (
                url.scheme == "https"
                or (local and url.scheme == "http" and not self.customer_cookie_secure)
            )
        ):
            raise AppError(
                code="customer_access_unavailable",
                message="Customer access is not configured",
                status_code=503,
            )
