from functools import lru_cache
from ipaddress import IPv4Address
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str = Field(
        default="postgresql+psycopg://xymphony:xymphony@localhost:5432/xymphony", repr=False
    )
    xymphony_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    livekit_url: str | None = None
    # Optional browser-reachable address for container deployments. Server-side
    # room management and workers continue using the private livekit_url.
    livekit_public_url: str | None = None
    livekit_api_key: str | None = Field(default=None, repr=False)
    livekit_api_secret: str | None = Field(default=None, repr=False)
    auth_jwt_secret: str = Field(default="", repr=False)
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
        ]
    )
    voice_enabled: bool = True
    enabled_llm_providers: list[str] = Field(default_factory=lambda: ["groq"])
    groq_api_key: str | None = Field(default=None, repr=False)
    openai_api_key: str | None = Field(default=None, repr=False)
    assemblyai_api_key: str | None = Field(default=None, repr=False)
    elevenlabs_api_key: str | None = Field(default=None, repr=False)
    sarvam_api_key: str | None = Field(default=None, repr=False)
    dev_routes_enabled: bool | None = None
    local_customer_link_issuance_enabled: bool = False
    local_customer_link_issuance_trusted_host_peer: IPv4Address | None = None
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_pool_timeout: float = Field(default=5, gt=0, le=60)
    db_connect_timeout: int = Field(default=5, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=15000, ge=100, le=300000)
    db_lock_timeout_ms: int = Field(default=3000, ge=100, le=60000)
    voice_worker_capacity: int = Field(default=2, ge=1, le=100)
    background_worker_capacity: int = Field(default=1, ge=1, le=8)
    embedding_model: Literal["BAAI/bge-small-en-v1.5"] = "BAAI/bge-small-en-v1.5"
    embedding_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    provider_concurrency: dict[str, int] = Field(
        default_factory=lambda: {
            "groq": 4,
            "openai": 4,
            "assemblyai": 2,
            "elevenlabs": 2,
            "sarvam": 2,
        }
    )
    provider_deadline_seconds: float = Field(default=60, ge=1, le=120)
    provider_cooldown_seconds: int = Field(default=30, ge=1, le=300)
    assemblyai_session_starts_per_minute: int = Field(default=5, ge=1, le=1000)
    assemblyai_session_start_scope: str = Field(
        default="server", pattern=r"^[A-Za-z0-9_.:-]{1,64}$"
    )
    evaluation_deadline_seconds: int = Field(default=1200, ge=30, le=3600)
    project_document_limit: int = Field(default=1000, ge=1, le=100000)
    project_knowledge_bytes: int = Field(default=50000000, ge=1000, le=1000000000)
    project_job_limit: int = Field(default=20, ge=1, le=1000)
    auth_requests_per_minute: int = Field(default=20, ge=1, le=1000)
    request_body_bytes: int = Field(default=12582912, ge=1000, le=50000000)
    telemetry_queue_size: int = Field(default=512, ge=1, le=10000)
    operational_retention_days: int = Field(default=30, ge=1, le=3650)
    evaluation_retention_days: int | None = Field(default=None, ge=1, le=3650)
    deployment_revision_retention_days: int | None = Field(default=None, ge=1, le=3650)
    metrics_token: str | None = Field(default=None, repr=False)
    worker_drain_seconds: float = Field(default=15, ge=0, le=120)

    @property
    def development_routes_enabled(self) -> bool:
        return self.xymphony_env == "development" and self.dev_routes_enabled is not False

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        if self.livekit_public_url:
            public = urlsplit(self.livekit_public_url)
            if (
                public.scheme not in {"ws", "wss"}
                or not public.hostname
                or public.username
                or public.password
                or public.query
                or public.fragment
                or public.path not in {"", "/"}
                or (self.xymphony_env == "production" and public.scheme != "wss")
            ):
                raise ValueError(
                    "LIVEKIT_PUBLIC_URL must be a WebSocket origin (WSS in production)"
                )
        if any(value < 1 or value > 100 for value in self.provider_concurrency.values()):
            raise ValueError("provider concurrency must be between 1 and 100")
        if len(self.embedding_revision) != 40 or any(
            c not in "0123456789abcdef" for c in self.embedding_revision
        ):
            raise ValueError("embedding revision must be a pinned commit")
        host_peer = self.local_customer_link_issuance_trusted_host_peer
        if host_peer is not None:
            if self.xymphony_env == "production" or not self.local_customer_link_issuance_enabled:
                raise ValueError(
                    "local customer link host peer requires enabled non-production local issuance"
                )
            if not host_peer.is_private or host_peer.is_loopback or host_peer.is_link_local:
                raise ValueError("local customer link host peer must be a private IPv4 address")
        if self.xymphony_env != "production":
            return self
        if self.local_customer_link_issuance_enabled:
            raise ValueError("local customer link issuance cannot be enabled in production")
        if self.dev_routes_enabled:
            raise ValueError("development routes cannot be enabled in production")
        if len(self.auth_jwt_secret) < 32:
            raise ValueError("production requires an AUTH_JWT_SECRET of at least 32 characters")
        if "database_url" not in self.model_fields_set:
            raise ValueError("production requires an explicit DATABASE_URL")
        if "cors_origins" not in self.model_fields_set or not self.cors_origins:
            raise ValueError("production requires explicit CORS_ORIGINS")
        url = make_url(self.database_url)
        if url.drivername != "postgresql+psycopg" or not url.host or not url.database:
            raise ValueError("production DATABASE_URL must use PostgreSQL with psycopg")

        def valid_origin(origin: str) -> bool:
            parsed = urlsplit(origin)
            return (
                parsed.scheme == "https"
                and bool(parsed.hostname)
                and not parsed.username
                and not parsed.password
                and parsed.path in {"", "/"}
                and not parsed.query
                and not parsed.fragment
                and "*" not in origin
            )

        if any(not valid_origin(origin) for origin in self.cors_origins):
            raise ValueError("production CORS_ORIGINS must be explicit HTTPS origins")
        credentials = {
            "groq": self.groq_api_key,
            "openai_compatible": self.openai_api_key,
            "openai": self.openai_api_key,
        }
        for provider in self.enabled_llm_providers:
            if provider not in credentials or not credentials[provider]:
                raise ValueError("an enabled LLM provider is unsupported or missing credentials")
        if self.voice_enabled and not (
            self.livekit_configured
            and self.assemblyai_api_key
            and (self.elevenlabs_api_key or self.sarvam_api_key)
        ):
            raise ValueError("voice requires LiveKit, AssemblyAI and a supported TTS credential")
        return self

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
