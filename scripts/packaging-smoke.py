"""Exercise built non-root containers against a fresh disposable local database.

Run from the repository root with uv run --no-sync python scripts/packaging-smoke.py.
Uses the existing Docker PostgreSQL on 5433, never the development schema.
No provider calls or credentials are needed; voice is disabled in this smoke test.
"""

import json
import secrets
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from xymphony_api.config import get_settings


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["docker", *args], capture_output=True, text=True, timeout=120, check=False
    )
    if check and result.returncode:
        # Container output may include configuration. Do not echo it on failure.
        raise RuntimeError(f"Docker {args[0]} failed (exit {result.returncode})")
    return result


def wait_http(url: str) -> None:
    for _ in range(60):
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except (OSError, TimeoutError):
            time.sleep(1)
    raise RuntimeError("Container HTTP probe did not become ready")


def main() -> None:
    configured = make_url(get_settings().database_url)
    if configured.port != 5433 or configured.host not in {"localhost", "127.0.0.1"}:
        raise SystemExit("Smoke test requires the existing local Docker database on 5433")
    suffix = uuid4().hex[:12]
    database = "xymphony_test_packaging_" + suffix
    prefix = "xymphony-smoke-" + suffix
    admin = create_engine(
        configured.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    target = create_engine(configured.set(database=database), hide_parameters=True)
    containers: list[str] = []
    report: dict[str, object] = {}
    created = False
    try:
        with admin.connect() as sql:
            sql.execute(text(f'CREATE DATABASE "{database}"'))
            created = True
        with tempfile.TemporaryDirectory(prefix="xymphony-smoke-") as temporary:
            environment = Path(temporary, "container.env")
            environment.write_text(
                "\n".join(
                    [
                        "DATABASE_URL="
                        + configured.set(
                            host="host.docker.internal", database=database
                        ).render_as_string(hide_password=False),
                        "XYMPHONY_ENV=production",
                        "AUTH_JWT_SECRET=" + secrets.token_urlsafe(48),
                        'CORS_ORIGINS=["https://dashboard.example.test"]',
                        "VOICE_ENABLED=false",
                        "ENABLED_LLM_PROVIDERS=[]",
                        "WORKER_DRAIN_SECONDS=2",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            migration = prefix + "-migration"
            containers.append(migration)
            docker(
                "run",
                "--name",
                migration,
                "--env-file",
                str(environment),
                "xymphony-python:m4",
                "python",
                "-m",
                "xymphony_api.migrate",
            )
            with target.connect() as sql:
                assert (
                    sql.scalar(text("SELECT version_num FROM alembic_version"))
                    == "0021_operation_worker_context"
                )
                assert (
                    sql.scalar(text("SELECT count(*) FROM pg_extension WHERE extname='vector'"))
                    == 1
                )
            report["fresh_migration_head_vector"] = "PASS"

            for kind, command in (
                ("api", []),
                ("background", ["python", "-m", "xymphony_runtime_worker.background"]),
                ("voice", ["python", "-m", "xymphony_runtime_worker.main", "--serve"]),
            ):
                name = prefix + "-" + kind
                containers.append(name)
                port = ["-p", "127.0.0.1:18000:8000"] if kind == "api" else []
                docker(
                    "run",
                    "-d",
                    "--init",
                    "--name",
                    name,
                    "--env-file",
                    str(environment),
                    *port,
                    "xymphony-python:m4",
                    *command,
                )
                uid = docker("exec", name, "id", "-u").stdout.strip()
                assert uid == "10001", "Python services must run as the unprivileged image user"
                if kind == "api":
                    wait_http("http://127.0.0.1:18000/v1/ready")
                else:
                    for _ in range(30):
                        if (
                            docker(
                                "exec",
                                name,
                                "python",
                                "-m",
                                "xymphony_runtime_worker.health",
                                kind,
                                check=False,
                            ).returncode
                            == 0
                        ):
                            break
                        time.sleep(1)
                    else:
                        raise RuntimeError("Worker registration health did not pass")
                report[kind + "_startup_health_nonroot"] = "PASS"

            dashboard_name = prefix + "-dashboard"
            containers.append(dashboard_name)
            docker(
                "run",
                "-d",
                "--init",
                "--name",
                dashboard_name,
                "-p",
                "127.0.0.1:13000:3000",
                "xymphony-dashboard:m4",
            )
            wait_http("http://127.0.0.1:13000/login")
            assert docker("exec", dashboard_name, "id", "-u").stdout.strip() == "1000"
            report["dashboard_standalone_nonroot"] = "PASS"
            for name in containers[1:]:
                started = time.monotonic()
                docker("stop", "--time", "20", name)
                state = json.loads(docker("inspect", "--format", "{{json .State}}", name).stdout)
                kind = name.removeprefix(prefix + "-")
                report[kind + "_exit_code"] = state["ExitCode"]
                if kind == "api":
                    logs = docker("logs", name).stderr
                    assert "Application shutdown complete" in logs
                    assert state["ExitCode"] in {0, 143} and not state["OOMKilled"]
                elif kind == "dashboard":
                    # Next standalone exits with the Unix SIGTERM code (143).
                    assert state["ExitCode"] in {0, 143} and not state["OOMKilled"]
                else:
                    assert state["ExitCode"] == 0 and not state["OOMKilled"], (
                        kind + " shutdown failed"
                    )
                report[name.removeprefix(prefix + "-") + "_sigterm_seconds"] = round(
                    time.monotonic() - started, 2
                )
            with target.connect() as sql:
                assert (
                    sql.scalar(
                        text("SELECT count(*) FROM worker_processes WHERE status <> 'stopped'")
                    )
                    == 0
                )
            report["idle_workers_graceful_registry_stop"] = "PASS"
        print(json.dumps(report, indent=2))
    finally:
        if not report.get("idle_workers_graceful_registry_stop"):
            print(json.dumps(report, indent=2))
        for name in reversed(containers):
            docker("rm", "-f", name, check=False)
        target.dispose()
        if created:
            # Only this invocation's freshly created, prefix-checked database.
            assert database.startswith("xymphony_test_packaging_")
            with admin.connect() as sql:
                sql.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
        admin.dispose()


if __name__ == "__main__":
    main()
