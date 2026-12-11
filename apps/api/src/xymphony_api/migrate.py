"""One-shot migration runner serialized across deployment replicas."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from xymphony_api.config import get_settings
from xymphony_api.db import get_engine, reset_engine


def main() -> None:
    settings = get_settings()
    source_config = Path(__file__).resolve().parents[2] / "alembic.ini"
    configuration = Path(os.environ.get("XYMPHONY_ALEMBIC_CONFIG", str(source_config)))
    if not configuration.is_file():
        raise SystemExit("Alembic configuration is missing; set XYMPHONY_ALEMBIC_CONFIG")
    cfg = Config(str(configuration))
    cfg.set_main_option("script_location", str(configuration.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    try:
        with get_engine(settings).connect() as owner:
            acquired = owner.scalar(text("SELECT pg_try_advisory_lock(784431021)"))
            if not acquired:
                raise SystemExit(
                    "Another migration runner owns this database; no migration was run"
                )
            try:
                command.upgrade(cfg, "head")
            finally:
                owner.execute(text("SELECT pg_advisory_unlock(784431021)"))
    finally:
        reset_engine()


if __name__ == "__main__":
    main()
