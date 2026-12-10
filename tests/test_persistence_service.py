"""Unit tests for storage/persistence_service.py's buffering/flush
behavior. The DB session and repository upsert calls are mocked --
this file proves the buffering/flush *orchestration* is correct, not
that Postgres actually persists the rows (see tests/test_storage_repository.py
and the Postgres-only conflict-handling note there for that boundary)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest

from core.events import EventBus
from market.events import (
    CandleClosedEvent,
    FundingRateEvent,
    MarketTickEvent,
    OpenInterestEvent,
)
from storage import persistence_service as ps


class _FakeDatabase:
    """Minimal stand-in for core.database.Database -- only .session()
    is used by StorageService.flush()."""

    def __init__(self) -> None:
        self.session_entries = 0

    @asynccontextmanager
    async def session(self):
        self.session_entries += 1
        yield object()  # StorageService never touches the session itself, only passes it through to repository.*


def _candle_event(**overrides) -> CandleClosedEvent:
    defaults = {
        "symbol": "BTCUSDT", "timeframe": "1h", "open_time_ms": 1000,
        "open": Decimal(1), "high": Decimal(1), "low": Decimal(1), "close": Decimal(1),
        "volume": Decimal(1), "quote_volume": Decimal(1), "trade_count": 1, "timestamp_ms": 1000,
    }
    defaults.update(overrides)
    return CandleClosedEvent(**defaults)  # type: ignore[arg-type]


def _tick_event(**overrides) -> MarketTickEvent:
    defaults = {
        "symbol": "BTCUSDT", "price": Decimal(1), "quantity": Decimal(1),
        "is_buyer_maker": True, "trade_id": 1, "timestamp_ms": 1000,
    }
    defaults.update(overrides)
    return MarketTickEvent(**defaults)  # type: ignore[arg-type]


def _funding_event(**overrides) -> FundingRateEvent:
    defaults = {
        "symbol": "BTCUSDT", "funding_rate": Decimal("0.0001"),
        "funding_time_ms": 1000, "next_funding_time_ms": 2000, "timestamp_ms": 1000,
    }
    defaults.update(overrides)
    return FundingRateEvent(**defaults)  # type: ignore[arg-type]


def _oi_event(**overrides) -> OpenInterestEvent:
    defaults = {
        "symbol": "BTCUSDT", "open_interest": Decimal(1),
        "open_interest_value": Decimal(1), "timestamp_ms": 1000,
    }
    defaults.update(overrides)
    return OpenInterestEvent(**defaults)  # type: ignore[arg-type]


@pytest.fixture()
def service(monkeypatch: pytest.MonkeyPatch) -> ps.StorageService:
    monkeypatch.setattr(ps.repository, "upsert_candles", AsyncMock(return_value=0))
    monkeypatch.setattr(ps.repository, "upsert_trades", AsyncMock(return_value=0))
    monkeypatch.setattr(ps.repository, "upsert_funding_rates", AsyncMock(return_value=0))
    monkeypatch.setattr(ps.repository, "upsert_open_interest", AsyncMock(return_value=0))
    return ps.StorageService(EventBus(), _FakeDatabase(), max_buffer_size=3)  # type: ignore[arg-type]


class TestEventHandlersBuffer:
    async def test_candle_event_is_buffered(self, service: ps.StorageService) -> None:
        await service._on_candle_closed(_candle_event())
        assert len(service._candles) == 1

    async def test_tick_event_is_buffered(self, service: ps.StorageService) -> None:
        await service._on_market_tick(_tick_event())
        assert len(service._trades) == 1

    async def test_funding_event_is_buffered(self, service: ps.StorageService) -> None:
        await service._on_funding_rate(_funding_event())
        assert len(service._funding) == 1

    async def test_oi_event_is_buffered(self, service: ps.StorageService) -> None:
        await service._on_open_interest(_oi_event())
        assert len(service._open_interest) == 1


class TestFlush:
    async def test_empty_flush_does_not_open_a_session(self, service: ps.StorageService) -> None:
        await service.flush()
        assert service._database.session_entries == 0  # type: ignore[attr-defined]

    async def test_flush_calls_upsert_with_buffered_events_and_clears_buffer(self, service: ps.StorageService) -> None:
        await service._on_candle_closed(_candle_event())
        await service._on_candle_closed(_candle_event(open_time_ms=2000))

        await service.flush()

        ps.repository.upsert_candles.assert_awaited_once()  # type: ignore[attr-defined]
        _, called_batch = ps.repository.upsert_candles.call_args.args  # type: ignore[attr-defined]
        assert len(called_batch) == 2
        assert service._candles == []  # drained

    async def test_flush_is_a_noop_second_time_with_nothing_new(self, service: ps.StorageService) -> None:
        await service._on_candle_closed(_candle_event())
        await service.flush()
        ps.repository.upsert_candles.reset_mock()  # type: ignore[attr-defined]

        await service.flush()
        ps.repository.upsert_candles.assert_not_called()  # type: ignore[attr-defined]

    async def test_threshold_triggers_immediate_flush(self, service: ps.StorageService) -> None:
        # max_buffer_size=3 in the fixture
        for i in range(3):
            await service._on_market_tick(_tick_event(trade_id=i))

        # The threshold-triggered flush should have already drained the buffer.
        assert service._trades == []
        ps.repository.upsert_trades.assert_awaited_once()  # type: ignore[attr-defined]

    async def test_flush_failure_is_logged_and_swallowed_not_raised(self, service: ps.StorageService) -> None:
        ps.repository.upsert_candles.side_effect = RuntimeError("db unreachable")  # type: ignore[attr-defined]
        await service._on_candle_closed(_candle_event())

        await service.flush()  # must not raise

        assert service._last_flush_error is not None
        assert "db unreachable" in service._last_flush_error


class TestHealth:
    async def test_unhealthy_before_start(self, service: ps.StorageService) -> None:
        status = await service.health()
        assert status.healthy is False
        assert status.detail == "not started"

    async def test_healthy_after_start_with_no_errors(self, service: ps.StorageService) -> None:
        await service.start()
        try:
            status = await service.health()
            assert status.healthy is True
        finally:
            await service.stop()

    async def test_unhealthy_after_flush_error(self, service: ps.StorageService) -> None:
        await service.start()
        try:
            ps.repository.upsert_candles.side_effect = RuntimeError("boom")  # type: ignore[attr-defined]
            await service._on_candle_closed(_candle_event())
            await service.flush()

            status = await service.health()
            assert status.healthy is False
            assert "boom" in status.detail
        finally:
            await service.stop()


class TestStopFlushesRemainingBuffer:
    async def test_stop_flushes_pending_events(self, service: ps.StorageService) -> None:
        await service.start()
        await service._on_candle_closed(_candle_event())
        await service.stop()

        ps.repository.upsert_candles.assert_awaited_once()  # type: ignore[attr-defined]


class TestFlushIsolatesTables:
    """Regression: flush() used one transaction for all five tables, so a
    single bad row in one (a real numeric overflow on open_interest) made
    Postgres abort everything, dropping that window's trades, candles and
    mark prices too. Each table must now succeed or fail on its own."""

    async def _load_all(self, service: ps.StorageService) -> None:
        await service._on_candle_closed(_candle_event())
        await service._on_market_tick(_tick_event())
        await service._on_funding_rate(_funding_event())
        await service._on_open_interest(_oi_event())

    async def test_failing_table_does_not_block_the_others(self, service: ps.StorageService) -> None:
        ps.repository.upsert_open_interest.side_effect = RuntimeError("numeric field overflow")  # type: ignore[attr-defined]
        await self._load_all(service)

        await service.flush()

        ps.repository.upsert_candles.assert_awaited_once()  # type: ignore[attr-defined]
        ps.repository.upsert_trades.assert_awaited_once()  # type: ignore[attr-defined]
        ps.repository.upsert_funding_rates.assert_awaited_once()  # type: ignore[attr-defined]
        ps.repository.upsert_open_interest.assert_awaited_once()  # type: ignore[attr-defined]  # attempted, failed
        assert set(service._last_flush_counts) == {"candles", "trades", "funding_rates"}

    async def test_error_names_the_failing_table_and_health_reports_it(self, service: ps.StorageService) -> None:
        await service.start()
        try:
            ps.repository.upsert_open_interest.side_effect = RuntimeError("numeric field overflow")  # type: ignore[attr-defined]
            await self._load_all(service)
            await service.flush()

            assert service._last_flush_error is not None
            assert "open_interest: numeric field overflow" in service._last_flush_error
            assert "candles" not in service._last_flush_error
            status = await service.health()
            assert status.healthy is False and "open_interest" in status.detail
        finally:
            await service.stop()

    async def test_error_clears_when_that_table_next_succeeds(self, service: ps.StorageService) -> None:
        ps.repository.upsert_open_interest.side_effect = RuntimeError("boom")  # type: ignore[attr-defined]
        await service._on_open_interest(_oi_event())
        await service.flush()
        assert service._last_flush_error is not None

        ps.repository.upsert_open_interest.side_effect = None  # type: ignore[attr-defined]
        await service._on_open_interest(_oi_event(timestamp_ms=2000))
        await service.flush()
        assert service._last_flush_error is None

    async def test_unrelated_table_success_does_not_clear_another_tables_error(self, service: ps.StorageService) -> None:
        ps.repository.upsert_open_interest.side_effect = RuntimeError("boom")  # type: ignore[attr-defined]
        await service._on_open_interest(_oi_event())
        await service.flush()

        await service._on_market_tick(_tick_event())  # only trades this time
        await service.flush()
        assert service._last_flush_error is not None and "open_interest" in service._last_flush_error

    async def test_each_table_gets_its_own_session(self, service: ps.StorageService) -> None:
        await self._load_all(service)
        before = service._database.session_entries  # type: ignore[attr-defined]
        await service.flush()
        assert service._database.session_entries - before == 4  # type: ignore[attr-defined]  # candles, trades, funding, oi