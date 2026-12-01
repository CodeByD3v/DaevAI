"""Opt-in PostgreSQL checks for paper state failure and signal audit behavior."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_config
from core.database import Database
from execution.base import NEW, REJECTED
from execution.events import OrderFailedEvent, PositionClosedEvent
from paper.store import SIGNAL_INVALID, SIGNAL_REJECTED
from storage.models import PaperStateRecord, SignalRecord
from storage.paper_store import PostgresSignalStore, PostgresStateStore
from tests.test_paper_exchange import make, open_long, order, px, spec
from tests.test_paper_resolver import sig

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
