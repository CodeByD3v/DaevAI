"""
WebSocket manager for Binance USDT-M Futures market data streams.

Implements auto-reconnecting, multiplexed WebSocket connections per
ARCHITECTURE.md §5.1. Handles stream subscription, message parsing,
and event publishing through the EventBus.

Binance limits:
  - Max 200 streams per single WebSocket connection
  - We use a conservative batch size of 60 streams per connection
    to leave headroom for dynamic subscriptions

Combined stream URL format (checked 2026-07-15):
  wss://{base}/market/stream?streams={stream1}/{stream2}/...

The `/market` path segment is mandatory, not cosmetic. Binance split
its WebSocket base URL into routed /public, /market, and /private
entry points; the old unrouted `/stream?streams=...` format was
decommissioned 2026-04-23. `aggTrade` and `kline_<interval>` -- the
only streams this manager subscribes to -- both fall under the
`/market` category. See:
https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams/Important-WebSocket-Change-Notice
If a future stream type is added that belongs to /public (e.g. book
depth) or /private (user data / listenKey), it needs its own routed
connection rather than being combined into this one.

Message envelope (combined streams):
  {"stream": "btcusdt@aggTrade", "data": {...}}
"""

from __future__ import annotations

import asyncio
import random
import time
from decimal import Decimal, InvalidOperation
from typing import Any

import websockets
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from core.events import Publisher
from core.health import HealthStatus
from core.logging import get_logger
from market.events import (
    CandleClosedEvent,
    CandleProvenance,
    CandleQuality,
    CandleUpdateEvent,
    LiquidationEvent,
    MarketTickEvent,
    MarkPriceUpdateEvent,
    StreamGapEvent,
)

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Testnet domain checked 2026-07-15 against Binance's official docs
# (see module docstring for the source). Mainnet's /public /market
# /private routing split is confirmed current and mandatory. Testnet
# almost certainly mirrors the same backend routing (it's the same
# server code, different account/data), but Binance's testnet-specific
# docs don't spell that out as explicitly as the mainnet notice does --
# if testnet connections fail immediately after a fix here, this
# constant is the first thing to re-verify against
# https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
_BASE_URL_TESTNET = "wss://fstream.binancefuture.com"
_BASE_URL_MAINNET = "wss://fstream.binance.com"

# Binance allows up to 200 streams per connection.  We use 60 as a
# conservative default so that dynamic subscribes rarely require a new
# connection.
_MAX_STREAMS_PER_CONNECTION = 60

# Reconnection back-off parameters
_BACKOFF_BASE_S = 1.0
_BACKOFF_MAX_S = 60.0
_BACKOFF_MULTIPLIER = 2.0
_JITTER_FACTOR = 0.5  # ±50 % jitter

# A group can be "connected" (open socket) while delivering zero real
# data -- this is exactly the failure mode Binance's legacy WebSocket
# URL decommissioning caused: the handshake succeeds, but /market
# category streams (aggTrade, kline) silently stop being pushed. 3
# minutes is long enough that even a single symbol in a 60-symbol
# group should have seen at least one aggTrade under normal conditions,
# so a group exceeding this without any message is treated as
# non-functional even though its socket is technically still open.
_STALE_DATA_THRESHOLD_S = 180.0

_FIXED_INTERVAL_MS = {
    "1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000,
    "30m": 1_800_000, "1h": 3_600_000, "2h": 7_200_000,
    "4h": 14_400_000, "6h": 21_600_000, "8h": 28_800_000,
    "12h": 43_200_000, "1d": 86_400_000,
}


class _StreamGapTracker:
    """Small per-connection gap recorder shared by the existing streams."""

    def __init__(self, event_bus: Publisher, connection_id: str, streams: tuple[str, ...]) -> None:
        self._event_bus = event_bus
        self.connection_id = connection_id
        self.streams = streams
        self.started_ms: int | None = None
        self.reason = ""
        self.recorded = 0
        self.kline_symbols: tuple[str, ...] = ()
        self.affected_symbols: set[str] = set()

    def open(self, reason: str) -> None:
        self.affected_symbols.update(self.kline_symbols)
        if self.started_ms is None:
            self.started_ms = int(time.time() * 1000)
            self.reason = reason[:200]

    async def close(self) -> None:
        if self.started_ms is None:
            return
        ended_ms = int(time.time() * 1000)
        started_ms, reason = self.started_ms, self.reason
        affected_symbols = tuple(sorted(self.affected_symbols))
        self.affected_symbols.clear()
        self.started_ms = None
        self.reason = ""
        for stream in self.streams:
            recoverable = stream == "kline_1m"
            # Reconnection closes the outage window; it does not prove that
            # lost klines were reconstructed. Startup/manual reconciliation
            # must explicitly advance this record later.
            status = "UNRESOLVED" if recoverable else "NOT_RECOVERABLE"
            try:
                await self._event_bus.publish(StreamGapEvent(
                    stream=stream,
                    connection_id=self.connection_id,
                    started_ms=started_ms,
                    ended_ms=ended_ms,
                    reason=reason,
                    recoverable=recoverable,
                    recovery_status=status,
                    affected_symbols=affected_symbols if recoverable else (),
                    timestamp_ms=ended_ms,
                ))
                self.recorded += 1
            except Exception:
                logger.exception("websocket.gap_publish_failed", stream=stream,
                                 connection_id=self.connection_id)

# The all-symbols Mark Price array stream -- ONE stream covering every
# symbol, pushed by Binance itself every 3s by default (the faster
# "@1s" variant also exists but isn't needed here; margin/liquidation
# risk monitoring doesn't need sub-3-second mark price resolution, and
# this project isn't doing HFT). Deliberately NOT folded into the
# per-symbol aggTrade/kline_1m stream batching (_MAX_STREAMS_PER_CONNECTION
# groups, see _ConnectionGroup): it is not symbol-scoped the way those
# are (one fixed stream name, not "symbol@suffix"), and its envelope's
# `data` field is a JSON ARRAY of per-symbol objects, not a single
# object -- _ConnectionGroup._handle_message()'s dispatch assumes a
# single dict and would need real surgery to handle both shapes safely.
# Handled by its own small, independent connection (_MarkPriceStream)
# instead, so this addition can't interact with or destabilize the
# already-hardened per-symbol subscribe/unsubscribe/group logic (that
# logic has a real history of subtle bugs in this project -- see
# docs/ROADMAP.md's Phase 1 bug list).
_MARK_PRICE_ARR_STREAM = "!markPrice@arr"


def _backoff_delay(attempt: int) -> float:
    """Compute exponential back-off delay with jitter."""
    delay = min(_BACKOFF_BASE_S * (_BACKOFF_MULTIPLIER ** attempt), _BACKOFF_MAX_S)
    jitter = delay * _JITTER_FACTOR * (2 * random.random() - 1)
    return max(0.1, delay + jitter)


def _group_is_stale(g: _ConnectionGroup, now: float) -> bool:
    """A group is "stale" if its socket is connected but it hasn't
    delivered a single message within _STALE_DATA_THRESHOLD_S. This
    distinction matters: a real production run showed all 20
    connection groups reporting `connected=True` while the underlying
    stream had silently stopped delivering data (Binance decommissioned
    the legacy unrouted WebSocket URL -- see the module docstring).
    Connection status alone is not the same as the connection actually
    working. Shared by connection_details() (reporting) and
    WebSocketManager.reconnect_stale_groups() (remediation) so the two
    can never disagree about what "stale" means.
    """
    if not g.is_connected:
        return False  # disconnected is its own, separate signal
    if g.last_message_ts == 0:
        # Never received anything since connecting. Only flag as stale
        # once past the threshold -- a group that connected 10 seconds
        # ago and hasn't spoken yet is normal, not stale.
        return (now - g.connected_at) > _STALE_DATA_THRESHOLD_S
    return (now - g.last_message_ts) > _STALE_DATA_THRESHOLD_S


# ---------------------------------------------------------------------------
# Connection group – one per WebSocket connection
# ---------------------------------------------------------------------------

class _ConnectionGroup:
    """Manages a single WebSocket connection serving a batch of streams."""

    __slots__ = (
        "_base_url",
        "_connected",
        "_connected_at",
        "_consecutive_failures",
        "_event_bus",
        "_gap_tracker",
        "_group_id",
        "_last_message_ts",
        "_stop_event",
        "_streams",
        "_task",
    )

    def __init__(
        self,
        group_id: int,
        base_url: str,
        streams: list[str],
        event_bus: Publisher,
    ) -> None:
        self._group_id = group_id
        self._base_url = base_url
        self._streams = list(streams)
        self._event_bus = event_bus
        categories: list[str] = []
        if any("@aggTrade" in name for name in streams):
            categories.append("aggTrade")
        if any("@kline_1m" in name for name in streams):
            categories.append("kline_1m")
        self._gap_tracker = _StreamGapTracker(event_bus, f"group-{group_id}", tuple(categories))
        self._gap_tracker.kline_symbols = tuple(
            name.split("@", 1)[0].upper() for name in streams if name.endswith("@kline_1m")
        )
        self._task: asyncio.Task[None] | None = None
        self._connected = False
        self._connected_at: float = 0.0
        self._consecutive_failures = 0
        self._stop_event = asyncio.Event()
        self._last_message_ts: float = 0.0

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        """Spawn the connection task."""
        self._stop_event.clear()
        self._task = asyncio.create_task(
            self._run_loop(), name=f"ws-group-{self._group_id}"
        )
        logger.info(
            "connection_group.started",
            group_id=self._group_id,
            stream_count=len(self._streams),
        )

    async def stop(self, *, record_unresolved_gap: bool = False) -> None:
        """Signal the loop to stop and wait for the task to finish."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._connected = False
        if record_unresolved_gap:
            await self._gap_tracker.close()
        logger.info("connection_group.stopped", group_id=self._group_id)

    async def force_reconnect(self, reason: str = "stale_no_data") -> None:
        """Forcibly close and restart this group's connection, even
        though the socket itself hasn't signalled any problem.

        Two callers, two different reasons:
        - WebSocketManager's stale-group watchdog (reconnect_stale_groups()):
          "connected, socket healthy, yet Binance has silently stopped
          pushing data" (see module docstring; this is exactly what
          happened in a real production run) never raises any
          exception for _run_loop's existing retry logic to catch.
        - remove_streams(): a symbol was unsubscribed and the only way
          to actually stop receiving its stream is to reconnect with a
          URL that no longer includes it (see remove_streams()'s
          docstring for why).

        Implemented as stop() + start() rather than trying to interrupt
        just the inner `async with websockets.connect(...)` block in
        place -- reuses the existing, already-tested lifecycle methods
        instead of adding new mid-loop cancellation signalling.
        """
        logger.warning(
            "ws.force_reconnect",
            group_id=self._group_id,
            reason=reason,
        )
        self._gap_tracker.open(reason)
        await self.stop()
        self.start()

    async def remove_streams(self, stream_names: set[str]) -> set[str]:
        """Remove the given stream names from this group and force a
        reconnect so the change actually takes effect.

        Binance's combined-stream URL format bakes the stream list in
        at connection time (see module docstring) -- there is no way to
        drop a single stream from an already-open connection the way
        Binance's separate JSON SUBSCRIBE/UNSUBSCRIBE protocol would
        allow (this project doesn't implement that protocol; it uses
        the combined-stream URL method exclusively). The only way to
        actually stop receiving a stream is to reconnect with a URL
        that no longer includes it.

        Used by WebSocketManager.unsubscribe() when a symbol is
        delisted (see MarketService._refresh_symbols()).

        Returns the subset of `stream_names` that were actually present
        in this group and removed (may be smaller than the input if
        some were already absent).
        """
        actually_removed = set(self._streams) & stream_names
        if not actually_removed:
            return set()

        self._streams = [s for s in self._streams if s not in stream_names]
        self._gap_tracker.kline_symbols = tuple(
            name.split("@", 1)[0].upper() for name in self._streams if name.endswith("@kline_1m")
        )

        if self._streams:
            await self.force_reconnect(reason="streams_unsubscribed")
        else:
            # Nothing left in this group -- no point reconnecting for
            # zero streams, just stop it so it doesn't hold an open
            # connection for nothing.
            await self.stop()

        logger.info(
            "ws.streams_removed",
            group_id=self._group_id,
            removed_count=len(actually_removed),
            remaining_count=len(self._streams),
        )
        return actually_removed

    # -- properties ----------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def group_id(self) -> int:
        return self._group_id

    @property
    def streams(self) -> tuple[str, ...]:
        """Read-only view of this group's current stream list. Used by
        WebSocketManager.unsubscribe() to find which group(s) hold a
        given symbol's streams."""
        return tuple(self._streams)

    @property
    def connected_at(self) -> float:
        return self._connected_at

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    @property
    def stream_count(self) -> int:
        return len(self._streams)

    @property
    def last_message_ts(self) -> float:
        return self._last_message_ts

    # -- internal ------------------------------------------------------------

    def _build_url(self) -> str:
        joined = "/".join(self._streams)
        # /market is mandatory for aggTrade/kline streams -- see module
        # docstring. Every stream this manager subscribes to falls under
        # /market; if that ever stops being true (e.g. a /public depth
        # stream gets added to the same group), this needs to route
        # per-stream instead of using one fixed path for the whole group.
        return f"{self._base_url}/market/stream?streams={joined}"

    async def _run_loop(self) -> None:
        """Reconnecting event loop for this connection group."""
        attempt = 0
        while not self._stop_event.is_set():
            url = self._build_url()
            try:
                logger.info(
                    "ws.connecting",
                    group_id=self._group_id,
                    attempt=attempt,
                    url_length=len(url),
                    stream_count=len(self._streams),
                )
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_size=2**22,  # 4 MiB – generous for market data
                ) as ws:
                    self._connected = True
                    self._connected_at = time.monotonic()
                    self._consecutive_failures = 0
                    attempt = 0
                    logger.info(
                        "ws.connected",
                        group_id=self._group_id,
                        stream_count=len(self._streams),
                    )
                    await self._gap_tracker.close()
                    await self._read_loop(ws)
                if not self._stop_event.is_set():
                    self._connected = False
                    self._gap_tracker.open("closed by server")
                    self._consecutive_failures += 1
                    delay = _backoff_delay(attempt)
                    attempt += 1
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                        break
                    except TimeoutError:
                        continue

            except asyncio.CancelledError:
                logger.debug("ws.cancelled", group_id=self._group_id)
                raise

            except (ConnectionClosed, ConnectionError, TimeoutError) as exc:
                self._connected = False
                self._gap_tracker.open(str(exc) or type(exc).__name__)
                self._consecutive_failures += 1
                delay = _backoff_delay(attempt)
                logger.warning(
                    "ws.disconnected",
                    group_id=self._group_id,
                    error=str(exc),
                    consecutive_failures=self._consecutive_failures,
                    reconnect_delay_s=round(delay, 2),
                )
                attempt += 1
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(), timeout=delay
                    )
                    # stop_event was set during wait → exit
                    break
                except TimeoutError:
                    # Delay elapsed, retry
                    continue

            except Exception:
                self._connected = False
                self._gap_tracker.open("unexpected websocket error")
                self._consecutive_failures += 1
                delay = _backoff_delay(attempt)
                logger.exception(
                    "ws.unexpected_error",
                    group_id=self._group_id,
                    consecutive_failures=self._consecutive_failures,
                    reconnect_delay_s=round(delay, 2),
                )
                attempt += 1
                try:
                    await asyncio.wait_for(
                        self._stop_event.wait(), timeout=delay
                    )
                    break
                except TimeoutError:
                    continue

        self._connected = False

    async def _read_loop(self, ws: ClientConnection) -> None:
        """Read messages until the connection drops or stop is signalled.

        Type note: websockets.connect() in this project's installed
        version (16.x) uses the modern websockets.asyncio.client API,
        which yields a ClientConnection -- not the legacy
        WebSocketClientProtocol this parameter was previously (and
        incorrectly) annotated as. The old annotation worked at runtime
        only because both types are async-iterable (duck typing), but it
        actively misdescribed what's actually passed in, and relied on a
        deprecated top-level alias. See websockets' own migration notes
        if this project ever needs to support both the legacy and
        asyncio client APIs simultaneously.
        """
        async for raw_msg in ws:
            if self._stop_event.is_set():
                break
            self._last_message_ts = time.monotonic()
            try:
                await self._handle_message(raw_msg)
            except Exception:
                # Never let a single bad message kill the connection
                logger.exception(
                    "ws.message_handler_error",
                    group_id=self._group_id,
                    raw_message=raw_msg[:500] if isinstance(raw_msg, str) else "<bytes>",
                )

    async def _handle_message(self, raw: str | bytes) -> None:
        """Parse the combined-stream envelope and dispatch."""
        import json

        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")

        envelope: dict[str, Any] = json.loads(raw)
        stream_name: str | None = envelope.get("stream")
        data: dict[str, Any] | None = envelope.get("data")

        if stream_name is None or data is None:
            logger.debug("ws.unknown_envelope", keys=list(envelope.keys()))
            return

        if "@aggTrade" in stream_name:
            await self._parse_agg_trade(data)
        elif "@kline_" in stream_name:
            await self._parse_kline(data, stream_name)
        else:
            logger.debug("ws.unhandled_stream", stream=stream_name)

    # -- parsers -------------------------------------------------------------

    async def _parse_agg_trade(self, data: dict[str, Any]) -> None:
        """Parse aggTrade payload into a MarketTickEvent."""
        try:
            event = MarketTickEvent(
                symbol=str(data["s"]),
                price=Decimal(str(data["p"])),
                quantity=Decimal(str(data["q"])),
                is_buyer_maker=bool(data["m"]),
                trade_id=int(data["a"]),
                timestamp_ms=int(data["T"]),
            )
        except (KeyError, InvalidOperation, ValueError, TypeError) as exc:
            logger.warning(
                "ws.agg_trade_parse_error",
                error=str(exc),
                data_keys=list(data.keys()),
            )
            return
        await self._event_bus.publish(event)

    async def _parse_kline(self, data: dict[str, Any], stream_name: str) -> None:
        """Parse kline payload into CandleUpdateEvent or CandleClosedEvent."""
        try:
            k: dict[str, Any] = data["k"]
            is_closed = bool(k["x"])
            timeframe = str(k["i"])
            open_time_ms = int(k["t"])
            interval_ms = _FIXED_INTERVAL_MS.get(timeframe)
            aligned = interval_ms is not None and open_time_ms >= 0 and open_time_ms % interval_ms == 0
            candle_fields: dict[str, Any] = {
                "symbol": str(data["s"]),
                "timeframe": timeframe,
                "open_time_ms": open_time_ms,
                "open": Decimal(str(k["o"])),
                "high": Decimal(str(k["h"])),
                "low": Decimal(str(k["l"])),
                "close": Decimal(str(k["c"])),
                "volume": Decimal(str(k["v"])),
                "quote_volume": Decimal(str(k["q"])),
                "trade_count": int(k["n"]),
                # "V" / "Q": taker buy base / quote volume. Absent -> unknown.
                "taker_buy_volume": Decimal(str(k["V"])) if "V" in k else None,
                "taker_buy_quote_volume": Decimal(str(k["Q"])) if "Q" in k else None,
                "timestamp_ms": int(data["E"]),
            }
            event: CandleClosedEvent | CandleUpdateEvent
            if is_closed:
                event = CandleClosedEvent(
                    **candle_fields,
                    quality=CandleQuality.COMPLETE if aligned else CandleQuality.UNKNOWN,
                    expected_count=1 if timeframe == "1m" else None,
                    received_count=1 if timeframe == "1m" else None,
                    provenance=CandleProvenance.WEBSOCKET,
                )
            else:
                event = CandleUpdateEvent(**candle_fields)
        except (KeyError, InvalidOperation, ValueError, TypeError) as exc:
            logger.warning(
                "ws.kline_parse_error",
                error=str(exc),
                stream=stream_name,
                data_keys=list(data.keys()),
            )
            return
        await self._event_bus.publish(event)


# ---------------------------------------------------------------------------
# Mark Price array stream – single dedicated connection, not grouped
# ---------------------------------------------------------------------------

class _MarkPriceStream:
    """Dedicated connection to Binance's all-symbols Mark Price array
    stream (``!markPrice@arr``). See the module-level comment on
    ``_MARK_PRICE_ARR_STREAM`` for why this is its own small class
    rather than another stream folded into ``_ConnectionGroup``.

    Structurally this mirrors ``_ConnectionGroup``'s reconnect loop
    (same backoff helper, same "stop event + cancel + await" shutdown
    pattern) but is deliberately simpler: exactly one stream, no
    subscribe/unsubscribe, no multi-connection batching.

    ROUTING CAVEAT (unverified, flagged honestly rather than silently
    assumed): this uses the same ``/market`` routed path as
    aggTrade/kline (see _ConnectionGroup._build_url's docstring for why
    that path is mandatory for those streams). Binance's 2026-04-23
    routing split documents aggTrade/kline under ``/market`` explicitly;
    it does not equally explicitly confirm the Mark Price array stream
    uses the same category rather than ``/public``. This sandbox has no
    network path to Binance to verify live. **Run
    tools/smoke_test_binance.py (or watch this stream's health on a
    real testnet run) before trusting this path** -- if it never
    connects or never receives data, try ``/public/stream?streams=...``
    first, before assuming anything else is wrong.
    """

    __slots__ = (
        "_base_url",
        "_connected",
        "_connected_at",
        "_consecutive_failures",
        "_event_bus",
        "_gap_tracker",
        "_last_message_ts",
        "_last_valid_mark_ts",
        "_stop_event",
        "_task",
    )

    def __init__(self, base_url: str, event_bus: Publisher) -> None:
        self._base_url = base_url
        self._event_bus = event_bus
        self._gap_tracker = _StreamGapTracker(event_bus, "mark-price-array", ("mark_price",))
        self._task: asyncio.Task[None] | None = None
        self._connected = False
        self._connected_at: float = 0.0
        self._consecutive_failures = 0
        self._stop_event = asyncio.Event()
        self._last_message_ts: float = 0.0
        self._last_valid_mark_ts: float = 0.0

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._last_valid_mark_ts = 0.0
        self._task = asyncio.create_task(self._run_loop(), name="ws-mark-price-arr")
        logger.info("mark_price_stream.started")

    async def stop(self, *, record_unresolved_gap: bool = False) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._connected = False
        if record_unresolved_gap:
            await self._gap_tracker.close()
        logger.info("mark_price_stream.stopped")

    async def force_reconnect(self, reason: str = "stale_no_data") -> None:
        """Close and restart the connection even though the socket never
        signalled a problem -- the same "connected but silent" failure
        _ConnectionGroup.force_reconnect() exists for. Called by
        WebSocketManager.reconnect_stale_groups(). stop() + start()
        rather than interrupting the inner connect block in place, for
        the same reason as _ConnectionGroup: reuses the already-tested
        lifecycle methods."""
        logger.warning("mark_price_stream.force_reconnect", reason=reason)
        self._gap_tracker.open(reason)
        await self.stop()
        self.start()

    # -- properties ----------------------------------------------------------

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def connected_at(self) -> float:
        return self._connected_at

    @property
    def last_message_ts(self) -> float:
        return self._last_message_ts

    @property
    def consecutive_failures(self) -> int:
        return self._consecutive_failures

    def health(self) -> HealthStatus:
        """Standalone health, not folded into WebSocketManager.health()'s
        existing per-symbol-group rollup -- see WebSocketManager's
        comment on why that aggregation is kept separate. Surfaced at
        MarketService level instead (see market_service.py health())."""
        if not self._connected:
            return HealthStatus(name="mark_price_stream", healthy=False, detail="not connected")
        if _stream_is_stale(self, time.monotonic()):
            return HealthStatus(name="mark_price_stream", healthy=False, detail="connected but stale (no data)")
        if not self._last_valid_mark_ts or time.monotonic() - self._last_valid_mark_ts > 15:
            return HealthStatus(name="mark_price_stream", healthy=False, detail="no current valid mark observations")
        return HealthStatus(name="mark_price_stream", healthy=True)

    # -- internal ------------------------------------------------------------

    def _build_url(self) -> str:
        return f"{self._base_url}/market/stream?streams={_MARK_PRICE_ARR_STREAM}"

    async def _run_loop(self) -> None:
        """Reconnecting event loop -- same shape as
        _ConnectionGroup._run_loop(), see that method for the reasoning
        behind each branch; not shared code because the two loops
        operate on different state (no `_streams` list to rebuild a URL
        from here, always the one fixed stream name)."""
        attempt = 0
        while not self._stop_event.is_set():
            url = self._build_url()
            try:
                logger.info("mark_price_stream.connecting", attempt=attempt)
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_size=2**22,
                ) as ws:
                    self._connected = True
                    self._connected_at = time.monotonic()
                    self._last_valid_mark_ts = 0.0
                    self._consecutive_failures = 0
                    attempt = 0
                    logger.info("mark_price_stream.connected")
                    await self._gap_tracker.close()
                    await self._read_loop(ws)
                if not self._stop_event.is_set():
                    self._connected = False
                    self._gap_tracker.open("closed by server")
                    self._consecutive_failures += 1
                    delay = _backoff_delay(attempt)
                    attempt += 1
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                        break
                    except TimeoutError:
                        continue

            except asyncio.CancelledError:
                logger.debug("mark_price_stream.cancelled")
                raise

            except (ConnectionClosed, ConnectionError, TimeoutError) as exc:
                self._connected = False
                self._gap_tracker.open(str(exc) or type(exc).__name__)
                self._consecutive_failures += 1
                delay = _backoff_delay(attempt)
                logger.warning(
                    "mark_price_stream.disconnected",
                    error=str(exc),
                    consecutive_failures=self._consecutive_failures,
                    reconnect_delay_s=round(delay, 2),
                )
                attempt += 1
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                    break
                except TimeoutError:
                    continue

            except Exception:
                self._connected = False
                self._gap_tracker.open("unexpected websocket error")
                self._consecutive_failures += 1
                delay = _backoff_delay(attempt)
                logger.exception(
                    "mark_price_stream.unexpected_error",
                    consecutive_failures=self._consecutive_failures,
                    reconnect_delay_s=round(delay, 2),
                )
                attempt += 1
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                    break
                except TimeoutError:
                    continue

        self._connected = False

    async def _read_loop(self, ws: ClientConnection) -> None:
        async for raw_msg in ws:
            if self._stop_event.is_set():
                break
            self._last_message_ts = time.monotonic()
            try:
                await self._handle_message(raw_msg)
            except Exception:
                logger.exception(
                    "mark_price_stream.message_handler_error",
                    raw_message=raw_msg[:500] if isinstance(raw_msg, str) else "<bytes>",
                )

    async def _handle_message(self, raw: str | bytes) -> None:
        """Parse the array-stream envelope. Unlike _ConnectionGroup's
        per-symbol streams, `data` here is a LIST of per-symbol
        objects, not a single object -- this is the one structural
        difference that rules out reusing _ConnectionGroup's dispatch
        directly (see module-level comment on _MARK_PRICE_ARR_STREAM)."""
        import json

        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")

        envelope: dict[str, Any] = json.loads(raw)
        data = envelope.get("data")

        if not isinstance(data, list):
            logger.debug("mark_price_stream.unknown_envelope", keys=list(envelope.keys()))
            return

        published = 0
        for entry in data:
            if await self._parse_entry(entry):
                published += 1
        logger.debug("mark_price_stream.published", count=published, total=len(data))

    async def _parse_entry(self, entry: dict[str, Any]) -> bool:
        """Parse one symbol's entry from the array payload into a
        MarkPriceUpdateEvent. Field names per Binance's markPriceUpdate
        payload: `s` symbol, `p` mark price, `i` index price, `P`
        estimated settle price (delivery contracts; perpetuals send
        this too, typically equal to mark price), `E` event time.
        Defaults mirror market_service.py's REST-side extraction of the
        same three price fields from `/fapi/v1/premiumIndex` -- same
        tolerance for a missing/malformed field on one entry not
        aborting the rest of the array."""
        try:
            event = MarkPriceUpdateEvent(
                symbol=str(entry["s"]),
                mark_price=Decimal(str(entry["p"])),
                index_price=Decimal(str(entry.get("i", "0"))),
                estimated_settle_price=Decimal(str(entry.get("P", "0"))),
                timestamp_ms=int(entry.get("E", 0)),
            )
        except (KeyError, InvalidOperation, ValueError, TypeError) as exc:
            logger.warning(
                "mark_price_stream.entry_parse_error",
                error=str(exc),
                entry_keys=list(entry.keys()) if isinstance(entry, dict) else "<non-dict-entry>",
            )
            return False
        if (not event.symbol or not event.mark_price.is_finite() or event.mark_price <= 0
                or not 0 <= int(time.time() * 1000) - event.timestamp_ms <= 15_000):
            return False
        self._last_valid_mark_ts = time.monotonic()
        await self._event_bus.publish(event)
        return True


# ---------------------------------------------------------------------------
# Liquidation stream -- one dedicated connection (``!forceOrder@arr``)
# ---------------------------------------------------------------------------

_LIQUIDATION_STREAM = "!forceOrder@arr"
_LIQUIDATION_GAP_NAME = "liquidations"  # value of stream_gaps.stream


class _LiquidationStream:
    """Dedicated connection to the all-symbols forced-liquidation stream.

    Same reconnect shape as ``_MarkPriceStream`` (deliberately a separate
    small class rather than a refactor of that verified one), with two
    differences:

    * ``data`` is a SINGLE object ``{"e": "forceOrder", "E": ..., "o":
      {...}}``, not an array, even though the stream name ends in ``@arr``.
    * Silence is normal -- Binance sends nothing when no liquidation
      happens -- so there is no staleness-based reconnect; a dead socket
      is caught by the websocket ping/pong instead.

    Binance pushes only the latest liquidation per symbol per 1000 ms, so
    this feed is a lower bound on forced selling/buying, not a full tape.
    Routing: ``/market`` (confirmed in Binance's stream docs; check with
    tools/smoke_test_binance.py).
    """

    def __init__(self, base_url: str, event_bus: Publisher) -> None:
        self._base_url = base_url
        self._event_bus = event_bus
        self._connection_id = "liquidation-array"
        self._task: asyncio.Task[None] | None = None
        self._connected = False
        self._consecutive_failures = 0
        self._stop_event = asyncio.Event()
        self.published_count = 0
        # Disconnect bookkeeping: the open gap, if any (see _open_gap /
        # _close_gap). Binance never replays liquidations, so every
        # disconnected period is recorded as a StreamGapEvent.
        self._gap_started_ms: int | None = None
        self._gap_reason = ""
        self.gaps_recorded = 0

    def start(self) -> None:
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="ws-liquidations")
        logger.info("liquidation_stream.started")

    async def stop(self, *, record_unresolved_gap: bool = False) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._connected = False
        if record_unresolved_gap:
            await self._close_gap()
        logger.info(
            "liquidation_stream.stopped",
            published=self.published_count, gaps=self.gaps_recorded,
        )

    @property
    def is_connected(self) -> bool:
        return self._connected

    def health(self) -> HealthStatus:
        if not self._connected:
            return HealthStatus(name="liquidation_stream", healthy=False, detail="not connected")
        return HealthStatus(name="liquidation_stream", healthy=True)

    def _build_url(self) -> str:
        return f"{self._base_url}/market/stream?streams={_LIQUIDATION_STREAM}"

    async def _run_loop(self) -> None:
        attempt = 0
        while not self._stop_event.is_set():
            try:
                logger.info("liquidation_stream.connecting", attempt=attempt)
                async with websockets.connect(
                    self._build_url(), ping_interval=20, ping_timeout=20,
                    close_timeout=10, max_size=2**22,
                ) as ws:
                    self._connected = True
                    self._consecutive_failures = 0
                    attempt = 0
                    logger.info("liquidation_stream.connected")
                    await self._close_gap()
                    await self._read_loop(ws)
                # The server ended the stream without an error (a normal
                # close). Reconnect, and record the gap.
                if not self._stop_event.is_set():
                    self._connected = False
                    self._open_gap("closed by server")
                    self._consecutive_failures += 1
                    delay = _backoff_delay(attempt)
                    attempt += 1
                    try:
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                        break
                    except TimeoutError:
                        continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - reconnect on anything
                self._connected = False
                self._open_gap(str(exc) or type(exc).__name__)
                self._consecutive_failures += 1
                delay = _backoff_delay(attempt)
                logger.warning(
                    "liquidation_stream.disconnected", error=str(exc),
                    consecutive_failures=self._consecutive_failures,
                    reconnect_delay_s=round(delay, 2),
                )
                attempt += 1
                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
                    break
                except TimeoutError:
                    continue
        self._connected = False

    def _open_gap(self, reason: str) -> None:
        """Note that the stream is down. Only the first call of an outage
        counts, so repeated failed reconnects extend one gap."""
        if self._gap_started_ms is None:
            self._gap_started_ms = int(time.time() * 1000)
            self._gap_reason = reason[:200]

    async def _close_gap(self) -> None:
        """The stream is connected again: publish the gap that just ended.
        Never raises -- losing a gap record must not break the stream."""
        started = self._gap_started_ms
        if started is None:
            return
        ended = int(time.time() * 1000)
        reason = self._gap_reason
        self._gap_started_ms = None
        self._gap_reason = ""
        try:
            await self._event_bus.publish(
                StreamGapEvent(
                    stream=_LIQUIDATION_GAP_NAME, started_ms=started, ended_ms=ended,
                    reason=reason, connection_id=self._connection_id, recoverable=False,
                    recovery_status="NOT_RECOVERABLE", timestamp_ms=ended,
                )
            )
            self.gaps_recorded += 1
            logger.warning(
                "liquidation_stream.gap", duration_s=round((ended - started) / 1000, 1), reason=reason,
            )
        except Exception:
            logger.exception("liquidation_stream.gap_publish_failed")

    async def _read_loop(self, ws: ClientConnection) -> None:
        async for raw_msg in ws:
            if self._stop_event.is_set():
                break
            try:
                await self._handle_message(raw_msg)
            except Exception:
                logger.exception(
                    "liquidation_stream.message_handler_error",
                    raw_message=raw_msg[:500] if isinstance(raw_msg, str) else "<bytes>",
                )

    async def _handle_message(self, raw: str | bytes) -> None:
        import json

        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        envelope: dict[str, Any] = json.loads(raw)
        data = envelope.get("data", envelope)  # combined-stream envelope or a bare payload
        if not isinstance(data, dict) or data.get("e") != "forceOrder":
            logger.debug("liquidation_stream.unknown_message", keys=list(envelope.keys()))
            return
        await self._parse_order(data)

    async def _parse_order(self, data: dict[str, Any]) -> bool:
        """``o`` fields per Binance: s symbol, S side, o order type, f
        time in force, q original qty, p price (bankruptcy), ap average
        price, X status, l last filled qty, z accumulated qty, T trade
        time. A malformed message is logged and skipped."""
        try:
            o = data["o"]
            event = LiquidationEvent(
                symbol=str(o["s"]),
                side=str(o["S"]),
                order_type=str(o.get("o", "")),
                time_in_force=str(o.get("f", "")),
                quantity=Decimal(str(o["q"])),
                price=Decimal(str(o.get("p", "0"))),
                avg_price=Decimal(str(o.get("ap", "0"))),
                status=str(o.get("X", "")),
                last_filled_qty=Decimal(str(o.get("l", "0"))),
                filled_qty=Decimal(str(o.get("z", "0"))),
                trade_time_ms=int(o["T"]),
                timestamp_ms=int(data.get("E", o["T"])),
            )
        except (KeyError, InvalidOperation, ValueError, TypeError) as exc:
            logger.warning("liquidation_stream.parse_error", error=str(exc))
            return False
        await self._event_bus.publish(event)
        self.published_count += 1
        return True


def _stream_is_stale(stream: _MarkPriceStream, now: float) -> bool:
    """Same staleness definition as _group_is_stale(), applied to the
    single mark-price stream instead of a per-symbol connection group."""
    if not stream.is_connected:
        return False
    if stream.last_message_ts == 0:
        return (now - stream.connected_at) > _STALE_DATA_THRESHOLD_S
    return (now - stream.last_message_ts) > _STALE_DATA_THRESHOLD_S


# ---------------------------------------------------------------------------
# WebSocketManager — public API
# ---------------------------------------------------------------------------

class WebSocketManager:
    """Auto-reconnecting WebSocket manager for Binance Futures streams.

    Implements the Service lifecycle protocol (``start``, ``stop``,
    ``health``, ``ready``).

    Usage::

        mgr = WebSocketManager(event_bus, testnet=True)
        mgr.subscribe(["BTCUSDT", "ETHUSDT"], ["aggTrade", "kline_1m"])
        await mgr.start()
        ...
        await mgr.stop()
    """

    def __init__(
        self, event_bus: Publisher, testnet: bool = True, collect_liquidations: bool = True,
    ) -> None:
        self._event_bus = event_bus
        self._testnet = testnet
        self._base_url = _BASE_URL_TESTNET if testnet else _BASE_URL_MAINNET

        # Pending stream names awaiting connection (set for dedup)
        self._pending_streams: set[str] = set()

        # Active connection groups
        self._groups: list[_ConnectionGroup] = []

        # Guards mutation of _pending_streams and _groups
        self._lock = asyncio.Lock()

        self._running = False

        # Dedicated, independent connection for the all-symbols Mark
        # Price array stream -- NOT part of _groups/_pending_streams,
        # see _MARK_PRICE_ARR_STREAM's module-level comment for why.
        self._mark_price_stream = _MarkPriceStream(self._base_url, event_bus)
        # Optional, also independent of the per-symbol groups. None when
        # COLLECT_LIQUIDATIONS=false.
        self._liquidation_stream: _LiquidationStream | None = (
            _LiquidationStream(self._base_url, event_bus) if collect_liquidations else None
        )

        logger.info(
            "websocket_manager.init",
            testnet=testnet,
            base_url=self._base_url,
        )

    # -- subscription --------------------------------------------------------

    async def subscribe(
        self,
        symbols: list[str],
        streams: list[str],
    ) -> None:
        """Register symbol streams.

        Parameters
        ----------
        symbols:
            List of trading pair symbols (e.g. ``["BTCUSDT", "ETHUSDT"]``).
        streams:
            List of stream suffixes (e.g. ``["aggTrade", "kline_1m"]``).

        Can be called before ``start()`` or dynamically while running.
        Dynamic calls will spawn additional connection groups as needed.
        """
        new_stream_names: list[str] = []
        async with self._lock:
            for sym in symbols:
                sym_lower = sym.lower()
                for suffix in streams:
                    stream_name = f"{sym_lower}@{suffix}"
                    if stream_name not in self._pending_streams:
                        self._pending_streams.add(stream_name)
                        new_stream_names.append(stream_name)

        logger.info(
            "websocket_manager.subscribe",
            new_streams=len(new_stream_names),
            total_pending=len(self._pending_streams),
            symbols=symbols,
            suffixes=streams,
        )

        # If already running, immediately spin up groups for the new streams
        if self._running and new_stream_names:
            await self._spawn_groups(new_stream_names)

    async def unsubscribe(
        self,
        symbols: list[str],
        streams: list[str],
    ) -> None:
        """Remove symbol streams from whatever connection group(s)
        currently hold them.

        Mirrors subscribe()'s signature, but the mechanics are
        asymmetric: subscribe() can cheaply spawn a brand-new group for
        genuinely new streams, but removing streams requires finding
        the existing group that holds them and reconnecting it with a
        reduced stream list -- see _ConnectionGroup.remove_streams()
        for why (Binance's combined-stream URL is fixed at connection
        time).

        Used by MarketService._refresh_symbols() when a symbol is
        delisted, so its WebSocket subscription doesn't keep consuming
        a connection slot indefinitely after Binance stops trading it.
        """
        stream_names_to_remove = {
            f"{sym.lower()}@{suffix}" for sym in symbols for suffix in streams
        }
        if not stream_names_to_remove:
            return

        async with self._lock:
            self._pending_streams -= stream_names_to_remove
            affected_groups = [
                g for g in self._groups
                if stream_names_to_remove & set(g.streams)
            ]

        total_removed = 0
        for group in affected_groups:
            removed = await group.remove_streams(stream_names_to_remove)
            total_removed += len(removed)

        # Clean up self._groups for anything remove_streams() just
        # emptied out and stopped -- checked after the fact (rather than
        # precomputed above) so there's exactly one place that decides
        # "this group is now empty", not two copies of that condition
        # that could drift out of sync with each other.
        async with self._lock:
            emptied = [g for g in affected_groups if g.stream_count == 0]
            if emptied:
                emptied_ids = {g.group_id for g in emptied}
                self._groups = [g for g in self._groups if g.group_id not in emptied_ids]

        logger.info(
            "websocket_manager.unsubscribe",
            requested_symbols=len(symbols),
            streams_removed=total_removed,
            groups_affected=len(affected_groups),
            groups_emptied=len(emptied) if affected_groups else 0,
            total_pending=len(self._pending_streams),
        )

    # -- service lifecycle ---------------------------------------------------

    def start_mark_price_stream(self) -> None:
        """Start independent current-price ingestion before candle recovery.

        Idempotent; the normal start/stop lifecycle owns this same task.
        No per-symbol subscriptions or candle streams are started here.
        """
        self._mark_price_stream.start()

    async def start(self) -> None:
        """Start all WebSocket connection groups."""
        if self._running:
            logger.warning("websocket_manager.already_running")
            return

        self._running = True

        # Started unconditionally, before the per-symbol-streams check
        # below -- the mark price array stream is independent of
        # whether any symbol has been subscribed yet (see
        # _MARK_PRICE_ARR_STREAM's module-level comment), so it must
        # not be gated behind the `not all_streams` early return a few
        # lines down. A failure to connect is handled entirely within
        # its own reconnect loop (same as a _ConnectionGroup failing to
        # connect) and never raises here, so it can't block the rest of
        # start().
        self.start_mark_price_stream()
        if self._liquidation_stream is not None:
            self._liquidation_stream.start()

        async with self._lock:
            all_streams = list(self._pending_streams)

        if not all_streams:
            logger.warning("websocket_manager.start_no_streams")
            return

        await self._spawn_groups(all_streams)

        logger.info(
            "websocket_manager.started",
            total_streams=len(all_streams),
            connection_groups=len(self._groups),
        )

    async def stop(self) -> None:
        """Gracefully shut down all connection groups."""
        self._running = False
        async with self._lock:
            groups = list(self._groups)

        # Stop all groups concurrently, plus the independent mark-price
        # stream alongside them (not part of `groups` -- see its own
        # start() comment for why it's managed separately).
        await asyncio.gather(
            *(g.stop(record_unresolved_gap=True) for g in groups),
            self._mark_price_stream.stop(record_unresolved_gap=True),
            *([self._liquidation_stream.stop(record_unresolved_gap=True)] if self._liquidation_stream else []),
            return_exceptions=True,
        )

        async with self._lock:
            self._groups.clear()

        logger.info("websocket_manager.stopped")

    async def connection_details(self) -> dict[str, Any]:
        """Rich per-connection-group diagnostics -- useful for a future
        dashboard, but NOT what the Service lifecycle protocol expects
        from health(). See health() below for the protocol-compliant
        version; this method exists so that detail isn't lost.

        A group is "stale" if its socket is connected but it hasn't
        delivered a single message within _STALE_DATA_THRESHOLD_S -- see
        _group_is_stale() at module level (shared with the reconnect
        watchdog, so reporting and remediation can never disagree about
        what "stale" means).

            {
                "status": "healthy" | "degraded" | "unhealthy",
                "total_groups": int,
                "connected_groups": int,
                "disconnected_groups": int,
                "stale_groups": int,
                "total_streams": int,
                "details": [...]
            }
        """
        async with self._lock:
            groups = list(self._groups)

        if not groups:
            return {
                "status": "unhealthy" if self._running else "healthy",
                "total_groups": 0,
                "connected_groups": 0,
                "disconnected_groups": 0,
                "stale_groups": 0,
                "total_streams": 0,
                "gap_events_recorded": self._gap_events_recorded(),
                "details": [],
            }

        now = time.monotonic()

        connected = sum(1 for g in groups if g.is_connected)
        disconnected = len(groups) - connected
        stale = sum(1 for g in groups if _group_is_stale(g, now))

        if disconnected == len(groups):
            status = "unhealthy"
        elif connected > 0 and stale == connected:
            # Every connected group is stale -- sockets are open but
            # nothing is actually coming through. This is the exact
            # scenario the real run above surfaced: don't call this healthy.
            status = "unhealthy"
        elif disconnected > 0 or stale > 0:
            status = "degraded"
        else:
            status = "healthy"

        details = [
            {
                "group_id": idx,
                "connected": g.is_connected,
                "stale": _group_is_stale(g, now),
                "streams": g.stream_count,
                "consecutive_failures": g.consecutive_failures,
                "connection_id": f"group-{g.group_id}",
                "gap_events_recorded": g._gap_tracker.recorded,
                "last_message_age_s": (
                    round(now - g.last_message_ts, 1)
                    if g.last_message_ts > 0
                    else None
                ),
            }
            for idx, g in enumerate(groups)
        ]

        return {
            "status": status,
            "total_groups": len(groups),
            "connected_groups": connected,
            "disconnected_groups": disconnected,
            "stale_groups": stale,
            "total_streams": sum(g.stream_count for g in groups),
            "gap_events_recorded": self._gap_events_recorded(),
            "details": details,
        }

    def _gap_events_recorded(self) -> int:
        total = self._mark_price_stream._gap_tracker.recorded
        if self._liquidation_stream is not None:
            total += self._liquidation_stream.gaps_recorded
        return total + sum(group._gap_tracker.recorded for group in self._groups)

    async def health(self) -> HealthStatus:
        """Service lifecycle protocol -- see core/lifecycle.py. Every other
        component (Database, EventBus, SymbolRegistry, Scheduler, ...)
        returns HealthStatus from health(); this now does too, instead of
        requiring every caller to special-case a dict return."""
        detail = await self.connection_details()
        healthy = detail["status"] in ("healthy",) or (
            detail["status"] == "degraded" and detail["connected_groups"] > 0
        )
        return HealthStatus(
            name="websocket_manager",
            healthy=healthy,
            detail=(
                f"{detail['status']}: {detail['connected_groups']}/{detail['total_groups']} "
                f"groups connected, {detail['stale_groups']} stale (no data), "
                f"{detail['gap_events_recorded']} gap events recorded"
            ),
        )

    async def reconnect_stale_groups(self) -> int:
        """Watchdog sweep: force-reconnect any group that's connected
        but has gone silent past _STALE_DATA_THRESHOLD_S.

        health()/connection_details() correctly *detect* this state
        (see _group_is_stale()), but detection alone doesn't fix
        anything -- without this, a stale group just sits there
        reporting unhealthy forever, since nothing at the socket level
        ever signals a problem for _run_loop's existing retry logic to
        react to. This is the active remediation half of that fix.

        Intended to be called periodically (see MarketService's
        Scheduler, similar to CandleAggregator.evict_stale()), not on
        every message -- staleness here is measured in minutes, so a
        periodic sweep loses nothing.

        Returns the number of connections force-reconnected -- stale
        per-symbol groups plus the Mark Price stream if it was stale
        (0 in the healthy case, which is the expected/common return value).
        """
        async with self._lock:
            groups = list(self._groups)

        now = time.monotonic()
        stale_groups = [g for g in groups if _group_is_stale(g, now)]

        for group in stale_groups:
            await group.force_reconnect()

        if stale_groups:
            logger.warning(
                "websocket_manager.stale_groups_reconnected",
                count=len(stale_groups),
                total_groups=len(groups),
            )

        # The Mark Price array stream is not in `_groups` (see
        # _MARK_PRICE_ARR_STREAM's comment), so it has to be swept
        # explicitly -- otherwise its staleness would be *reported* by
        # mark_price_stream_health() but never *fixed*, the exact gap
        # this method exists to close for the per-symbol groups. Only
        # while running: after stop() it is intentionally disconnected.
        mark_stale = self._running and _stream_is_stale(self._mark_price_stream, now)
        if mark_stale:
            await self._mark_price_stream.force_reconnect()
            logger.warning("websocket_manager.mark_price_stream_reconnected")

        return len(stale_groups) + (1 if mark_stale else 0)

    async def ready(self) -> bool:
        """Return True if at least one connection group is connected."""
        async with self._lock:
            groups = list(self._groups)
        return any(g.is_connected for g in groups)

    def mark_price_stream_health(self) -> HealthStatus:
        """Health of the independent Mark Price array stream. Exposed
        as its own method rather than folded into health()/
        connection_details() -- those two have an existing, tested
        rollup semantics over `_groups` (see tests/test_websocket.py)
        that this deliberately doesn't disturb. MarketService.health()
        calls this separately alongside the other sub-component checks
        -- see market_service.py."""
        return self._mark_price_stream.health()

    def liquidation_stream_health(self) -> HealthStatus | None:
        """Health of the liquidation stream, or None when it is disabled
        (COLLECT_LIQUIDATIONS=false). Connected = healthy; silence is
        normal for this stream, so there is no staleness rule."""
        return self._liquidation_stream.health() if self._liquidation_stream else None

    # -- internals -----------------------------------------------------------

    async def _spawn_groups(self, stream_names: list[str]) -> None:
        """Partition *stream_names* into batches and create connection groups."""
        batches = [
            stream_names[i : i + _MAX_STREAMS_PER_CONNECTION]
            for i in range(0, len(stream_names), _MAX_STREAMS_PER_CONNECTION)
        ]

        async with self._lock:
            start_id = len(self._groups)
            for idx, batch in enumerate(batches):
                group = _ConnectionGroup(
                    group_id=start_id + idx,
                    base_url=self._base_url,
                    streams=batch,
                    event_bus=self._event_bus,
                )
                group.start()
                self._groups.append(group)

        logger.info(
            "websocket_manager.groups_spawned",
            new_groups=len(batches),
            total_groups=start_id + len(batches),
        )

    # -- convenience ---------------------------------------------------------

    def __repr__(self) -> str:
        net = "testnet" if self._testnet else "mainnet"
        return (
            f"<WebSocketManager {net} "
            f"groups={len(self._groups)} "
            f"pending_streams={len(self._pending_streams)} "
            f"running={self._running}>"
        )
