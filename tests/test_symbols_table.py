"""The `symbols` reference table: parsing -> event -> buffering -> upsert SQL.

Why it exists: data tables store only the symbol name, so "USDT
perpetuals only" would otherwise be guessed from names such as
BTCUSDT_261225, and delisted symbols would silently drop out of research
(survivorship bias).
"""

from __future__ import annotations

import re
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from core.events import EventBus
from market.events import SymbolsRefreshedEvent
from market.symbols import parse_symbols
from shared.models import Symbol
from storage import persistence_service as ps
from storage import repository
from storage.models import SymbolRecord

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "d5f2b7a9c314_add_symbols_table.py"
)


def _entry(symbol="BTCUSDT", **extra) -> dict:
    base = {
        "symbol": symbol, "baseAsset": "BTC", "quoteAsset": "USDT", "status": "TRADING",
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.10"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001"},
        ],
    }
    base.update(extra)
    return base


def _sym(name="BTCUSDT", **kw) -> Symbol:
    d = {"name": name, "base_asset": "BTC", "quote_asset": "USDT", "tick_size": Decimal("0.1"),
         "lot_size": Decimal("0.001"), "max_leverage": 20}
    d.update(kw)
    return Symbol(**d)


class TestParsing:
    def test_listing_metadata_is_captured(self) -> None:
        raw = {"symbols": [_entry(
            "BTCUSDT_261225", contractType="CURRENT_QUARTER", marginAsset="USDT",
            underlyingType="COIN", underlyingSubType=["PoW", "Layer-1"],
            onboardDate=1_700_000_000_000, deliveryDate=1_798_156_800_000,
        )]}
        s = parse_symbols(raw)[0]
        assert (s.contract_type, s.margin_asset, s.underlying_type) == ("CURRENT_QUARTER", "USDT", "COIN")
        assert s.underlying_sub_type == "PoW,Layer-1"
        assert (s.onboard_date_ms, s.delivery_date_ms) == (1_700_000_000_000, 1_798_156_800_000)
        assert s.status == "TRADING"

    def test_missing_metadata_defaults_instead_of_dropping_the_symbol(self) -> None:
        s = parse_symbols({"symbols": [_entry()]})[0]
        assert s.contract_type == "" and s.underlying_sub_type == ""
        assert s.onboard_date_ms is None and s.delivery_date_ms is None

    def test_non_trading_status_is_kept_raw_and_inactive(self) -> None:
        s = parse_symbols({"symbols": [_entry(status="SETTLING")]})[0]
        assert s.status == "SETTLING" and s.is_active is False

    def test_garbage_dates_become_unknown_not_errors(self) -> None:
        s = parse_symbols({"symbols": [_entry(onboardDate="soon", deliveryDate=None)]})[0]
        assert s.onboard_date_ms is None and s.delivery_date_ms is None

    def test_non_ascii_and_usdc_symbols_pass_through(self) -> None:
        names = [e.name for e in parse_symbols({"symbols": [_entry("币安人生USDT"), _entry("BTCUSDC")]})]
        assert names == ["币安人生USDT", "BTCUSDC"]


class TestUpsertSql:
    @staticmethod
    async def _compile(events) -> str:
        captured = []

        class _Session:
            async def execute(self, stmt):
                captured.append(stmt)

        await repository.upsert_symbols(_Session(), events)  # type: ignore[arg-type]
        return str(captured[0].compile(dialect=postgresql.dialect()))

    async def test_is_a_real_upsert_that_preserves_first_seen(self) -> None:
        sql = await self._compile([SymbolsRefreshedEvent(symbols=(_sym(),), timestamp_ms=5)])
        assert "ON CONFLICT (symbol) DO UPDATE" in sql
        update_part = sql.split("DO UPDATE SET")[1]
        assert "last_seen_ms" in update_part and "status" in update_part
        assert "first_seen_ms" not in update_part  # set once, never overwritten

    async def test_only_the_latest_snapshot_in_a_batch_is_written(self) -> None:
        old = SymbolsRefreshedEvent(symbols=(_sym("OLDUSDT"),), timestamp_ms=1)
        new = SymbolsRefreshedEvent(symbols=(_sym("NEWUSDT"),), timestamp_ms=2)
        captured = []

        class _Session:
            async def execute(self, stmt):
                captured.append(stmt)

        n = await repository.upsert_symbols(_Session(), [old, new])  # type: ignore[arg-type]
        assert n == 1
        params = captured[0].compile(dialect=postgresql.dialect()).params
        assert "NEWUSDT" in params.values() and "OLDUSDT" not in params.values()

    async def test_large_universe_is_chunked_under_the_parameter_limit(self) -> None:
        syms = tuple(_sym(f"S{i}USDT") for i in range(1200))
        captured = []

        class _Session:
            async def execute(self, stmt):
                captured.append(stmt)

        n = await repository.upsert_symbols(  # type: ignore[arg-type]
            _Session(), [SymbolsRefreshedEvent(symbols=syms, timestamp_ms=1)],  # type: ignore[arg-type]
        )
        assert n == 1200 and len(captured) == 3  # 500 + 500 + 200

    async def test_empty_input_writes_nothing(self) -> None:
        assert await repository.upsert_symbols(object(), []) == 0  # type: ignore[arg-type]


class TestMigrationMatchesOrm:
    def test_columns_in_migration_equal_orm_columns(self) -> None:
        ddl = _MIGRATION.read_text(encoding="utf-8")
        body = ddl.split("CREATE TABLE IF NOT EXISTS symbols (")[1].split("PRIMARY KEY")[0]
        migration_cols = set(re.findall(r"^\s{12}([a-z_]+)\s+(?:VARCHAR|BIGINT)", body, re.MULTILINE))
        assert migration_cols == {c.name for c in SymbolRecord.__table__.columns}

    def test_revision_chain(self) -> None:
        text = _MIGRATION.read_text(encoding="utf-8")
        assert 'revision: str = "d5f2b7a9c314"' in text
        assert '"c3e8a1f5d927"' in text


class _FakeDatabase:
    @asynccontextmanager
    async def session(self):
        yield object()


@pytest.fixture()
def service(monkeypatch) -> ps.StorageService:
    for name in ("upsert_candles", "upsert_trades", "upsert_funding_rates",
                 "upsert_open_interest", "upsert_mark_prices", "upsert_symbols"):
        monkeypatch.setattr(ps.repository, name, AsyncMock(return_value=0))
    return ps.StorageService(EventBus(), _FakeDatabase())  # type: ignore[arg-type]


class TestStorageService:
    async def test_snapshot_is_flushed_to_the_symbols_table(self, service) -> None:
        ev = SymbolsRefreshedEvent(symbols=(_sym(),), timestamp_ms=1)
        await service._on_symbols_refreshed(ev)
        await service.flush()
        ps.repository.upsert_symbols.assert_awaited_once()  # type: ignore[attr-defined]
        assert service._last_flush_counts == {"symbols": 1}

    async def test_newer_snapshot_replaces_an_unflushed_older_one(self, service) -> None:
        await service._on_symbols_refreshed(SymbolsRefreshedEvent(symbols=(_sym("A"),), timestamp_ms=1))
        await service._on_symbols_refreshed(SymbolsRefreshedEvent(symbols=(_sym("B"),), timestamp_ms=2))
        assert len(service._symbols) == 1
        await service.flush()
        _, batch = ps.repository.upsert_symbols.call_args.args  # type: ignore[attr-defined]
        assert [e.timestamp_ms for e in batch] == [2]

    async def test_symbols_failure_does_not_block_other_tables(self, service) -> None:
        from tests.test_persistence_service import _tick_event

        ps.repository.upsert_symbols.side_effect = RuntimeError("boom")  # type: ignore[attr-defined]
        await service._on_market_tick(_tick_event())
        await service._on_symbols_refreshed(SymbolsRefreshedEvent(symbols=(_sym(),), timestamp_ms=1))
        await service.flush()
        ps.repository.upsert_trades.assert_awaited_once()  # type: ignore[attr-defined]
        assert "symbols: boom" in (service._last_flush_error or "")

    async def test_subscribes_on_start(self, monkeypatch) -> None:
        bus = EventBus()
        svc = ps.StorageService(bus, _FakeDatabase())  # type: ignore[arg-type]
        await svc.start()
        try:
            await bus.publish(SymbolsRefreshedEvent(symbols=(_sym(),), timestamp_ms=1))
            assert len(svc._symbols) == 1
        finally:
            await svc.stop()


class TestMarketServicePublishes:
    @pytest.fixture()
    def market(self, monkeypatch):
        from core.config import Settings
        from market.market_service import MarketService

        monkeypatch.setenv("BINANCE_API_KEY", "t")
        monkeypatch.setenv("BINANCE_API_SECRET", "t")
        monkeypatch.setenv("POSTGRES_USER", "t")
        monkeypatch.setenv("POSTGRES_PASSWORD", "t")
        svc = MarketService(EventBus(), Settings(_env_file=None))  # type: ignore[call-arg]
        published: list = []

        class _Bus:
            async def publish(self, event):
                published.append(event)

        svc._event_bus = _Bus()  # type: ignore[assignment]
        svc._symbol_registry._symbols = {s.name: s for s in (_sym("BTCUSDT"), _sym("OLDUSDT", is_active=False))}
        return svc, published

    async def test_publishes_all_symbols_including_inactive(self, market) -> None:
        svc, published = market
        await svc._publish_symbol_universe()
        assert len(published) == 1 and isinstance(published[0], SymbolsRefreshedEvent)
        assert {s.name for s in published[0].symbols} == {"BTCUSDT", "OLDUSDT"}  # delisted ones too

    async def test_refresh_publishes_even_when_the_active_set_is_unchanged(self, market) -> None:
        svc, published = market
        svc._symbol_registry.refresh = AsyncMock()  # type: ignore[method-assign]
        await svc._refresh_symbols()  # active set identical before/after -> early return path
        assert len(published) == 1

    async def test_publish_failure_never_breaks_the_caller(self, market) -> None:
        svc, _ = market

        class _Boom:
            async def publish(self, event):
                raise RuntimeError("bus down")

        svc._event_bus = _Boom()  # type: ignore[assignment]
        await svc._publish_symbol_universe()  # must not raise