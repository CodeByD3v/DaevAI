"""Idempotent OHLCV aggregation across Binance candle timeframes.

Only closed 1m candles are consumed. Each higher timeframe is assembled
from unique, correctly aligned minute opens. Missing minutes remain
INCOMPLETE; absent quality metadata remains UNKNOWN. Partial bars are held
for a bounded late-arrival grace period before being persisted.
"""

from __future__ import annotations

import heapq
import time
from decimal import Decimal
from typing import NamedTuple

from core.events import Publisher
from core.logging import get_logger
from market.events import CandleClosedEvent, CandleProvenance, CandleQuality

log = get_logger(__name__)

AGGREGATE_TIMEFRAMES: list[tuple[str, int]] = [
    ("5m", 5),
    ("15m", 15),
    ("1h", 60),
    ("4h", 240),
]

_ONE_MINUTE_MS = 60_000
_DEFAULT_STALE_GRACE_MS = 5 * 60_000


class _BarKey(NamedTuple):
    """Unique forming-bar identity: canonical symbol, timeframe, open."""

    symbol: str
    timeframe: str
    open_time_ms: int


class _FormingBar:
    """Stores one selected record per constituent minute."""

    __slots__ = (
        "_incomplete_count",
        "_unknown_count",
        "constituents",
        "duplicates",
        "expected_count",
        "open_time_ms",
    )

    def __init__(self, open_time_ms: int, expected_count: int) -> None:
        self.open_time_ms = open_time_ms
        self.expected_count = expected_count
        self.constituents: dict[int, CandleClosedEvent] = {}
        self.duplicates = 0
        self._incomplete_count = 0
        self._unknown_count = 0

    def _count_quality(self, candle: CandleClosedEvent, delta: int) -> None:
        if candle.quality is CandleQuality.INCOMPLETE:
            self._incomplete_count += delta
        elif candle.quality is CandleQuality.UNKNOWN:
            self._unknown_count += delta

    @staticmethod
    def _source_rank(candle: CandleClosedEvent) -> tuple:
        quality_rank = {
            CandleQuality.COMPLETE: 2,
            CandleQuality.INCOMPLETE: 1,
            CandleQuality.UNKNOWN: 0,
        }[candle.quality]
        provenance_rank = {
            CandleProvenance.REST_BACKFILL: 3,
            CandleProvenance.RECOVERED: 3,
            CandleProvenance.WEBSOCKET: 2,
            CandleProvenance.AGGREGATED: 1,
            CandleProvenance.UNKNOWN: 0,
        }[candle.provenance]
        payload = tuple(str(getattr(candle, name)) for name in (
            "open", "high", "low", "close", "volume", "quote_volume",
            "trade_count", "taker_buy_volume", "taker_buy_quote_volume",
        ))
        # Conflicting duplicates prefer better quality, authoritative
        # provenance, the latest observation, then a stable payload order.
        return quality_rank, provenance_rank, candle.timestamp_ms, payload

    def add(self, candle: CandleClosedEvent) -> bool:
        """Insert or resolve one minute. Repeats never add volume twice."""
        previous = self.constituents.get(candle.open_time_ms)
        if previous is None:
            self.constituents[candle.open_time_ms] = candle
            self._count_quality(candle, 1)
            return True
        self.duplicates += 1
        if self._source_rank(candle) > self._source_rank(previous):
            self.constituents[candle.open_time_ms] = candle
            self._count_quality(previous, -1)
            self._count_quality(candle, 1)
            return True
        return False

    @property
    def received(self) -> int:
        return len(self.constituents)

    @property
    def expected_close_ms(self) -> int:
        return self.open_time_ms + self.expected_count * _ONE_MINUTE_MS

    @property
    def expected_open_times(self) -> range:
        return range(self.open_time_ms, self.expected_close_ms, _ONE_MINUTE_MS)

    @property
    def has_all_constituents(self) -> bool:
        # Each accepted constituent is minute-aligned and was grouped by
        # its aligned bucket, so N unique keys can only mean all N opens.
        return self.received == self.expected_count

    @property
    def quality(self) -> CandleQuality:
        if not self.has_all_constituents or self._incomplete_count:
            return CandleQuality.INCOMPLETE
        if self._unknown_count:
            return CandleQuality.UNKNOWN
        return CandleQuality.COMPLETE

    @property
    def ordered(self) -> list[CandleClosedEvent]:
        return [self.constituents[t] for t in sorted(self.constituents)]

    def aggregate(self, key: _BarKey) -> CandleClosedEvent:
        candles = self.ordered
        first, last = candles[0], candles[-1]
        taker_known = all(
            candle.taker_buy_volume is not None and candle.taker_buy_quote_volume is not None
            for candle in candles
        )
        recovered = any(candle.recovered for candle in candles)
        return CandleClosedEvent(
            symbol=key.symbol,
            timeframe=key.timeframe,
            open_time_ms=self.open_time_ms,
            open=first.open,
            high=max(candle.high for candle in candles),
            low=min(candle.low for candle in candles),
            close=last.close,
            volume=sum((candle.volume for candle in candles), Decimal(0)),
            quote_volume=sum((candle.quote_volume for candle in candles), Decimal(0)),
            trade_count=sum(candle.trade_count for candle in candles),
            taker_buy_volume=(
                sum((c.taker_buy_volume for c in candles if c.taker_buy_volume is not None), Decimal(0))
                if taker_known else None
            ),
            taker_buy_quote_volume=(
                sum((c.taker_buy_quote_volume for c in candles if c.taker_buy_quote_volume is not None), Decimal(0))
                if taker_known else None
            ),
            quality=self.quality,
            expected_count=self.expected_count,
            received_count=self.received,
            provenance=CandleProvenance.AGGREGATED,
            recovered=recovered,
            timestamp_ms=max(candle.timestamp_ms for candle in candles),
        )


def _align_open_time(candle_open_ms: int, bar_minutes: int) -> int:
    """Align a UTC minute open to its epoch-based timeframe boundary."""
    if bar_minutes <= 0:
        raise ValueError("bar_minutes must be positive")
    period_ms = bar_minutes * _ONE_MINUTE_MS
    return candle_open_ms - (candle_open_ms % period_ms)


def rebuild_closed_aggregates(
    symbol: str, minutes: dict[int, CandleClosedEvent], start_ms: int, end_ms: int, closed_through_ms: int,
) -> list[CandleClosedEvent]:
    """Rebuild only fully verified aggregates overlapping a repaired minute window."""
    rebuilt = []
    for timeframe, count in AGGREGATE_TIMEFRAMES:
        width = count * _ONE_MINUTE_MS
        for open_ms in range(_align_open_time(start_ms, count), end_ms, width):
            if open_ms + width > closed_through_ms:
                break
            constituents = [minutes.get(t) for t in range(open_ms, open_ms + width, _ONE_MINUTE_MS)]
            if any(c is None or c.quality is not CandleQuality.COMPLETE for c in constituents):
                continue
            bar = _FormingBar(open_ms, count)
            for candle in constituents:
                assert candle is not None
                bar.add(candle)
            rebuilt.append(bar.aggregate(_BarKey(symbol, timeframe, open_ms)).model_copy(update={"recovered": True}))
    return rebuilt


class CandleAggregator:
    """Aggregate closed 1m bars, deduplicate, and expose explicit quality."""

    def __init__(
        self,
        event_bus: Publisher,
        timeframes: list[tuple[str, int]] | None = None,
        stale_grace_ms: int = _DEFAULT_STALE_GRACE_MS,
    ) -> None:
        self._event_bus = event_bus
        self._timeframes = timeframes or AGGREGATE_TIMEFRAMES
        self._stale_grace_ms = max(0, stale_grace_ms)
        self._bars: dict[_BarKey, _FormingBar] = {}
        self._by_symbol: dict[str, set[_BarKey]] = {}
        self._expiry_heap: list[tuple[int, _BarKey]] = []
        self._current_open: dict[tuple[str, str], int] = {}
        self._emitted_through: dict[tuple[str, str], int] = {}

        log.info("candle_aggregator.init", timeframes=[tf for tf, _ in self._timeframes])

    async def on_candle_closed(self, event: CandleClosedEvent) -> None:
        """Consume valid 1m candles only; other timeframes are our output."""
        if event.timeframe != "1m":
            return
        symbol = event.symbol.strip().upper()
        if not symbol or event.open_time_ms < 0 or event.open_time_ms % _ONE_MINUTE_MS:
            log.warning("candle_aggregator.invalid_minute_boundary", symbol=event.symbol,
                        open_time_ms=event.open_time_ms)
            return
        if event.high < max(event.open, event.close) or event.low > min(event.open, event.close):
            log.warning("candle_aggregator.invalid_ohlc", symbol=symbol, open_time_ms=event.open_time_ms)
            return

        for tf_label, tf_minutes in self._timeframes:
            aligned = _align_open_time(event.open_time_ms, tf_minutes)
            tracking_key = (symbol, tf_label)
            watermark = self._emitted_through.get(tracking_key)
            if watermark is not None and aligned <= watermark:
                log.info("candle_aggregator.late_after_emit", symbol=symbol, timeframe=tf_label,
                         open_time_ms=event.open_time_ms, emitted_through=watermark)
                continue
            key = _BarKey(symbol, tf_label, aligned)
            bar = self._get_or_create(key, tf_minutes)
            duplicate_count = bar.duplicates
            bar.add(event)
            if bar.duplicates != duplicate_count:
                log.warning("candle_aggregator.duplicate_constituent", symbol=symbol,
                            timeframe=tf_label, constituent_open_ms=event.open_time_ms,
                            selected_timestamp_ms=bar.constituents[event.open_time_ms].timestamp_ms)
            self._current_open[tracking_key] = max(aligned, self._current_open.get(tracking_key, aligned))
            if bar.quality is CandleQuality.COMPLETE:
                await self._finalize(key, reason="all_constituents_received")

        await self._finalize_ready(self._event_time_ms(event))

    def seed(self, event: CandleClosedEvent) -> bool:
        """Restore one verified stored minute into the forming aggregates.

        This changes in-memory aggregation state only. It does not publish
        the old minute or write it back to storage.
        """
        if (event.timeframe != "1m" or event.quality is not CandleQuality.COMPLETE
                or event.open_time_ms < 0 or event.open_time_ms % _ONE_MINUTE_MS):
            return False
        symbol = event.symbol.strip().upper()
        if not symbol:
            return False
        recovered_event = event.model_copy(update={"recovered": True})
        for tf_label, tf_minutes in self._timeframes:
            aligned = _align_open_time(event.open_time_ms, tf_minutes)
            tracking_key = (symbol, tf_label)
            watermark = self._emitted_through.get(tracking_key)
            if watermark is not None and aligned <= watermark:
                continue
            key = _BarKey(symbol, tf_label, aligned)
            bar = self._get_or_create(key, tf_minutes)
            # One replay copy is shared across timeframe bars. Persisted
            # provenance stays unchanged; consumers still know this seed was
            # recovered without allocating one copy per timeframe.
            bar.add(recovered_event)
            self._current_open[tracking_key] = max(aligned, self._current_open.get(tracking_key, aligned))
        return True

    async def flush_recovered(self, now_ms: int, *, symbol: str | None = None) -> int:
        """Publish complete restored bars and aged incomplete bars safely."""
        candidate_keys = (
            tuple(self._bars) if symbol is None
            else tuple(self._by_symbol.get(symbol.strip().upper(), ()))
        )
        ready = [
            key for key in candidate_keys
            if (bar := self._bars.get(key)) is not None
            and (bar.quality is CandleQuality.COMPLETE or self._is_expired(bar, now_ms))
        ]
        for key in sorted(ready):
            await self._finalize(key, reason="startup_reconciliation")
        return len(ready)

    @staticmethod
    def _event_time_ms(event: CandleClosedEvent) -> int:
        # REST timestamps describe retrieval time, not minute availability.
        if event.recovered or event.provenance in (CandleProvenance.RECOVERED, CandleProvenance.REST_BACKFILL):
            return event.open_time_ms + _ONE_MINUTE_MS
        return max(event.timestamp_ms, event.open_time_ms + _ONE_MINUTE_MS)

    async def _finalize_ready(self, now_ms: int) -> int:
        count = 0
        while self._expiry_heap and self._expiry_heap[0][0] <= now_ms:
            _, key = heapq.heappop(self._expiry_heap)
            bar = self._bars.get(key)
            if bar is not None and self._is_expired(bar, now_ms):
                await self._finalize(key, reason="late_grace_elapsed")
                count += 1
        return count

    def _get_or_create(self, key: _BarKey, expected_count: int) -> _FormingBar:
        bar = self._bars.get(key)
        if bar is not None:
            return bar
        bar = _FormingBar(key.open_time_ms, expected_count)
        self._bars[key] = bar
        self._by_symbol.setdefault(key.symbol, set()).add(key)
        heapq.heappush(self._expiry_heap, (bar.expected_close_ms + self._stale_grace_ms, key))
        return bar

    def _is_expired(self, bar: _FormingBar, now_ms: int) -> bool:
        return bar.expected_close_ms + self._stale_grace_ms <= now_ms

    async def _finalize(self, key: _BarKey, *, reason: str) -> None:
        bar = self._bars.pop(key, None)
        if bar is None or bar.received == 0:
            return
        tracking_key = (key.symbol, key.timeframe)
        symbol_keys = self._by_symbol.get(key.symbol)
        if symbol_keys is not None:
            symbol_keys.discard(key)
            if not symbol_keys:
                self._by_symbol.pop(key.symbol, None)
        self._emitted_through[tracking_key] = max(
            key.open_time_ms, self._emitted_through.get(tracking_key, -1),
        )
        remaining = [candidate.open_time_ms for candidate in symbol_keys or ()
                     if candidate.timeframe == key.timeframe]
        if remaining:
            self._current_open[tracking_key] = max(remaining)
        else:
            self._current_open.pop(tracking_key, None)
        await self._emit(key, bar, reason=reason)

    async def _emit(self, key: _BarKey, bar: _FormingBar, *, reason: str) -> None:
        event = bar.aggregate(key)
        if event.quality is CandleQuality.INCOMPLETE:
            log.warning("candle_aggregator.incomplete_bar", symbol=key.symbol, timeframe=key.timeframe,
                        open_time_ms=key.open_time_ms, received=event.received_count,
                        expected=event.expected_count, reason=reason)
        await self._event_bus.publish(event)
        log.debug("candle_aggregator.bar_closed", symbol=key.symbol, timeframe=key.timeframe,
                  reason=reason, received=bar.received, expected=bar.expected_count,
                  quality=event.quality.value, open=str(event.open), close=str(event.close),
                  volume=str(event.volume))

    @property
    def forming_bar_count(self) -> int:
        return len(self._bars)

    async def evict_stale(self, now_ms: int | None = None) -> int:
        """Emit expired partial bars as INCOMPLETE/UNKNOWN, never verified."""
        now = now_ms if now_ms is not None else int(time.time() * 1000)
        count = await self._finalize_ready(now)
        if count:
            log.info("candle_aggregator.eviction_swept", evicted=count, remaining=len(self._bars))
        return count
