"""
OHLCV aggregation across timeframes.

The WebSocket manager subscribes only to ``kline_1m`` streams to keep
the per-connection stream count low.  This module listens for 1-minute
``CandleClosedEvent``s and aggregates them into higher-timeframe bars
(5m, 15m, 1h, 4h).  When a higher-timeframe bar completes, a new
``CandleClosedEvent`` is published with the aggregated OHLCV data.

See docs/ARCHITECTURE.md §5.1 (``candles.py — OHLCV aggregation
across timeframes``).

Bar closing is TIME-driven, not COUNT-driven: a bar closes either when
it receives its expected number of constituent 1m candles (the common,
fast path), OR as soon as a new 1m candle arrives whose open time
belongs to a LATER bucket -- whichever happens first. The second path
matters because WebSocket reconnects are a normal, expected occurrence
over any long-running period (Binance itself recycles connections
periodically), and a reconnect can drop one or more 1m candles. Closing
strictly on an exact count means a single missed 1m candle would
discard the ENTIRE higher-timeframe bar (e.g. losing a whole 4h candle
over one missed minute) -- a permanent, silent gap in the resulting
dataset. Closing on time progression instead means a missed candle
just means slightly less precise OHLC for that one bar (accumulated
from however many constituent candles actually arrived), which is a
far smaller cost than losing the bar entirely.

evict_stale() remains as a secondary safety net for the case time-driven
closing can't handle on its own: a stream that goes completely silent
(no candles at all, for any symbol/timeframe) has no new candle to
trigger the "time moved on" comparison, so those bars still need a
periodic sweep. Consistent with the reasoning above, evict_stale() now
also emits whatever partial data a stale bar accumulated (if any)
before discarding it, rather than silently dropping it -- there's no
principled reason "closed because a newer candle arrived" and "closed
because it was swept as stale" should be treated differently.

Usage (wired by MarketService)::

    aggregator = CandleAggregator(event_bus)
    event_bus.subscribe(CandleClosedEvent, aggregator.on_candle_closed)
    # No start/stop needed -- it's purely event-driven.
    #
    # Wire evict_stale() into the Scheduler for a periodic sweep (every
    # few minutes) so a bar that never completes -- e.g. because the
    # stream went silent entirely -- doesn't sit in memory forever.
    # See MarketService.start(). evict_stale() is async now (it may
    # publish partial bars), so it must be awaited.
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import NamedTuple

from core.events import Publisher
from core.logging import get_logger
from market.events import CandleClosedEvent

log = get_logger(__name__)

# ── Configuration ────────────────────────────────────────────────────────────

# Timeframes to aggregate, in ascending order of duration.
# Each entry: (label, number of 1m candles that compose it).
# Only 1m → higher is supported; chaining (e.g. building 1h from 15m)
# is not needed because every higher bar is an exact multiple of 1m.
AGGREGATE_TIMEFRAMES: list[tuple[str, int]] = [
    ("5m", 5),
    ("15m", 15),
    ("1h", 60),
    ("4h", 240),
]

# Duration of one minute in milliseconds -- used to align bar open times
# to exact boundaries (e.g. a 5m bar starting at a multiple of 300_000 ms).
_ONE_MINUTE_MS = 60_000

# How long past a bar's expected close time to wait before giving up on
# it and evicting it from memory. A WebSocket reconnect (with backoff up
# to ~60s, see market/websocket.py) can legitimately delay a candle by
# up to roughly a minute -- 5 minutes gives real reconnect gaps room to
# recover on their own before we conclude the bar is permanently stuck.
_DEFAULT_STALE_GRACE_MS = 5 * 60_000


class _BarKey(NamedTuple):
    """Unique identifier for a forming bar: (symbol, timeframe, aligned open time)."""
    symbol: str
    timeframe: str
    open_time_ms: int


class _FormingBar:
    """Accumulates 1m candles into a higher-timeframe bar.

    The bar is considered complete when it has received the expected
    number of constituent 1m candles.

    Attributes
    ----------
    open_time_ms:
        Aligned open time of this bar (e.g. for a 5m bar, the ms
        timestamp of the start of the 5-minute window).
    expected_count:
        How many 1m candles compose this bar (5 for 5m, 60 for 1h, …).
    received:
        Number of 1m candles aggregated so far.
    open / high / low / close / volume / quote_volume / trade_count:
        Running OHLCV aggregation.
    """

    __slots__ = (
        "close",
        "expected_count",
        "high",
        "low",
        "open",
        "open_time_ms",
        "quote_volume",
        "received",
        "taker_buy_known",
        "taker_buy_quote_volume",
        "taker_buy_volume",
        "trade_count",
        "volume",
    )

    def __init__(self, open_time_ms: int, expected_count: int) -> None:
        self.open_time_ms = open_time_ms
        self.expected_count = expected_count
        self.received: int = 0
        self.open: Decimal = Decimal(0)
        self.high: Decimal = Decimal(0)
        self.low: Decimal = Decimal(0)
        self.close: Decimal = Decimal(0)
        self.volume: Decimal = Decimal(0)
        self.quote_volume: Decimal = Decimal(0)
        self.trade_count: int = 0
        # Taker-buy volume is summed only while every constituent 1m candle
        # carried it; one unknown candle makes the whole bar unknown (None
        # when emitted) rather than a silently understated sum.
        self.taker_buy_known: bool = True
        self.taker_buy_volume: Decimal = Decimal(0)
        self.taker_buy_quote_volume: Decimal = Decimal(0)

    def add(self, candle: CandleClosedEvent) -> None:
        """Fold one 1m candle into this forming bar."""
        if self.received == 0:
            # First constituent candle — take its open price.
            self.open = candle.open
            self.high = candle.high
            self.low = candle.low
        else:
            # Subsequent candles — extend high/low.
            self.high = max(self.high, candle.high)
            self.low = min(self.low, candle.low)

        # Close always comes from the latest candle.
        self.close = candle.close

        # Volume and trade count are summed.
        self.volume += candle.volume
        self.quote_volume += candle.quote_volume
        self.trade_count += candle.trade_count

        if candle.taker_buy_volume is None or candle.taker_buy_quote_volume is None:
            self.taker_buy_known = False
        elif self.taker_buy_known:
            self.taker_buy_volume += candle.taker_buy_volume
            self.taker_buy_quote_volume += candle.taker_buy_quote_volume

        self.received += 1

    @property
    def is_complete(self) -> bool:
        return self.received >= self.expected_count

    @property
    def expected_close_ms(self) -> int:
        """Wall-clock time this bar should have completed by, assuming no
        missed candles. Used by CandleAggregator.evict_stale() to detect
        bars that got stuck (e.g. a WebSocket reconnect dropped one of
        their constituent 1m candles) rather than measuring anything
        about received candles themselves."""
        return self.open_time_ms + self.expected_count * _ONE_MINUTE_MS


def _align_open_time(candle_open_ms: int, bar_minutes: int) -> int:
    """Round a 1m candle's open time down to the nearest higher-timeframe
    boundary.

    Example: a 1m candle at 09:37 belongs to the 5m bar starting at 09:35
    (``candle_open_ms - candle_open_ms % (5 * 60_000)``).
    """
    period_ms = bar_minutes * _ONE_MINUTE_MS
    return candle_open_ms - (candle_open_ms % period_ms)


class CandleAggregator:
    """Aggregates 1m candles into higher timeframes.

    Purely event-driven — no background tasks, no lifecycle protocol
    needed.  Register :meth:`on_candle_closed` as an EventBus subscriber
    for ``CandleClosedEvent`` and it will publish new
    ``CandleClosedEvent``s for each completed higher-timeframe bar.

    Parameters
    ----------
    event_bus:
        The EventBus to publish aggregated candle events on.
    timeframes:
        List of ``(label, minutes)`` tuples.  Defaults to
        :data:`AGGREGATE_TIMEFRAMES` (5m, 15m, 1h, 4h).
    """

    def __init__(
        self,
        event_bus: Publisher,
        timeframes: list[tuple[str, int]] | None = None,
        stale_grace_ms: int = _DEFAULT_STALE_GRACE_MS,
    ) -> None:
        self._event_bus = event_bus
        self._timeframes = timeframes or AGGREGATE_TIMEFRAMES
        self._stale_grace_ms = stale_grace_ms

        # Map of bar key -> forming bar.  Completed bars are removed
        # immediately after publishing to avoid unbounded memory growth.
        self._bars: dict[_BarKey, _FormingBar] = {}

        # Map of (symbol, timeframe) -> the open_time_ms of whichever
        # bucket is currently forming for that pair. Used by
        # on_candle_closed to detect "a new candle arrived for a LATER
        # bucket than the one currently forming" -- the signal that
        # drives time-based bar closing. See module docstring.
        self._current_open: dict[tuple[str, str], int] = {}

        log.info(
            "candle_aggregator.init",
            timeframes=[tf for tf, _ in self._timeframes],
        )

    async def on_candle_closed(self, event: CandleClosedEvent) -> None:
        """EventBus handler for ``CandleClosedEvent``.

        Only processes 1m candles — higher-timeframe candles (including
        ones *we* published) are ignored to prevent infinite loops.
        """
        if event.timeframe != "1m":
            return

        for tf_label, tf_minutes in self._timeframes:
            aligned = _align_open_time(event.open_time_ms, tf_minutes)
            tracking_key = (event.symbol, tf_label)

            current_open = self._current_open.get(tracking_key)
            if current_open is not None and current_open != aligned:
                # A candle arrived for a bucket other than the one
                # currently forming -- since 1m candles arrive in
                # chronological order, this means time has moved past
                # the old bucket's window, whether or not it ever
                # received every constituent candle. Close it out now
                # with whatever it has, rather than waiting for it to
                # time out via evict_stale(). See module docstring.
                old_key = _BarKey(event.symbol, tf_label, current_open)
                old_bar = self._bars.pop(old_key, None)
                if old_bar is not None and old_bar.received > 0:
                    await self._emit(old_key, old_bar, reason="time_advanced")
                self._current_open.pop(tracking_key, None)

            bar = self._bars.get(_BarKey(event.symbol, tf_label, aligned))
            if bar is None:
                bar = _FormingBar(open_time_ms=aligned, expected_count=tf_minutes)
                self._bars[_BarKey(event.symbol, tf_label, aligned)] = bar
                self._current_open[tracking_key] = aligned

            bar.add(event)

            if bar.is_complete:
                key = _BarKey(event.symbol, tf_label, aligned)
                # Mutate state BEFORE awaiting, not after -- matches the
                # time_advanced path above. If this awaited first, a
                # concurrently-interleaved candle for this same
                # (symbol, timeframe)'s NEXT bucket could see this bar
                # still sitting in self._bars (not yet deleted), pop it
                # out from under this coroutine via the time_advanced
                # path, and emit it a second time -- then this coroutine
                # would resume and `del self._bars[key]` a key that's
                # already gone, raising KeyError. Not reachable through
                # a single connection group's sequential message
                # processing today, but would become reachable the
                # moment dynamic resubscription can cause two groups to
                # briefly deliver the same symbol concurrently.
                del self._bars[key]
                self._current_open.pop(tracking_key, None)
                await self._emit(key, bar, reason="count_complete")

    async def _emit(self, key: _BarKey, bar: _FormingBar, *, reason: str) -> None:
        """Publish a ``CandleClosedEvent`` for a completed (or force-closed)
        higher-timeframe bar.

        `reason` is purely diagnostic (log field), distinguishing the
        three ways a bar can end up here: the fast path (exactly the
        expected number of 1m candles arrived), a newer candle showing
        up before that count was reached (time-driven close, partial
        data), or the periodic staleness sweep catching a fully silent
        stream (also partial data). Downstream consumers of
        CandleClosedEvent can't currently tell these apart from the
        event alone -- if that distinction becomes important (e.g. for
        a backtest that wants to exclude partial bars), the event schema
        would need a `partial: bool` field. Not added preemptively since
        nothing consumes it yet (see docs/ROADMAP.md Phase 2).
        """
        event = CandleClosedEvent(
            symbol=key.symbol,
            timeframe=key.timeframe,
            open_time_ms=bar.open_time_ms,
            open=bar.open,
            high=bar.high,
            low=bar.low,
            close=bar.close,
            volume=bar.volume,
            quote_volume=bar.quote_volume,
            trade_count=bar.trade_count,
            taker_buy_volume=bar.taker_buy_volume if bar.taker_buy_known else None,
            taker_buy_quote_volume=bar.taker_buy_quote_volume if bar.taker_buy_known else None,
            timestamp_ms=int(time.time() * 1000),
        )
        await self._event_bus.publish(event)
        log.debug(
            "candle_aggregator.bar_closed",
            symbol=key.symbol,
            timeframe=key.timeframe,
            reason=reason,
            received=bar.received,
            expected=bar.expected_count,
            open=str(bar.open),
            close=str(bar.close),
            volume=str(bar.volume),
        )

    @property
    def forming_bar_count(self) -> int:
        """Number of bars currently being accumulated (diagnostic)."""
        return len(self._bars)

    async def evict_stale(self, now_ms: int | None = None) -> int:
        """Drop forming bars that are well past their expected close time
        without ever completing via either closing path.

        This is the fallback for when time-driven closing (see
        on_candle_closed) can't help: a stream that's gone completely
        silent has no new candle arriving to trigger that comparison, so
        without this sweep such bars would sit in self._bars forever,
        growing unbounded over a long-running process.

        Consistent with on_candle_closed's time-driven path, a stale bar
        with any accumulated data (received > 0) is emitted as a partial
        CandleClosedEvent before being discarded, rather than silently
        dropped -- there's no principled reason this closing path should
        lose data that the other closing path preserves.

        Called periodically by MarketService via the Scheduler (a coarse
        sweep every few minutes), not on every candle -- an O(n) scan on
        every single 1m tick across hundreds of symbols would be
        wasteful, and staleness here is measured in minutes, not
        seconds, so a periodic sweep loses nothing.

        Returns the number of bars evicted (0 in the healthy case, which
        is the expected/common return value).
        """
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        stale_keys = [
            key
            for key, bar in self._bars.items()
            if now - bar.expected_close_ms > self._stale_grace_ms
        ]

        for key in stale_keys:
            bar = self._bars.pop(key)
            self._current_open.pop((key.symbol, key.timeframe), None)
            log.warning(
                "candle_aggregator.stale_bar_evicted",
                symbol=key.symbol,
                timeframe=key.timeframe,
                received=bar.received,
                expected=bar.expected_count,
                overdue_ms=now - bar.expected_close_ms,
            )
            if bar.received > 0:
                await self._emit(key, bar, reason="stale_eviction")

        if stale_keys:
            log.info(
                "candle_aggregator.eviction_swept",
                evicted=len(stale_keys),
                remaining=len(self._bars),
            )

        return len(stale_keys)