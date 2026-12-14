from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from ledger.config import get_settings
from ledger.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """`alembic upgrade head --sql`: emit SQL for review instead of executing it."""
    context.configure(
        url=get_settings().sqlalchemy_url.render_as_string(hide_password=True),
        target_metadata=target_metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # lock_timeout: don't let a migration queue forever behind a long-running transaction's
    # lock (every query behind it queues too, and the API goes down with it). Set as a
    # connection option -- a SET statement here would open a transaction that Alembic then
    # treats as the outer one and never commits.
    engine = create_engine(
        get_settings().sqlalchemy_url,
        poolclass=pool.NullPool,
        connect_args={"options": "-c lock_timeout=5s"},
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
