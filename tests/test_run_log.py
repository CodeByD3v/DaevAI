"""collection_runs: the run log records each collector run and closes
runs a crashed process left open."""

from __future__ import annotations

import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.database import Base, Database
from storage.models import CollectionRunRecord
from storage.run_log import END_CLEAN, END_CRASHED, RunLog

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "e7a4c9d2b581_add_collection_runs.py"
)


class _Db(Database):
    """Minimal stand-in for core.database.Database over in-memory SQLite."""

    def __init__(self, factory) -> None:
        self._factory = factory

    @asynccontextmanager
    async def session(self):
        async with self._factory() as s:
            yield s
            await s.commit()


@pytest.fixture
async def db(tmp_path):
    # A file database, not ":memory:": the heartbeat task is cancelled
    # mid-query by stop(), which drops its connection, and an in-memory
    # SQLite database vanishes with its connection.
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'runs.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield _Db(async_sessionmaker(engine, expire_on_commit=False))
    await engine.dispose()


async def _rows(db):
    async with db.session() as s:
        return (await s.execute(
            select(CollectionRunRecord).order_by(CollectionRunRecord.started_ms)
        )).scalars().all()


class _Clock:
    def __init__(self, t: int) -> None:
        self.t = t

    def __call__(self) -> int:
        return self.t


class TestRunLifecycle:
    async def test_start_writes_an_open_run_with_network_and_version(self, db) -> None:
        clock = _Clock(1_000)
        log = RunLog(db, network="mainnet", environment="local", code_version="abc123",
                     heartbeat_interval_s=3600, clock_ms=clock)
        await log.start()
        try:
            (row,) = await _rows(db)
            assert row.run_id == log.run_id
            assert (row.network, row.environment, row.code_version) == ("mainnet", "local", "abc123")
            assert row.started_ms == row.last_heartbeat_ms == 1_000
            assert row.ended_ms is None and row.end_reason == ""
        finally:
            await log.stop()

    async def test_clean_stop_closes_the_run(self, db) -> None:
        clock = _Clock(1_000)
        log = RunLog(db, network="testnet", code_version="x", heartbeat_interval_s=3600, clock_ms=clock)
        await log.start()
        clock.t = 9_000
        await log.stop()
        (row,) = await _rows(db)
        assert (row.ended_ms, row.end_reason, row.last_heartbeat_ms) == (9_000, END_CLEAN, 9_000)

    async def test_heartbeat_advances_last_heartbeat(self, db) -> None:
        clock = _Clock(1_000)
        log = RunLog(db, network="mainnet", code_version="x", heartbeat_interval_s=3600, clock_ms=clock)
        await log.start()
        clock.t = 61_000
        await log.heartbeat()
        (row,) = await _rows(db)
        assert row.last_heartbeat_ms == 61_000 and row.ended_ms is None
        await log.stop()

    async def test_next_start_closes_a_crashed_run_at_its_last_heartbeat(self, db) -> None:
        clock = _Clock(1_000)
        first = RunLog(db, network="mainnet", code_version="x", heartbeat_interval_s=3600, clock_ms=clock)
        await first.start()
        clock.t = 5_000
        await first.heartbeat()
        # process dies here: stop() never runs, the heartbeat task just vanishes
        assert first._task is not None
        first._task.cancel()

        clock.t = 90_000
        second = RunLog(db, network="mainnet", code_version="y", heartbeat_interval_s=3600, clock_ms=clock)
        await second.start()
        old, new = await _rows(db)
        assert (old.end_reason, old.ended_ms) == (END_CRASHED, 5_000)
        assert new.ended_ms is None and new.started_ms == 90_000
        await second.stop()

    async def test_does_not_touch_runs_that_already_ended_cleanly(self, db) -> None:
        clock = _Clock(1_000)
        a = RunLog(db, network="mainnet", code_version="x", heartbeat_interval_s=3600, clock_ms=clock)
        await a.start()
        clock.t = 2_000
        await a.stop()
        clock.t = 3_000
        b = RunLog(db, network="mainnet", code_version="x", heartbeat_interval_s=3600, clock_ms=clock)
        await b.start()
        first, _ = await _rows(db)
        assert (first.end_reason, first.ended_ms) == (END_CLEAN, 2_000)
        await b.stop()


class TestNeverBreaksTheApp:
    async def test_version_probe_runs_off_the_event_loop(self, db, monkeypatch: pytest.MonkeyPatch) -> None:
        from storage import run_log

        event_loop_thread = threading.get_ident()
        probe_threads: list[int] = []

        def probe() -> run_log.CodeProvenance:
            probe_threads.append(threading.get_ident())
            return run_log.CodeProvenance("unknown")

        monkeypatch.setattr(run_log, "detect_code_provenance", probe)
        log = RunLog(db, network="mainnet")
        await log.start()
        try:
            assert len(probe_threads) == 1 and probe_threads[0] != event_loop_thread
            (row,) = await _rows(db)
            assert row.code_version == "unknown"
        finally:
            await log.stop()

    async def test_missing_table_is_a_warning_not_an_exception(self) -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")  # no tables created
        bad = _Db(async_sessionmaker(engine, expire_on_commit=False))
        log = RunLog(bad, network="mainnet", code_version="x", heartbeat_interval_s=3600)
        await log.start()          # must not raise
        assert log.run_id is None
        await log.heartbeat()      # no-ops
        await log.stop()
        health = await log.health()
        assert health.healthy and "unavailable" in health.detail
        await engine.dispose()

    async def test_heartbeat_loop_runs_on_its_interval(self, db) -> None:
        import asyncio
        clock = _Clock(1_000)
        log = RunLog(db, network="mainnet", code_version="x", heartbeat_interval_s=0.01, clock_ms=clock)
        await log.start()
        clock.t = 7_777
        await asyncio.sleep(0.1)
        await log.stop()
        (row,) = await _rows(db)
        assert row.last_heartbeat_ms >= 7_777


class TestMigrationMatchesOrm:
    def test_migration_declares_every_orm_column(self) -> None:
        sql = _MIGRATION.read_text()
        for column in CollectionRunRecord.__table__.c:
            assert re.search(rf"^\s+{column.name}\s", sql, re.MULTILINE), column.name

    def test_primary_key_is_run_id(self) -> None:
        assert [c.name for c in CollectionRunRecord.__table__.primary_key] == ["run_id"]
        assert "PRIMARY KEY (run_id)" in _MIGRATION.read_text()


def test_code_version_never_raises() -> None:
    from storage.run_log import detect_code_version
    assert isinstance(detect_code_version(), str)
