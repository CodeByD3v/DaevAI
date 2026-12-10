"""Regression tests for the numeric-overflow bug found in a real run:
NUMERIC(24, 10) allows only 14 integer digits, but DOGEUSDT's open
interest (~2.6e14 units) needs 15, so Postgres raised "numeric field
overflow". Columns are now NUMERIC(38, 10) and migration c3e8a1f5d927
widens existing databases."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy import Numeric
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

import storage.models  # noqa: F401  (registers tables on Base.metadata)
from core.database import Base

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "storage" / "migrations" / "versions" / "c3e8a1f5d927_widen_numeric_columns.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("widen_migration", _MIGRATION)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


# Numeric columns that are intentionally NOT price/quantity-sized.
# funding_rate is a small ratio (|rate| << 1), so NUMERIC(12, 10) is plenty.
_NARROW_ON_PURPOSE = {("funding_rates", "funding_rate"), ("funding_settlements", "rate")}

# Tables created (already at NUMERIC(38, 10)) by migrations AFTER the widening
# migration, so they are not in its WIDENED_COLUMNS. Each has its own
# migration-matches-ORM test (e.g. tests/test_liquidations.py).
_CREATED_LATER = {"liquidations", "signals", "signal_outcomes", "funding_settlements"}

# Columns added to an existing table by a later migration (so they are not in
# the widening migration's list). Covered by tests/test_taker_buy.py.
_ADDED_LATER = {("candles", "taker_buy_volume"), ("candles", "taker_buy_quote_volume")}


def _orm_wide_numeric_columns() -> dict[str, set[str]]:
    """Every Numeric column except the deliberately narrow ones."""
    out: dict[str, set[str]] = {}
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if isinstance(col.type, Numeric) and (table.name, col.name) not in _NARROW_ON_PURPOSE | _ADDED_LATER:
                out.setdefault(table.name, set()).add(col.name)
    return out


class TestOrmPrecision:
    def test_every_price_and_quantity_column_is_38_10(self) -> None:
        cols = _orm_wide_numeric_columns()
        assert cols, "expected price/quantity columns in the ORM"
        for table, names in cols.items():
            for name in names:
                t = Base.metadata.tables[table].columns[name].type
                assert (t.precision, t.scale) == (38, 10), f"{table}.{name} is {t.precision},{t.scale}"  # type: ignore[attr-defined]

    def test_funding_rate_stays_narrow(self) -> None:
        t = Base.metadata.tables["funding_rates"].columns["funding_rate"].type
        assert (t.precision, t.scale) == (12, 10)  # type: ignore[attr-defined]

    def test_ddl_renders_38_10_for_postgres(self) -> None:
        ddl = str(CreateTable(Base.metadata.tables["open_interest"]).compile(dialect=postgresql.dialect()))
        assert "NUMERIC(38, 10)" in ddl and "NUMERIC(24, 10)" not in ddl

    def test_value_that_overflowed_before_fits_the_new_limit(self) -> None:
        doge_oi = 257_669_452_451_910  # 15 integer digits, from the real failure
        assert doge_oi >= 10 ** (24 - 10)  # did NOT fit NUMERIC(24, 10)
        assert doge_oi < 10 ** (38 - 10)  # fits NUMERIC(38, 10)


class TestMigrationMatchesOrm:
    """The migration hand-lists columns (it cannot import the ORM safely),
    so this fails loudly if a column is added/removed without updating it."""

    def test_migration_column_list_equals_orm(self) -> None:
        mig = _load_migration()
        listed = {t: set(cols) for t, cols in mig.WIDENED_COLUMNS.items()}
        orm = {t: c for t, c in _orm_wide_numeric_columns().items() if t not in _CREATED_LATER}
        assert listed == orm

    def test_revision_chain(self) -> None:
        mig = _load_migration()
        assert mig.revision == "c3e8a1f5d927"
        assert mig.down_revision == "ad4f9623a602"

    def test_upgrade_and_downgrade_emit_alter_for_every_table(self, monkeypatch) -> None:
        mig = _load_migration()
        statements: list[str] = []
        monkeypatch.setattr(mig.op, "execute", statements.append)

        mig.upgrade()
        assert len(statements) == len(mig.WIDENED_COLUMNS)
        assert all("TYPE NUMERIC(38, 10)" in s for s in statements)
        assert any(s.startswith("ALTER TABLE candles ") and "volume" in s for s in statements)

        statements.clear()
        mig.downgrade()
        assert all("TYPE NUMERIC(24, 10)" in s for s in statements)

    def test_funding_rate_deliberately_untouched(self) -> None:
        assert "funding_rates" not in _load_migration().WIDENED_COLUMNS