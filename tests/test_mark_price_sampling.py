"""MARK_PRICE_SAMPLE_SECONDS: at most one stored mark price per symbol per
N-second wall-clock window; 0 stores every update (the default)."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from core.config import Settings
from core.events import EventBus
from market.events import MarkPriceUpdateEvent
from storage import persistence_service as ps


def _event(symbol: str, t_ms: int) -> MarkPriceUpdateEvent:
    return MarkPriceUpdateEvent(
        timestamp_ms=t_ms, symbol=symbol, mark_price=Decimal(100),
        index_price=Decimal(100), estimated_settle_price=Decimal(100),
    )


def _service(seconds: int) -> ps.StorageService:
    return ps.StorageService(EventBus(), object(), mark_price_sample_seconds=seconds)  # type: ignore[arg-type]


class TestSampling:
    async def test_default_stores_every_update(self) -> None:
        svc = _service(0)
        for k in range(20):
            await svc._on_mark_price_update(_event("BTCUSDT", 60_000 + k * 3000))
        assert len(svc._mark_prices) == 20 and svc._mark_prices_skipped == 0

    async def test_keeps_the_first_update_of_each_window(self) -> None:
        svc = _service(60)
        for k in range(20):                                  # one minute of 3 s updates
            await svc._on_mark_price_update(_event("BTCUSDT", 120_000 + 1_000 + k * 3000))
        assert [e.timestamp_ms for e in svc._mark_prices] == [121_000]
        assert svc._mark_prices_skipped == 19

    async def test_next_window_stores_again(self) -> None:
        svc = _service(60)
        for t in (121_000, 150_000, 179_999, 180_000, 200_000):
            await svc._on_mark_price_update(_event("BTCUSDT", t))
        assert [e.timestamp_ms for e in svc._mark_prices] == [121_000, 180_000]

    async def test_symbols_are_sampled_independently(self) -> None:
        svc = _service(60)
        for sym in ("BTCUSDT", "ETHUSDT", "BTCUSDC"):
            for t in (121_000, 124_000):
                await svc._on_mark_price_update(_event(sym, t))
        assert sorted(e.symbol for e in svc._mark_prices) == ["BTCUSDC", "BTCUSDT", "ETHUSDT"]

    async def test_volume_reduction_matches_the_estimate(self) -> None:
        svc = _service(60)
        for k in range(20 * 60):                             # one hour of 3 s updates
            await svc._on_mark_price_update(_event("BTCUSDT", k * 3000))
        assert len(svc._mark_prices) == 60                   # 1 per minute


class TestSetting:
    @pytest.fixture(autouse=True)
    def _env(self, monkeypatch):
        monkeypatch.setenv("BINANCE_API_KEY", "k")
        monkeypatch.setenv("BINANCE_API_SECRET", "s")
        monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@h:5432/d")
        monkeypatch.delenv("MARK_PRICE_SAMPLE_SECONDS", raising=False)

    def test_default_stores_everything(self) -> None:
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.mark_price_sample_seconds == 0
        assert s.loaded_summary()["mark_price_sampling"] == "every update"

    def test_value_is_read_from_env(self, monkeypatch) -> None:
        monkeypatch.setenv("MARK_PRICE_SAMPLE_SECONDS", "60")
        s = Settings(_env_file=None)  # type: ignore[call-arg]
        assert s.mark_price_sample_seconds == 60
        assert "60s" in s.loaded_summary()["mark_price_sampling"]

    @pytest.mark.parametrize("bad", ["-5", "3601"])
    def test_out_of_range_fails_at_boot(self, monkeypatch, bad) -> None:
        monkeypatch.setenv("MARK_PRICE_SAMPLE_SECONDS", bad)
        with pytest.raises(Exception, match="mark_price_sample_seconds"):
            Settings(_env_file=None)  # type: ignore[call-arg]

    def test_env_example_documents_the_setting_with_the_safe_default(self) -> None:
        text = (Path(__file__).resolve().parents[1] / ".env.example").read_text()
        assert "MARK_PRICE_SAMPLE_SECONDS=0" in text