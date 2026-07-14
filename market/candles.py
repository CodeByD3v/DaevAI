"""
OHLCV aggregation across timeframes.

The WebSocket manager subscribes only to ``kline_1m`` streams to keep
the per-connection stream count low.  This module listens for 1-minute
``CandleClosedEvent``s and aggregates them into higher-timeframe bars
(5m, 15m, 1h, 4h).  When a higher-timeframe bar completes, a new
``CandleClosedEvent`` is published with the aggregated OHLCV data.

See docs/ARCHITECTURE.md §5.1 (``candles.py — OHLCV aggregation
across timeframes``).

Usage (wired by MarketService)::

    aggregator = CandleAggregator(event_bus)
    event_bus.subscribe(CandleClosedEvent, aggregator.on_candle_closed)
    # No start/stop needed -- it's purely event-driven.
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import NamedTuple

from core.events import EventBus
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
        "open_time_ms",
        "expected_count",
        "received",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "quote_volume",
        "trade_count",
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

    def add(self, candle: CandleClosedEvent) -> None:
        """Fold one 1m candle into this forming bar."""
        if self.received == 0:
            # First constituent candle — take its open price.
            self.open = candle.open
            self.high = candle.high
            self.low = candle.low
        else:
            # Subsequent candles — extend high/low.
            if candle.high > self.high:
                self.high = candle.high
            if candle.low < self.low:
                self.low = candle.low

        # Close always comes from the latest candle.
        self.close = candle.close

        # Volume and trade count are summed.
        self.volume += candle.volume
        self.quote_volume += candle.quote_volume
        self.trade_count += candle.trade_count

        self.received += 1

    @property
    def is_complete(self) -> bool:
        return self.received >= self.expected_count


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
        event_bus: EventBus,
        timeframes: list[tuple[str, int]] | None = None,
    ) -> None:
        self._event_bus = event_bus
        self._timeframes = timeframes or AGGREGATE_TIMEFRAMES

        # Map of bar key -> forming bar.  Completed bars are removed
        # immediately after publishing to avoid unbounded memory growth.
        self._bars: dict[_BarKey, _FormingBar] = {}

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
            key = _BarKey(event.symbol, tf_label, aligned)

            bar = self._bars.get(key)
            if bar is None:
                bar = _FormingBar(open_time_ms=aligned, expected_count=tf_minutes)
                self._bars[key] = bar

            bar.add(event)

            if bar.is_complete:
                await self._emit(key, bar)
                del self._bars[key]

    async def _emit(self, key: _BarKey, bar: _FormingBar) -> None:
        """Publish a ``CandleClosedEvent`` for a completed higher-timeframe bar."""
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
            timestamp_ms=int(time.time() * 1000),
        )
        await self._event_bus.publish(event)
        log.debug(
            "candle_aggregator.bar_closed",
            symbol=key.symbol,
            timeframe=key.timeframe,
            open=str(bar.open),
            close=str(bar.close),
            volume=str(bar.volume),
        )

    @property
    def forming_bar_count(self) -> int:
        """Number of bars currently being accumulated (diagnostic)."""
        return len(self._bars)
