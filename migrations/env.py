"""Alembic environment: migrate the database named by the application settings."""

from __future__ import annotations

from alembic import context

from portorium.db import create_db_engine, driver_url
from portorium.orm import Base
from portorium.settings import get_settings

config = context.config
target_metadata = Base.metadata


def _database_url() -> str:
    """The URL handed over by ``portorium.migrate``, else the configured one."""
    override: str | None = config.attributes.get("database_url")
    return override or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=driver_url(_database_url()),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_db_engine(_database_url())
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
