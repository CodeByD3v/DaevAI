"""Opt-in PostgreSQL checks for paper state failure and signal audit behavior."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import paper.service as paper_module
from core.config import get_config
from core.database import Database
from execution.base import NEW, REJECTED, STOP
from execution.events import OrderFailedEvent, PositionClosedEvent
from paper.store import SIGNAL_INVALID, SIGNAL_REJECTED
from storage.models import PaperStateRecord, SignalRecord
from storage.paper_store import PostgresSignalStore, PostgresStateStore
from tests.test_paper_exchange import make, open_long, order, px, spec
from tests.test_paper_resolver import sig
from tests.test_paper_service import World, long_intent

pytestmark = pytest.mark.skipif(
    os.getenv("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in test against a disposable PostgreSQL database",
)


class _ShortLockTimeout(Database):
    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with super().session() as session:
            await session.execute(text("SET LOCAL lock_timeout = '100ms'"))
            yield session


async def test_last_position_save_recovers_automatically_after_postgres_unlock(monkeypatch):
    db = _ShortLockTimeout(get_config().resolved_database_url)
    await db.start()
    key = uuid4().hex
    store = PostgresStateStore(db, key)
    monkeypatch.setattr(paper_module, "_PERSIST_RETRY_INTERVAL_S", 0.02, raising=False)
    world = World({("AAAUSDT", 0): long_intent()}, symbols=("AAAUSDT", "BBBUSDT"), store=store)
    try:
        await world.start()
        await world.price("AAAUSDT", 100)
        await world.candle("AAAUSDT", 0, 100)
        await world.price("AAAUSDT", 100)
        before = await store.load()
        assert before is not None and len(before["positions"]) == 1
        await world.price("BBBUSDT", 100)
        pending = order("pending", symbol="BBBUSDT")
        assert (await world.exchange.place_order(pending)).status == NEW

        async with db.session() as locker:
            await locker.execute(
                select(PaperStateRecord.key).where(PaperStateRecord.key == key).with_for_update()
            )
            await world.price("AAAUSDT", 94)
            assert [e.reason for e in world.closed] == [STOP]
            assert not world.exchange.ledger.positions and not world.exchange.persist_ok
            assert not world.exchange.pending_entry_count() and await store.load() == before
            assert (await world.exchange.place_order(order("blocked", symbol="BBBUSDT"))).status == REJECTED
            revision = world.exchange._ledger_revision

        # No further candle, price, order, or manual persistence call drives recovery.
        async with asyncio.timeout(2):
            while not world.exchange.persist_ok:
                await asyncio.sleep(0.01)
        assert await store.load() == world.exchange.ledger.to_dict()
        assert world.exchange._saved_revision == world.exchange._ledger_revision == revision
        assert (await world.exchange.place_order(pending)).status == REJECTED
        assert not world.exchange.pending_entry_count()
        assert (await world.exchange.place_order(order("healthy", symbol="BBBUSDT"))).status == NEW
    finally:
        await world.service.stop()
        async with db.session() as session:
            await session.execute(delete(PaperStateRecord).where(PaperStateRecord.key == key))
        await db.stop()


async def test_postgres_save_lock_failure_preserves_liquidation_and_requires_current_save():
    db = _ShortLockTimeout(get_config().resolved_database_url)
    await db.start()
    key = uuid4().hex
    store = PostgresStateStore(db, key)
    exchange, bus, clock = make(store=store)
    exchange.set_symbols([spec("BBBUSDT")])
    try:
        await open_long(exchange, clock, stop="50", lev=10)
        before = await store.load()
        assert before is not None and before["positions"]
        await px(exchange, "100", clock.t, "BBBUSDT")
        assert (await exchange.place_order(order("pending", symbol="BBBUSDT"))).status == NEW
        async with db.session() as locker:
            await locker.execute(
                select(PaperStateRecord.key).where(PaperStateRecord.key == key).with_for_update()
            )
            # The competing PostgreSQL upsert fails while this row is locked.
            await px(exchange, "80", clock.t + 2)
            assert [e.reason for e in bus.of(PositionClosedEvent)] == ["LIQUIDATED"]
            assert not exchange.ledger.positions and not exchange.persist_ok
            assert exchange.stats["persistence_failures"] == 1
            assert exchange.pending_entry_count() == 0
            assert await store.load() == before
            assert (await exchange.place_order(order("blocked", symbol="BBBUSDT"))).status == REJECTED
            assert {e.order_id: e.reason for e in bus.of(OrderFailedEvent)} == {
                "pending": "persistence_degraded", "blocked": "persistence_degraded",
            }
        await exchange.persist()
        assert exchange.persist_ok and await store.load() == exchange.ledger.to_dict()
        restored, _, _ = make(store=store)
        assert await restored.restore() and not restored.ledger.positions
        assert (await exchange.place_order(order("healthy", symbol="BBBUSDT"))).status == NEW
    finally:
        async with db.session() as session:
            await session.execute(delete(PaperStateRecord).where(PaperStateRecord.key == key))
        await db.stop()


async def test_postgres_invalid_signal_stays_auditable_and_is_excluded_from_scoring():
    db = Database(get_config().resolved_database_url)
    await db.start()
    invalid = replace(sig(max_bars=0), signal_id=uuid4().hex, status=SIGNAL_INVALID, reason="invalid_expiry")
    risk_limited = replace(sig(), signal_id=uuid4().hex, status=SIGNAL_REJECTED, reason="max_positions")
    legacy = replace(sig(max_bars=None), signal_id=uuid4().hex, status=SIGNAL_REJECTED, take_profit=None)
    ids = {row.signal_id for row in (invalid, risk_limited, legacy)}
    try:
        store = PostgresSignalStore(db)
        for row in (invalid, risk_limited, legacy):
            await store.insert_signal(row)
        candidates = {row.signal_id for row in await store.unresolved_signals(limit=5000)}
        assert candidates & ids == {risk_limited.signal_id, legacy.signal_id}
        async with db.session() as session:
            rejected = await session.get(SignalRecord, invalid.signal_id)
            assert rejected is not None and rejected.status == SIGNAL_INVALID
            assert rejected.reason == "invalid_expiry" and rejected.max_bars == 0
    finally:
        async with db.session() as session:
            await session.execute(delete(SignalRecord).where(SignalRecord.signal_id.in_(ids)))
        await db.stop()


def test_state_store_rejects_keys_longer_than_the_column():
    """A silent key[:32] truncation could make two long keys share one ledger row."""
    import pytest

    with pytest.raises(ValueError):
        PostgresStateStore(None, "k" * 33)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        PostgresStateStore(None, "")  # type: ignore[arg-type]
    assert PostgresStateStore(None, "k" * 32)._key == "k" * 32  # type: ignore[arg-type]
