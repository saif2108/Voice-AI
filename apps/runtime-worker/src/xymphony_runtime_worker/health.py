"""Container health checks against this process's registration and lease."""

import json
import os
import sys
from pathlib import Path
from tempfile import gettempdir
from uuid import UUID

from sqlalchemy import func, select

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import WorkerProcessRow


def record(kind: str, process_id: UUID) -> None:
    Path(gettempdir(), "xymphony-" + kind + ".json").write_text(
        json.dumps({"pid": os.getpid(), "process_id": str(process_id)}), encoding="utf-8"
    )


def process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        # os.kill(pid, 0) is not a portable Windows liveness check. Open a
        # query/synchronize handle and observe it without sending any signal.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x100000 | 0x1000, False, pid)
        if not handle:
            return False
        try:
            return bool(kernel.WaitForSingleObject(handle, 0) == 0x102)
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def main() -> None:
    kind = sys.argv[1]
    state = json.loads(Path(gettempdir(), "xymphony-" + kind + ".json").read_text())
    if not process_alive(int(state["pid"])):
        raise SystemExit(1)
    with get_session_factory(get_settings())() as sql:
        alive = sql.scalar(
            select(WorkerProcessRow.id).where(
                WorkerProcessRow.id == UUID(state["process_id"]),
                WorkerProcessRow.status == "active",
                WorkerProcessRow.lease_expires_at > func.clock_timestamp(),
            )
        )
    raise SystemExit(0 if alive else 1)


if __name__ == "__main__":
    main()
