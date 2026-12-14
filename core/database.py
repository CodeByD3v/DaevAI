"""
SQLAlchemy async engine/session management. One Postgres database,
no connection pooling exotica until there's a proven need.
See docs/ARCHITECTURE.md §2, §7.

Usage:
    db = Database(config.resolved_database_url)
    await db.start()
    async with db.session() as session:
        ...
    await db.stop()
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from core.exceptions import DaevAIError
from core.health import HealthStatus


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models (storage/ layer)."""


class DatabaseError(DaevAIError):
    """Connection or session-level database failure."""


class SessionProvider(Protocol):
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


class Database:
    """Implements the Service lifecycle protocol (start/stop/health/ready)
    so it can be booted and shut down by the runtime like any other
    platform component. See core/lifecycle.py."""

    def __init__(self, database_url: str, *, echo: bool = False) -> None:
        self._url = database_url
        self._echo = echo
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    async def start(self) -> None:
        # pool_pre_ping: test a pooled connection before use and replace it
        # if the server closed it (idle timeout, restart, network blip).
        # Without it the first flush after such a close fails with
        # "connection is closed" and the whole batch is dropped.
        # pool_recycle: retire connections older than 30 minutes.
        self._engine = create_async_engine(
            self._url,
            echo=self._echo,
            future=True,
            pool_pre_ping=True,
            pool_recycle=1800,
        )
        self._session_factory = async_sessionmaker(
            self._engine, expire_on_commit=False, class_=AsyncSession
        )
        # Fail fast if the DB is unreachable, rather than on the first query.
        # A real SELECT roundtrips to the server -- conn.run_sync(lambda _: None)
        # only proves the local DBAPI proxy can invoke a callable, not that
        # Postgres actually responded.
        async with self._engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def stop(self) -> None:
        if self._engine is not None:
            await self._engine.dispose()
            self._engine = None
            self._session_factory = None

    async def health(self) -> HealthStatus:
        if self._engine is None:
            return HealthStatus(name="database", healthy=False, detail="not started")
        try:
            async with self._engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return HealthStatus(name="database", healthy=True)
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - a health probe reports any failure
            return HealthStatus(name="database", healthy=False, detail=str(exc))

    async def ready(self) -> bool:
        status = await self.health()
        return status.healthy

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        if self._session_factory is None:
            raise DatabaseError("Database.start() must be called before session()")
        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def create_all(self) -> None:
        """Dev/test convenience only -- real schema changes go through
        Alembic migrations, not this. See docs/ROADMAP.md Phase 2."""
        if self._engine is None:
            raise DatabaseError("Database.start() must be called before create_all()")
        async with self._engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
