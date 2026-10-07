import subprocess
import sys

from xymphony_runtime_worker.health import process_alive


def test_health_probe_does_not_signal_or_terminate_process():
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        assert process_alive(child.pid)
        assert child.poll() is None
    finally:
        child.terminate()
        child.wait(timeout=5)
    assert not process_alive(child.pid)
