"""Taker-buy volume on candles: parsers, aggregation, storage statement,
migration and the backfill --overwrite guard."""

from __future__ import annotations

import importlib.util
import time
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from market.candles import CandleAggregator
from market.events import CandleClosedEvent, CandleProvenance, CandleQuality
from storage import repository
from storage.models import CandleRecord
from tests.test_websocket import MockEventBus as WsBus
from tests.test_websocket import _ConnectionGroup, _kline_payload
from tools.backfill_history import _parse_klines

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "c7a2e9f4b158_add_candle_taker_buy_volume.py"
)


def _1m(minute: int, buy: str | None = "4", buy_quote: str | None = "200000") -> CandleClosedEvent:
    return CandleClosedEvent(
        symbol="BTCUSDT", timeframe="1m", open_time_ms=minute * 60_000,
        open=Decimal(1), high=Decimal(2), low=Decimal(1), close=Decimal(2),
        volume=Decimal(10), quote_volume=Decimal(500_000), trade_count=100,
        taker_buy_volume=None if buy is None else Decimal(buy),
        taker_buy_quote_volume=None if buy_quote is None else Decimal(buy_quote),
        quality=CandleQuality.COMPLETE,
        expected_count=1,
        received_count=1,
        provenance=CandleProvenance.WEBSOCKET,
        timestamp_ms=0,
    )


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)

    def subscribe(self, event_type, handler) -> None:
        pass


class TestAggregation:
    @pytest.mark.asyncio
    async def test_bar_sums_taker_buy_when_every_candle_has_it(self) -> None:
        bus = _Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])  # type: ignore[arg-type]
        for m in range(5):
            await agg.on_candle_closed(_1m(m))
        bar = bus.events[0]
        assert bar.volume == Decimal(50)
        assert bar.taker_buy_volume == Decimal(20)
        assert bar.taker_buy_quote_volume == Decimal(1_000_000)

    @pytest.mark.asyncio
    async def test_one_unknown_candle_makes_the_bar_unknown_not_understated(self) -> None:
        bus = _Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])  # type: ignore[arg-type]
        for m in range(5):
            await agg.on_candle_closed(_1m(m, buy=None if m == 2 else "4"))
        bar = bus.events[0]
        assert bar.taker_buy_volume is None
        assert bar.taker_buy_quote_volume is None

    @pytest.mark.asyncio
    async def test_old_style_events_without_the_fields_still_work(self) -> None:
        event = CandleClosedEvent(
            symbol="X", timeframe="1m", open_time_ms=0, open=Decimal(1), high=Decimal(1),
            low=Decimal(1), close=Decimal(1), volume=Decimal(1), quote_volume=Decimal(1),
            trade_count=1, timestamp_ms=0,
        )
        assert event.taker_buy_volume is None and event.taker_buy_quote_volume is None


class TestParsers:
    @pytest.mark.asyncio
    async def test_websocket_kline_reads_V_and_Q(self) -> None:
        bus = WsBus()
        group = _ConnectionGroup(group_id=0, base_url="wss://t", streams=[], event_bus=bus)  # type: ignore[arg-type]
        payload = _kline_payload(closed=True)
        payload["k"]["V"] = "400.25"
        payload["k"]["Q"] = "20000000.5"
        await group._parse_kline(payload, stream_name="btcusdt@kline_1m")
        event = bus.events[0]
        assert event.taker_buy_volume == Decimal("400.25")
        assert event.taker_buy_quote_volume == Decimal("20000000.5")

    @pytest.mark.asyncio
    async def test_websocket_kline_without_V_Q_is_unknown(self) -> None:
        bus = WsBus()
        group = _ConnectionGroup(group_id=0, base_url="wss://t", streams=[], event_bus=bus)  # type: ignore[arg-type]
        payload = _kline_payload(closed=True)
        payload["k"].pop("V", None)
        payload["k"].pop("Q", None)
        await group._parse_kline(payload, stream_name="btcusdt@kline_1m")
        assert bus.events[0].taker_buy_volume is None

    def test_rest_kline_row_reads_columns_9_and_10(self) -> None:
        row = [0, "1", "2", "1", "2", "10", 59_999, "500", 7, "4.5", "250.5", "0"]
        (event,) = _parse_klines("BTCUSDT", "1m", row and [row])
        assert event.taker_buy_volume == Decimal("4.5")
        assert event.taker_buy_quote_volume == Decimal("250.5")
        assert event.provenance is CandleProvenance.REST_BACKFILL
        assert event.recovered is False


class TestStorage:
    def test_columns_are_nullable_numeric_38_10(self) -> None:
        cols = CandleRecord.__table__.columns
        for name in ("taker_buy_volume", "taker_buy_quote_volume"):
            assert cols[name].nullable is True
            assert (cols[name].type.precision, cols[name].type.scale) == (38, 10)  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_default_upsert_uses_quality_and_source_precedence(self) -> None:
        captured: list[str] = []

        class _Session:
            async def execute(self, stmt) -> None:
                captured.append(str(stmt.compile(dialect=postgresql.dialect())))

        await repository.upsert_candles(_Session(), [_1m(0)])  # type: ignore[arg-type]
        await repository.upsert_candles(_Session(), [_1m(0)], overwrite=True)  # type: ignore[arg-type]
        assert "DO UPDATE SET" in captured[0]
        assert "WHERE" in captured[0] and "candles.quality" in captured[0]
        assert "candles.provenance" in captured[0]
        assert "taker_buy_volume = excluded.taker_buy_volume" in captured[0]
        assert "DO UPDATE SET" in captured[1]
        assert "taker_buy_volume = excluded.taker_buy_volume" in captured[1]
        assert "taker_buy_quote_volume = excluded.taker_buy_quote_volume" in captured[1]
        assert "volume = excluded.volume" in captured[1]
        # the key columns are never rewritten
        assert "open_time_ms = excluded" not in captured[1]

    @pytest.mark.asyncio
    async def test_recovered_observation_uses_quality_guard_without_overwrite_flag(self) -> None:
        captured: list[str] = []

        class _Session:
            async def execute(self, stmt) -> None:
                captured.append(str(stmt.compile(dialect=postgresql.dialect())))

        recovered = _1m(0).model_copy(update={"recovered": True})
        await repository.upsert_candles(_Session(), [recovered])  # type: ignore[arg-type]
        assert len(captured) == 1
        assert "DO UPDATE SET" in captured[0]
        assert "WHERE" in captured[0] and "CASE" in captured[0]
        assert "quality = excluded.quality" in captured[0]
        assert "recovered = excluded.recovered" in captured[0]

    @pytest.mark.asyncio
    async def test_manual_rest_backfill_can_upgrade_quality_but_not_equal_source(self) -> None:
        captured: list[str] = []

        class _Session:
            async def execute(self, stmt) -> None:
                captured.append(str(stmt.compile(dialect=postgresql.dialect())))

        manual_backfill = _1m(0).model_copy(update={
            "provenance": CandleProvenance.REST_BACKFILL,
            "recovered": False,
        })
        await repository.upsert_candles(_Session(), [manual_backfill])  # type: ignore[arg-type]
        assert len(captured) == 1
        assert "DO UPDATE SET" in captured[0]
        assert "WHERE" in captured[0]

    @pytest.mark.asyncio
    async def test_duplicate_primary_keys_are_reduced_before_batch_upsert(self) -> None:
        captured: list[tuple[str, dict[str, object]]] = []

        class _Session:
            async def execute(self, stmt) -> None:
                compiled = stmt.compile(dialect=postgresql.dialect())
                captured.append((str(compiled), compiled.params))

        partial = _1m(0).model_copy(update={"quality": CandleQuality.INCOMPLETE})
        authoritative = _1m(0).model_copy(update={"provenance": CandleProvenance.REST_BACKFILL})
        attempted = await repository.upsert_candles(_Session(), [partial, authoritative])  # type: ignore[arg-type]
        assert attempted == 1
        assert captured[0][0].count("VALUES") == 1
        assert CandleProvenance.REST_BACKFILL.value in captured[0][1].values()

    @pytest.mark.skipif(
        __import__("os").environ.get("DAEVAI_RUN_DB_TESTS") != "1",
        reason="opt-in PostgreSQL integration test; set DAEVAI_RUN_DB_TESTS=1 with a migrated test DB",
    )
    @pytest.mark.asyncio
    async def test_postgres_quality_and_provenance_conflicts(self) -> None:
        from uuid import uuid4

        from sqlalchemy import select

        from core.config import get_config
        from core.database import Database

        db = Database(get_config().resolved_database_url)
        await db.start()
        symbol = f"R01{uuid4().hex[:12].upper()}"
        open_time_ms = int(time.time() * 1000) // 60_000 * 60_000 - 60_000
        try:
            async with db.session() as session:
                try:
                    from storage.partitions import ensure_partitions_covering

                    await ensure_partitions_covering(
                        session, table="candles", start_ms=open_time_ms, end_ms=open_time_ms + 60_000,
                    )
                    incomplete = _1m(open_time_ms // 60_000).model_copy(update={
                        "symbol": symbol, "quality": CandleQuality.INCOMPLETE,
                        "provenance": CandleProvenance.WEBSOCKET,
                    })
                    complete = incomplete.model_copy(update={"quality": CandleQuality.COMPLETE})
                    await repository.upsert_candles(session, [incomplete, complete])
                    row = await session.scalar(select(CandleRecord).where(
                        CandleRecord.symbol == symbol, CandleRecord.timeframe == "1m",
                        CandleRecord.open_time_ms == open_time_ms,
                    ).execution_options(populate_existing=True))
                    assert row is not None and row.quality == CandleQuality.COMPLETE.value

                    recovered_incomplete = incomplete.model_copy(update={
                        "recovered": True, "provenance": CandleProvenance.REST_BACKFILL,
                    })
                    await repository.upsert_candles(session, [recovered_incomplete])
                    row = await session.scalar(select(CandleRecord).where(
                        CandleRecord.symbol == symbol,
                    ).execution_options(populate_existing=True))
                    assert row is not None and row.quality == CandleQuality.COMPLETE.value

                    rest_complete = complete.model_copy(update={
                        "provenance": CandleProvenance.REST_BACKFILL,
                        "close": Decimal(3), "high": Decimal(3),
                    })
                    await repository.upsert_candles(session, [rest_complete])
                    row = await session.scalar(select(CandleRecord).where(
                        CandleRecord.symbol == symbol,
                    ).execution_options(populate_existing=True))
                    assert row is not None and row.close == Decimal(3)

                    websocket_conflict = complete.model_copy(update={
                        "close": Decimal(4), "high": Decimal(4),
                    })
                    await repository.upsert_candles(session, [websocket_conflict], overwrite=True)
                    row = await session.scalar(select(CandleRecord).where(
                        CandleRecord.symbol == symbol,
                    ).execution_options(populate_existing=True))
                    assert row is not None and row.close == Decimal(3)

                    operator_repair = rest_complete.model_copy(update={"close": Decimal(5), "high": Decimal(5)})
                    await repository.upsert_candles(session, [operator_repair], overwrite=True)
                    row = await session.scalar(select(CandleRecord).where(
                        CandleRecord.symbol == symbol,
                    ).execution_options(populate_existing=True))
                    assert row is not None and row.close == Decimal(5)
                finally:
                    await session.rollback()
        finally:
            await db.stop()


class TestMigration:
    def _load(self):
        spec = importlib.util.spec_from_file_location("taker_buy_migration", _MIGRATION)
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        return mod

    def test_revision_chain(self) -> None:
        mig = self._load()
        assert mig.revision == "c7a2e9f4b158"
        assert mig.down_revision == "b4e8d1f6a237"

    def test_upgrade_adds_nullable_columns_without_default_and_downgrade_drops(self, monkeypatch) -> None:
        mig = self._load()
        statements: list[str] = []
        monkeypatch.setattr(mig.op, "execute", statements.append)
        mig.upgrade()
        assert len(statements) == 2
        assert all(s.startswith("ALTER TABLE candles ADD COLUMN IF NOT EXISTS") for s in statements)
        assert all("NUMERIC(38, 10)" in s and "DEFAULT" not in s and "NOT NULL" not in s for s in statements)
        statements.clear()
        mig.downgrade()
        assert len(statements) == 2 and all("DROP COLUMN IF EXISTS" in s for s in statements)

    def test_migration_columns_match_the_orm(self) -> None:
        mig = self._load()
        assert set(mig.NEW_COLUMNS) == {
            "taker_buy_volume", "taker_buy_quote_volume"
        } == {c.key for c in CandleRecord.__table__.columns if c.key.startswith("taker_buy")}


class TestBackfillOverwriteGuard:
    @pytest.mark.asyncio
    async def test_overwrite_without_start_is_refused(self, capsys) -> None:
        from tools import backfill_history

        args = SimpleNamespace(
            symbols="BTCUSDT", timeframe="1m", data_type="candles",
            start=None, end=None, days_back=1, overwrite=True,
        )
        with pytest.raises(SystemExit) as exc:
            await backfill_history.run(args)  # type: ignore[arg-type]
        assert exc.value.code == 2
        assert "--overwrite" in capsys.readouterr().err

    @pytest.mark.asyncio
    async def test_overwrite_with_mark_price_is_refused(self, capsys) -> None:
        from tools import backfill_history

        args = SimpleNamespace(
            symbols="BTCUSDT", timeframe="1m", data_type="mark_price",
            start="2026-11-05", end=None, days_back=None, overwrite=True,
        )
        with pytest.raises(SystemExit) as exc:
            await backfill_history.run(args)  # type: ignore[arg-type]
        assert exc.value.code == 2
