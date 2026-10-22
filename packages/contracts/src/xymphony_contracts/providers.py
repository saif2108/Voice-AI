"""Provider *selection* contracts. Adapters live elsewhere; keys are opaque slugs."""

from json import dumps

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from xymphony_contracts.sarvam import V3_SPEAKERS, V4_SPEAKERS, validate_sarvam

_SECRET_PARAM_NAMES = frozenset(
    {
        "api_key",
        "api_subscription_key",
        "apikey",
        "secret",
        "password",
        "token",
        "access_token",
        "authorization",
        "private_key",
        "client_secret",
        "jwt_secret",
        "auth_jwt_secret",
        "refresh_token",
        "clientsecret",
        "jwtsecret",
        "accesstoken",
    }
)

PROVIDER_KEY_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


def _reject_secret_params(params: dict[str, JsonValue]) -> dict[str, JsonValue]:
    if len(dumps(params, ensure_ascii=False).encode()) > 65536:
        raise ValueError("provider params exceed 64 KiB")

    def check(value: JsonValue, depth: int = 0) -> None:
        if depth > 16:
            raise ValueError("provider params exceed maximum nesting depth")
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = key.lower().replace("-", "_")
                if normalized in _SECRET_PARAM_NAMES:
                    raise ValueError("provider params must not contain credentials")
                check(child, depth + 1)
        elif isinstance(value, list):
            for child in value:
                check(child, depth + 1)

    check(params)
    return params


class LLMBinding(FrozenModel):
    """AgentVersion LLM selection. `provider_key` is a registry slug, not a vendor SDK type."""

    provider_key: str = Field(pattern=PROVIDER_KEY_PATTERN)
    model: str = Field(min_length=1, max_length=256)
    params: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("params")
    @classmethod
    def params_must_not_hold_secrets(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return _reject_secret_params(value)


class STTBinding(FrozenModel):
    provider_key: str = Field(pattern=PROVIDER_KEY_PATTERN)
    model: str = Field(min_length=1, max_length=256)
    params: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("params")
    @classmethod
    def params_must_not_hold_secrets(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return _reject_secret_params(value)


class TTSBinding(FrozenModel):
    provider_key: str = Field(pattern=PROVIDER_KEY_PATTERN)
    voice_ref: str = Field(min_length=1, max_length=256)
    params: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_provider_selection(self) -> "TTSBinding":
        if self.provider_key == "sarvam":
            validate_sarvam(self.voice_ref, self.params)
        elif self.provider_key == "elevenlabs" and (
            str(self.params.get("model_id", "")).startswith("bulbul:")
            or self.voice_ref in V3_SPEAKERS | V4_SPEAKERS
        ):
            raise ValueError("Sarvam models and speakers cannot be used with ElevenLabs")
        return self

    @field_validator("params")
    @classmethod
    def params_must_not_hold_secrets(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return _reject_secret_params(value)


class AgentToolBinding(FrozenModel):
    """AgentVersion tool binding referencing an approved tool in the global ToolRegistry."""

    tool_name: str = Field(min_length=1, max_length=128)
    enabled: bool = True
    params: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("tool_name")
    @classmethod
    def tool_name_must_not_be_empty(cls, value: str) -> str:
        if not value or not value.strip():
            msg = "tool_name must not be empty"
            raise ValueError(msg)
        return value.strip()

    @field_validator("params")
    @classmethod
    def params_must_not_hold_secrets(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        return _reject_secret_params(value)
