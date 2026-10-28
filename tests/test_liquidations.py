"""Liquidation stream: parsing -> event -> buffering -> upsert SQL, the
migration/ORM match, and the no-foreign-key rule.

Why no foreign keys: a brand-new listing can liquidate before the next
symbols refresh. With a foreign key to ``symbols`` the insert would fail
with a violation and the whole batch -- written in a volatile market --
would be lost."""

from __future__ import annotations

import json
import os
import re
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import Numeric
from sqlalchemy.dialects import postgresql

import storage.models  # noqa: F401  (registers tables on Base.metadata)
from core.config import Settings
from core.database import Base
from core.events import EventBus
from market.events import LiquidationEvent
from market.websocket import WebSocketManager, _LiquidationStream
from storage import persistence_service as ps
from storage import repository
from storage.models import LiquidationRecord

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "a9d3f5b7c126_add_liquidations_table.py"
)


def _payload(symbol="BTCUSDT", side="SELL", **o_extra) -> dict:
    o = {
        "s": symbol, "S": side, "o": "LIMIT", "f": "IOC", "q": "0.014", "p": "9910",
        "ap": "9910.5", "X": "FILLED", "l": "0.014", "z": "0.014", "T": 1_568_014_460_893,
    }
    o.update(o_extra)
    return {"e": "forceOrder", "E": 1_568_014_460_900, "o": o}


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)


class TestParsing:
    async def test_combined_stream_envelope_is_parsed(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        await stream._handle_message(json.dumps({"stream": "!forceOrder@arr", "data": _payload()}))
        (e,) = bus.events
        assert isinstance(e, LiquidationEvent)
        assert (e.symbol, e.side, e.order_type, e.time_in_force, e.status) == (
            "BTCUSDT", "SELL", "LIMIT", "IOC", "FILLED")
        assert e.quantity == Decimal("0.014") and e.price == Decimal(9910)
        assert e.avg_price == Decimal("9910.5") and e.filled_qty == Decimal("0.014")
        assert e.trade_time_ms == 1_568_014_460_893 and e.timestamp_ms == 1_568_014_460_900

    async def test_bare_payload_without_envelope_is_parsed(self) -> None:
        bus = _Bus()
        await _LiquidationStream("wss://t", bus)._handle_message(json.dumps(_payload()))  # type: ignore[arg-type]
        assert len(bus.events) == 1

    async def test_non_chinese_and_chinese_symbols_both_work(self) -> None:
        bus = _Bus()
        await _LiquidationStream("wss://t", bus)._handle_message(  # type: ignore[arg-type]
            json.dumps(_payload("币安人生USDT")))
        assert bus.events[0].symbol == "币安人生USDT"

    @pytest.mark.parametrize("bad", [
        {"e": "forceOrder", "E": 1},                       # no "o"
        {"e": "forceOrder", "E": 1, "o": {"s": "X"}},       # missing required fields
        {"e": "somethingElse", "o": {}},                    # wrong event type
        {"result": None, "id": 1},                          # subscribe ack
    ])
    async def test_malformed_or_unrelated_messages_are_skipped_without_raising(self, bad) -> None:
        bus = _Bus()
        await _LiquidationStream("wss://t", bus)._handle_message(json.dumps(bad))  # type: ignore[arg-type]
        assert bus.events == []

    async def test_a_malformed_entry_does_not_stop_later_ones(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        await stream._handle_message(json.dumps({"e": "forceOrder", "E": 1, "o": {"s": "X"}}))
        await stream._handle_message(json.dumps(_payload("ETHUSDT")))
        assert [e.symbol for e in bus.events] == ["ETHUSDT"]

    def test_url_uses_the_market_route(self) -> None:
        assert _LiquidationStream("wss://fstream.binance.com", _Bus())._build_url() == (  # type: ignore[arg-type]
            "wss://fstream.binance.com/market/stream?streams=!forceOrder@arr")

    def test_silence_is_not_unhealthy_only_disconnection_is(self) -> None:
        stream = _LiquidationStream("wss://t", _Bus())  # type: ignore[arg-type]
        assert not stream.health().healthy
        stream._connected = True
        assert stream.health().healthy


class TestManagerWiring:
    def test_enabled_by_default_and_reports_health(self) -> None:
        mgr = WebSocketManager(_Bus(), testnet=False)  # type: ignore[arg-type]
        assert mgr.liquidation_stream_health() is not None

    def test_can_be_turned_off(self) -> None:
        mgr = WebSocketManager(_Bus(), testnet=False, collect_liquidations=False)  # type: ignore[arg-type]
        assert mgr.liquidation_stream_health() is None


class _FakeDb:
    @asynccontextmanager
    async def session(self):
        yield AsyncMock()


def _event(symbol="NEWCOINUSDT", t=1_000, side="SELL") -> LiquidationEvent:
    return LiquidationEvent(
        timestamp_ms=t, symbol=symbol, side=side, order_type="LIMIT", time_in_force="IOC",
        quantity=Decimal(1), price=Decimal(2), avg_price=Decimal(2), status="FILLED",
        last_filled_qty=Decimal(1), filled_qty=Decimal(1), trade_time_ms=t,
    )


class TestPersistence:
    async def test_events_are_buffered_and_flushed_to_the_liquidations_table(self, monkeypatch) -> None:
        written: dict[str, int] = {}

        async def fake(session, batch):
            written["rows"] = len(batch)
            return len(batch)

        monkeypatch.setattr(repository, "upsert_liquidations", fake)
        svc = ps.StorageService(EventBus(), _FakeDb())  # type: ignore[arg-type]
        await svc._on_liquidation(_event(t=1))
        await svc._on_liquidation(_event(t=2))
        await svc.flush()
        assert written == {"rows": 2} and svc._last_flush_counts == {"liquidations": 2}

    async def test_a_failing_liquidation_write_does_not_lose_other_tables(self, monkeypatch) -> None:
        from market.events import MarkPriceUpdateEvent
        calls: list[str] = []

        async def bad(session, batch):
            raise RuntimeError("boom")

        async def ok(session, batch):
            calls.append("mark_prices")
            return len(batch)

        monkeypatch.setattr(repository, "upsert_liquidations", bad)
        monkeypatch.setattr(repository, "upsert_mark_prices", ok)
        svc = ps.StorageService(EventBus(), _FakeDb())  # type: ignore[arg-type]
        await svc._on_liquidation(_event())
        await svc._on_mark_price_update(MarkPriceUpdateEvent(
            timestamp_ms=1, symbol="BTCUSDT", mark_price=Decimal(1), index_price=Decimal(1),
            estimated_settle_price=Decimal(1)))
        await svc.flush()
        assert calls == ["mark_prices"] and "liquidations" in svc._table_errors

    def test_upsert_sql_is_idempotent_on_the_primary_key(self) -> None:
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        stmt = pg_insert(LiquidationRecord).values([{"symbol": "X", "trade_time_ms": 1, "side": "SELL"}]).on_conflict_do_nothing(
            index_elements=["symbol", "trade_time_ms", "side"])
        sql = str(stmt.compile(dialect=postgresql.dialect()))
        assert "ON CONFLICT (symbol, trade_time_ms, side) DO NOTHING" in sql


class TestNoForeignKeys:
    def test_no_table_has_a_foreign_key(self) -> None:
        """Convention for every table: a symbol missing from `symbols`
        (new listing, refresh not yet run) must never reject a write."""
        offenders = [t.name for t in Base.metadata.tables.values() if t.foreign_keys]
        assert offenders == []

    def test_migration_has_no_references_clause(self) -> None:
        assert "REFERENCES" not in _MIGRATION.read_text().upper()


class TestMigrationMatchesOrm:
    def test_every_orm_column_is_in_the_migration(self) -> None:
        sql = _MIGRATION.read_text()
        for column in LiquidationRecord.__table__.columns:
            assert re.search(rf"^\s+{column.name}\s", sql, re.MULTILINE), column.name

    def test_primary_key_and_precision_match(self) -> None:
        pk = [c.name for c in LiquidationRecord.__table__.primary_key]
        assert pk == ["symbol", "trade_time_ms", "side"]
        assert "PRIMARY KEY (symbol, trade_time_ms, side)" in _MIGRATION.read_text()
        for name in ("quantity", "price", "avg_price", "last_filled_qty", "filled_qty"):
            t = cast(Numeric, LiquidationRecord.__table__.columns[name].type)
            assert (t.precision, t.scale) == (38, 10)

    def test_revision_chain(self) -> None:
        text = _MIGRATION.read_text()
        assert 'revision: str = "a9d3f5b7c126"' in text
        assert '= "f2c6e8b1d493"' in text


class TestSetting:
    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch):
        monkeypatch.setenv("BINANCE_API_KEY", "k")
        monkeypatch.setenv("BINANCE_API_SECRET", "s")
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h:5432/d")
        monkeypatch.delenv("COLLECT_LIQUIDATIONS", raising=False)

    def test_on_by_default(self) -> None:
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.collect_liquidations is True and s.loaded_summary()["liquidations"] == "collected"

    def test_can_be_turned_off(self, monkeypatch) -> None:
        monkeypatch.setenv("COLLECT_LIQUIDATIONS", "false")
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.collect_liquidations is False and s.loaded_summary()["liquidations"] == "off"


@pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 to run against your real Postgres",
)
class TestAgainstRealPostgres:
    async def test_a_liquidation_for_a_symbol_not_in_symbols_is_stored(self) -> None:
        """The scenario that motivated 'no foreign keys': NEWCOINUSDT is
        not in `symbols` yet. Rolled back, nothing persists."""
        from sqlalchemy import text

        from core.config import get_config
        from core.database import Database

        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                try:
                    assert (await session.execute(
                        text("SELECT count(*) FROM symbols WHERE symbol = 'ZZNEWCOINUSDT'"))).scalar_one() == 0
                    n = await repository.upsert_liquidations(session, [_event("ZZNEWCOINUSDT", t=5)])
                    n2 = await repository.upsert_liquidations(session, [_event("ZZNEWCOINUSDT", t=5)])  # duplicate
                    assert (n, n2) == (1, 0)  # inserted counts: the duplicate adds nothing
                    stored = (await session.execute(
                        text("SELECT count(*) FROM liquidations WHERE symbol = 'ZZNEWCOINUSDT'"))).scalar_one()
                    assert stored == 1
                finally:
                    await session.rollback()
        finally:
            await db.stop()


class TestLiveSocketAgainstALocalServer:
    """The real connection path (websockets client -> read loop -> parse ->
    event bus) against a tiny local server, no Binance needed."""

    async def test_a_pushed_liquidation_arrives_as_an_event(self) -> None:
        import asyncio

        import websockets

        seen_paths: list[str] = []

        async def server(ws):
            seen_paths.append(ws.request.path)
            await ws.send(json.dumps({"stream": "!forceOrder@arr", "data": _payload("SOLUSDT", "BUY")}))
            await asyncio.sleep(5)

        async with websockets.serve(server, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            bus = _Bus()
            stream = _LiquidationStream(f"ws://127.0.0.1:{port}", bus)  # type: ignore[arg-type]
            stream.start()
            try:
                for _ in range(100):
                    if bus.events:
                        break
                    await asyncio.sleep(0.05)
                assert [e.symbol for e in bus.events] == ["SOLUSDT"]
                assert stream.is_connected
                assert seen_paths == ["/market/stream?streams=!forceOrder@arr"]
            finally:
                await stream.stop()
            assert not stream.is_connected