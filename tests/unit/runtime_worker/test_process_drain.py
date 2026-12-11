import asyncio
import importlib
import signal
from types import SimpleNamespace
from uuid import uuid4

import pytest


@pytest.mark.asyncio
@pytest.mark.parametrize("heartbeat_failure", [False, True])
async def test_multiple_sessions_drain_or_abort_on_heartbeat_failure(
    monkeypatch, heartbeat_failure
):
    module = importlib.import_module("xymphony_runtime_worker.main")
    started, cancelled, heartbeats, stopped = [], [], [], []
    handlers = {}
    process_id = uuid4()
    native_sleep = asyncio.sleep

    async def fast_heartbeat_sleep(seconds):
        await native_sleep(0.01 if seconds == 5 else seconds)

    class Coordinator:
        def __init__(self, factory):
            pass

        def register_process(self, **kwargs):
            return process_id

        def heartbeat_process(self, pid, *, draining=False):
            heartbeats.append(draining)
            if heartbeat_failure and not draining:
                raise RuntimeError("injected database heartbeat failure")
            return True

        def stop_process(self, pid):
            stopped.append(pid)

    async def worker(*, session_id, **kwargs):
        started.append(session_id)
        try:
            await asyncio.Event().wait()
        finally:
            if heartbeat_failure:
                assert stopped == [process_id], "Fence ownership before cancelling session work"
            cancelled.append(session_id)

    candidates = [(uuid4(), "test-room") for _ in range(2)]
    monkeypatch.setattr(
        module,
        "Settings",
        lambda: SimpleNamespace(voice_worker_capacity=2, worker_drain_seconds=0.08),
    )
    monkeypatch.setattr(module, "WorkerCoordinator", Coordinator)
    monkeypatch.setattr(module, "get_session_factory", lambda _: object())
    monkeypatch.setattr(module, "pending_voice_sessions", lambda limit: candidates[:limit])
    monkeypatch.setattr(module, "run_worker", worker)
    monkeypatch.setattr("xymphony_runtime_worker.health.record", lambda *_args: None)
    monkeypatch.setattr(module.asyncio, "sleep", fast_heartbeat_sleep)
    loop = asyncio.get_running_loop()
    monkeypatch.setattr(
        loop, "add_signal_handler", lambda sig, callback: handlers.setdefault(sig, callback)
    )
    monkeypatch.setattr(loop, "remove_signal_handler", lambda sig: handlers.pop(sig, None))
    task = asyncio.create_task(module.serve_voice_sessions(poll_seconds=0.001))
    for _ in range(100):
        if len(started) == 2:
            break
        await native_sleep(0.001)
    assert len(started) == 2
    if not heartbeat_failure:
        handlers[signal.SIGTERM]()
        await asyncio.wait_for(task, 2)
        assert heartbeats.count(True) > 1, "Drain must keep the process lease renewed"
    else:
        with pytest.raises(RuntimeError, match="heartbeat failure"):
            await asyncio.wait_for(task, 2)
        assert True not in heartbeats, "A lost process must not renew its lease during cleanup"
    assert set(cancelled) == set(started)
    assert stopped == [process_id]
    assert not handlers
