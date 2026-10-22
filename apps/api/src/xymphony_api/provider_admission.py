"""Account-wide PostgreSQL admission; never replay provider side effects."""

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from hashlib import sha256
from typing import Any, cast
from uuid import uuid4

from sqlalchemy import text

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_contracts.tts import TTSOutputAudioFrame

logger = logging.getLogger(__name__)


class ProviderAdmission:
    def __init__(self, provider: Any) -> None:
        self.provider = provider
        self.provider_key = provider.provider_key
        settings = get_settings()
        credential = os.getenv(self.provider_key.upper() + "_API_KEY", "")
        self.account = sha256((self.provider_key + ":" + credential).encode()).hexdigest()
        self.limit = settings.provider_concurrency.get(self.provider_key, 2)
        self.deadline = settings.provider_deadline_seconds
        self.cooldown = settings.provider_cooldown_seconds
        self.factory = get_session_factory(settings)

    def acquire(self, token: str) -> None:
        with self.factory.begin() as sql:
            sql.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": self.account},
            )
            sql.execute(
                text(
                    "DELETE FROM provider_slots WHERE account = :key "
                    "AND expires_at <= clock_timestamp()"
                ),
                {"key": self.account},
            )
            blocked = sql.scalar(
                text(
                    "SELECT expires_at > clock_timestamp() "
                    "FROM provider_cooldowns WHERE account = :key"
                ),
                {"key": self.account},
            )
            count = sql.scalar(
                text("SELECT count(*) FROM provider_slots WHERE account = :key"),
                {"key": self.account},
            )
            if blocked or int(count or 0) >= self.limit:
                from xymphony_api.metrics_state import rejection

                rejection("provider_busy")
                raise ProviderError(
                    code=ProviderErrorCode.RATE_LIMIT,
                    message="Provider account is busy; try again later",
                    provider_key=self.provider_key,
                    retryable=True,
                )
            # Lease exceeds the strictly bounded coroutine lifetime. A killed
            # process leaks only this finite lease, never a permanent slot.
            sql.execute(
                text(
                    "INSERT INTO provider_slots (id, account, expires_at) "
                    "VALUES (:id, :key, clock_timestamp() + :lease * interval '1 second')"
                ),
                {"id": token, "key": self.account, "lease": self.deadline + 30},
            )

    def release(self, token: str, *, rate_limited: bool) -> None:
        with self.factory.begin() as sql:
            sql.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": self.account},
            )
            sql.execute(text("DELETE FROM provider_slots WHERE id = :id"), {"id": token})
            if rate_limited:
                sql.execute(
                    text(
                        "INSERT INTO provider_cooldowns (account, expires_at) "
                        "VALUES (:key, clock_timestamp() + :cooldown * interval '1 second') "
                        "ON CONFLICT (account) DO UPDATE SET expires_at = "
                        "GREATEST(provider_cooldowns.expires_at, EXCLUDED.expires_at)"
                    ),
                    {"key": self.account, "cooldown": self.cooldown},
                )

    async def _call(self, method: str, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        token = str(uuid4())
        await asyncio.to_thread(self.acquire, token)
        limited = False
        iterator = None
        try:
            async with asyncio.timeout(self.deadline):
                iterator = getattr(self.provider, method)(*args, **kwargs)
                async for chunk in iterator:
                    yield chunk
        except ProviderError as exc:
            limited = exc.code == ProviderErrorCode.RATE_LIMIT
            if limited:
                from xymphony_api.metrics_state import rejection

                rejection("provider_rate_limit")
            raise
        except TimeoutError as exc:
            raise ProviderError(
                code=ProviderErrorCode.TIMEOUT,
                message="Provider deadline exceeded",
                provider_key=self.provider_key,
                retryable=False,
            ) from exc
        finally:
            try:
                if iterator is not None and hasattr(iterator, "aclose"):
                    await iterator.aclose()
            except Exception:
                logger.warning(
                    "provider_stream_cleanup_failed", extra={"provider_key": self.provider_key}
                )
            # A release failure is safe: the finite lease expires. It must
            # never replace the actual provider error or completed output.
            try:
                await asyncio.to_thread(self.release, token, rate_limited=limited)
            except Exception:
                logger.warning(
                    "provider_slot_release_failed", extra={"provider_key": self.provider_key}
                )

    def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        return self._call("stream", *args, **kwargs)

    def transcribe(self, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        return self._call("transcribe", *args, **kwargs)

    def resolve_output_audio(self, audio_ref: str) -> TTSOutputAudioFrame | None:
        """Keep synthesized audio available to the media bridge through admission."""
        resolver = getattr(self.provider, "resolve_output_audio", None)
        if not callable(resolver):
            return None
        return cast(TTSOutputAudioFrame | None, resolver(audio_ref))

    async def aclose(self) -> None:
        close = getattr(self.provider, "aclose", None)
        if close is not None:
            await close()


def admitted(provider: Any) -> Any:
    # Test adapters are explicitly injected; production providers are always
    # admitted across HTTP, evaluations and voice processes.
    if provider.provider_key in {"groq", "openai", "assemblyai", "elevenlabs", "sarvam"}:
        settings = get_settings()
        enabled = {
            "openai" if key == "openai_compatible" else key
            for key in settings.enabled_llm_providers
        }
        if (
            settings.xymphony_env == "production"
            and provider.provider_key in {"groq", "openai"}
            and provider.provider_key not in enabled
        ):
            raise ProviderError(
                code=ProviderErrorCode.INVALID_REQUEST,
                message="LLM provider is disabled",
                provider_key=provider.provider_key,
                retryable=False,
            )
        return ProviderAdmission(provider)
    return provider
