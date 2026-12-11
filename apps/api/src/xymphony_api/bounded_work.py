"""No unbounded executor queue; cancellation retains the native work slot."""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="rag")
_slots = BoundedSemaphore(2)


async def bounded_retrieval[T](call: Callable[[], T]) -> T:
    if not _slots.acquire(blocking=False):
        raise RuntimeError("retrieval capacity exhausted")
    try:
        future = _executor.submit(call)
    except BaseException:
        _slots.release()
        raise
    future.add_done_callback(lambda _: _slots.release())
    # Shield the future: timeout cancels the caller, while actual work keeps
    # the slot until it exits. At most two tasks exist, with no queued work.
    return await asyncio.shield(asyncio.wrap_future(future))
