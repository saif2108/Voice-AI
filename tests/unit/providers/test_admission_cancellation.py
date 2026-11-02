import asyncio
from threading import Event

import pytest

from xymphony_api.provider_admission import ProviderAdmission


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
