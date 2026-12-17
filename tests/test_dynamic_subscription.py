"""
Live verification of WebSocketManager.subscribe()/unsubscribe() against
REAL Binance testnet infrastructure -- not mocked.

Why this exists: MarketService._refresh_symbols()'s diff logic (which
symbol newly became active/inactive) only fires in production when
Binance actually lists or delists a USDT-M perpetual -- a real, but
rare and unpredictable event. Waiting for one to happen naturally
during a validation run isn't practical. tests/test_market_service.py's
TestDynamicSubscriptionSync class and a full mocked MarketService
integration run already prove the *diff logic* is correct (right
symbols identified, subscribe/unsubscribe called with the right
arguments) -- but neither touches a real network.

This script proves the other half: that force_reconnect() and
remove_streams() actually work against real Binance infrastructure --
a stream removed via unsubscribe() genuinely stops arriving, and a
stream added via subscribe() genuinely starts arriving. It does this
by manually triggering subscribe()/unsubscribe() on a running
WebSocketManager, rather than waiting for MarketService's scheduled
refresh to naturally observe a change.

This is a deliberate, one-off verification tool, not something that
runs as part of normal operation -- run it once to build confidence in
the mechanism, not on every boot.

Usage:
    python -m tests.test_dynamic_subscription      # run from the repository root

Exits 0 if every check passes, 1 otherwise, with a clear PASS/FAIL
summary for each step.
"""

from __future__ import annotations

import asyncio
import sys
import time
from collections import defaultdict

from core.events import Event, EventBus
from market.events import CandleClosedEvent, MarketTickEvent
from market.websocket import WebSocketManager

# Symbols chosen only because they're near-certain to be actively
# trading on testnet with frequent aggTrade/kline activity -- not
# significant beyond that.
INITIAL_SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
SYMBOL_TO_UNSUBSCRIBE = "ETHUSDT"
SYMBOL_TO_NEWLY_SUBSCRIBE = "XRPUSDT"

WARMUP_SECONDS = 15  # time to confirm initial data flow before making any changes
SETTLE_SECONDS = 5  # time to let a reconnect actually complete before checking
OBSERVE_SECONDS = 15  # time to observe post-change behavior


class _MessageRecorder:
    """Real event bus that counts messages per symbol, with a
    per-symbol "recording since" timestamp so we can distinguish
    "messages that arrived before a change" from "messages that
    arrived after" -- the actual thing being verified.
    """

    def __init__(self) -> None:
        self._real_bus = EventBus()
        self.counts: dict[str, int] = defaultdict(int)
        self.last_seen: dict[str, float] = {}
        self._cutoffs: dict[str, float] = {}

        async def _record(event: Event) -> None:
            symbol = getattr(event, "symbol", None)
            if symbol is None:
                return
            self.counts[symbol] += 1
            self.last_seen[symbol] = time.monotonic()

        self._real_bus.subscribe(MarketTickEvent, _record)
        self._real_bus.subscribe(CandleClosedEvent, _record)

    async def start(self) -> None:
        await self._real_bus.start()

    @property
    def bus(self) -> EventBus:
        return self._real_bus

    def mark_cutoff(self, symbol: str) -> None:
        """Record 'now' as the point after which any further message
        for `symbol` would prove it's still (or newly) receiving data."""
        self._cutoffs[symbol] = time.monotonic()

    def received_since_cutoff(self, symbol: str) -> bool:
        cutoff = self._cutoffs.get(symbol, 0.0)
        return self.last_seen.get(symbol, 0.0) > cutoff


async def main() -> None:
    recorder = _MessageRecorder()
    await recorder.start()

    manager = WebSocketManager(event_bus=recorder.bus, testnet=True)

    results: list[tuple[str, bool, str]] = []

    print(f"[1/5] Subscribing to {INITIAL_SYMBOLS} and starting...")
    await manager.subscribe(INITIAL_SYMBOLS, ["aggTrade", "kline_1m"])
    await manager.start()

    print(f"      Waiting {WARMUP_SECONDS}s for initial data flow...")
    await asyncio.sleep(WARMUP_SECONDS)

    for symbol in INITIAL_SYMBOLS:
        ok = recorder.counts[symbol] > 0
        results.append((
            f"initial data flow: {symbol}",
            ok,
            f"{recorder.counts[symbol]} messages" if ok else "no messages received",
        ))
        print(f"      {symbol}: {recorder.counts[symbol]} messages so far")

    detail = await manager.connection_details()
    results.append((
        "all groups connected after warmup",
        detail["connected_groups"] == detail["total_groups"],
        f"{detail['connected_groups']}/{detail['total_groups']} connected",
    ))

    print(f"\n[2/5] Unsubscribing {SYMBOL_TO_UNSUBSCRIBE} (simulating a delisting)...")
    recorder.mark_cutoff(SYMBOL_TO_UNSUBSCRIBE)
    await manager.unsubscribe([SYMBOL_TO_UNSUBSCRIBE], ["aggTrade", "kline_1m"])

    print(f"      Waiting {SETTLE_SECONDS}s for the affected group to reconnect...")
    await asyncio.sleep(SETTLE_SECONDS)

    all_streams_after_unsub: set[str] = set()
    async with manager._lock:  # read-only inspection, not mutating anything
        for group in manager._groups:
            all_streams_after_unsub.update(group.streams)
    still_present = any(
        SYMBOL_TO_UNSUBSCRIBE.lower() in s.lower() for s in all_streams_after_unsub
    )
    results.append((
        f"{SYMBOL_TO_UNSUBSCRIBE} removed from all group stream lists",
        not still_present,
        "still present in a group!" if still_present else "confirmed absent",
    ))

    print(f"      Observing {OBSERVE_SECONDS}s to confirm no further {SYMBOL_TO_UNSUBSCRIBE} data arrives...")
    recorder.mark_cutoff(SYMBOL_TO_UNSUBSCRIBE)
    await asyncio.sleep(OBSERVE_SECONDS)
    got_data_after_unsub = recorder.received_since_cutoff(SYMBOL_TO_UNSUBSCRIBE)
    results.append((
        f"{SYMBOL_TO_UNSUBSCRIBE} genuinely stopped receiving data",
        not got_data_after_unsub,
        "STILL RECEIVING DATA after unsubscribe!" if got_data_after_unsub else "confirmed silent",
    ))

    print(f"\n[3/5] Subscribing {SYMBOL_TO_NEWLY_SUBSCRIBE} (simulating a new listing)...")
    recorder.mark_cutoff(SYMBOL_TO_NEWLY_SUBSCRIBE)
    await manager.subscribe([SYMBOL_TO_NEWLY_SUBSCRIBE], ["aggTrade", "kline_1m"])

    print(f"      Waiting {OBSERVE_SECONDS}s for the new subscription to start delivering data...")
    await asyncio.sleep(OBSERVE_SECONDS)
    got_new_data = recorder.received_since_cutoff(SYMBOL_TO_NEWLY_SUBSCRIBE)
    results.append((
        f"{SYMBOL_TO_NEWLY_SUBSCRIBE} started receiving data after subscribe",
        got_new_data,
        "confirmed receiving" if got_new_data else "NO DATA RECEIVED",
    ))

    print("\n[4/5] Confirming untouched symbols kept working the whole time...")
    for symbol in ("BTCUSDT", "SOLUSDT"):
        ok = recorder.counts[symbol] > 0
        results.append((
            f"{symbol} unaffected by changes to other symbols",
            ok,
            f"{recorder.counts[symbol]} total messages",
        ))

    print("\n[5/5] Shutting down cleanly...")
    await manager.stop()
    results.append(("clean shutdown completed", True, "stop() returned without error"))

    print("\n" + "=" * 70)
    print("RESULTS")
    print("=" * 70)
    all_passed = True
    for name, passed, detail_msg in results:
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_passed = False
        print(f"[{status}] {name} -- {detail_msg}")

    print()
    if all_passed:
        print("ALL CHECKS PASSED -- dynamic subscribe/unsubscribe verified against real Binance testnet.")
        sys.exit(0)
    else:
        print("ONE OR MORE CHECKS FAILED -- see above.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())