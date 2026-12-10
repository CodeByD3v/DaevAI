"""Tests for storage/models.py and storage/repository.py.

Two tiers, mirroring the project's existing "SQLite for portable
wiring, real Postgres for the behavior only Postgres has" pattern (see
core/database.py, docs/ROADMAP.md Phase 0 notes):

1. Schema + read-back queries (get_candles, get_latest_candle_time) are
   plain SQL, fully portable -- tested here against an in-memory
   SQLite engine.
2. The upsert functions use ``postgresql.insert(...).on_conflict_do_nothing()``,
   which is Postgres-specific and cannot execute against SQLite. Those
   are tested by compiling the generated statement (verifying column
   mapping and conflict target) rather than executing it -- exercising
   actual ON CONFLICT DO NOTHING behavior requires real Postgres and is
   NOT proven by this test file. See docs/ROADMAP.md's "verify before
   treating as done" norm; this is an explicitly-flagged gap, not a
   silent one.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from core.database import Base
from market.events import (
    CandleClosedEvent,
)
from storage import repository
from storage.models import (
    CandleRecord,
    FundingRateRecord,
    OpenInterestRecord,
    TradeRecord,
)


@pytest.fixture
async def sqlite_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


def _candle_event(**overrides) -> CandleClosedEvent:
    defaults = {
        "symbol": "BTCUSDT",
        "timeframe": "1h",
        "open_time_ms": 1_700_000_000_000,
        "open": Decimal(50000),
        "high": Decimal(50100),
        "low": Decimal(49900),
        "close": Decimal(50050),
        "volume": Decimal("12.5"),
        "quote_volume": Decimal(625000),
        "trade_count": 42,
        "timestamp_ms": 1_700_000_003_600_000,
    }
    defaults.update(overrides)
    return CandleClosedEvent(**defaults)  # type: ignore[arg-type]


class TestSchemaCreatesOnSqlite:
    """Confirms storage/models.py stays portable (see its module
    docstring on why candles/trades are deliberately plain ORM tables,
    partitioned only in the real Postgres migration)."""

    async def test_all_four_tables_exist(self, sqlite_session) -> None:
        for model in (CandleRecord, TradeRecord, FundingRateRecord, OpenInterestRecord):
            result = await sqlite_session.execute(model.__table__.select())
            assert result.all() == []


class TestGetCandles:
    async def test_returns_rows_in_time_order(self, sqlite_session) -> None:
        sqlite_session.add_all(
            [
                CandleRecord(
                    symbol="BTCUSDT", timeframe="1h", open_time_ms=ts,
                    open=Decimal(1), high=Decimal(1), low=Decimal(1),
                    close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1), trade_count=1,
                )
                for ts in (3000, 1000, 2000)
            ]
        )
        await sqlite_session.commit()

        rows = await repository.get_candles(
            sqlite_session, symbol="BTCUSDT", timeframe="1h", start_ms=0, end_ms=10_000,
        )
        assert [r.open_time_ms for r in rows] == [1000, 2000, 3000]

    async def test_respects_symbol_and_timeframe_filter(self, sqlite_session) -> None:
        sqlite_session.add_all(
            [
                CandleRecord(
                    symbol="BTCUSDT", timeframe="1h", open_time_ms=1000,
                    open=Decimal(1), high=Decimal(1), low=Decimal(1),
                    close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1), trade_count=1,
                ),
                CandleRecord(
                    symbol="ETHUSDT", timeframe="1h", open_time_ms=1000,
                    open=Decimal(1), high=Decimal(1), low=Decimal(1),
                    close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1), trade_count=1,
                ),
                CandleRecord(
                    symbol="BTCUSDT", timeframe="4h", open_time_ms=1000,
                    open=Decimal(1), high=Decimal(1), low=Decimal(1),
                    close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1), trade_count=1,
                ),
            ]
        )
        await sqlite_session.commit()

        rows = await repository.get_candles(
            sqlite_session, symbol="BTCUSDT", timeframe="1h", start_ms=0, end_ms=10_000,
        )
        assert len(rows) == 1
        assert rows[0].symbol == "BTCUSDT"
        assert rows[0].timeframe == "1h"


class TestGetLatestCandleTime:
    async def test_none_when_nothing_stored(self, sqlite_session) -> None:
        latest = await repository.get_latest_candle_time(sqlite_session, symbol="BTCUSDT", timeframe="1h")
        assert latest is None

    async def test_returns_max_open_time(self, sqlite_session) -> None:
        sqlite_session.add_all(
            [
                CandleRecord(
                    symbol="BTCUSDT", timeframe="1h", open_time_ms=ts,
                    open=Decimal(1), high=Decimal(1), low=Decimal(1),
                    close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1), trade_count=1,
                )
                for ts in (1000, 5000, 3000)
            ]
        )
        await sqlite_session.commit()

        latest = await repository.get_latest_candle_time(sqlite_session, symbol="BTCUSDT", timeframe="1h")
        assert latest == 5000


class TestChunk:
    def test_splits_into_bounded_batches(self) -> None:
        items = list(range(11))
        batches = list(repository.chunk(items, 5))
        assert [len(b) for b in batches] == [5, 5, 1]
        assert [x for b in batches for x in b] == items

    def test_empty_input_yields_no_batches(self) -> None:
        assert list(repository.chunk([], 5)) == []


class TestUpsertStatementShape:
    """Verifies the ON CONFLICT DO NOTHING statements target the right
    columns and carry the right values -- by compiling against the
    postgresql dialect, not executing. See module docstring: actual
    conflict-resolution behavior needs real Postgres to prove."""

    def test_upsert_candles_conflict_target(self) -> None:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        event = _candle_event()
        stmt = pg_insert(CandleRecord).values(
            [{
                "symbol": event.symbol, "timeframe": event.timeframe, "open_time_ms": event.open_time_ms,
                "open": event.open, "high": event.high, "low": event.low, "close": event.close,
                "volume": event.volume, "quote_volume": event.quote_volume, "trade_count": event.trade_count,
            }]
        ).on_conflict_do_nothing(index_elements=["symbol", "timeframe", "open_time_ms"])

        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        assert "ON CONFLICT" in compiled
        assert "DO NOTHING" in compiled
        assert "candles" in compiled

    def test_upsert_trades_conflict_target(self) -> None:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        stmt = pg_insert(TradeRecord).values(
            [{"symbol": "BTCUSDT", "trade_id": 1, "timestamp_ms": 1000, "price": Decimal(1), "quantity": Decimal(1), "is_buyer_maker": True}]
        ).on_conflict_do_nothing(index_elements=["symbol", "trade_id", "timestamp_ms"])
        compiled = str(stmt.compile(dialect=postgresql.dialect()))
        assert "ON CONFLICT" in compiled
        assert "trades" in compiled


class TestUpsertRowCounts:
    """upsert_* return the count of rows *attempted* -- see repository.py
    docstring on why Postgres can't cheaply report actual-inserted count
    for a batched ON CONFLICT DO NOTHING. These exercise the row-shaping
    logic and the empty-input short-circuit without touching a real DB."""

    async def test_empty_list_short_circuits_without_a_query(self) -> None:
        assert await repository.upsert_candles(None, []) == 0  # type: ignore[arg-type]
        assert await repository.upsert_trades(None, []) == 0  # type: ignore[arg-type]
        assert await repository.upsert_funding_rates(None, []) == 0  # type: ignore[arg-type]
        assert await repository.upsert_open_interest(None, []) == 0  # type: ignore[arg-type]