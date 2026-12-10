"""
Quick connectivity check against Binance's futures endpoints -- testnet
or mainnet, chosen by BINANCE_TESTNET in your .env (or forced with
--testnet / --mainnet) -- run this BEFORE starting the 24h unattended run (see
docs/ROADMAP.md, Phase 1 exit criteria).

Why this exists: the base URLs in market/rest_client.py and
market/websocket.py were fixed on 2026-07-15 against Binance's official
docs (see those files' module docstrings), but this sandbox's network
can't reach Binance at all to verify the fix live. This script is the
fast (~10 second) way to confirm it actually works on your machine
before committing to a full day of runtime -- much cheaper than
discovering a bad URL 6 hours into the real run.

Usage:
    python tools/smoke_test_binance.py              # target follows BINANCE_TESTNET in .env
    python tools/smoke_test_binance.py --mainnet    # force mainnet, no .env needed
    python tools/smoke_test_binance.py --testnet    # force testnet / Demo Trading

The URLs come from market/rest_client.py and market/websocket.py -- the
same constants the app uses -- so a pass here means the app's own URLs
work. The first output line says which target was tested.

Exits 0 and prints "ALL CHECKS PASSED" if both REST and WebSocket
connectivity work. Exits 1 with a specific error otherwise.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import aiohttp
import websockets

from market.rest_client import MAINNET_BASE_URL, TESTNET_BASE_URL
from market.websocket import _BASE_URL_MAINNET, _BASE_URL_TESTNET

# Mark Price array stream -- the route (/market vs /public) is the one
# assumption in market/websocket.py::_MarkPriceStream that could not be
# verified from the dev sandbox, so both are probed and reported.
# (Verified on /market for both testnet and mainnet in real runs.)
MARK_STREAM = "!markPrice@arr"

# Set by configure(); defaults to testnet so importing this module is safe.
REST_URL = WS_URL = PREMIUM_INDEX_URL = MARK_WS_BASE = TARGET = ""


def _host_of(url: str) -> str:
    """``https://fapi.binance.com/fapi/v1/x`` -> ``https://fapi.binance.com``.
    (Splitting on '/fapi' cut the host itself: 'https://fapi...' contains it.)"""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def configure(testnet: bool) -> None:
    """Point every check at testnet or mainnet, using the app's own URL constants."""
    global REST_URL, WS_URL, PREMIUM_INDEX_URL, MARK_WS_BASE, TARGET
    rest = TESTNET_BASE_URL if testnet else MAINNET_BASE_URL
    ws = _BASE_URL_TESTNET if testnet else _BASE_URL_MAINNET
    REST_URL = f"{rest}/fapi/v1/exchangeInfo"
    PREMIUM_INDEX_URL = f"{rest}/fapi/v1/premiumIndex"
    WS_URL = f"{ws}/market/stream?streams=btcusdt@aggTrade"
    MARK_WS_BASE = ws
    TARGET = "TESTNET (Demo Trading)" if testnet else "MAINNET (real exchange)"


configure(True)


def resolve_testnet(argv: list[str]) -> bool:
    """--testnet / --mainnet win; otherwise follow BINANCE_TESTNET from config."""
    parser = argparse.ArgumentParser(description="Binance futures connectivity check")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--testnet", action="store_true", help="force testnet / Demo Trading")
    group.add_argument("--mainnet", action="store_true", help="force mainnet")
    args = parser.parse_args(argv)
    if args.testnet:
        return True
    if args.mainnet:
        return False
    from core.config import get_config

    return get_config().binance_testnet


async def check_rest() -> bool:
    print(f"[REST] GET {REST_URL} ...")
    try:
        async with aiohttp.ClientSession() as session:  # noqa: SIM117
            async with session.get(REST_URL, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    print(f"[REST] FAILED -- HTTP {resp.status}: {body[:300]}")
                    return False
                data = await resp.json()
                symbol_count = len(data.get("symbols", []))
                print(f"[REST] OK -- got {symbol_count} symbols")
                return symbol_count > 0
    except Exception as exc:  # noqa: BLE001  # a smoke check reports any failure
        print(f"[REST] FAILED -- {exc!r}")
        return False


async def check_websocket() -> bool:
    print(f"[WS]   connecting to {WS_URL} ...")
    try:
        async with websockets.connect(WS_URL, open_timeout=10) as ws:
            print("[WS]   connected, waiting for one message (up to 15s)...")
            raw = await asyncio.wait_for(ws.recv(), timeout=15)
            raw_str = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            msg = json.loads(raw_str)
            if "stream" in msg and "data" in msg:
                print(f"[WS]   OK -- received a message on stream '{msg['stream']}'")
                return True
            print(f"[WS]   FAILED -- unexpected message shape: {raw_str[:300]}")
            return False
    except TimeoutError:
        print("[WS]   FAILED -- connected but no message arrived within 15s "
              "(connection succeeded, so the URL is probably right, but "
              "check whether BTCUSDT aggTrade is actually trading on this target right now)")
        return False
    except Exception as exc:  # noqa: BLE001  # a smoke check reports any failure
        print(f"[WS]   FAILED -- {exc!r}")
        return False


async def check_premium_index() -> bool:
    """Confirms /fapi/v1/premiumIndex still returns markPrice/indexPrice
    alongside lastFundingRate -- the fields _poll_premium_index extracts."""
    print(f"[MARK-REST] GET {PREMIUM_INDEX_URL} ...")
    try:
        async with aiohttp.ClientSession() as session:  # noqa: SIM117
            async with session.get(PREMIUM_INDEX_URL, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    print(f"[MARK-REST] FAILED -- HTTP {resp.status}: {(await resp.text())[:300]}")
                    return False
                data = await resp.json()
                if not isinstance(data, list) or not data:
                    print(f"[MARK-REST] FAILED -- unexpected shape: {str(data)[:300]}")
                    return False
                missing = {"markPrice", "indexPrice", "lastFundingRate"} - set(data[0])
                if missing:
                    print(f"[MARK-REST] FAILED -- fields missing from response: {sorted(missing)}")
                    return False
                print(f"[MARK-REST] OK -- {len(data)} symbols, e.g. {data[0]['symbol']} "
                      f"markPrice={data[0]['markPrice']} indexPrice={data[0]['indexPrice']}")
                return True
    except Exception as exc:  # noqa: BLE001  # a smoke check reports any failure
        print(f"[MARK-REST] FAILED -- {exc!r}")
        return False


async def _try_mark_route(route: str) -> bool:
    url = f"{MARK_WS_BASE}/{route}/stream?streams={MARK_STREAM}"
    try:
        async with websockets.connect(url, open_timeout=10) as ws:
            raw = await asyncio.wait_for(ws.recv(), timeout=15)
            msg = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
            data = msg.get("data")
            if isinstance(data, list) and data and {"s", "p"} <= set(data[0]):
                print(f"[MARK-WS] OK on /{route} -- array of {len(data)} symbols, e.g. "
                      f"{data[0]['s']} p={data[0]['p']}")
                return True
            print(f"[MARK-WS] /{route} connected but payload not as expected: {str(msg)[:300]}")
            return False
    except Exception as exc:  # noqa: BLE001  # a smoke check reports any failure
        print(f"[MARK-WS] /{route} failed -- {exc!r}")
        return False


async def check_mark_price_ws() -> bool:
    """Probes /market first (what market/websocket.py currently uses),
    then /public. If only /public works, _MarkPriceStream._build_url()
    must be changed to match."""
    print(f"[MARK-WS] probing {MARK_STREAM} ...")
    if await _try_mark_route("market"):
        return True
    if await _try_mark_route("public"):
        print("[MARK-WS] >>> ACTION: works on /public, NOT /market. Change "
              "_MarkPriceStream._build_url() in market/websocket.py to use /public.")
    return False


LIQUIDATION_STREAM = "!forceOrder@arr"
_LIQUIDATION_WAIT_S = 45


def _liquidation_payload_ok(msg: dict) -> bool:
    """``{"data": {"e": "forceOrder", "o": {"s":..., "S":..., "q":..., "T":...}}}``"""
    data = msg.get("data", msg)
    return (
        isinstance(data, dict) and data.get("e") == "forceOrder"
        and isinstance(data.get("o"), dict) and {"s", "S", "q", "T"} <= set(data["o"])
    )


async def check_liquidation_ws() -> bool:
    """Connects to the forced-liquidation stream on /market. Liquidations
    are sporadic, so a connection that stays open with no message for
    _LIQUIDATION_WAIT_S seconds still counts as a pass -- only a refused
    connection, or a message in an unexpected shape, fails."""
    url = f"{MARK_WS_BASE}/market/stream?streams={LIQUIDATION_STREAM}"
    print(f"[LIQ-WS] probing {LIQUIDATION_STREAM} (waiting up to {_LIQUIDATION_WAIT_S}s for one) ...")
    try:
        async with websockets.connect(url, open_timeout=10) as ws:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=_LIQUIDATION_WAIT_S)
            except TimeoutError:
                print("[LIQ-WS] OK -- connected; no liquidation in the window (normal, they are sporadic)")
                return True
            msg = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
            if _liquidation_payload_ok(msg):
                o = msg.get("data", msg)["o"]
                print(f"[LIQ-WS] OK -- received a liquidation: {o['s']} {o['S']} q={o['q']}")
                return True
            print(f"[LIQ-WS] connected but payload not as expected: {str(msg)[:300]}")
            return False
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        print(f"[LIQ-WS] failed -- {exc!r}")
        return False


async def main(argv: list[str] | None = None) -> None:
    try:
        configure(resolve_testnet(sys.argv[1:] if argv is None else argv))
    except Exception as exc:  # noqa: BLE001 - ConfigError carries a readable message
        print(f"Could not read BINANCE_TESTNET from your config: {exc}")
        print("Pass --mainnet or --testnet to choose explicitly.")
        sys.exit(2)
    print(f"Target: {TARGET} -- {_host_of(REST_URL)}\n")

    rest_ok = await check_rest()
    ws_ok = await check_websocket()
    mark_rest_ok = await check_premium_index()
    mark_ws_ok = await check_mark_price_ws()
    liq_ws_ok = await check_liquidation_ws()

    print()
    if rest_ok and ws_ok and mark_rest_ok and mark_ws_ok and liq_ws_ok:
        print("ALL CHECKS PASSED -- safe to start the 24h run.")
        sys.exit(0)
    else:
        print("ONE OR MORE CHECKS FAILED -- do not start the 24h run yet.")
        print("If REST failed: check market/rest_client.py's TESTNET_BASE_URL / MAINNET_BASE_URL.")
        print("If WS failed: check market/websocket.py's _BASE_URL_TESTNET / _BASE_URL_MAINNET and _build_url().")
        print("Both docstrings cite the Binance docs pages to re-check against.")
        print("If MARK-REST failed: check _poll_premium_index in market/market_service.py.")
        print("If MARK-WS failed: see the ACTION line above, and _MarkPriceStream in market/websocket.py.")
        print("If LIQ-WS failed: see _LiquidationStream in market/websocket.py (set COLLECT_LIQUIDATIONS=false to skip it).")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())