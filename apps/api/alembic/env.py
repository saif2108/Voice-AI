from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from xymphony_api import (
    execution_models,  # noqa: F401
    feedback_models,  # noqa: F401
    job_models,  # noqa: F401
    knowledge_models,  # noqa: F401
    memory_models,  # noqa: F401
    plan_models,  # noqa: F401
)
from xymphony_api.claims import (  # noqa: F401
    access_models,
    local_access_models,
    media_models,
    notification_models,
    review_models,  # noqa: F401
)
from xymphony_api.claims import models as claim_models  # noqa: F401
from xymphony_api.config import get_settings
from xymphony_api.models import Base
from xymphony_api.telephony import handoff_models  # noqa: F401
from xymphony_api.telephony import models as telephony_models  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    override = config.get_main_option("sqlalchemy.url")
    if override and "xymphony_test" in override:
        return override
    return get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = _url()
    connectable = engine_from_config(configuration, prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
