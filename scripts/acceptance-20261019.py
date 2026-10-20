"""Local acceptance launcher; never edits .env or creates a database.

Defaults intentionally disable paid voice and external side effects. This is
an operator tool for the existing, dedicated 2026-10-19 acceptance database.
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[1]
TARGET = "xymphony_test_acceptance_20261019"
HEAD = "0037_claim_handoffs"


def prepare(*, provider_config: bool = False) -> None:
    os.chdir(ROOT)
    load_dotenv(ROOT / ".env", override=False)
    configured = make_url(os.environ["DATABASE_URL"])
    if configured.host not in {"localhost", "127.0.0.1"} or configured.port != 5433:
        raise RuntimeError("Expected verified local Docker PostgreSQL endpoint on port 5433")
    if configured.drivername != "postgresql+psycopg":
        raise RuntimeError("Expected the existing psycopg PostgreSQL driver")
    # Only the database component changes. Credentials never appear in commands/logs.
    os.environ["DATABASE_URL"] = configured.set(database=TARGET).render_as_string(
        hide_password=False
    )
    if not provider_config:
        os.environ.update(
            VOICE_ENABLED="false",
            TELEPHONY_ENABLED="false",
            MESSAGING_ENABLED="false",
            CLAIM_MEDIA_ENABLED="false",
            CLAIM_AUDIO_STT_ENABLED="false",
            CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED="false",
            HANDOFF_ENABLED="false",
            CUSTOMER_PUBLIC_ORIGIN="http://localhost:3000",
            CUSTOMER_COOKIE_SECURE="false",
            CORS_ORIGINS='["http://localhost:3000","http://127.0.0.1:3000"]',
        )


def inspect() -> tuple[str | None, int]:
    engine = create_engine(
        os.environ["DATABASE_URL"],
        hide_parameters=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        with engine.connect() as sql:
            sql.execute(text("SET TRANSACTION READ ONLY"))
            name, port = sql.execute(text("SELECT current_database(), inet_server_port()")).one()
            if name != TARGET or port != 5432:
                raise RuntimeError("Connected server identity did not match verified Docker target")
            revision = None
            if sql.scalar(text("SELECT to_regclass('public.alembic_version') IS NOT NULL")):
                revisions = (
                    sql.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
                )
                if len(revisions) != 1:
                    raise RuntimeError("Expected one Alembic revision")
                revision = revisions[0]
            tables = sql.scalar(
                text("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")
            )
            print(
                f"Verified database: {name}; host 127.0.0.1:5433; "
                f"revision {revision or 'none'}; tables {tables}",
                flush=True,
            )
            return revision, int(tables)
    finally:
        engine.dispose()


def migrate() -> None:
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    revision, tables = inspect()
    if revision is None and tables:
        raise RuntimeError("Refusing migration of an unversioned nonempty database")
    cfg = Config(str(ROOT / "apps/api/alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "apps/api/alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"].replace("%", "%%"))
    if ScriptDirectory.from_config(cfg).get_heads() != [HEAD]:
        raise RuntimeError("Source migration head changed; review before proceeding")
    # Both settings and Alembic's explicit override point to the verified target.
    command.upgrade(cfg, HEAD)
    if inspect()[0] != HEAD:
        raise RuntimeError("Migration did not reach the expected revision")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--provider-config",
        action="store_true",
        help="Manual opt-in: retain operator-supplied provider/origin gates; may incur usage",
    )
    parser.add_argument(
        "action",
        choices=(
            "check",
            "migrate",
            "api",
            "voice",
            "background",
            "dashboard",
            "health-voice",
            "health-background",
        ),
    )
    args = parser.parse_args()
    prepare(provider_config=args.provider_config)
    if args.action == "migrate":
        migrate()
        return 0
    revision, _ = inspect()
    if args.action == "check":
        return 0
    if revision != HEAD:
        raise RuntimeError("Acceptance database must be migrated before starting services")
    if args.action.startswith("health-"):
        return subprocess.call(
            [
                sys.executable,
                "-B",
                "-m",
                "xymphony_runtime_worker.health",
                args.action.removeprefix("health-"),
            ],
            cwd=ROOT,
        )
    if args.action in {"voice", "background"}:
        engine = create_engine(os.environ["DATABASE_URL"], hide_parameters=True)
        try:
            with engine.connect() as sql:
                sql.execute(text("SET TRANSACTION READ ONLY"))
                pending = sql.scalar(
                    text(
                        "SELECT count(*) FROM background_jobs WHERE status IN ('queued','running')"
                    )
                )
                requested = sql.scalar(
                    text("SELECT count(*) FROM sessions WHERE livekit_room IS NOT NULL")
                )
                if pending or requested:
                    raise RuntimeError(
                        "Review existing queued jobs/voice requests before worker startup"
                    )
        finally:
            engine.dispose()
    print(
        "Operator provider profile: externally configured gates retained"
        if args.provider_config
        else "Local safe profile: voice/calling/messaging/recording/handoff disabled",
        flush=True,
    )
    commands = {
        "api": [
            sys.executable,
            "-B",
            "-m",
            "uvicorn",
            "xymphony_api.main:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ],
        "voice": [sys.executable, "-B", "-m", "xymphony_runtime_worker.main", "--serve"],
        "background": [sys.executable, "-B", "-m", "xymphony_runtime_worker.background"],
        "dashboard": [
            shutil.which("npm.cmd") or "npm",
            "run",
            "dev",
            "--",
            "--webpack",
            "--hostname",
            "127.0.0.1",
            "--port",
            "3000",
        ],
    }
    os.environ.update(
        NEXT_PUBLIC_API_BASE_URL="http://localhost:8000",
        CUSTOMER_API_BASE_URL="http://127.0.0.1:8000",
    )
    return subprocess.call(
        commands[args.action], cwd=ROOT / "apps/dashboard" if args.action == "dashboard" else ROOT
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as exc:
        # DB/provider exceptions may embed credentials or data: no raw message.
        print(
            f"Acceptance operation stopped ({type(exc).__name__}); inspect configuration locally.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
