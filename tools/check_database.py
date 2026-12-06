"""
Database check -- answers one question: "is my Postgres set up correctly
for DaevAI?" Works the same whether Postgres is installed natively on
the machine (the recommended way for 24/7 data collection) or started
with ``docker compose up -d`` (convenient for development).

Run from the project root, after ``alembic upgrade head``:

    python tools/check_database.py

What it checks, in order (each prints [ OK ] / [FAIL] / [WARN]; a failure
prints an ACTION line saying what to do):

  1. Config      -- the DB settings in .env resolve (password never printed).
  2. Connect     -- the server answers and is a supported version (15+).
  3. Migrations  -- the database is at the latest Alembic revision.
  4. Tables      -- all six tables exist; ``candles`` and ``trades`` are
                    partitioned and the current period (day for trades, month for candles) has a partition.
  5. Round-trip  -- writes and reads back real rows through the same
                    repository code the app uses, including (a) a value
                    that overflowed the old NUMERIC(24,10) columns, (b)
                    the same row twice to prove ON CONFLICT DO NOTHING
                    de-duplicates, and (c) a trade row, which exercises
                    the monthly partition routing.

Nothing is left behind: the round-trip runs inside a transaction that is
rolled back. Exit code is 0 only if nothing failed, so it can gate a
script or CI job.
"""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url

from core.config import get_config
from core.database import Database
from market.events import (
    LiquidationEvent,
    MarketTickEvent,
    OpenInterestEvent,
    StreamGapEvent,
    SymbolsRefreshedEvent,
)
from shared.models import Symbol
from storage import repository

MIN_SERVER_VERSION = 150000  # Postgres 15, as stated in README.md
EXPECTED_CANDLE_COLUMNS = ("taker_buy_volume", "taker_buy_quote_volume")

EXPECTED_TABLES = (
    "candles",
    "trades",
    "funding_rates",
    "funding_settlements",
    "funding_settlement_issues",
    "open_interest",
    "mark_prices",
    "mark_price_klines",
    "symbols",
    "collection_runs",
    "liquidations",
    "stream_gaps",
    "signals",
    "signal_outcomes",
    "paper_state",
)
PARTITIONED = ("candles", "trades")

# A value with 15 integer digits: DOGE's open interest on testnet, which
# overflowed NUMERIC(24, 10) in a real run (see docs/ROADMAP.md Phase 2).
_BIG_VALUE = Decimal("257669452451910.1234567890")
# Deliberately non-ASCII: Binance lists symbols with Chinese names (e.g.
# 币安人生USDT), and a database that is not UTF-8 cannot store them -- which
# would make a whole table's flush fail. Writing one proves it can.
_SENTINEL_SYMBOL = "ZZ检查USDT"

OK, FAIL, WARN = "OK", "FAIL", "WARN"


@dataclass
class CheckResult:
    name: str
    status: str
    detail: str = ""
    action: str = ""


# ── helpers (pure, unit-tested) ──────────────────────────────────────────────


def describe_url(url: str) -> str:
    """host:port/database as user -- never includes the password."""
    u = make_url(url)
    return f"{u.host}:{u.port}/{u.database} as {u.username}"


def explain_connect_error(exc: BaseException, url: str) -> str:
    """Turn a raw driver exception into a plain-language ACTION line."""
    u = make_url(url)
    name = type(exc).__name__
    msg = str(exc).lower()
    if name == "InvalidPasswordError" or "password authentication failed" in msg:
        return (
            f"Wrong password or user. Make POSTGRES_USER / POSTGRES_PASSWORD in .env "
            f"match the Postgres role '{u.username}' (in psql: "
            f"ALTER USER {u.username} PASSWORD '...';)."
        )
    if name == "InvalidCatalogNameError" or ("database" in msg and "does not exist" in msg):
        return (
            f"The database '{u.database}' doesn't exist yet. Create it once in psql: "
            f"CREATE DATABASE {u.database} OWNER {u.username};"
        )
    if isinstance(exc, (ConnectionRefusedError, OSError)) or "connect call failed" in msg:
        return (
            f"Nothing is listening on {u.host}:{u.port}. Is Postgres running? "
            f"Native install: check the 'postgresql-x64-*' service in Windows Services. "
            f"Docker: run `docker compose up -d`. Also check POSTGRES_PORT in .env "
            f"(native default is 5432; this project's docker-compose uses 5433)."
        )
    return f"Unexpected error ({name}). See the message above and check your .env database settings."


_UTF8_FIX = (
    "Create the database with UTF8: in psql, "
    "CREATE DATABASE daevai OWNER daevai ENCODING 'UTF8' TEMPLATE template0; "
    "(on Windows you may also need LC_COLLATE/LC_CTYPE set, e.g. 'en-US'), "
    "then run `alembic upgrade head` again."
)


def encoding_problem(encoding: str) -> str | None:
    """None if the database encoding can store Binance symbol names, else an ACTION line."""
    if encoding.upper() == "UTF8":
        return None
    return (
        f"The database encoding is {encoding}, not UTF8. Binance lists symbols with Chinese "
        "names, which this database cannot store, so those rows (and the whole batch they are "
        f"in) would be rejected. {_UTF8_FIX}"
    )


# ── checks ───────────────────────────────────────────────────────────────────


async def check_connect(db: Database, url: str) -> CheckResult:
    try:
        async with db.session() as session:
            version = (await session.execute(text("SHOW server_version"))).scalar_one()
            num = int((await session.execute(text("SHOW server_version_num"))).scalar_one())
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        return CheckResult("Connect", FAIL, f"{type(exc).__name__}: {exc}", explain_connect_error(exc, url))
    if num < MIN_SERVER_VERSION:
        return CheckResult(
            "Connect", FAIL, f"Postgres {version} is too old",
            "Install Postgres 15 or newer (16+ recommended; matches docker-compose.yml).",
        )
    async with db.session() as session:
        encoding = (await session.execute(text("SHOW server_encoding"))).scalar_one()
    problem = encoding_problem(encoding)
    if problem:
        return CheckResult("Connect", FAIL, f"Postgres {version}, database encoding {encoding}", problem)
    return CheckResult("Connect", OK, f"Postgres {version}, encoding {encoding}")


def _alembic_head() -> str:
    cfg = AlembicConfig(str(ROOT / "alembic.ini"))
    return ScriptDirectory.from_config(cfg).get_current_head() or ""


async def check_migrations(db: Database) -> CheckResult:
    head = _alembic_head()
    async with db.session() as session:
        has_table = (
            await session.execute(text("SELECT to_regclass('public.alembic_version') IS NOT NULL"))
        ).scalar_one()
        current = (
            (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
            if has_table
            else None
        )
    if current == head:
        return CheckResult("Migrations", OK, f"at head ({head})")
    return CheckResult(
        "Migrations", FAIL, f"database is at {current or 'no migrations'}, code expects {head}",
        "Run `alembic upgrade head` (stop main.py first if it is running).",
    )


async def check_tables(db: Database) -> list[CheckResult]:
    results: list[CheckResult] = []
    async with db.session() as session:
        rows = await session.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        )
        present = {r[0] for r in rows}
        missing = [t for t in EXPECTED_TABLES if t not in present]
        if missing:
            return [CheckResult(
                "Tables", FAIL, f"missing: {', '.join(missing)}", "Run `alembic upgrade head`.",
            )]
        results.append(CheckResult("Tables", OK, f"all {len(EXPECTED_TABLES)} present"))

        have_cols = {
            r[0]
            for r in await session.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'candles'"
                )
            )
        }
        absent = [c for c in EXPECTED_CANDLE_COLUMNS if c not in have_cols]
        if absent:
            return [*results, CheckResult(
                "Candle columns", FAIL, f"candles is missing: {', '.join(absent)}",
                "Run `alembic upgrade head`.",
            )]
        results.append(CheckResult("Candle columns", OK, "taker-buy volume columns present"))

        for table in PARTITIONED:
            n = (
                await session.execute(
                    text(
                        "SELECT count(*) FROM pg_inherits "
                        "WHERE inhparent = to_regclass(:t)"
                    ),
                    {"t": f"public.{table}"},
                )
            ).scalar_one()
            if n == 0:
                results.append(CheckResult(
                    f"Partitions ({table})", FAIL, "no partitions found",
                    "Run `alembic upgrade head`; if it is already at head, the table was "
                    "created unpartitioned (e.g. via create_all) -- recreate the database.",
                ))
                continue
            now_ms = int(time.time() * 1000)
            has_current = await _has_partition_for(session, table, now_ms)
            if has_current:
                results.append(CheckResult(f"Partitions ({table})", OK, f"{n} partitions, current period covered"))
            else:
                results.append(CheckResult(
                    f"Partitions ({table})", FAIL, f"{n} partitions, none covers the current period",
                    "Start main.py (its maintenance job creates upcoming partitions) or run "
                    "`alembic upgrade head`. Inserts for the current period will fail until then.",
                ))
    return results


async def _has_partition_for(session, table: str, ms: int) -> bool:
    """True if some child partition's bounds contain ``ms`` (read from
    Postgres's own partition-bound expressions)."""
    rows = await session.execute(
        text(
            "SELECT pg_get_expr(c.relpartbound, c.oid) FROM pg_inherits i "
            "JOIN pg_class c ON c.oid = i.inhrelid "
            "WHERE i.inhparent = to_regclass(:t)"
        ),
        {"t": f"public.{table}"},
    )
    for (bound,) in rows:
        # e.g. "FOR VALUES FROM ('1788220800000') TO ('1790812800000')"
        nums = [int(x) for x in "".join(c if c.isdigit() else " " for c in bound).split()]
        if len(nums) >= 2 and nums[0] <= ms < nums[1]:
            return True
    return False


async def check_roundtrip(db: Database) -> CheckResult:
    now_ms = int(time.time() * 1000)
    oi = OpenInterestEvent(
        timestamp_ms=now_ms, symbol=_SENTINEL_SYMBOL,
        open_interest=_BIG_VALUE, open_interest_value=Decimal("1.5"),
    )
    trade = MarketTickEvent(
        timestamp_ms=now_ms, symbol=_SENTINEL_SYMBOL, price=Decimal("0.2"),
        quantity=Decimal(3), is_buyer_maker=False, trade_id=1,
    )
    # A symbol that is deliberately NOT in `symbols`: a brand-new listing can
    # liquidate before the next symbols refresh, and that write must succeed.
    liquidation = LiquidationEvent(
        timestamp_ms=now_ms, symbol="ZZNEWLISTINGUSDT", side="SELL", order_type="LIMIT",
        time_in_force="IOC", quantity=Decimal(2), price=Decimal("0.1"), avg_price=Decimal("0.1"),
        status="FILLED", last_filled_qty=Decimal(2), filled_qty=Decimal(2), trade_time_ms=now_ms,
    )

    def _snapshot(status: str, ts: int) -> SymbolsRefreshedEvent:
        sym = Symbol(
            name=_SENTINEL_SYMBOL, base_asset="ZZ", quote_asset="USDT", tick_size=Decimal("0.1"),
            lot_size=Decimal("0.001"), max_leverage=20, status=status, contract_type="PERPETUAL",
        )
        return SymbolsRefreshedEvent(symbols=(sym,), timestamp_ms=ts)

    try:
        async with db.session() as session:
            try:
                await repository.upsert_symbols(session, [_snapshot("TRADING", now_ms)])
                await repository.upsert_symbols(session, [_snapshot("BREAK", now_ms + 5)])  # same symbol, later
                sym_row = (
                    await session.execute(
                        text("SELECT status, first_seen_ms, last_seen_ms, count(*) OVER () FROM symbols WHERE symbol = :s"),
                        {"s": _SENTINEL_SYMBOL},
                    )
                ).one()
                await repository.upsert_open_interest(session, [oi])
                await repository.upsert_open_interest(session, [oi])  # duplicate on purpose
                await repository.upsert_trades(session, [trade])
                liq_first = await repository.upsert_liquidations(session, [liquidation])
                liq_again = await repository.upsert_liquidations(session, [liquidation])  # duplicate on purpose
                gap = StreamGapEvent(
                    timestamp_ms=now_ms, stream="zz_check", started_ms=now_ms, ended_ms=now_ms + 9000,
                    reason="check_database",
                )
                gap_first = await repository.upsert_stream_gaps(session, [gap])
                gap_again = await repository.upsert_stream_gaps(session, [gap])
                n_liq = (
                    await session.execute(
                        text("SELECT count(*) FROM liquidations WHERE symbol = 'ZZNEWLISTINGUSDT'"),
                    )
                ).scalar_one()
                n_oi = (
                    await session.execute(
                        text("SELECT count(*) FROM open_interest WHERE symbol = :s"),
                        {"s": _SENTINEL_SYMBOL},
                    )
                ).scalar_one()
                back = (
                    await session.execute(
                        text("SELECT open_interest FROM open_interest WHERE symbol = :s"),
                        {"s": _SENTINEL_SYMBOL},
                    )
                ).scalar_one()
                n_tr = (
                    await session.execute(
                        text("SELECT count(*) FROM trades WHERE symbol = :s"), {"s": _SENTINEL_SYMBOL},
                    )
                ).scalar_one()
            finally:
                await session.rollback()  # leave nothing behind, pass or fail
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        hint = "Run `alembic upgrade head`."
        if "numeric field overflow" in str(exc):
            hint = "Columns are still NUMERIC(24,10). Run `alembic upgrade head` (migration c3e8a1f5d927)."
        elif "encoding" in str(exc).lower() or "no equivalent in encoding" in str(exc):
            hint = f"The database cannot store non-ASCII symbol names -- it is probably not UTF8. {_UTF8_FIX}"
        elif "no partition of relation" in str(exc):
            hint = "No partition covers the current day for trades. See the Partitions check above."
        return CheckResult("Round-trip", FAIL, f"{type(exc).__name__}: {exc}", hint)

    problems = []
    if n_oi != 1:
        problems.append(f"duplicate insert produced {n_oi} rows, expected 1 (ON CONFLICT not de-duplicating)")
    if Decimal(back) != _BIG_VALUE:
        problems.append(f"large value read back as {back}, wrote {_BIG_VALUE}")
    if n_tr != 1:
        problems.append(f"trade row count {n_tr}, expected 1")
    if n_liq != 1:
        problems.append(
            f"liquidation for a symbol not in `symbols`: {n_liq} rows, expected 1 "
            "(a foreign key or duplicate problem)"
        )
    if (liq_first, liq_again) != (1, 0) or (gap_first, gap_again) != (1, 0):
        problems.append(
            f"inserted-row counts wrong: liquidations {liq_first}/{liq_again}, stream_gaps "
            f"{gap_first}/{gap_again}, expected 1/0 each (the received-vs-stored counters rely on this)"
        )
    status, first_seen, last_seen, n_sym = sym_row
    if n_sym != 1 or status != "BREAK" or first_seen != now_ms or last_seen != now_ms + 5:
        problems.append(
            f"symbols upsert wrong: rows={n_sym} status={status} first_seen_ms={first_seen} "
            f"last_seen_ms={last_seen} (expected 1 row, BREAK, first={now_ms}, last={now_ms + 5})"
        )
    if problems:
        return CheckResult("Round-trip", FAIL, "; ".join(problems), "Run `alembic upgrade head`; if it persists, report it.")
    return CheckResult(
        "Round-trip", OK,
        "wrote/read open_interest (15-digit value, non-ASCII symbol, duplicate ignored), a trade, a symbols upsert, a liquidation for an unlisted symbol and a stream gap (inserted counts verified); rolled back",
    )


# ── driver ───────────────────────────────────────────────────────────────────


def _print(result: CheckResult) -> None:
    tag = {OK: "[ OK ]", FAIL: "[FAIL]", WARN: "[WARN]"}[result.status]
    print(f"{tag} {result.name}: {result.detail}")
    if result.action:
        print(f"       ACTION: {result.action}")


async def run_checks() -> list[CheckResult]:
    results: list[CheckResult] = []

    try:
        url = get_config().resolved_database_url
    except Exception as exc:  # noqa: BLE001 - ConfigError carries a readable message
        r = CheckResult("Config", FAIL, str(exc), "Copy .env.example to .env and fill in the POSTGRES_* values.")
        _print(r)
        return [r]
    r = CheckResult("Config", OK, describe_url(url))
    _print(r)
    results.append(r)

    db = Database(url)
    try:
        await db.start()
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        r = CheckResult("Connect", FAIL, f"{type(exc).__name__}: {exc}", explain_connect_error(exc, url))
        _print(r)
        return [*results, r]

    try:
        connect = await check_connect(db, url)
        _print(connect)
        results.append(connect)
        if connect.status == FAIL:
            return results

        mig = await check_migrations(db)
        _print(mig)
        results.append(mig)
        if mig.status == FAIL:
            return results  # tables/round-trip would only repeat the same root cause

        for r in await check_tables(db):
            _print(r)
            results.append(r)
        if any(r.status == FAIL for r in results):
            return results

        rt = await check_roundtrip(db)
        _print(rt)
        results.append(rt)
    finally:
        await db.stop()
    return results


def main() -> int:
    print(f"DaevAI database check ({ROOT.name})\n")
    results = asyncio.run(run_checks())
    failed = [r for r in results if r.status == FAIL]
    print()
    if failed:
        print(f"FAILED: {len(failed)} check(s). Fix the ACTION lines above and run this again.")
        return 1
    print("All checks passed -- the database is ready for DaevAI.")
    return 0


if __name__ == "__main__":
    sys.exit(main())