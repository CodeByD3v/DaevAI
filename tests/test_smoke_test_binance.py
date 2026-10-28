"""The smoke test must test the target the app will actually use.

Regression: it used to hardcode testnet URLs, so "ALL CHECKS PASSED" was
printed for testnet even with BINANCE_TESTNET=false, and said nothing
about mainnet.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_TOOL = Path(__file__).resolve().parents[1] / "tools" / "smoke_test_binance.py"
spec = importlib.util.spec_from_file_location("smoke_test_binance", _TOOL)
smoke = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
sys.modules["smoke_test_binance"] = smoke
spec.loader.exec_module(smoke)  # type: ignore[union-attr]


@pytest.fixture(autouse=True)
def _restore_target():
    yield
    smoke.configure(True)


def test_mainnet_urls_use_the_apps_own_constants() -> None:
    from market.rest_client import MAINNET_BASE_URL
    from market.websocket import _BASE_URL_MAINNET

    smoke.configure(False)
    assert smoke.REST_URL == f"{MAINNET_BASE_URL}/fapi/v1/exchangeInfo"
    assert smoke.PREMIUM_INDEX_URL == f"{MAINNET_BASE_URL}/fapi/v1/premiumIndex"
    assert smoke.WS_URL.startswith(f"{_BASE_URL_MAINNET}/market/stream")
    assert smoke.MARK_WS_BASE == _BASE_URL_MAINNET
    assert "MAINNET" in smoke.TARGET
    assert "demo" not in smoke.REST_URL and "binancefuture" not in smoke.WS_URL


def test_testnet_urls() -> None:
    from market.rest_client import TESTNET_BASE_URL
    from market.websocket import _BASE_URL_TESTNET

    smoke.configure(True)
    assert smoke.REST_URL.startswith(TESTNET_BASE_URL)
    assert smoke.WS_URL.startswith(_BASE_URL_TESTNET)
    assert "TESTNET" in smoke.TARGET


def test_flags_override_everything() -> None:
    assert smoke.resolve_testnet(["--mainnet"]) is False
    assert smoke.resolve_testnet(["--testnet"]) is True


def test_default_follows_binance_testnet_from_config(monkeypatch) -> None:
    from core import config

    for k, v in {
        "POSTGRES_USER": "u", "POSTGRES_PASSWORD": "p",
        "BINANCE_API_KEY": "k", "BINANCE_API_SECRET": "s",
    }.items():
        monkeypatch.setenv(k, v)
    clear = getattr(config.get_config, "cache_clear", lambda: None)
    try:
        for value, expected in (("false", False), ("true", True)):
            monkeypatch.setenv("BINANCE_TESTNET", value)
            clear()
            assert smoke.resolve_testnet([]) is expected
    finally:
        clear()


def test_both_flags_together_are_rejected() -> None:
    with pytest.raises(SystemExit):
        smoke.resolve_testnet(["--mainnet", "--testnet"])


def test_target_line_shows_the_whole_host() -> None:
    """Regression: splitting the REST URL on '/fapi' printed 'https:/'."""
    assert smoke._host_of("https://fapi.binance.com/fapi/v1/exchangeInfo") == "https://fapi.binance.com"
    assert smoke._host_of("https://testnet.binancefuture.com/fapi/v1/ping") == "https://testnet.binancefuture.com"


def test_liquidation_payload_shape_check() -> None:
    good = {"stream": "!forceOrder@arr", "data": {"e": "forceOrder", "E": 1, "o": {"s": "BTCUSDT", "S": "SELL", "q": "1", "T": 2}}}
    assert smoke._liquidation_payload_ok(good)
    assert not smoke._liquidation_payload_ok({"data": {"e": "forceOrder", "o": {"s": "X"}}})
    assert not smoke._liquidation_payload_ok({"data": [1, 2]})
    assert not smoke._liquidation_payload_ok({"result": None, "id": 1})