"""Unit tests for tools/backfill_history.py's pure logic (kline parsing,
date parsing). The network/DB-driving parts (_backfill_symbol, run) are
exercised live against real Binance testnet per the tool's own
docstring, not here -- consistent with tools/smoke_test_binance.py and
tools/test_dynamic_subscriptions.py both being live-verification
scripts rather than unit-tested end to end."""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.backfill_history import _parse_date, _parse_klines


class TestParseDate:
    def test_parses_date_only_string_as_utc_midnight(self) -> None:
        ms = _parse_date("2026-01-01")
        assert ms == 1767225600000

    def test_parses_full_iso_datetime(self) -> None:
        ms = _parse_date("2026-01-01T12:00:00+00:00")
        assert ms == 1767268800000


class TestParseKlines:
    def _raw_row(self, open_time=1000, close_time=1999):
        return [
            open_time, "50000.00", "50100.00", "49900.00", "50050.00",
            "12.5", close_time, "625000.00", 42, "6.0", "300000.00", "0",
        ]

    def test_parses_valid_row_into_candle_closed_event(self) -> None:
        events = _parse_klines("BTCUSDT", "1h", [self._raw_row()])
        assert len(events) == 1
        e = events[0]
        assert e.symbol == "BTCUSDT"
        assert e.timeframe == "1h"
        assert e.open_time_ms == 1000
        assert e.open == Decimal("50000.00")
        assert e.close == Decimal("50050.00")
        assert e.quote_volume == Decimal("625000.00")
        assert e.trade_count == 42

    def test_skips_malformed_row_without_raising(self) -> None:
        malformed = ["not", "enough", "fields"]
        events = _parse_klines("BTCUSDT", "1h", [malformed, self._raw_row()])
        assert len(events) == 1  # only the valid row survives

    def test_empty_input_returns_empty_list(self) -> None:
        assert _parse_klines("BTCUSDT", "1h", []) == []