"""One bounded, nonblocking telemetry exporter per process."""

from __future__ import annotations

import logging
import time
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from typing import Protocol

from xymphony_runtime.observability import OperationSummary

logger = logging.getLogger(__name__)
_lock = Lock()
_counts_lock = Lock()
_exporter: Exporter | None = None
_counts = {"enqueued": 0, "dropped": 0, "exported": 0, "failed": 0}


class Recorder(Protocol):
    def persist(self, summary: OperationSummary) -> None: ...


def increment(key: str, count: int = 1) -> None:
    with _counts_lock:
        _counts[key] += count


class Exporter:
    def __init__(self, capacity: int) -> None:
        self.queue: Queue[tuple[Recorder, OperationSummary]] = Queue(maxsize=capacity)
        self.stopping = Event()
        self.thread = Thread(target=self.run, name="operation-exporter", daemon=True)
        self.thread.start()

    def run(self) -> None:
        while not self.stopping.is_set():
            try:
                recorder, summary = self.queue.get(timeout=0.2)
            except Empty:
                continue
            try:
                if self.stopping.is_set():
                    increment("dropped")
                else:
                    recorder.persist(summary)
                    increment("exported")
            except Exception:
                increment("failed")
                logger.warning("telemetry_export_failed")
            finally:
                self.queue.task_done()


def enqueue(recorder: Recorder, summary: OperationSummary, capacity: int) -> None:
    global _exporter
    with _lock:
        if _exporter is None or (_exporter.stopping.is_set() and not _exporter.thread.is_alive()):
            _exporter = Exporter(capacity)
        if _exporter.stopping.is_set():
            increment("dropped")
            return
        try:
            _exporter.queue.put_nowait((recorder, summary))
            increment("enqueued")
        except Full:
            increment("dropped")


def flush(timeout: float = 5) -> bool:
    deadline = time.monotonic() + timeout
    while _exporter is not None and _exporter.queue.unfinished_tasks:
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)
    return True


def shutdown(timeout: float = 5) -> None:
    global _exporter
    with _lock:
        current = _exporter
        if current is None:
            return
        current.stopping.set()
        # Never start another SQL write during drain. At most the in-flight
        # statement can outlive this join, bounded by its database timeout.
        while True:
            try:
                current.queue.get_nowait()
            except Empty:
                break
            increment("dropped")
            current.queue.task_done()
    current.thread.join(timeout=timeout)
    with _lock:
        if not current.thread.is_alive() and _exporter is current:
            _exporter = None


def counters() -> dict[str, int]:
    with _counts_lock:
        return dict(_counts)
