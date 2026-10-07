from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = Field(
        default="postgresql+psycopg://xymphony:xymphony@localhost:5432/xymphony", repr=False
    )
    xymphony_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    livekit_url: str | None = None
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
    dev_routes_enabled: bool | None = None
    db_pool_size: int = Field(default=5, ge=1, le=100)
    db_max_overflow: int = Field(default=5, ge=0, le=100)
    db_pool_timeout: float = Field(default=5, gt=0, le=60)
    db_connect_timeout: int = Field(default=5, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=15000, ge=100, le=300000)
    db_lock_timeout_ms: int = Field(default=3000, ge=100, le=60000)
    voice_worker_capacity: int = Field(default=2, ge=1, le=100)
    worker_drain_seconds: float = Field(default=15, ge=0, le=120)

    @property
    def development_routes_enabled(self) -> bool:
        return self.xymphony_env == "development" and self.dev_routes_enabled is not False

    @model_validator(mode="after")
    def validate_production(self) -> "Settings":
        if self.xymphony_env != "production":
            return self
        if self.dev_routes_enabled:
            raise ValueError("development routes cannot be enabled in production")
        if len(self.auth_jwt_secret) < 32:
            raise ValueError("production requires an AUTH_JWT_SECRET of at least 32 characters")
        if "database_url" not in self.model_fields_set:
            raise ValueError("production requires an explicit DATABASE_URL")
        if "cors_origins" not in self.model_fields_set or not self.cors_origins:
            raise ValueError("production requires explicit CORS_ORIGINS")
        if any(not origin.startswith("https://") or "*" in origin for origin in self.cors_origins):
            raise ValueError("production CORS_ORIGINS must be explicit HTTPS origins")
        credentials = {"groq": self.groq_api_key, "openai_compatible": self.openai_api_key}
        for provider in self.enabled_llm_providers:
            if provider not in credentials or not credentials[provider]:
                raise ValueError("an enabled LLM provider is unsupported or missing credentials")
        if self.voice_enabled and not (
            self.livekit_configured and self.assemblyai_api_key and self.elevenlabs_api_key
        ):
            raise ValueError("voice requires LiveKit, AssemblyAI and ElevenLabs credentials")
        return self

    @property
    def livekit_configured(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
