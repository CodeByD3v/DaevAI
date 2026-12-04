"""
SQLAlchemy ORM models (storage layer) -- Phase 2, Historical Data Store.
See docs/ROADMAP.md Phase 2 and docs/ARCHITECTURE.md §7.

Four tables land in this phase (the other eight listed in
ARCHITECTURE.md §7 -- signals, predictions, features, orders,
positions, executions, decision_audit, model_registry -- belong to
later phases and aren't defined here yet):

    candles         one OHLCV bar per symbol/timeframe/open_time
    trades          one executed-trade tick per symbol/trade_id
    funding_rates   one funding snapshot per symbol/funding_time
    open_interest   one OI snapshot per symbol/poll timestamp

Every model here extends core.database.Base so Alembic's autogenerate
picks it up automatically -- this file just needs to be imported
(storage/migrations/env.py already does this).

IMPORTANT -- partitioning split responsibility: ``candles`` and
``trades`` (daily) are partitioned in production Postgres (see
storage/partitions.py for why and how), but the ``Table`` objects
below are declared as plain, unpartitioned tables. This is
intentional, not an oversight:

- It keeps this module portable, so ``Database.create_all()`` still
  works against SQLite for local dev/tests (see core/database.py --
  SQLite has no concept of ``PARTITION BY``).
- Alembic's autogenerate cannot cleanly diff partitioned DDL. Keeping
  the ORM metadata "plain" avoids autogenerate ever proposing to
  collapse the real partitioned table back to a single one; the actual
  partitioned CREATE TABLE lives in the Phase 2 migration as explicit
  DDL, not something diffed against these classes.
- The columns, types, and primary keys declared here MUST stay in sync
  with the migration's raw DDL by hand. If you add/remove a column on
  ``CandleRecord`` or ``TradeRecord``, you also need a hand-written
  migration touching the real partitioned table -- autogenerate will
  not catch drift on these two tables. (``FundingRateRecord`` and
  ``OpenInterestRecord`` are plain tables in both places and autogenerate
  works normally for them.)
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Float, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base

# NUMERIC(38, 10) = up to 28 integer digits. This was NUMERIC(24, 10)
# (only 14 integer digits, i.e. values < 10^14), which a real run
# overflowed: high-supply tokens (DOGE, 1000PEPE, 1000SHIB, ...) report
# open interest/volume in the hundreds of trillions of units, and
# Postgres raised "numeric field overflow", rejecting the whole batch.
# Postgres NUMERIC precision is only a constraint, not a storage
# reservation (values are variable-length), so there is no cost to
# generous headroom -- applied to prices too, since a rejected row costs
# far more than the wider limit. Existing databases are widened by
# migration c3e8a1f5d927; keep that migration's column list in sync with
# every column that uses _PRICE/_QTY (tests/test_numeric_precision.py
# fails if they drift).
_PRICE = Numeric(38, 10)
_QTY = Numeric(38, 10)


class CandleRecord(Base):
    """One OHLCV bar for a symbol/timeframe. Partitioned by month on
    ``open_time_ms`` in production -- see module docstring."""

    __tablename__ = "candles"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    open_time_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    open: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    high: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    low: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    close: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    volume: Mapped[Decimal] = mapped_column(_QTY, nullable=False)
    quote_volume: Mapped[Decimal] = mapped_column(_QTY, nullable=False, default="0")
    trade_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # Taker-buy (aggressive buyer) volume, base and quote. NULL = unknown
    # (rows stored before migration c7a2e9f4b158, or an incomplete bar);
    # sell-side volume = volume - taker_buy_volume. Never 0 as a stand-in.
    taker_buy_volume: Mapped[Decimal | None] = mapped_column(_QTY, nullable=True)
    taker_buy_quote_volume: Mapped[Decimal | None] = mapped_column(_QTY, nullable=True)
    # Old rows migrate to UNKNOWN. Consumers must opt in to COMPLETE; absence
    # of metadata is never interpreted as a verified candle.
    quality: Mapped[str] = mapped_column(String(12), nullable=False, default="UNKNOWN")
    expected_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    received_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    provenance: Mapped[str] = mapped_column(String(24), nullable=False, default="UNKNOWN")
    recovered: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class TradeRecord(Base):
    """One executed-trade tick (Binance aggTrade) for a symbol.
    Partitioned by month on ``timestamp_ms`` in production -- see
    module docstring."""

    __tablename__ = "trades"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    trade_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    timestamp_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(_QTY, nullable=False)
    is_buyer_maker: Mapped[bool] = mapped_column(Boolean, nullable=False)


class FundingRateRecord(Base):
    """One funding-rate snapshot per symbol per funding period.

    ``funding_time_ms`` is the period's upcoming settlement time
    (``nextFundingTime``) -- constant within a period, so repeated polls
    de-duplicate. ``funding_rate`` is the LAST SETTLED rate (the one that
    settled at the end of the previous period). See
    storage/repository.py::upsert_funding_rates."""

    __tablename__ = "funding_rates"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    funding_time_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    funding_rate: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    next_funding_time_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


# ``funding_settlements.source`` values. Mainnet and testnet history must never be mixed: the loader
# reads the mainnet value only.
FUNDING_SETTLEMENT_SOURCE_MAINNET = "binance_fundingRate:mainnet"
FUNDING_SETTLEMENT_SOURCE_TESTNET = "binance_fundingRate:testnet"


class FundingSettlementRecord(Base):
    """One settled funding rate per symbol per settlement (``/fapi/v1/fundingRate``).

    Unlike ``funding_rates`` (live snapshots of the last settled rate), each row is an
    exact historical settlement: ``settlement_ms`` is Binance's ``fundingTime``. Only
    ``Regular`` rates are stored. ``mark_price`` is Binance's value, NULL when absent.
    Added by migration c5d9a3e7f128; written by tools/backfill_funding.py."""

    __tablename__ = "funding_settlements"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    settlement_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Part of the key so mainnet and testnet history can never overwrite or block one another.
    source: Mapped[str] = mapped_column(String(32), primary_key=True)

    rate: Mapped[Decimal] = mapped_column(Numeric(12, 10), nullable=False)
    mark_price: Mapped[Decimal | None] = mapped_column(_PRICE, nullable=True)
    observed_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


FUNDING_ISSUE_CONFLICT = "CONFLICT"
FUNDING_ISSUE_SPECIAL = "SPECIAL"


class FundingSettlementIssueRecord(Base):
    """Unresolved funding evidence the backfill could not store as a regular settlement: an offered row that
    conflicts with a stored one (different rate or mark price) or a ``Special`` rate. Strict research treats
    a symbol with an issue in its exposure window as unsupported. Rows are only ever added; ``detail`` is a
    short human-readable description. Added by migration c5d9a3e7f128."""

    __tablename__ = "funding_settlement_issues"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    settlement_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    detail: Mapped[str] = mapped_column(String(200), nullable=False)
    observed_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


class OpenInterestRecord(Base):
    """One open-interest snapshot per symbol per poll cycle."""

    __tablename__ = "open_interest"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timestamp_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    open_interest: Mapped[Decimal] = mapped_column(_QTY, nullable=False)
    open_interest_value: Mapped[Decimal] = mapped_column(_QTY, nullable=False, default="0")


class MarkPriceRecord(Base):
    """One mark-price snapshot per symbol per observation.

    Deliberately a separate table from ``candles``/``trades``, not a
    column bolted onto either -- Mark Price and Last (traded) Price
    are NOT the same series and must stay independently queryable
    (see market/events.py's MarkPriceUpdateEvent docstring and
    docs/DESIGN.md §9 for why both exist). Every observation is kept
    as its own row (same reasoning as OpenInterestRecord, not
    collapsed like FundingRateRecord) because both the REST poll
    (~60s cadence) and the live WebSocket array stream (~3s cadence,
    see market/websocket.py's _MarkPriceStream) write into this same
    table -- two different, equally valid observation frequencies, not
    duplicates of each other."""

    __tablename__ = "mark_prices"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timestamp_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    mark_price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    index_price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False, default="0")
    estimated_settle_price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False, default="0")


class MarkPriceKlineRecord(Base):
    """Historical Mark Price OHLC bar (backfilled from Binance's
    ``/fapi/v1/markPriceKlines``). Separate from ``mark_prices`` (point
    snapshots collected live) because the shapes differ: bars have
    open/high/low/close over an interval, snapshots are a single
    value at an instant. Together they let backtests replay both
    long history (klines) and fine-grained recent history (snapshots)
    of the price Binance actually liquidates against."""

    __tablename__ = "mark_price_klines"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    timeframe: Mapped[str] = mapped_column(String(8), primary_key=True)
    open_time_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)

    open: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    high: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    low: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    close: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)


class SymbolRecord(Base):
    """One row per symbol ever seen in Binance's exchangeInfo -- the
    reference table that labels every other table's ``symbol`` column.

    Why it exists: the data tables store only the symbol name
    (``BTCUSDC``, ``BTCUSDT_261225``). Without this table, filtering
    "USDT perpetuals only" would mean guessing from the name, and a
    backtest over only today's symbols would silently ignore delisted
    ones (survivorship bias).

    Updated by upsert on every refresh (about every 15 minutes), not
    insert-only: attributes (status, contract type...) take the latest
    values; ``first_seen_ms`` is set once, ``last_seen_ms`` advances every
    time the symbol appears. A symbol that is no longer listed keeps its
    row with a frozen ``last_seen_ms`` -- that is how delisting shows up.
    No foreign keys (same convention as the other tables).
    """

    __tablename__ = "symbols"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)

    base_asset: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(32), nullable=False)
    margin_asset: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    contract_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    underlying_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    underlying_sub_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")

    onboard_date_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    delivery_date_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    first_seen_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_seen_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


class CollectionRunRecord(Base):
    """One row per process run of the collector (``main.py``).

    Answers "was the app even running?" for any gap in the data tables:
    a gap inside a run is a real data hole; a gap between runs is an
    outage. ``network`` ('mainnet' / 'testnet') also keeps testnet rows
    from being mistaken for mainnet ones.

    ``last_heartbeat_ms`` is refreshed about once a minute while the app
    runs. A run that ended without ``ended_ms`` (power loss, kill -9,
    laptop crash) is closed by the next start: ``ended_ms`` becomes the
    last heartbeat and ``end_reason`` becomes 'crashed'. No foreign keys
    (same convention as the other tables).
    """

    __tablename__ = "collection_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    network: Mapped[str] = mapped_column(String(16), nullable=False)
    environment: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    code_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    host: Mapped[str] = mapped_column(String(128), nullable=False, default="")

    started_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_heartbeat_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ended_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    end_reason: Mapped[str] = mapped_column(String(16), nullable=False, default="")


class LiquidationRecord(Base):
    """One forced-liquidation order from Binance's ``!forceOrder@arr``
    stream. A snapshot feed (Binance pushes only the latest liquidation
    per symbol per 1000 ms), so counts are a lower bound on forced flow.

    ``side`` BUY = a short position was liquidated, SELL = a long one.
    ``price`` is the order's bankruptcy price, ``avg_price`` the average
    fill price. NO foreign key to ``symbols`` (same convention as every
    table): a brand-new listing can liquidate before the next symbols
    refresh, and a foreign-key violation must never be able to drop a
    batch of rows during a volatile market. Plain (unpartitioned) table:
    volume is small. Created by migration a9d3f5b7c126.
    """

    __tablename__ = "liquidations"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    trade_time_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    side: Mapped[str] = mapped_column(String(4), primary_key=True)

    order_type: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    time_in_force: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    quantity: Mapped[Decimal] = mapped_column(_QTY, nullable=False)
    price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    avg_price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    last_filled_qty: Mapped[Decimal] = mapped_column(_QTY, nullable=False)
    filled_qty: Mapped[Decimal] = mapped_column(_QTY, nullable=False)


class StreamGapRecord(Base):
    """One period during which a live stream was disconnected.

    Written when the stream reconnects. Anything that arrives only over
    that stream (liquidations today) is missing inside the window and
    cannot be replayed, so signals and backtests should treat the window
    as unknown rather than as 'quiet'. ``started_ms`` is when we noticed
    the disconnect, so a silently dead socket may have stopped a few
    seconds earlier. A gap that is still open when the app exits is not
    written; the matching ``collection_runs`` row shows that outage.
    No foreign keys (same convention as the other tables). Created by
    migration b4e8d1f6a237.
    """

    __tablename__ = "stream_gaps"

    stream: Mapped[str] = mapped_column(String(32), primary_key=True)
    connection_id: Mapped[str] = mapped_column(String(64), primary_key=True, default="")
    started_ms: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ended_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    recoverable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recovery_status: Mapped[str] = mapped_column(String(24), nullable=False, default="NOT_RECOVERABLE")


class SignalRecord(Base):
    """A trade proposal from a strategy: what it said, not what happened.

    One row per signal, written BEFORE the risk check or any order (write-ahead), with the entry
    reference (``ref_price``, the closing price of the bar that produced it), the stop, the target
    and the expiry. ``status`` records the decision, including INVALID for structurally invalid proposals
    (``reason`` says why). Created by migration d8b3f6a1c492. No foreign keys.
    """

    __tablename__ = "signals"

    signal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False)
    strategy_name: Mapped[str] = mapped_column(String(64), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    created_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    ref_price: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    stop_loss: Mapped[Decimal] = mapped_column(_PRICE, nullable=False)
    take_profit: Mapped[Decimal | None] = mapped_column(_PRICE, nullable=True)
    max_bars: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expiry_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    rationale: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="NEW")
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class SignalOutcomeRecord(Base):
    """What later happened to a signal, kept apart from the signal so a signal is never rewritten.

    ``verification_source`` says where the verdict came from: ``paper_exchange`` (the paper exchange
    traded it, so PnL and fees are real simulated numbers) or ``candles`` (never traded; scored
    from price history, so ``net_pnl``, ``fees`` and ``funding`` are NULL and only the R multiple means
    anything). Created by migration d8b3f6a1c492.
    """

    __tablename__ = "signal_outcomes"

    signal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    entry_price: Mapped[Decimal | None] = mapped_column(_PRICE, nullable=True)
    entry_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    exit_price: Mapped[Decimal | None] = mapped_column(_PRICE, nullable=True)
    exit_ms: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    net_pnl: Mapped[Decimal | None] = mapped_column(_QTY, nullable=True)
    r_multiple: Mapped[float | None] = mapped_column(Float, nullable=True)
    fees: Mapped[Decimal | None] = mapped_column(_QTY, nullable=True)
    funding: Mapped[Decimal | None] = mapped_column(_QTY, nullable=True)
    verification_source: Mapped[str] = mapped_column(String(24), nullable=False)
    resolved_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)


class PaperStateRecord(Base):
    """One JSON document per key (``ledger``): the paper account, so open paper positions survive a
    restart. Created by migration d8b3f6a1c492."""

    __tablename__ = "paper_state"

    key: Mapped[str] = mapped_column(String(32), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_ms: Mapped[int] = mapped_column(BigInteger, nullable=False)
