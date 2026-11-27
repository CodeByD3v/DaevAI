"""Stream-gap log and liquidation received-vs-stored counters.

Binance never replays liquidations, so every period the stream is down is
unknown data. The stream records each disconnect as a StreamGapEvent
(written to ``stream_gaps`` by StorageService), and StorageService counts
liquidations received / stored / dropped / duplicate so the numbers always
add up."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

import storage.models  # noqa: F401  (registers tables on Base.metadata)
from core.events import EventBus
from market.events import LiquidationEvent, MarkPriceUpdateEvent, StreamGapEvent
from market.websocket import _LiquidationStream, _MarkPriceStream, _StreamGapTracker
from storage import persistence_service as ps
from storage import repository
from storage.models import CandleRecord, StreamGapRecord

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "f4a1c9d2e730_candle_quality_and_stream_recovery.py"
)


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event) -> None:
        self.events.append(event)


class _FakeDb:
    @asynccontextmanager
    async def session(self):
        yield AsyncMock()


def _liq(t: int = 1, symbol: str = "BTCUSDT", side: str = "SELL") -> LiquidationEvent:
    return LiquidationEvent(
        timestamp_ms=t, symbol=symbol, side=side, order_type="LIMIT", time_in_force="IOC",
        quantity=Decimal(1), price=Decimal(2), avg_price=Decimal(2), status="FILLED",
        last_filled_qty=Decimal(1), filled_qty=Decimal(1), trade_time_ms=t,
    )


def _gap(started: int = 1_000, ended: int = 11_000, reason: str = "x") -> StreamGapEvent:
    return StreamGapEvent(
        timestamp_ms=ended, stream="liquidations", started_ms=started, ended_ms=ended, reason=reason,
    )


class TestGapTracking:
    async def test_no_gap_is_published_on_the_first_connect(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        await stream._close_gap()
        assert bus.events == []

    async def test_a_disconnect_then_reconnect_publishes_one_gap(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        stream._open_gap("no close frame received or sent")
        await asyncio.sleep(0.01)
        await stream._close_gap()
        (gap,) = bus.events
        assert isinstance(gap, StreamGapEvent)
        assert gap.stream == "liquidations"
        assert gap.reason == "no close frame received or sent"
        assert gap.ended_ms is not None
        assert 0 < gap.ended_ms - gap.started_ms < 5_000
        assert gap.timestamp_ms == gap.ended_ms
        assert stream.gaps_recorded == 1
        await stream._close_gap()  # already closed: nothing more
        assert len(bus.events) == 1

    @pytest.mark.asyncio
    async def test_market_stream_gaps_keep_connection_duration_and_recovery_state(self) -> None:
        bus = _Bus()
        tracker = _StreamGapTracker(bus, "group-7", ("aggTrade", "kline_1m"))
        tracker.open("socket reset")
        await asyncio.sleep(0.001)
        await tracker.close()

        trade, kline = bus.events
        assert trade.stream == "aggTrade" and not trade.recoverable
        assert trade.recovery_status == "NOT_RECOVERABLE"
        assert kline.stream == "kline_1m" and kline.recoverable
        assert kline.recovery_status == "UNRESOLVED"
        assert trade.connection_id == kline.connection_id == "group-7"
        assert trade.ended_ms >= trade.started_ms

    @pytest.mark.asyncio
    async def test_mark_price_gap_is_not_recoverable(self) -> None:
        bus = _Bus()
        tracker = _StreamGapTracker(bus, "mark-price-array", ("mark_price",))
        tracker.open("connection lost")
        await tracker.close()
        (gap,) = bus.events
        assert gap.connection_id == "mark-price-array"
        assert gap.stream == "mark_price" and not gap.recoverable
        assert gap.recovery_status == "NOT_RECOVERABLE"

    async def test_repeated_failed_reconnects_extend_one_gap(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        stream._open_gap("first failure")
        first_start = stream._gap_started_ms
        await asyncio.sleep(0.01)
        stream._open_gap("second failure")  # still the same outage
        await stream._close_gap()
        (gap,) = bus.events
        assert gap.started_ms == first_start and gap.reason == "first failure"

    async def test_a_long_reason_is_truncated(self) -> None:
        bus = _Bus()
        stream = _LiquidationStream("wss://t", bus)  # type: ignore[arg-type]
        stream._open_gap("e" * 1000)
        await stream._close_gap()
        assert len(bus.events[0].reason) == 200

    async def test_a_failing_publish_never_breaks_the_stream(self) -> None:
        class _BadBus:
            async def publish(self, event) -> None:
                raise RuntimeError("bus down")

        stream = _LiquidationStream("wss://t", _BadBus())  # type: ignore[arg-type]
        stream._open_gap("x")
        await stream._close_gap()  # must not raise
        assert stream._gap_started_ms is None


class TestAgainstALocalServer:
    async def test_a_server_side_close_is_recorded_as_a_gap(self) -> None:
        """First connection is closed normally by the server (no exception
        on our side); the second stays open. One gap must be published."""
        import websockets

        connections = 0

        async def server(ws):
            nonlocal connections
            connections += 1
            if connections == 1:
                return  # handler returns -> the server closes the socket cleanly
            await asyncio.sleep(5)

        async with websockets.serve(server, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            bus = _Bus()
            stream = _LiquidationStream(f"ws://127.0.0.1:{port}", bus)  # type: ignore[arg-type]
            stream.start()
            try:
                for _ in range(200):
                    if bus.events:
                        break
                    await asyncio.sleep(0.05)
            finally:
                await stream.stop()
            gaps = [e for e in bus.events if isinstance(e, StreamGapEvent)]
            assert len(gaps) == 1
            assert gaps[0].reason == "closed by server"
            assert connections >= 2

    async def test_a_refused_connection_is_recorded_once_it_recovers(self) -> None:
        """Nothing listens at first (connection refused, retried with
        backoff); when a server appears the whole outage is ONE gap."""
        import socket

        import websockets

        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        bus = _Bus()
        stream = _LiquidationStream(f"ws://127.0.0.1:{port}", bus)  # type: ignore[arg-type]
        stream.start()
        try:
            # Wait for the first refusal to be noticed. Windows takes about
            # 2 s to refuse a localhost connection, Linux is instant, so
            # poll instead of sleeping a fixed time.
            for _ in range(300):
                if stream._gap_started_ms is not None:
                    break
                await asyncio.sleep(0.05)
            assert stream._gap_started_ms is not None and bus.events == []

            async def server(ws):
                await asyncio.sleep(5)

            async with websockets.serve(server, "127.0.0.1", port):
                for _ in range(300):
                    if bus.events:
                        break
                    await asyncio.sleep(0.05)
        finally:
            await stream.stop()
        assert len(bus.events) == 1 and isinstance(bus.events[0], StreamGapEvent)


async def test_mark_stream_recovers_after_keepalive_close_and_repeated_connect_failures(monkeypatch) -> None:
    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    bus = _Bus()
    stream = _MarkPriceStream("ws://example.test", bus)
    first_mark, disconnect, retrying, allow_retry = (asyncio.Event() for _ in range(4))
    reconnected, allow_mark, recovered_mark = (asyncio.Event() for _ in range(3))
    attempts = 0
    backoff_attempts: list[int] = []

    def backoff(attempt: int) -> float:
        backoff_attempts.append(attempt)
        return 0

    class Socket:
        def __init__(self, first: bool) -> None:
            self.first = first

        async def __aiter__(self):
            if not self.first:
                reconnected.set()
                await allow_mark.wait()
            yield json.dumps({"data": [{"s": "BTCUSDT", "p": "100", "E": int(time.time() * 1000)}]})
            if self.first:
                first_mark.set()
                await disconnect.wait()
                raise ConnectionClosedError(None, Close(1011, "keepalive ping timeout"))
            recovered_mark.set()
            await asyncio.Future()

    @asynccontextmanager
    async def connect(url, **kwargs):
        nonlocal attempts
        attempts += 1
        assert "!markPrice@arr" in url and kwargs["ping_timeout"] > 0
        if attempts in (2, 3):
            raise ConnectionRefusedError("test outage")
        if attempts == 4:
            retrying.set()
            await allow_retry.wait()
        yield Socket(first=attempts == 1)

    monkeypatch.setattr("market.websocket.websockets.connect", connect)
    monkeypatch.setattr("market.websocket._backoff_delay", backoff)
    stream.start()
    try:
        await asyncio.wait_for(first_mark.wait(), 2)
        assert stream.health().healthy
        disconnect.set()
        await asyncio.wait_for(retrying.wait(), 2)
        assert not stream.health().healthy and not stream.is_connected
        assert backoff_attempts == [0, 1, 2]
        assert not any(isinstance(e, StreamGapEvent) for e in bus.events)
        allow_retry.set()
        await asyncio.wait_for(reconnected.wait(), 2)
        assert stream.is_connected and not stream.health().healthy
        gaps = [e for e in bus.events if isinstance(e, StreamGapEvent)]
        assert len(gaps) == 1
        gap = gaps[0]
        assert gap.stream == "mark_price" and gap.connection_id == "mark-price-array"
        assert "keepalive ping timeout" in gap.reason
        assert gap.ended_ms >= gap.started_ms
        assert not gap.recoverable and gap.recovery_status == "NOT_RECOVERABLE"
        allow_mark.set()
        await asyncio.wait_for(recovered_mark.wait(), 2)
        assert stream.health().healthy
        assert sum(isinstance(e, MarkPriceUpdateEvent) for e in bus.events) == 2
    finally:
        await stream.stop()


class TestStoragePersistsGaps:
    async def test_gaps_are_buffered_and_flushed_to_stream_gaps(self, monkeypatch) -> None:
        written: list = []

        async def fake(session, batch):
            written.extend(batch)
            return len(batch)

        monkeypatch.setattr(repository, "upsert_stream_gaps", fake)
        svc = ps.StorageService(EventBus(), _FakeDb())  # type: ignore[arg-type]
        await svc._on_stream_gap(_gap())
        await svc.flush()
        assert [g.started_ms for g in written] == [1_000]
        assert svc._last_flush_counts == {"stream_gaps": 1}

    async def test_the_service_subscribes_to_gap_events(self) -> None:
        bus = EventBus()
        svc = ps.StorageService(bus, _FakeDb())  # type: ignore[arg-type]
        await svc.start()
        try:
            await bus.publish(_gap())
            assert len(svc._stream_gaps) == 1
        finally:
            await svc.stop()


class TestLiquidationCounters:
    def _svc(self, monkeypatch, *, inserted=None, fail=False) -> ps.StorageService:
        async def fake(session, batch):
            if fail:
                raise RuntimeError("boom")
            return len(batch) if inserted is None else inserted

        monkeypatch.setattr(repository, "upsert_liquidations", fake)
        return ps.StorageService(EventBus(), _FakeDb())  # type: ignore[arg-type]

    async def test_everything_stored(self, monkeypatch) -> None:
        svc = self._svc(monkeypatch)
        for t in (1, 2, 3):
            await svc._on_liquidation(_liq(t))
        assert svc.liquidation_stats()["waiting"] == 3
        await svc.flush()
        assert svc.liquidation_stats() == {
            "received": 3, "stored": 3, "dropped": 0, "waiting": 0, "duplicates": 0,
        }

    async def test_duplicates_are_the_difference_between_received_and_inserted(self, monkeypatch) -> None:
        svc = self._svc(monkeypatch, inserted=2)  # the database says 2 of 3 were new
        for t in (1, 1, 2):
            await svc._on_liquidation(_liq(t))
        await svc.flush()
        stats = svc.liquidation_stats()
        assert stats["received"] == 3 and stats["stored"] == 2 and stats["duplicates"] == 1

    async def test_a_failed_write_counts_as_dropped_not_duplicate(self, monkeypatch) -> None:
        svc = self._svc(monkeypatch, fail=True)
        for t in (1, 2):
            await svc._on_liquidation(_liq(t))
        await svc.flush()
        assert svc.liquidation_stats() == {
            "received": 2, "stored": 0, "dropped": 2, "waiting": 0, "duplicates": 0,
        }

    async def test_the_four_numbers_always_add_up(self, monkeypatch) -> None:
        svc = self._svc(monkeypatch, inserted=1)
        for t in range(5):
            await svc._on_liquidation(_liq(t))
        await svc.flush()
        for t in range(5, 8):
            await svc._on_liquidation(_liq(t))  # still buffered
        s = svc.liquidation_stats()
        assert s["received"] == s["stored"] + s["dropped"] + s["waiting"] + s["duplicates"]

    async def test_stats_are_logged_and_warn_when_rows_were_dropped(self, monkeypatch) -> None:
        calls: list[tuple[str, dict]] = []

        class _Log:
            def info(self, event, **kw):
                calls.append(("info", kw))

            def warning(self, event, **kw):
                calls.append(("warning", kw))

            def exception(self, *a, **k):
                pass

            def debug(self, *a, **k):
                pass

        monkeypatch.setattr(ps, "log", _Log())
        svc = self._svc(monkeypatch)
        await svc._on_liquidation(_liq())
        await svc.flush()
        await svc._log_liquidation_stats()
        assert calls[-1][0] == "info" and calls[-1][1]["received"] == 1

        bad = self._svc(monkeypatch, fail=True)
        await bad._on_liquidation(_liq())
        await bad.flush()
        await bad._log_liquidation_stats()
        assert calls[-1][0] == "warning" and calls[-1][1]["dropped"] == 1


class TestSchema:
    def test_migration_matches_the_orm(self) -> None:
        sql = _MIGRATION.read_text()
        for name in ("connection_id", "recoverable", "recovery_status"):
            assert re.search(rf"\b{name}\b", sql), name
        pk = [c.name for c in StreamGapRecord.__table__.primary_key]
        assert pk == ["stream", "connection_id", "started_ms"]
        assert "PRIMARY KEY (stream, connection_id, started_ms)" in sql
        assert "ADD COLUMN IF NOT EXISTS recovery_status" in sql
        assert "ADD COLUMN IF NOT EXISTS quality" in sql
        candle_metadata = {"quality", "expected_count", "received_count", "provenance", "recovered"}
        assert candle_metadata.issubset(CandleRecord.__table__.columns.keys())
        for name in candle_metadata:
            assert name in sql

    def test_no_foreign_key(self) -> None:
        assert not StreamGapRecord.__table__.foreign_keys
        assert "REFERENCES" not in _MIGRATION.read_text().upper()

    def test_revision_chain(self) -> None:
        sql = _MIGRATION.read_text()
        assert 'revision: str = "f4a1c9d2e730"' in sql
        assert '"d8b3f6a1c492"' in sql


@pytest.mark.skipif(
    os.environ.get("DAEVAI_RUN_DB_TESTS") != "1",
    reason="opt-in: set DAEVAI_RUN_DB_TESTS=1 to run against your real Postgres",
)
class TestAgainstRealPostgres:
    async def test_inserted_counts_and_idempotency(self) -> None:
        from sqlalchemy import text

        from core.config import get_config
        from core.database import Database

        db = Database(get_config().resolved_database_url)
        await db.start()
        try:
            async with db.session() as session:
                try:
                    pending = StreamGapEvent(
                        timestamp_ms=9, stream="zz_test", started_ms=1, ended_ms=10_001, reason="t",
                        connection_id="runtime-1", recoverable=True, recovery_status="PENDING",
                    )
                    unresolved = pending.model_copy(update={
                        "timestamp_ms": 11, "ended_ms": 11_001, "recovery_status": "UNRESOLVED",
                    })
                    recovered = unresolved.model_copy(update={
                        "timestamp_ms": 12, "ended_ms": 12_001, "recovery_status": "RECOVERED",
                    })
                    first = await repository.upsert_stream_gaps(session, [pending])
                    again = await repository.upsert_stream_gaps(session, [pending])
                    advanced = await repository.upsert_stream_gaps(session, [unresolved])
                    finished = await repository.upsert_stream_gaps(session, [recovered])
                    stale = await repository.upsert_stream_gaps(session, [unresolved])
                    liq = await repository.upsert_liquidations(session, [_liq(7, "ZZCOUNTUSDT")])
                    liq_again = await repository.upsert_liquidations(session, [_liq(7, "ZZCOUNTUSDT")])
                    assert (first, again, advanced, finished, stale, liq, liq_again) == (1, 0, 1, 1, 0, 1, 0)
                    row = (await session.execute(text(
                        "SELECT count(*), min(recovery_status), max(ended_ms) "
                        "FROM stream_gaps WHERE stream='zz_test'"
                    ))).one()
                    assert row == (1, "RECOVERED", 12_001)
                finally:
                    await session.rollback()
        finally:
            await db.stop()
