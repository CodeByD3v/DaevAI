"""Regression tests for explicit quality and idempotent 1m candle aggregation."""
from __future__ import annotations

from decimal import Decimal
from typing import cast

import pytest

from core.events import Event
from market.candles import CandleAggregator, _align_open_time
from market.events import CandleClosedEvent, CandleProvenance, CandleQuality


class Bus:
    def __init__(self) -> None:
        self.events: list[CandleClosedEvent] = []

    async def publish(self, event: Event) -> None:
        self.events.append(cast(CandleClosedEvent, event))


def candle(
    minute: int,
    *,
    symbol: str = "BTCUSDT",
    quality: CandleQuality = CandleQuality.COMPLETE,
    open_price: str | None = None,
    close_price: str | None = None,
    high: str | None = None,
    low: str | None = None,
    volume: str = "1",
    timestamp_ms: int | None = None,
    provenance: CandleProvenance = CandleProvenance.WEBSOCKET,
) -> CandleClosedEvent:
    opening = Decimal(open_price if open_price is not None else str(100 + minute))
    closing = Decimal(close_price if close_price is not None else str(101 + minute))
    return CandleClosedEvent(
        symbol=symbol,
        timeframe="1m",
        open_time_ms=minute * 60_000,
        open=opening,
        high=Decimal(high) if high is not None else max(opening, closing),
        low=Decimal(low) if low is not None else min(opening, closing),
        close=closing,
        volume=Decimal(volume),
        quote_volume=Decimal(volume) * 100,
        trade_count=1,
        taker_buy_volume=Decimal(volume) / 2,
        taker_buy_quote_volume=Decimal(volume) * 50,
        quality=quality,
        expected_count=1,
        received_count=1,
        provenance=provenance,
        timestamp_ms=timestamp_ms if timestamp_ms is not None else (minute + 1) * 60_000,
    )


class TestAlignment:
    def test_exact_and_mid_window(self) -> None:
        assert _align_open_time(5 * 60_000, 5) == 5 * 60_000
        assert _align_open_time(37 * 60_000, 5) == 35 * 60_000
        assert _align_open_time(642 * 60_000, 60) == 600 * 60_000


class TestCandleAggregator:
    @pytest.mark.asyncio
    async def test_clean_bar_aggregates_chronological_ohlcv_and_quality(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        for minute in range(5):
            await agg.on_candle_closed(candle(minute))

        (bar,) = bus.events
        assert (bar.open, bar.high, bar.low, bar.close) == (
            Decimal(100), Decimal(105), Decimal(100), Decimal(105),
        )
        assert bar.volume == Decimal(5)
        assert bar.trade_count == 5
        assert bar.quality is CandleQuality.COMPLETE
        assert bar.expected_count == bar.received_count == 5
        assert bar.provenance is CandleProvenance.AGGREGATED

    @pytest.mark.asyncio
    async def test_symbols_and_timeframes_are_tracked_independently(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("3m", 3), ("6m", 6)])
        for minute in range(6):
            await agg.on_candle_closed(candle(minute, symbol="BTCUSDT"))
            if minute < 3:
                await agg.on_candle_closed(candle(minute, symbol="ETHUSDT"))

        assert len([event for event in bus.events if event.symbol == "BTCUSDT" and event.timeframe == "3m"]) == 2
        assert len([event for event in bus.events if event.symbol == "BTCUSDT" and event.timeframe == "6m"]) == 1
        eth_bars = [event for event in bus.events if event.symbol == "ETHUSDT"]
        assert [(event.timeframe, event.quality) for event in eth_bars] == [("3m", CandleQuality.COMPLETE)]

    @pytest.mark.asyncio
    async def test_duplicate_minute_is_idempotent(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        await agg.on_candle_closed(candle(0))
        await agg.on_candle_closed(candle(0))
        for minute in range(1, 5):
            await agg.on_candle_closed(candle(minute))
        await agg.on_candle_closed(candle(2))

        assert len(bus.events) == 1
        assert bus.events[0].received_count == 5
        assert bus.events[0].volume == Decimal(5)

    @pytest.mark.asyncio
    async def test_concurrent_completion_and_late_duplicate_do_not_double_emit(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        for minute in range(4):
            await agg.on_candle_closed(candle(minute))

        import asyncio

        await asyncio.gather(agg.on_candle_closed(candle(4)), agg.on_candle_closed(candle(0)))
        assert len(bus.events) == 1
        assert bus.events[0].received_count == 5

    @pytest.mark.asyncio
    async def test_conflicting_duplicate_uses_deterministic_payload_tiebreak(self) -> None:
        async def aggregate(order: tuple[str, str]) -> CandleClosedEvent:
            bus = Bus()
            agg = CandleAggregator(bus, timeframes=[("5m", 5)])
            for high in order:
                await agg.on_candle_closed(candle(0, high=high, timestamp_ms=60_000))
            for minute in range(1, 5):
                await agg.on_candle_closed(candle(minute))
            return bus.events[0]

        forward = await aggregate(("108", "109"))
        reverse = await aggregate(("109", "108"))
        assert forward.high == reverse.high == Decimal(109)
        assert forward.volume == reverse.volume == Decimal(5)

    @pytest.mark.asyncio
    async def test_missing_minute_waits_for_late_grace_then_emits_incomplete(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=60_000)
        for minute in (0, 1, 2, 4):
            await agg.on_candle_closed(candle(minute))

        assert bus.events == []
        assert await agg.evict_stale(now_ms=359_999) == 0
        assert bus.events == []
        assert await agg.evict_stale(now_ms=360_000) == 1
        assert len(bus.events) == 1
        assert bus.events[0].quality is CandleQuality.INCOMPLETE
        assert bus.events[0].expected_count == 5
        assert bus.events[0].received_count == 4

    @pytest.mark.asyncio
    async def test_late_minute_completes_before_grace_expires(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=60_000)
        for minute in (0, 1, 2, 4):
            await agg.on_candle_closed(candle(minute))
        await agg.on_candle_closed(candle(3, timestamp_ms=310_000))

        assert len(bus.events) == 1
        assert bus.events[0].quality is CandleQuality.COMPLETE
        assert bus.events[0].volume == Decimal(5)

    @pytest.mark.asyncio
    async def test_out_of_order_arrival_still_uses_timestamp_order_for_ohlc(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        for minute in (4, 0, 3, 2, 1):
            await agg.on_candle_closed(candle(minute))

        (bar,) = bus.events
        assert bar.open == Decimal(100)
        assert bar.close == Decimal(105)

    @pytest.mark.asyncio
    async def test_late_constituent_after_emission_cannot_emit_a_duplicate(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        for minute in range(5):
            await agg.on_candle_closed(candle(minute))
        await agg.on_candle_closed(candle(2, timestamp_ms=999_000))
        assert len(bus.events) == 1

    @pytest.mark.asyncio
    async def test_invalid_minute_boundary_is_ignored(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        invalid = candle(0).model_copy(update={"open_time_ms": 1_000})
        await agg.on_candle_closed(invalid)
        assert agg.forming_bar_count == 0
        assert bus.events == []

    @pytest.mark.asyncio
    async def test_unknown_constituent_never_promotes_a_bar_to_complete(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=60_000)
        for minute in range(5):
            quality = CandleQuality.UNKNOWN if minute == 2 else CandleQuality.COMPLETE
            await agg.on_candle_closed(candle(minute, quality=quality))
        assert bus.events == []
        await agg.evict_stale(now_ms=360_000)
        assert bus.events[0].quality is CandleQuality.UNKNOWN

    @pytest.mark.asyncio
    async def test_seed_restores_complete_bars_without_republishing_source_minutes(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        for minute in range(5):
            assert agg.seed(candle(minute))
        assert await agg.flush_recovered(10 * 60_000, symbol="BTCUSDT") == 1
        assert len(bus.events) == 1
        assert bus.events[0].quality is CandleQuality.COMPLETE
        assert bus.events[0].recovered is True

    @pytest.mark.asyncio
    async def test_non_1m_events_are_ignored(self) -> None:
        bus = Bus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])
        await agg.on_candle_closed(candle(0).model_copy(update={"timeframe": "5m"}))
        assert agg.forming_bar_count == 0
        assert bus.events == []
