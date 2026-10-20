"""Provider-neutral messaging and a fail-closed Twilio REST adapter."""

import base64
import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.errors import AppError


class MessagingSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    messaging_enabled: bool = False
    messaging_provider: Literal["twilio"] = "twilio"
    messaging_keys: dict[str, SecretStr] = Field(default_factory=dict, repr=False)
    messaging_key_id: str = "v1"
    messaging_destinations: dict[str, str] = Field(default_factory=dict, repr=False)
    messaging_allowed_countries: list[str] = Field(default_factory=list)
    messaging_channels: list[Literal["sms", "whatsapp"]] = Field(default=["sms"])
    messaging_daily_budget_microunits: int = Field(default=0, ge=0)
    messaging_channel_budget_microunits: dict[str, int] = Field(default_factory=dict)
    messaging_reserve_microunits: int = Field(default=0, ge=0)
    messaging_cooldown_seconds: int = Field(default=60, ge=1, le=86400)
    messaging_max_attempts: int = Field(default=2, ge=1, le=3)
    messaging_delivery_seconds: int = Field(default=3600, ge=60, le=86400)
    messaging_callback_url: str = ""
    twilio_account_sid: SecretStr | None = None
    twilio_api_key_sid: SecretStr | None = None
    twilio_api_key_secret: SecretStr | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_sms_sender: str = ""
    twilio_whatsapp_sender: str = ""
    twilio_whatsapp_content_sid: str = ""

    def cipher(self, key_id: str | None = None) -> Fernet:
        value = self.messaging_keys.get(key_id or self.messaging_key_id)
        try:
            if value is None:
                raise ValueError("missing")
            return Fernet(value.get_secret_value().encode())
        except (ValueError, TypeError):
            raise AppError(
                code="messaging_encryption_unavailable",
                message="Delivery encryption is not configured",
                status_code=503,
            ) from None

    def policy(self, destination: str, channel: str) -> None:
        AccessSettings().require()
        self.cipher()
        if (
            channel not in self.messaging_channels
            or self.messaging_destinations.get(destination) not in self.messaging_allowed_countries
            or not self.messaging_allowed_countries
            or self.messaging_reserve_microunits <= 0
            or self.messaging_daily_budget_microunits < self.messaging_reserve_microunits
            or self.messaging_channel_budget_microunits.get(channel, 0)
            < self.messaging_reserve_microunits
        ):
            raise AppError(
                code="messaging_policy_denied",
                message="Delivery destination or budget is not authorized",
                status_code=403,
            )

    def live(self) -> None:
        callback = urlsplit(self.messaging_callback_url)
        if not (
            self.messaging_enabled
            and self.twilio_account_sid
            and self.twilio_api_key_sid
            and self.twilio_api_key_secret
            and self.twilio_auth_token
            and callback.scheme == "https"
            and callback.netloc
            and not callback.query
            and not callback.fragment
            and not callback.username
        ):
            raise AppError(
                code="messaging_unavailable",
                message="Live messaging is disabled or not configured",
                status_code=503,
            )

    def callback_ready(self) -> None:
        """Validate only inbound callback configuration, independent of send activation."""
        callback = urlsplit(self.messaging_callback_url)
        if not (
            self.twilio_account_sid
            and self.twilio_auth_token
            and callback.scheme == "https"
            and callback.netloc
            and not callback.query
            and not callback.fragment
            and not callback.username
            and not callback.password
        ):
            raise AppError(
                code="messaging_callback_unavailable",
                message="Messaging callback verification is not configured",
                status_code=503,
            )


@dataclass(frozen=True, repr=False)
class Message:
    destination: str
    channel: str
    url: str
    correlation_id: str


@dataclass(frozen=True)
class Accepted:
    message_id: str
    state: str = "accepted"


class SendFailure(Exception):
    def __init__(self, code: str, *, uncertain: bool = False, retryable: bool = False):
        super().__init__(code)
        self.code, self.uncertain, self.retryable = code, uncertain, retryable


class MessagingProvider(Protocol):
    async def send(self, message: Message) -> Accepted: ...
    async def lookup(self, message_id: str) -> str: ...
    def verify_callback(
        self, signature: str, parameters: dict[str, str], correlation_id: str
    ) -> None: ...


def normalized(status: str) -> str:
    return {
        "queued": "accepted",
        "accepted": "accepted",
        "sending": "accepted",
        "sent": "sent",
        "delivered": "delivered",
        "read": "read",
        "failed": "failed",
        "undelivered": "failed",
        "canceled": "failed",
    }.get(status, "uncertain")


class TwilioMessaging:
    def __init__(self, settings: MessagingSettings):
        settings.live()
        self.settings = settings

    def verify_callback(
        self, signature: str, parameters: dict[str, str], correlation_id: str
    ) -> None:
        verify_twilio(self.settings, signature, parameters, correlation_id)

    async def send(self, message: Message) -> Accepted:
        s = self.settings
        assert s.twilio_account_sid and s.twilio_api_key_sid and s.twilio_api_key_secret
        sender = s.twilio_sms_sender if message.channel == "sms" else s.twilio_whatsapp_sender
        if not sender or (message.channel == "whatsapp" and not s.twilio_whatsapp_content_sid):
            raise SendFailure("messaging_sender_unavailable")
        callback = s.messaging_callback_url + "?attempt=" + message.correlation_id
        data = {
            "To": message.destination
            if message.channel == "sms"
            else "whatsapp:" + message.destination,
            "From": sender,
            "StatusCallback": callback,
        }
        if message.channel == "sms":
            data["Body"] = "Your claims assistance form is available securely: " + message.url
        else:
            # Approved template's variable 1 must be the complete secure URL.
            data.update(
                ContentSid=s.twilio_whatsapp_content_sid,
                ContentVariables=json.dumps({"1": message.url}),
            )
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                response = await client.post(
                    f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid.get_secret_value()}/Messages.json",
                    data=data,
                    auth=(
                        s.twilio_api_key_sid.get_secret_value(),
                        s.twilio_api_key_secret.get_secret_value(),
                    ),
                )
        except httpx.RequestError:
            raise SendFailure("messaging_dispatch_uncertain", uncertain=True) from None
        if response.status_code == 429:
            raise SendFailure("messaging_throttled", retryable=True)
        if response.status_code >= 500:
            raise SendFailure("messaging_dispatch_uncertain", uncertain=True)
        if response.status_code != 201:
            raise SendFailure("messaging_rejected")
        try:
            payload = response.json()
            message_id = payload["sid"]
            if not isinstance(message_id, str) or not message_id.startswith("SM"):
                raise ValueError("id")
            return Accepted(message_id)
        except (ValueError, KeyError, TypeError):
            raise SendFailure("messaging_dispatch_uncertain", uncertain=True) from None

    async def lookup(self, message_id: str) -> str:
        s = self.settings
        assert s.twilio_account_sid and s.twilio_api_key_sid and s.twilio_api_key_secret
        try:
            async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
                response = await client.get(
                    f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid.get_secret_value()}/Messages/{message_id}.json",
                    auth=(
                        s.twilio_api_key_sid.get_secret_value(),
                        s.twilio_api_key_secret.get_secret_value(),
                    ),
                )
            if response.status_code != 200:
                return "uncertain"
            return normalized(str(response.json().get("status", "")))
        except (httpx.RequestError, ValueError):
            return "uncertain"


def verify_twilio(
    settings: MessagingSettings, signature: str, parameters: dict[str, str], attempt: str
) -> None:
    settings.callback_ready()
    assert settings.twilio_auth_token and settings.twilio_account_sid
    url = settings.messaging_callback_url + "?attempt=" + attempt
    material = url + "".join(key + parameters[key] for key in sorted(parameters))
    expected = base64.b64encode(
        hmac.new(
            settings.twilio_auth_token.get_secret_value().encode(), material.encode(), hashlib.sha1
        ).digest()
    ).decode()
    if (
        not hmac.compare_digest(signature.encode(), expected.encode())
        or parameters.get("AccountSid") != settings.twilio_account_sid.get_secret_value()
    ):
        raise AppError(
            code="messaging_webhook_invalid", message="Invalid callback", status_code=401
        )


def decrypt(settings: MessagingSettings, ciphertext: str, key_id: str) -> str:
    try:
        return settings.cipher(key_id).decrypt(ciphertext.encode(), ttl=86400).decode()
    except (InvalidToken, ValueError, UnicodeError):
        raise SendFailure("messaging_payload_invalid") from None
