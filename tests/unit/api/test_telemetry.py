from threading import Event
from time import perf_counter

from xymphony_api import telemetry


def test_queue_overflow_and_shutdown_never_block_execution():
    telemetry.shutdown()
    entered, release = Event(), Event()

    class Recorder:
        calls = 0

        def persist(self, summary):
            self.calls += 1
            entered.set()
            release.wait(timeout=5)

    recorder = Recorder()
    before = telemetry.counters()["dropped"]
    telemetry.enqueue(recorder, None, 1)
    assert entered.wait(timeout=2)
    started = perf_counter()
    for _ in range(100):
        telemetry.enqueue(recorder, None, 1)
    assert perf_counter() - started < 0.5
    assert telemetry.counters()["dropped"] >= before + 99
    telemetry.shutdown(timeout=0.01)
    release.set()
    telemetry.shutdown()
    assert recorder.calls == 1


def test_exporter_restarts_after_timed_out_shutdown_finishes():
    telemetry.shutdown()
    entered, release, exported = Event(), Event(), Event()

    class BlockedRecorder:
        def persist(self, summary):
            entered.set()
            release.wait(timeout=5)

    class NextRecorder:
        def persist(self, summary):
            exported.set()

    telemetry.enqueue(BlockedRecorder(), None, 1)
    assert entered.wait(timeout=2)
    previous = telemetry._exporter
    assert previous is not None
    telemetry.shutdown(timeout=0.01)
    release.set()
    previous.thread.join(timeout=2)
    assert not previous.thread.is_alive()
    telemetry.enqueue(NextRecorder(), None, 1)
    assert exported.wait(timeout=2)
    telemetry.shutdown()
