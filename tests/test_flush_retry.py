"""A flush that fails because the database is briefly unreachable is retried;
anything else is dropped immediately (see storage/persistence_service.py)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import DBAPIError, OperationalError

from core.events import EventBus
from market.events import LiquidationEvent, MarkPriceUpdateEvent
from storage import persistence_service as ps
from storage import repository


class _FakeDb:
    @asynccontextmanager
    async def session(self):
        yield AsyncMock()


def _liq(t: int = 1) -> LiquidationEvent:
    return LiquidationEvent(
        timestamp_ms=t, symbol="BTCUSDT", side="SELL", order_type="LIMIT", time_in_force="IOC",
        quantity=Decimal(1), price=Decimal(2), avg_price=Decimal(2), status="FILLED",
        last_filled_qty=Decimal(1), filled_qty=Decimal(1), trade_time_ms=t,
    )


def _mark() -> MarkPriceUpdateEvent:
    return MarkPriceUpdateEvent(
        timestamp_ms=1, symbol="BTCUSDT", mark_price=Decimal(1), index_price=Decimal(1),
        estimated_settle_price=Decimal(1),
    )


def _service(delays: tuple[float, ...] = (0.0, 0.0, 0.0)) -> ps.StorageService:
    return ps.StorageService(EventBus(), _FakeDb(), retry_delays_s=delays)  # type: ignore[arg-type]


class _ServerDown(Exception):
    pass


STARTING_UP = DBAPIError("INSERT ...", {}, Exception("the database system is starting up"))


class TestClassification:
    @pytest.mark.parametrize(
        "exc",
        [
            STARTING_UP,
            ConnectionRefusedError("refused"),
            TimeoutError(),
            Exception("terminating connection due to administrator command"),
            Exception("connection is closed"),
            OperationalError("SELECT 1", {}, Exception("server closed the connection unexpectedly")),
            type("CannotConnectNowError", (Exception,), {})("x"),
        ],
    )
    def test_connection_level_errors_are_transient(self, exc: BaseException) -> None:
        assert ps._is_transient_db_error(exc)

    @pytest.mark.parametrize(
        "exc",
        [
            RuntimeError("boom"),
            DBAPIError("INSERT ...", {}, Exception("numeric field overflow")),
            DBAPIError("INSERT ...", {}, Exception('no partition of relation "candles" found for row')),
            ValueError("bad row"),
        ],
    )
    def test_data_errors_are_not_transient(self, exc: BaseException) -> None:
        assert not ps._is_transient_db_error(exc)

    def test_the_cause_chain_is_followed(self) -> None:
        try:
            try:
                raise _ServerDown("the database system is starting up")
            except _ServerDown as inner:
                raise RuntimeError("wrapper") from inner
        except RuntimeError as outer:
            assert ps._is_transient_db_error(outer)


class TestRetry:
    async def test_a_transient_failure_is_retried_and_written_once(self, monkeypatch) -> None:
        calls = {"n": 0}

        async def flaky(session, batch):
            calls["n"] += 1
            if calls["n"] <= 2:
                raise STARTING_UP
            return len(batch)

        monkeypatch.setattr(repository, "upsert_liquidations", flaky)
        svc = _service()
        await svc._on_liquidation(_liq(1))
        await svc._on_liquidation(_liq(2))
        await svc.flush()
        assert calls["n"] == 3
        stats = svc.liquidation_stats()
        assert (stats["received"], stats["stored"], stats["dropped"], stats["waiting"]) == (2, 2, 0, 0)
        assert "liquidations" not in svc._table_errors

    async def test_a_data_error_is_not_retried(self, monkeypatch) -> None:
        calls = {"n": 0}

        async def bad(session, batch):
            calls["n"] += 1
            raise DBAPIError("INSERT ...", {}, Exception("numeric field overflow"))

        monkeypatch.setattr(repository, "upsert_liquidations", bad)
        svc = _service()
        await svc._on_liquidation(_liq())
        await svc.flush()
        assert calls["n"] == 1
        assert svc.liquidation_stats()["dropped"] == 1 and "liquidations" in svc._table_errors

    async def test_retries_run_out_then_the_batch_is_dropped_and_other_tables_fail_fast(self, monkeypatch) -> None:
        liq_calls = {"n": 0}
        mark_calls = {"n": 0}

        async def down_liq(session, batch):
            liq_calls["n"] += 1
            raise STARTING_UP

        async def down_mark(session, batch):
            mark_calls["n"] += 1
            raise STARTING_UP

        monkeypatch.setattr(repository, "upsert_liquidations", down_liq)
        monkeypatch.setattr(repository, "upsert_mark_prices", down_mark)
        svc = _service(delays=(0.0, 0.0, 0.0))
        await svc._on_liquidation(_liq())
        await svc._on_mark_price_update(_mark())
        await svc.flush()
        # liquidations is written after mark_prices in the table order, so mark_prices
        # exhausts its retries first and liquidations then gets a single attempt.
        assert mark_calls["n"] == 4        # 1 try + 3 retries
        assert liq_calls["n"] == 1         # fails fast: the database is known to be down
        assert svc.liquidation_stats()["dropped"] == 1
        assert {"mark_prices", "liquidations"} <= set(svc._table_errors)

    async def test_waits_follow_the_configured_delays(self, monkeypatch) -> None:
        slept: list[float] = []

        async def fake_sleep(seconds: float) -> None:
            slept.append(seconds)

        monkeypatch.setattr(ps.asyncio, "sleep", fake_sleep)

        async def down(session, batch):
            raise STARTING_UP

        monkeypatch.setattr(repository, "upsert_liquidations", down)
        svc = _service(delays=(1.0, 2.0, 4.0, 8.0))
        await svc._on_liquidation(_liq())
        await svc.flush()
        assert slept == [1.0, 2.0, 4.0, 8.0]

    def test_the_default_wait_covers_a_postgres_restart_but_not_forever(self) -> None:
        assert 10 <= sum(ps._RETRY_DELAYS_S) <= 30