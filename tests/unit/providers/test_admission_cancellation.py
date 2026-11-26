import asyncio
from threading import Event

import pytest

from xymphony_api.provider_admission import ProviderAdmission
from xymphony_contracts.provider import ProviderError, ProviderErrorCode


async def test_cancelled_sql_acquisition_is_released_after_late_commit():
    started, commit = Event(), Event()
    slots = set()
    wrapped = object.__new__(ProviderAdmission)
    wrapped.provider_key = "synthetic"
    wrapped.deadline = 1

    def acquire(token):
        started.set()
        assert commit.wait(5)
        slots.add(token)

    def release(token, **_):
        slots.remove(token)

    wrapped.acquire, wrapped.release = acquire, release
    stream = wrapped._call("stream")
    task = asyncio.create_task(anext(stream))
    await asyncio.to_thread(started.wait, 1)
    task.cancel()
    await asyncio.sleep(0)
    commit.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not slots


async def test_voice_policy_rejects_before_account_slot_or_provider():
    wrapped = object.__new__(ProviderAdmission)
    calls = []

    def deny():
        raise PermissionError("voice_execution_disabled")

    wrapped.policy = deny
    wrapped.acquire = lambda *_: calls.append("acquire")
    with pytest.raises(PermissionError, match="voice_execution_disabled"):
        await anext(wrapped._call("stream"))
    assert not calls


async def test_unknown_stream_cleanup_does_not_refund_concurrency_lease():
    from types import SimpleNamespace

    wrapped = object.__new__(ProviderAdmission)
    wrapped.provider_key, wrapped.deadline = "synthetic", 1

    async def stream():
        yield "synthetic"

    wrapped.provider = SimpleNamespace(has_pending_cleanup=True, stream=stream)
    released = []
    wrapped.acquire = lambda *_: None
    wrapped.release = lambda *args, **kwargs: released.append(True)
    assert [item async for item in wrapped._call("stream")] == ["synthetic"]
    assert not released


async def test_provider_retry_after_includes_effective_account_cooldown():
    class RateLimitedProvider:
        async def stream(self, *_args, **_kwargs):
            raise ProviderError(
                code=ProviderErrorCode.RATE_LIMIT,
                message="Temporarily rate limited",
                provider_key="groq",
                retryable=True,
                status=429,
                retry_after_seconds=2,
            )
            yield None

    wrapped = object.__new__(ProviderAdmission)
    wrapped.provider_key, wrapped.deadline, wrapped.cooldown = "groq", 1, 30
    wrapped.provider, wrapped.policy = RateLimitedProvider(), None
    wrapped.acquire = lambda _token: None
    released = []
    wrapped.release = lambda _token, *, rate_limited: released.append(rate_limited)

    with pytest.raises(ProviderError) as failure:
        async for _ in wrapped._call("stream"):
            pass

    assert failure.value.category == "rate_limit"
    assert failure.value.retry_after_seconds == 30
    assert released == [True]


async def test_local_cooldown_reports_remaining_delay_without_provider_call():
    from types import SimpleNamespace

    wrapped = object.__new__(ProviderAdmission)
    wrapped.provider_key, wrapped.deadline, wrapped.cooldown = "groq", 1, 30
    def provider_called(*_args, **_kwargs):
        pytest.fail("provider called")

    wrapped.provider = SimpleNamespace(stream=provider_called)
    wrapped.policy = None

    def denied(_token):
        raise ProviderError(
            code=ProviderErrorCode.RATE_LIMIT,
            message="Provider cooldown active",
            provider_key="groq",
            retryable=True,
            status=429,
            retry_after_seconds=17,
        )

    wrapped.acquire = denied

    with pytest.raises(ProviderError) as failure:
        async for _ in wrapped._call("stream"):
            pass

    assert failure.value.retry_after_seconds == 17
