"""
Quick, standalone connectivity check against Binance's testnet endpoints
-- run this BEFORE starting the 24h unattended run (see
docs/ROADMAP.md, Phase 1 exit criteria).

Why this exists: the base URLs in market/rest_client.py and
market/websocket.py were fixed on 2026-07-15 against Binance's official
docs (see those files' module docstrings), but this sandbox's network
can't reach Binance at all to verify the fix live. This script is the
fast (~10 second) way to confirm it actually works on your machine
before committing to a full day of runtime -- much cheaper than
discovering a bad URL 6 hours into the real run.

Usage:
    python tools/smoke_test_binance.py

Exits 0 and prints "ALL CHECKS PASSED" if both REST and WebSocket
connectivity work. Exits 1 with a specific error otherwise.
"""

from __future__ import annotations

import asyncio
import json
import sys

import aiohttp
import websockets

REST_URL = "https://demo-fapi.binance.com/fapi/v1/exchangeInfo"
WS_URL = "wss://fstream.binancefuture.com/market/stream?streams=btcusdt@aggTrade"


async def check_rest() -> bool:
    print(f"[REST] GET {REST_URL} ...")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(REST_URL, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    body = await resp.text()
                    print(f"[REST] FAILED -- HTTP {resp.status}: {body[:300]}")
                    return False
                data = await resp.json()
                symbol_count = len(data.get("symbols", []))
                print(f"[REST] OK -- got {symbol_count} symbols")
                return symbol_count > 0
    except Exception as exc:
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
    except asyncio.TimeoutError:
        print("[WS]   FAILED -- connected but no message arrived within 15s "
              "(connection succeeded, so the URL is probably right, but "
              "check whether BTCUSDT aggTrade is actually trading on testnet right now)")
        return False
    except Exception as exc:
        print(f"[WS]   FAILED -- {exc!r}")
        return False


async def main() -> None:
    rest_ok = await check_rest()
    ws_ok = await check_websocket()

    print()
    if rest_ok and ws_ok:
        print("ALL CHECKS PASSED -- safe to start the 24h run.")
        sys.exit(0)
    else:
        print("ONE OR MORE CHECKS FAILED -- do not start the 24h run yet.")
        print("If REST failed: check market/rest_client.py's TESTNET_BASE_URL.")
        print("If WS failed: check market/websocket.py's _BASE_URL_TESTNET and _build_url().")
        print("Both docstrings cite the Binance docs pages to re-check against.")
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())