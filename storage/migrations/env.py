"""
Alembic environment. Wired to DaevAI's own config (core.config) and the
declarative Base (core.database.Base) so `alembic revision --autogenerate`
picks up ORM models defined under storage/ automatically, and so this
never needs a hardcoded connection string checked into the repo.

The resolved DB URL is passed directly to SQLAlchemy, never through
alembic's configparser-based Config object -- configparser treats `%`
as interpolation syntax, which breaks on any password containing a
URL-encoded character (e.g. `%40` for `@`). Bypassing it avoids that
entirely rather than requiring every password to be escaped by hand.
"""

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context

# Make the project root importable (this file lives in storage/migrations/).
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.config import get_config  # noqa: E402
from core.database import Base  # noqa: E402
import storage.models  # noqa: E402,F401  -- ensures models are registered on Base.metadata

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Resolved once here, used directly below -- never stored in `config`
# (the configparser-backed object), so no `%`-escaping is ever required.
DATABASE_URL = get_config().resolved_database_url

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = create_async_engine(DATABASE_URL, poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())