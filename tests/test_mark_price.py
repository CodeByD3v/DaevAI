"""Tests for Mark Price support (Phase 2 addendum, docs/DESIGN.md §9).

Covers every layer the new series touches:
  * REST path: MarketService._poll_premium_index publishes BOTH a
    FundingRateEvent and a MarkPriceUpdateEvent from the one response
    (regression for the original bug where markPrice/indexPrice were
    fetched and silently discarded).
  * WebSocket path: _MarkPriceStream parses the all-symbols array
    envelope, tolerates bad entries, and WebSocketManager starts it
    independently of per-symbol subscriptions.
  * Storage path: StorageService buffers/flushes mark prices; repository
    statements and reads; backfill row parsing.

What is NOT proven here (no Binance access from the test environment):
the real ``!markPrice@arr`` route/path and payload field names. See
market/websocket.py's _MarkPriceStream docstring.
"""

from __future__ import annotations

import json
import sys
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.config import Settings
from core.database import Base
from core.events import EventBus
from market.events import FundingRateEvent, MarkPriceKlineEvent, MarkPriceUpdateEvent
from market.market_service import MarketService
from market.websocket import WebSocketManager, _MarkPriceStream
from storage import persistence_service as ps
from storage import repository
from storage.models import MarkPriceKlineRecord, MarkPriceRecord
from tools.backfill_history import _parse_mark_price_klines


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)


# ── REST path ────────────────────────────────────────────────────────────────


@pytest.fixture()
def service(monkeypatch: pytest.MonkeyPatch) -> tuple[MarketService, _Bus]:
    monkeypatch.setenv("BINANCE_API_KEY", "test")
    monkeypatch.setenv("BINANCE_API_SECRET", "test")
    monkeypatch.setenv("POSTGRES_USER", "test")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")
    config = Settings(_env_file=None)  # type: ignore[call-arg]
    svc = MarketService(EventBus(), config)
    bus = _Bus()
    svc._event_bus = bus  # type: ignore[assignment]
    return svc, bus


def _premium_record(symbol: str = "BTCUSDT", **overrides) -> dict:
    rec = {
        "symbol": symbol,
        "markPrice": "68540.20",
        "indexPrice": "68535.10",
        "estimatedSettlePrice": "68538.00",
        "lastFundingRate": "0.00010000",
        "nextFundingTime": 1721030400000,
        "time": 1721012345000,
    }
    rec.update(overrides)
    return rec


class TestPollPremiumIndex:
    async def test_publishes_funding_and_mark_price_from_one_call(self, service) -> None:
        svc, bus = service
        calls = []

        async def fake_get(path, params=None, weight=1):
            calls.append(path)
            return [_premium_record("BTCUSDT"), _premium_record("ETHUSDT", markPrice="3500.5")]

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()

        assert len(calls) == 1  # one REST call, not two
        funding = [e for e in bus.events if isinstance(e, FundingRateEvent)]
        marks = [e for e in bus.events if isinstance(e, MarkPriceUpdateEvent)]
        assert len(funding) == 2
        assert len(marks) == 2
        btc = next(m for m in marks if m.symbol == "BTCUSDT")
        assert btc.mark_price == Decimal("68540.20")
        assert btc.index_price == Decimal("68535.10")
        assert btc.estimated_settle_price == Decimal("68538.00")

    async def test_funding_key_is_the_period_not_the_poll_time(self, service) -> None:
        """Regression: premiumIndex's "time" changes every poll. Keying
        funding_rates on it wrote one row per symbol per poll."""
        svc, bus = service
        polls = iter([
            [_premium_record(time=1721012345000)],
            [_premium_record(time=1721012405000)],  # 60s later, same funding period
        ])

        async def fake_get(path, params=None, weight=1):
            return next(polls)

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()
        await svc._poll_premium_index()

        funding = [e for e in bus.events if isinstance(e, FundingRateEvent)]
        assert len(funding) == 2
        assert funding[0].funding_time_ms == funding[1].funding_time_ms == 1721030400000
        assert funding[0].next_funding_time_ms == 1721030400000

    async def test_funding_period_advances_when_the_period_rolls_over(self, service) -> None:
        svc, bus = service
        polls = iter([
            [_premium_record(nextFundingTime=1721030400000)],
            [_premium_record(nextFundingTime=1721059200000)],  # next 8h period
        ])

        async def fake_get(path, params=None, weight=1):
            return next(polls)

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()
        await svc._poll_premium_index()

        funding = [e for e in bus.events if isinstance(e, FundingRateEvent)]
        assert funding[0].funding_time_ms != funding[1].funding_time_ms

    async def test_falls_back_to_time_only_if_next_funding_time_missing(self, service) -> None:
        svc, bus = service
        rec = _premium_record()
        del rec["nextFundingTime"]

        async def fake_get(path, params=None, weight=1):
            return [rec]

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()

        funding = [e for e in bus.events if isinstance(e, FundingRateEvent)]
        assert funding[0].funding_time_ms == 1721012345000

    async def test_bad_mark_price_does_not_block_funding_rate(self, service) -> None:
        svc, bus = service

        async def fake_get(path, params=None, weight=1):
            return [_premium_record("BTCUSDT", markPrice="not-a-number")]

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()

        assert len([e for e in bus.events if isinstance(e, FundingRateEvent)]) == 1
        assert [e for e in bus.events if isinstance(e, MarkPriceUpdateEvent)] == []

    async def test_non_list_response_publishes_nothing(self, service) -> None:
        svc, bus = service

        async def fake_get(path, params=None, weight=1):
            return {"code": -1121, "msg": "Invalid symbol."}

        svc._rest_client.get = fake_get  # type: ignore[method-assign]
        await svc._poll_premium_index()
        assert bus.events == []

    async def test_scheduler_job_registered_under_new_name(self, service) -> None:
        svc, _ = service
        # start() needs network; check the factory the job would use exists
        assert callable(svc._poll_premium_index)
        assert not hasattr(svc, "_poll_funding_rates")


# ── WebSocket path ───────────────────────────────────────────────────────────


def _arr_envelope(entries: list) -> str:
    return json.dumps({"stream": "!markPrice@arr", "data": entries})


def _arr_entry(symbol: str = "BTCUSDT", **overrides) -> dict:
    e = {"e": "markPriceUpdate", "E": 1721012345000, "s": symbol, "p": "68540.20",
         "P": "68538.00", "i": "68535.10", "r": "0.0001", "T": 1721030400000}
    e.update(overrides)
    return e


class TestMarkPriceStreamParsing:
    @pytest.fixture(autouse=True)
    def fixed_clock(self, monkeypatch):
        monkeypatch.setattr("market.websocket.time.time", lambda: 1721012345.0)

    async def test_array_payload_publishes_one_event_per_symbol(self) -> None:
        bus = _Bus()
        stream = _MarkPriceStream("wss://test", bus)  # type: ignore[arg-type]
        await stream._handle_message(_arr_envelope([_arr_entry("BTCUSDT"), _arr_entry("ETHUSDT", p="3500.5")]))

        assert [e.symbol for e in bus.events] == ["BTCUSDT", "ETHUSDT"]
        assert bus.events[1].mark_price == Decimal("3500.5")
        assert bus.events[0].index_price == Decimal("68535.10")
        assert bus.events[0].timestamp_ms == 1721012345000

    async def test_malformed_entry_skipped_others_survive(self) -> None:
        bus = _Bus()
        stream = _MarkPriceStream("wss://test", bus)  # type: ignore[arg-type]
        await stream._handle_message(
            _arr_envelope([{"s": "BADUSDT"}, _arr_entry("BTCUSDT"), _arr_entry("XUSDT", p="oops")])
        )
        assert [e.symbol for e in bus.events] == ["BTCUSDT"]

    async def test_non_array_data_is_ignored(self) -> None:
        bus = _Bus()
        stream = _MarkPriceStream("wss://test", bus)  # type: ignore[arg-type]
        await stream._handle_message(json.dumps({"stream": "x", "data": {"s": "BTCUSDT"}}))
        await stream._handle_message(json.dumps({"result": None, "id": 1}))
        assert bus.events == []

    async def test_bytes_message_supported(self) -> None:
        bus = _Bus()
        stream = _MarkPriceStream("wss://test", bus)  # type: ignore[arg-type]
        await stream._handle_message(_arr_envelope([_arr_entry()]).encode())
        assert len(bus.events) == 1

    def test_url_is_single_fixed_stream(self) -> None:
        stream = _MarkPriceStream("wss://base", _Bus())  # type: ignore[arg-type]
        assert stream._build_url() == "wss://base/market/stream?streams=!markPrice@arr"


class TestMarkPriceStreamHealth:
    def test_unhealthy_when_not_connected(self) -> None:
        stream = _MarkPriceStream("wss://test", _Bus())  # type: ignore[arg-type]
        h = stream.health()
        assert h.healthy is False and h.name == "mark_price_stream"

    def test_healthy_when_connected_and_recent(self) -> None:
        import time

        stream = _MarkPriceStream("wss://test", _Bus())  # type: ignore[arg-type]
        stream._connected = True
        stream._connected_at = time.monotonic()
        stream._last_message_ts = time.monotonic()
        stream._last_valid_mark_ts = time.monotonic()
        assert stream.health().healthy is True

    def test_unhealthy_when_connected_but_stale(self) -> None:
        import time

        stream = _MarkPriceStream("wss://test", _Bus())  # type: ignore[arg-type]
        stream._connected = True
        stream._connected_at = time.monotonic() - 1000
        stream._last_message_ts = time.monotonic() - 1000
        h = stream.health()
        assert h.healthy is False and "stale" in h.detail


class TestManagerOwnsMarkPriceStream:
    async def test_starts_even_with_no_symbol_subscriptions(self, monkeypatch) -> None:
        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        started = []
        monkeypatch.setattr(_MarkPriceStream, "start", lambda self: started.append(True))
        await mgr.start()  # no subscribe() -> hits the "no streams" early return
        assert started == [True]

    async def test_stop_stops_mark_price_stream(self, monkeypatch) -> None:
        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        stop = AsyncMock()
        monkeypatch.setattr(_MarkPriceStream, "stop", stop)
        await mgr.stop()
        stop.assert_awaited_once()

    async def test_does_not_touch_per_symbol_groups(self) -> None:
        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        assert mgr._groups == [] and mgr._pending_streams == set()
        assert mgr.mark_price_stream_health().healthy is False  # not connected yet
        detail = await mgr.connection_details()
        assert detail["total_groups"] == 0  # unchanged semantics


# ── Storage path ─────────────────────────────────────────────────────────────


def _mark_event(**overrides) -> MarkPriceUpdateEvent:
    d = {"symbol": "BTCUSDT", "mark_price": Decimal(100), "index_price": Decimal(99),
         "estimated_settle_price": Decimal(100), "timestamp_ms": 1000}
    d.update(overrides)
    return MarkPriceUpdateEvent(**d)  # type: ignore[arg-type]


class _FakeDb:
    @asynccontextmanager
    async def session(self):
        yield object()


@pytest.fixture()
def storage(monkeypatch):
    for name in ("upsert_candles", "upsert_trades", "upsert_funding_rates",
                 "upsert_open_interest", "upsert_mark_prices"):
        monkeypatch.setattr(ps.repository, name, AsyncMock(return_value=0))
    return ps.StorageService(EventBus(), _FakeDb(), max_buffer_size=3)  # type: ignore[arg-type]


class TestStorageServiceMarkPrices:
    async def test_buffers_and_flushes(self, storage) -> None:
        await storage._on_mark_price_update(_mark_event())
        await storage._on_mark_price_update(_mark_event(timestamp_ms=2000))
        await storage.flush()
        ps.repository.upsert_mark_prices.assert_awaited_once()  # type: ignore[attr-defined]
        assert len(ps.repository.upsert_mark_prices.call_args.args[1]) == 2  # type: ignore[attr-defined]
        assert storage._mark_prices == []

    async def test_mark_prices_alone_trigger_a_flush(self, storage) -> None:
        # regression guard: the "nothing to flush" short-circuit must
        # include mark_prices, or a mark-price-only buffer never persists
        await storage._on_mark_price_update(_mark_event())
        await storage.flush()
        ps.repository.upsert_mark_prices.assert_awaited_once()  # type: ignore[attr-defined]

    async def test_threshold_flush(self, storage) -> None:
        for i in range(3):
            await storage._on_mark_price_update(_mark_event(timestamp_ms=i))
        assert storage._mark_prices == []

    async def test_subscribes_to_event_on_start(self, storage) -> None:
        await storage.start()
        try:
            assert MarkPriceUpdateEvent in storage._event_bus._subscribers
        finally:
            await storage.stop()


@pytest.fixture()
async def sqlite_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


class TestRepository:
    async def test_tables_exist(self, sqlite_session) -> None:
        for model in (MarkPriceRecord, MarkPriceKlineRecord):
            assert (await sqlite_session.execute(model.__table__.select())).all() == []

    async def test_get_mark_prices_ordered_and_bounded(self, sqlite_session) -> None:
        sqlite_session.add_all([
            MarkPriceRecord(symbol="BTCUSDT", timestamp_ms=t, mark_price=Decimal(t),
                            index_price=Decimal(1), estimated_settle_price=Decimal(1))
            for t in (3000, 1000, 2000, 9000)
        ] + [MarkPriceRecord(symbol="ETHUSDT", timestamp_ms=1500, mark_price=Decimal(1),
                             index_price=Decimal(1), estimated_settle_price=Decimal(1))])
        await sqlite_session.commit()
        rows = await repository.get_mark_prices(sqlite_session, symbol="BTCUSDT", start_ms=0, end_ms=5000)
        assert [r.timestamp_ms for r in rows] == [1000, 2000, 3000]

    async def test_latest_kline_time(self, sqlite_session) -> None:
        assert await repository.get_latest_mark_price_kline_time(
            sqlite_session, symbol="BTCUSDT", timeframe="1h") is None
        sqlite_session.add_all([
            MarkPriceKlineRecord(symbol="BTCUSDT", timeframe="1h", open_time_ms=t,
                                 open=Decimal(1), high=Decimal(1), low=Decimal(1), close=Decimal(1))
            for t in (1000, 5000, 3000)
        ])
        await sqlite_session.commit()
        assert await repository.get_latest_mark_price_kline_time(
            sqlite_session, symbol="BTCUSDT", timeframe="1h") == 5000

    async def test_empty_upserts_short_circuit(self) -> None:
        assert await repository.upsert_mark_prices(None, []) == 0  # type: ignore[arg-type]
        assert await repository.upsert_mark_price_klines(None, []) == 0  # type: ignore[arg-type]

    def test_conflict_targets_compile(self) -> None:
        stmt = pg_insert(MarkPriceRecord).values(
            [{"symbol": "X", "timestamp_ms": 1, "mark_price": Decimal(1),
              "index_price": Decimal(1), "estimated_settle_price": Decimal(1)}]
        ).on_conflict_do_nothing(index_elements=["symbol", "timestamp_ms"])
        sql = str(stmt.compile(dialect=postgresql.dialect()))
        assert "mark_prices" in sql and "ON CONFLICT" in sql


# ── Backfill parsing ─────────────────────────────────────────────────────────


class TestParseMarkPriceKlines:
    def _row(self, t=1000):
        return [t, "100.0", "110.0", "90.0", "105.0", "0", t + 999, "0", 0, "0", "0", "0"]

    def test_parses_valid_row(self) -> None:
        (e,) = _parse_mark_price_klines("BTCUSDT", "1h", [self._row()])
        assert isinstance(e, MarkPriceKlineEvent)
        assert (e.open, e.high, e.low, e.close) == (
            Decimal("100.0"), Decimal("110.0"), Decimal("90.0"), Decimal("105.0"))
        assert e.open_time_ms == 1000 and e.timeframe == "1h"

    def test_skips_malformed_rows(self) -> None:
        events = _parse_mark_price_klines("BTCUSDT", "1h", [["bad"], self._row(2000)])
        assert [e.open_time_ms for e in events] == [2000]

    def test_empty(self) -> None:
        assert _parse_mark_price_klines("BTCUSDT", "1h", []) == []


# ── Watchdog: stale Mark Price stream must be remediated, not just reported ──


class TestMarkPriceStreamWatchdog:
    @staticmethod
    def _make_stale(mgr: WebSocketManager) -> None:
        import time

        s = mgr._mark_price_stream
        s._connected = True
        s._connected_at = time.monotonic() - 1000
        s._last_message_ts = time.monotonic() - 1000

    async def test_stale_stream_is_force_reconnected(self, monkeypatch) -> None:
        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        mgr._running = True
        self._make_stale(mgr)
        fr = AsyncMock()
        monkeypatch.setattr(_MarkPriceStream, "force_reconnect", fr)

        assert await mgr.reconnect_stale_groups() == 1
        fr.assert_awaited_once()

    async def test_healthy_stream_left_alone(self, monkeypatch) -> None:
        import time

        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        mgr._running = True
        s = mgr._mark_price_stream
        s._connected = True
        s._connected_at = time.monotonic()
        s._last_message_ts = time.monotonic()
        fr = AsyncMock()
        monkeypatch.setattr(_MarkPriceStream, "force_reconnect", fr)

        assert await mgr.reconnect_stale_groups() == 0
        fr.assert_not_awaited()

    async def test_not_touched_when_manager_stopped(self, monkeypatch) -> None:
        mgr = WebSocketManager(event_bus=_Bus(), testnet=True)  # type: ignore[arg-type]
        mgr._running = False
        self._make_stale(mgr)
        fr = AsyncMock()
        monkeypatch.setattr(_MarkPriceStream, "force_reconnect", fr)

        assert await mgr.reconnect_stale_groups() == 0
        fr.assert_not_awaited()

    async def test_force_reconnect_is_stop_then_start(self, monkeypatch) -> None:
        order: list[str] = []
        stream = _MarkPriceStream("wss://test", _Bus())  # type: ignore[arg-type]

        async def fake_stop(self) -> None:
            order.append("stop")

        monkeypatch.setattr(_MarkPriceStream, "stop", fake_stop)
        monkeypatch.setattr(_MarkPriceStream, "start", lambda self: order.append("start"))
        await stream.force_reconnect()
        assert order == ["stop", "start"]
