import re

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from xymphony_api.claims.contracts import FieldSpec
from xymphony_api.claims.form_engine import validate_value
from xymphony_api.config import Settings
from xymphony_api.errors import AppError

PHONE_SPEC = FieldSpec(
    id="contactNumber", label="Telephone number", type="string", format="phone_e164", max_length=16
)


class TelephonySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    telephony_enabled: bool = False
    telephony_trunk_id: SecretStr | None = None
    telephony_caller_id: SecretStr | None = None
    # Exact destination -> operator-verified ISO country. E.164 syntax follows
    # existing claim Registration; no guess about shared calling-code countries.
    telephony_destinations: dict[str, str] = Field(default_factory=dict, repr=False)
    telephony_allowed_countries: list[str] = Field(default_factory=list)
    telephony_concurrency: int = Field(default=1, ge=1, le=10)
    telephony_max_duration_seconds: int = Field(default=300, ge=30, le=1800)
    telephony_ring_seconds: int = Field(default=30, ge=10, le=60)
    telephony_readiness_seconds: int = Field(default=60, ge=10, le=120)
    telephony_retry_delay_seconds: int = Field(default=900, ge=900, le=86400)
    telephony_max_attempts: int = Field(default=2, ge=1, le=2)
    telephony_daily_budget_microunits: int = Field(default=0, ge=0)
    telephony_call_reserve_microunits: int = Field(default=0, ge=0)
    telephony_calling_start_hour_utc: int = Field(default=9, ge=0, le=23)
    telephony_calling_end_hour_utc: int = Field(default=17, ge=1, le=24)

    def require(self, base: Settings, destination: str) -> None:
        if not (
            self.telephony_enabled
            and base.voice_enabled
            and base.livekit_configured
            and self.telephony_trunk_id
            and self.telephony_caller_id
            and self.telephony_call_reserve_microunits > 0
            and self.telephony_daily_budget_microunits >= self.telephony_call_reserve_microunits
            and self.telephony_calling_start_hour_utc < self.telephony_calling_end_hour_utc
        ):
            raise AppError(
                code="telephony_not_configured",
                message="Outbound calling is disabled or missing required safety configuration",
                status_code=503,
            )
        country = self.telephony_destinations.get(destination)
        try:
            validate_value(PHONE_SPEC, destination)
            validate_value(PHONE_SPEC, self.telephony_caller_id.get_secret_value())
        except AppError:
            raise AppError(
                code="call_destination_denied", message="Invalid E.164 number", status_code=403
            ) from None
        if not (
            country in self.telephony_allowed_countries
            and country is not None
            and re.fullmatch(r"[A-Z]{2}", country)
        ):
            raise AppError(
                code="call_destination_denied",
                message="Destination is not approved",
                status_code=403,
            )
