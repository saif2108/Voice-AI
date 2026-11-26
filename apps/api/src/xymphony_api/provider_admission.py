"""Account-wide PostgreSQL admission; never replay provider side effects."""

import asyncio
import logging
import math
import os
from collections.abc import AsyncIterator, Callable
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
    def __init__(self, provider: Any, policy: Callable[[], None] | None = None) -> None:
        self.provider = provider
        self.policy = policy
        self.provider_key = provider.provider_key
        settings = get_settings()
        credential = os.getenv(self.provider_key.upper() + "_API_KEY", "")
        self.account = sha256((self.provider_key + ":" + credential).encode()).hexdigest()
        self.limit = settings.provider_concurrency.get(self.provider_key, 2)
        self.deadline = settings.provider_deadline_seconds
        self.cooldown = settings.provider_cooldown_seconds
        self.factory = get_session_factory(settings)
        self.session_start_limit = settings.assemblyai_session_starts_per_minute
        self.session_start_account = (
            "s"
            + sha256(
                ("assemblyai:session-starts:" + settings.assemblyai_session_start_scope).encode()
            ).hexdigest()[:63]
        )
        if self.provider_key == "assemblyai" and hasattr(provider, "start_admission"):
            provider.start_admission = self.admit_session_start
            provider.cleanup_scope = settings.assemblyai_session_start_scope

    def reserve_session_start(self) -> None:
        """Rolling 60-second starts, shared across processes; never released on close."""
        from xymphony_providers.assemblyai_stt import _event, _start_limit

        # Non-hex prefix keeps start reservations distinguishable from concurrency leases.
        account = getattr(self, "session_start_account", None) or (
            "s" + sha256((self.account + ":session-starts").encode()).hexdigest()[:63]
        )
        retry_after = None
        with self.factory.begin() as sql:
            sql.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": account}
            )
            count, remaining = sql.execute(
                text(
                    "SELECT count(*), EXTRACT(EPOCH FROM min(expires_at)-clock_timestamp()) "
                    "FROM provider_slots WHERE account=:key AND expires_at > clock_timestamp()"
                ),
                {"key": account},
            ).one()
            if count >= self.session_start_limit:
                retry_after = float(remaining or 0)
            else:
                sql.execute(
                    text(
                        "INSERT INTO provider_slots (id, account, expires_at) "
                        "VALUES (:id, :key, clock_timestamp() + interval '60 seconds')"
                    ),
                    {"id": str(uuid4()), "key": account},
                )
        _event("start_denied" if retry_after is not None else "start_admitted")
        if retry_after is not None:
            raise _start_limit(retry_after)

    async def admit_session_start(self) -> None:
        # A cancelled SQL thread can still reserve a slot. Conservatively keep it:
        # the start may have reached the vendor; closing never refunds this budget.
        await asyncio.to_thread(self.reserve_session_start)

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
            cooldown_remaining = sql.scalar(
                text(
                    "SELECT GREATEST(0, EXTRACT(EPOCH FROM expires_at - clock_timestamp())) "
                    "FROM provider_cooldowns WHERE account = :key"
                ),
                {"key": self.account},
            )
            count, slot_remaining = sql.execute(
                text(
                    "SELECT count(*), EXTRACT(EPOCH FROM min(expires_at) - clock_timestamp()) "
                    "FROM provider_slots WHERE account = :key"
                ),
                {"key": self.account},
            ).one()
            reason: str | None = None
            retry_after: float | None = None
            if cooldown_remaining is not None and float(cooldown_remaining) > 0:
                reason = "rate_limit"
                retry_after = max(1, math.ceil(float(cooldown_remaining)))
            elif int(count or 0) >= self.limit:
                reason = "concurrent_capacity"
                if slot_remaining is not None:
                    retry_after = max(1, math.ceil(float(slot_remaining)))
            if reason is not None:
                from xymphony_api.metrics_state import rejection

                rejection("provider_busy")
                logger.info(
                    "provider_admission_denied",
                    extra={
                        "provider_key": self.provider_key,
                        "failure_category": reason,
                        "retry_after_seconds": retry_after,
                    },
                )
                raise ProviderError(
                    code=ProviderErrorCode.RATE_LIMIT,
                    message="Provider account is busy; try again later",
                    provider_key=self.provider_key,
                    retryable=True,
                    category=reason,
                    status=429,
                    retry_after_seconds=retry_after,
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
        policy = getattr(self, "policy", None)
        if policy is not None:
            policy()
        token = str(uuid4())
        acquisition = asyncio.create_task(asyncio.to_thread(self.acquire, token))
        acquired = False
        limited = False
        iterator = None
        try:
            try:
                await asyncio.shield(acquisition)
                acquired = True
            except asyncio.CancelledError:
                # A thread cannot be cancelled; wait for its bounded SQL operation
                # before releasing, so a late INSERT cannot follow our DELETE.
                await asyncio.shield(acquisition)
                acquired = True
                raise
            async with asyncio.timeout(self.deadline):
                if policy is not None:
                    policy()
                iterator = getattr(self.provider, method)(*args, **kwargs)
                async for chunk in iterator:
                    yield chunk
        except ProviderError as exc:
            limited = exc.code == ProviderErrorCode.RATE_LIMIT and not (
                exc.category == "session_start_rate" and exc.retry_after_seconds is not None
            )
            if limited:
                from xymphony_api.metrics_state import rejection

                rejection("provider_rate_limit")
            if limited and acquired:
                # The account-wide cooldown is the effective retry boundary, even
                # when the provider's Retry-After header is shorter. Do not tell
                # the customer to retry while this process-wide admission gate
                # will still reject the request.
                effective_delay = max(
                    float(self.cooldown), float(exc.retry_after_seconds or 0)
                )
                if effective_delay > (exc.retry_after_seconds or 0):
                    raise ProviderError(
                        code=exc.code,
                        message=exc.message,
                        provider_key=exc.provider_key,
                        retryable=exc.retryable,
                        category=exc.category,
                        status=exc.status,
                        retry_after_seconds=effective_delay,
                    ) from exc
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
                if acquired and getattr(
                    getattr(self, "provider", None), "has_pending_cleanup", False
                ):
                    # Unknown socket closure is not a released concurrency resource.
                    # Keep the conservative finite lease; process death cannot leak it forever.
                    logger.warning(
                        "provider_slot_quarantined", extra={"provider_key": self.provider_key}
                    )
                elif acquired:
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

    def speech_profile(self, request: Any) -> dict[str, str | float | int]:
        profile = getattr(self.provider, "speech_profile", None)
        return cast(dict[str, str | float | int], profile(request)) if callable(profile) else {}

    async def aclose(self) -> None:
        close = getattr(self.provider, "aclose", None)
        if close is not None:
            await close()


def admitted(provider: Any, *, policy: Callable[[], None] | None = None) -> Any:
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
        return ProviderAdmission(provider, policy)
    return provider
