"""Tests for market/candles.py — multi-timeframe OHLCV aggregation."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from market.candles import CandleAggregator, _FormingBar, _align_open_time
from market.events import CandleClosedEvent


# ── Helpers ──────────────────────────────────────────────────────────────────

class TestTimeDrivenClosing:
    """Regression coverage for the actual bug: a bar previously required
    EXACTLY expected_count constituent 1m candles to ever close. A
    single missed candle (e.g. from a WebSocket reconnect -- which is
    routine over any 24h period) meant the bar sat forming forever and
    was eventually discarded WHOLE by evict_stale(), silently losing an
    entire higher-timeframe candle over one missed minute.

    The fix: a bar also closes as soon as a NEWER candle arrives for a
    later bucket -- with whatever partial data it accumulated -- rather
    than only ever closing on an exact count match."""

    @pytest.mark.asyncio
    async def test_missed_candle_still_emits_a_partial_bar(self) -> None:
        """The core scenario: 5m bar needs 5 candles, only 4 arrive
        (candle #3 was dropped by a reconnect), then a candle for the
        NEXT 5m bucket shows up. The first bar must still be emitted --
        not silently lost -- using only the 4 candles it actually got."""
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Candles at minutes 0, 1, 2, [3 MISSING], 4 -- 4 of 5 expected.
        for minute in (0, 1, 2, 4):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=minute * 60_000))

        assert len(bus.events) == 0  # not complete by count yet, still forming
        assert agg.forming_bar_count == 1

        # A candle for the NEXT 5m bucket (minute 5) arrives -- this is
        # what a WebSocket resuming after a reconnect looks like.
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=5 * 60_000))

        # The first bar must have been force-closed and emitted with its
        # 4 received candles, NOT silently discarded.
        assert len(bus.events) == 1
        emitted = bus.events[0]
        assert emitted.timeframe == "5m"
        assert emitted.open_time_ms == 0
        # forming_bar_count is now 1 again -- just the new bucket (minute 5) forming
        assert agg.forming_bar_count == 1

    @pytest.mark.asyncio
    async def test_no_missed_candles_still_works_normally(self) -> None:
        """The fast path (exact count reached) must still work
        unchanged -- this fix shouldn't change the common case."""
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        for minute in range(5):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=minute * 60_000))

        assert len(bus.events) == 1  # closed by count, no need to wait for the next bucket
        assert agg.forming_bar_count == 0

    @pytest.mark.asyncio
    async def test_completely_empty_gap_bucket_emits_nothing_for_it(self) -> None:
        """If an ENTIRE bucket's worth of candles is missed (not just
        one), there's no forming bar for it to force-close -- only the
        bucket that has data gets emitted. This is expected: there's
        nothing to aggregate for a bucket that received zero candles."""
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # First bucket: only 2 candles.
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=0))
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=60_000))

        # Jump straight to the THIRD bucket (skipping the second bucket
        # entirely, e.g. an extended outage) -- open_time_ms=600_000 is
        # minute 10, i.e. bucket #3 (0-4, 5-9, 10-14).
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=600_000))

        assert len(bus.events) == 1  # only the first (non-empty) bucket emitted
        assert bus.events[0].open_time_ms == 0

    @pytest.mark.asyncio
    async def test_partial_bar_reason_is_logged_for_diagnosis(self) -> None:
        """Not strictly behavior, but worth pinning: the emitted event
        itself doesn't currently distinguish partial vs. complete bars
        (see _emit()'s docstring) -- received/expected on the log line
        is the only place that's currently visible, so at minimum the
        bar's aggregated fields must be internally consistent for a
        partial close."""
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        for minute in (0, 1):  # only 2 of 5
            await agg.on_candle_closed(_make_1m_candle(
                open_time_ms=minute * 60_000, h="51000", l="49000",
            ))
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=5 * 60_000))

        emitted = bus.events[0]
        assert emitted.high == Decimal("51000")
        assert emitted.low == Decimal("49000")
        assert emitted.volume == Decimal("20.0")  # 2 candles × 10.0 each


class TestEvictStaleEmitsPartialData:
    """evict_stale() must behave consistently with time-driven closing:
    a stale bar with any accumulated data should be emitted, not
    silently dropped -- there's no principled reason a bar that times
    out via the sweep should lose data that a bar closed by a newer
    candle arriving preserves."""

    @pytest.mark.asyncio
    async def test_stale_bar_with_data_is_emitted_not_dropped(self) -> None:
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=5 * 60_000)

        for i in range(3):  # 3 of 5, then the stream goes fully silent
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=i * 60_000))

        now_ms = (0 + 5 * 60_000) + 6 * 60_000  # 6 min past expected close, grace is 5
        evicted = await agg.evict_stale(now_ms=now_ms)

        assert evicted == 1
        assert len(bus.events) == 1  # the 3 received candles were NOT thrown away
        assert bus.events[0].open_time_ms == 0

    @pytest.mark.asyncio
    async def test_stale_bar_with_zero_data_emits_nothing(self) -> None:
        """Edge case: a bar key can theoretically exist with received=0
        only in pathological states, but the eviction logic should
        still guard against emitting an empty/meaningless event."""
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=1000)

        # Directly construct a bar with zero received candles to exercise
        # the guard, since normal usage can't easily produce this state.
        from market.candles import _BarKey, _FormingBar
        key = _BarKey("BTCUSDT", "5m", 0)
        agg._bars[key] = _FormingBar(open_time_ms=0, expected_count=5)

        evicted = await agg.evict_stale(now_ms=10**9)
        assert evicted == 1  # removed from memory...
        assert len(bus.events) == 0  # ...but nothing meaningful to emit


class TestConcurrentInterleavingSafety:
    """Regression coverage for a real bug: the count_complete closing
    path used to await self._emit() BEFORE deleting the bar from
    self._bars, unlike the time_advanced path which (correctly) deletes
    first. If a second on_candle_closed() call for the SAME
    (symbol, timeframe) interleaved during that await window -- e.g. a
    slow event bus subscriber -- it would see the stale bucket still
    present, pop it out from under the first coroutine via the
    time_advanced path, and emit it a SECOND time. The first coroutine
    would then resume and `del self._bars[key]` an already-removed key,
    raising KeyError.

    Reproduced directly against the pre-fix code before writing this
    test: double emission + KeyError crash, exactly as described.

    Not reachable today through a single WebSocket connection group's
    sequential message processing (each publish() is fully awaited
    before the next message is read), but becomes reachable the moment
    two groups can ever concurrently deliver the same symbol -- e.g.
    during a future dynamic-resubscription window."""

    @pytest.mark.asyncio
    async def test_interleaved_call_during_emit_does_not_double_emit_or_crash(self) -> None:
        class SteppableBus:
            """Pauses mid-publish() so a concurrent call can be injected
            at the exact point the race used to occur."""

            def __init__(self) -> None:
                self.events: list = []
                self.paused = asyncio.Event()
                self.resume = asyncio.Event()
                self._first = True

            async def publish(self, event) -> None:
                self.events.append(event)
                if self._first:
                    self._first = False
                    self.paused.set()
                    await self.resume.wait()

        bus = SteppableBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        for minute in range(4):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=minute * 60_000))

        # 5th candle completes the bar -- pauses mid-emit via SteppableBus.
        task_a = asyncio.create_task(
            agg.on_candle_closed(_make_1m_candle(open_time_ms=4 * 60_000))
        )
        await bus.paused.wait()

        # State must already be cleaned up BEFORE the await -- this is
        # the actual fix being tested.
        assert agg.forming_bar_count == 0
        assert agg._current_open == {}

        # A concurrent candle for the NEXT bucket arrives while task_a
        # is still suspended mid-emit.
        await agg.on_candle_closed(_make_1m_candle(open_time_ms=5 * 60_000))

        bus.resume.set()
        await task_a  # must not raise KeyError

        assert len(bus.events) == 1  # must not be double-emitted


class MockEventBus:
    """Minimal event-bus spy that records published events."""

    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event: object) -> None:
        self.events.append(event)

    def subscribe(self, event_type, handler):
        pass


def _make_1m_candle(
    symbol: str = "BTCUSDT",
    open_time_ms: int = 0,
    o: str = "50000",
    h: str = "50100",
    l: str = "49900",  # noqa: E741
    c: str = "50050",
    v: str = "10.0",
    qv: str = "500000.0",
    tc: int = 100,
) -> CandleClosedEvent:
    return CandleClosedEvent(
        symbol=symbol,
        timeframe="1m",
        open_time_ms=open_time_ms,
        open=Decimal(o),
        high=Decimal(h),
        low=Decimal(l),
        close=Decimal(c),
        volume=Decimal(v),
        quote_volume=Decimal(qv),
        trade_count=tc,
        timestamp_ms=open_time_ms + 60_000,
    )


# ── Pure function tests ─────────────────────────────────────────────────────

class TestAlignOpenTime:
    def test_exact_boundary(self):
        # 09:35:00 is already a 5m boundary
        ms = 5 * 60_000  # 300_000
        assert _align_open_time(ms, 5) == ms

    def test_mid_window(self):
        # 09:37:00 -> should align to 09:35:00
        ms_37 = 37 * 60_000
        ms_35 = 35 * 60_000
        assert _align_open_time(ms_37, 5) == ms_35

    def test_1h_alignment(self):
        # 10:42:00 -> should align to 10:00:00
        ms_642 = 642 * 60_000  # 642 minutes = 10h42m
        ms_600 = 600 * 60_000  # 600 minutes = 10h00m
        assert _align_open_time(ms_642, 60) == ms_600

    def test_4h_alignment(self):
        # 5h30m -> aligns to 4h00m (240 min boundary)
        ms_330 = 330 * 60_000
        ms_240 = 240 * 60_000
        assert _align_open_time(ms_330, 240) == ms_240


# ── _FormingBar tests ────────────────────────────────────────────────────────

class TestFormingBar:
    def test_first_candle_sets_ohlc(self):
        bar = _FormingBar(open_time_ms=0, expected_count=5)
        candle = _make_1m_candle(o="100", h="110", l="90", c="105")
        bar.add(candle)

        assert bar.open == Decimal("100")
        assert bar.high == Decimal("110")
        assert bar.low == Decimal("90")
        assert bar.close == Decimal("105")
        assert bar.received == 1

    def test_second_candle_extends_high_low(self):
        bar = _FormingBar(open_time_ms=0, expected_count=5)
        bar.add(_make_1m_candle(o="100", h="110", l="90", c="105"))
        bar.add(_make_1m_candle(o="105", h="120", l="85", c="115"))

        assert bar.open == Decimal("100")  # stays from first
        assert bar.high == Decimal("120")  # extended
        assert bar.low == Decimal("85")    # extended
        assert bar.close == Decimal("115") # from latest
        assert bar.received == 2

    def test_volume_and_trades_accumulate(self):
        bar = _FormingBar(open_time_ms=0, expected_count=5)
        bar.add(_make_1m_candle(v="10", qv="1000", tc=50))
        bar.add(_make_1m_candle(v="20", qv="2000", tc=75))

        assert bar.volume == Decimal("30")
        assert bar.quote_volume == Decimal("3000")
        assert bar.trade_count == 125

    def test_is_complete(self):
        bar = _FormingBar(open_time_ms=0, expected_count=3)
        assert not bar.is_complete

        for _ in range(3):
            bar.add(_make_1m_candle())

        assert bar.is_complete


# ── CandleAggregator tests ──────────────────────────────────────────────────

class TestCandleAggregator:
    @pytest.mark.asyncio
    async def test_ignores_non_1m_candles(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Publish a 5m candle — should be ignored (prevent infinite loop)
        event = CandleClosedEvent(
            symbol="BTCUSDT", timeframe="5m", open_time_ms=0,
            open=Decimal("100"), high=Decimal("110"), low=Decimal("90"),
            close=Decimal("105"), volume=Decimal("10"),
            quote_volume=Decimal("1000"), trade_count=50,
            timestamp_ms=300_000,
        )
        await agg.on_candle_closed(event)
        assert len(bus.events) == 0

    @pytest.mark.asyncio
    async def test_5m_aggregation_emits_after_5_candles(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Feed 5 consecutive 1m candles with open times at 0, 1, 2, 3, 4 min
        for i in range(5):
            candle = _make_1m_candle(
                open_time_ms=i * 60_000,
                o=str(100 + i),
                h=str(110 + i),
                l=str(90 - i),
                c=str(105 + i),
                v="10",
                qv="1000",
                tc=50,
            )
            await agg.on_candle_closed(candle)

        # Should have emitted exactly one 5m CandleClosedEvent
        assert len(bus.events) == 1
        emitted = bus.events[0]
        assert isinstance(emitted, CandleClosedEvent)
        assert emitted.timeframe == "5m"
        assert emitted.symbol == "BTCUSDT"
        assert emitted.open_time_ms == 0

        # OHLCV checks
        assert emitted.open == Decimal("100")      # from first candle
        assert emitted.high == Decimal("114")       # max high (110+4)
        assert emitted.low == Decimal("86")         # min low (90-4)
        assert emitted.close == Decimal("109")      # from last candle (105+4)
        assert emitted.volume == Decimal("50")      # 5 * 10
        assert emitted.trade_count == 250           # 5 * 50

    @pytest.mark.asyncio
    async def test_no_emit_before_complete(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Feed only 4 candles — should not emit
        for i in range(4):
            await agg.on_candle_closed(
                _make_1m_candle(open_time_ms=i * 60_000)
            )

        assert len(bus.events) == 0
        assert agg.forming_bar_count == 1

    @pytest.mark.asyncio
    async def test_multiple_symbols_tracked_independently(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Feed 5 candles for BTC and 3 for ETH
        for i in range(5):
            await agg.on_candle_closed(
                _make_1m_candle(symbol="BTCUSDT", open_time_ms=i * 60_000)
            )
        for i in range(3):
            await agg.on_candle_closed(
                _make_1m_candle(symbol="ETHUSDT", open_time_ms=i * 60_000)
            )

        # Only BTC should have emitted
        assert len(bus.events) == 1
        assert bus.events[0].symbol == "BTCUSDT"

    @pytest.mark.asyncio
    async def test_multiple_timeframes_emit_independently(self):
        bus = MockEventBus()
        # Use small timeframes for testing
        agg = CandleAggregator(bus, timeframes=[("3m", 3), ("6m", 6)])

        # Feed 6 candles
        for i in range(6):
            await agg.on_candle_closed(
                _make_1m_candle(open_time_ms=i * 60_000)
            )

        # 3m should have emitted twice (at candle 3 and candle 6)
        # 6m should have emitted once (at candle 6)
        three_m_events = [e for e in bus.events if e.timeframe == "3m"]
        six_m_events = [e for e in bus.events if e.timeframe == "6m"]

        assert len(three_m_events) == 2
        assert len(six_m_events) == 1

    @pytest.mark.asyncio
    async def test_completed_bar_is_cleaned_up(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Complete one bar
        for i in range(5):
            await agg.on_candle_closed(
                _make_1m_candle(open_time_ms=i * 60_000)
            )

        # Bar should be removed from memory
        assert agg.forming_bar_count == 0


class TestEvictStale:
    """The bug this fixes: a WebSocket reconnect can drop one of a bar's
    constituent 1m candles, so it never reaches expected_count and would
    otherwise sit in memory forever. evict_stale() is the periodic sweep
    (wired via MarketService's Scheduler) that catches this."""

    @pytest.mark.asyncio
    async def test_healthy_bar_within_grace_period_is_not_evicted(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=5 * 60_000)

        # Only 3 of 5 constituent candles received -- still legitimately forming.
        for i in range(3):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=i * 60_000))
        assert agg.forming_bar_count == 1

        # "Now" is only a few minutes past the bar's expected close --
        # well within the grace period, e.g. mid-reconnect-backoff.
        expected_close_ms = 0 + 5 * 60_000
        now_ms = expected_close_ms + 60_000  # 1 minute overdue, grace is 5
        evicted = await agg.evict_stale(now_ms=now_ms)

        assert evicted == 0
        assert agg.forming_bar_count == 1  # still there, correctly not evicted

    @pytest.mark.asyncio
    async def test_stuck_bar_past_grace_period_is_evicted(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=5 * 60_000)

        # Only 3 of 5 candles ever arrive -- a reconnect permanently
        # dropped the other 2, so this bar can never complete.
        for i in range(3):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=i * 60_000))
        assert agg.forming_bar_count == 1

        expected_close_ms = 0 + 5 * 60_000
        now_ms = expected_close_ms + 6 * 60_000  # 6 minutes overdue, grace is 5
        evicted = await agg.evict_stale(now_ms=now_ms)

        assert evicted == 1
        assert agg.forming_bar_count == 0  # gone -- doesn't leak forever

    @pytest.mark.asyncio
    async def test_completed_bars_are_never_candidates_for_eviction(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)])

        # Bar completes normally and is already removed by on_candle_closed.
        for i in range(5):
            await agg.on_candle_closed(_make_1m_candle(open_time_ms=i * 60_000))
        assert agg.forming_bar_count == 0

        # A sweep long after should find nothing to evict -- there's
        # nothing left in _bars for a completed bar to leak from.
        evicted = await agg.evict_stale(now_ms=10**12)
        assert evicted == 0

    @pytest.mark.asyncio
    async def test_only_stale_bars_are_evicted_others_survive(self):
        bus = MockEventBus()
        agg = CandleAggregator(bus, timeframes=[("5m", 5)], stale_grace_ms=5 * 60_000)

        # BTC: stuck at 3/5, way overdue -- should be evicted.
        for i in range(3):
            await agg.on_candle_closed(
                _make_1m_candle(symbol="BTCUSDT", open_time_ms=i * 60_000)
            )
        # ETH: only just started forming at a much later open_time -- not overdue yet.
        recent_open_ms = 10 * 60_000
        await agg.on_candle_closed(
            _make_1m_candle(symbol="ETHUSDT", open_time_ms=recent_open_ms)
        )
        assert agg.forming_bar_count == 2

        now_ms = recent_open_ms + 60_000  # only 1 min past ETH's bar start,
        # but BTC's bar (open_time 0, expected close 300_000) is ~9.7 min overdue at this point
        evicted = await agg.evict_stale(now_ms=now_ms)

        assert evicted == 1
        assert agg.forming_bar_count == 1  # ETH's bar survives, still legitimately forming