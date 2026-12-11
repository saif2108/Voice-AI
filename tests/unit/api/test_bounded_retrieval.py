import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest

from xymphony_api import bounded_work, text_turn


@pytest.mark.asyncio
async def test_cancelled_retrieval_retains_capacity_until_native_work_finishes():
    entered = [Event(), Event()]
    release = Event()

    def native(index):
        entered[index].set()
        release.wait(timeout=5)
        return index

    tasks = [
        asyncio.create_task(bounded_work.bounded_retrieval(lambda i=i: native(i))) for i in range(2)
    ]
    try:
        assert await asyncio.to_thread(entered[0].wait, 2)
        assert await asyncio.to_thread(entered[1].wait, 2)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with pytest.raises(RuntimeError, match="capacity exhausted"):
            await bounded_work.bounded_retrieval(lambda: "must not run")
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
    # Wait for the real executor tasks, rather than assuming cancellation stopped them.
    await asyncio.to_thread(bounded_work._executor.submit(lambda: None).result, 2)
    assert await bounded_work.bounded_retrieval(lambda: "recovered") == "recovered"


def test_embedding_initialization_is_singleflight_under_parallel_cold_start(monkeypatch):
    text_turn._cached_embedding_provider.cache_clear()
    barrier = Barrier(8)
    calls = []
    provider = object()

    def initialize(*args, **kwargs):
        calls.append(1)
        return provider

    monkeypatch.setattr(text_turn, "LocalEmbeddingProvider", initialize)

    def load(_):
        barrier.wait(timeout=3)
        return text_turn._embedding_provider()

    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(load, range(8)))
        assert all(result is provider for result in results)
        assert len(calls) == 1
    finally:
        text_turn._cached_embedding_provider.cache_clear()
