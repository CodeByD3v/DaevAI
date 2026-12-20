"""Plain data types for the backtester: configuration, trades and results."""

from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from typing import TYPE_CHECKING

from backtest.funding import validate_mark_funding_interval

if TYPE_CHECKING:
    from backtest.diagnostics import ReplayDiagnostics

HOUR_MS = 3_600_000

TIMEFRAME_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 5 * 60_000,
    "15m": 15 * 60_000,
    "1h": HOUR_MS,
    "4h": 4 * HOUR_MS,
}


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Every assumption the simulation makes, in one place, so a report can
    state exactly what it assumed. Rates are fractions (0.0005 = 0.05%)."""

    timeframe: str = "1h"
    initial_equity: float = 10_000.0
    risk_per_trade: float = 0.01        # fraction of equity lost if the stop is hit (before costs)
    leverage: float = 3.0               # margin = notional / leverage; also sets the liquidation price
    max_positions: int = 10             # simultaneous open positions across all symbols
    taker_fee: float = 0.0005           # market entries, stops, expiries, liquidations
    maker_fee: float = 0.0002           # take-profit limit orders
    slippage: float = 0.0005            # adverse, on every taker fill
    maintenance_margin: float = 0.005   # fraction of notional; a flat approximation of Binance's tiers
    liquidation_fee: float = 0.005      # extra fraction of notional charged when liquidated
    target_must_trade_through: bool = True  # a limit target fills only if price trades PAST it
    assumed_funding_8h: float = 0.0001  # used where no stored funding rate exists (0.01% per 8 h)
    funding_interval_ms: int = 8 * HOUR_MS
    # "compat": assume ``assumed_funding_8h`` where no settlement is stored (exploratory baselines).
    # "strict": charge only exact settlements and exclude symbols whose settlement coverage is not
    # supported by evidence (research). See backtest/funding.py.
    funding_mode: str = "compat"
    liquidation_source: str = "trade"

    def __post_init__(self) -> None:
        if self.timeframe not in TIMEFRAME_MS:
            raise ValueError(f"unsupported timeframe {self.timeframe!r}; use one of {sorted(TIMEFRAME_MS)}")
        if self.initial_equity <= 0 or self.leverage < 1 or self.max_positions < 1:
            raise ValueError("initial_equity must be > 0, leverage >= 1, max_positions >= 1")
        if not 0 < self.risk_per_trade <= 0.5:
            raise ValueError("risk_per_trade must be in (0, 0.5]")
        if self.funding_mode not in ("compat", "strict"):
            raise ValueError("funding_mode must be 'compat' or 'strict'")
        if self.liquidation_source not in ("mark", "trade"):
            raise ValueError("liquidation_source must be 'mark' or 'trade'")
        if self.liquidation_source == "mark":
            fees = (self.taker_fee, self.maker_fee, self.liquidation_fee)
            if (
                not isfinite(self.initial_equity) or not isfinite(self.leverage)
                or not isfinite(self.assumed_funding_8h)
                or type(self.funding_interval_ms) is not int or self.funding_interval_ms <= 0
                or not 0 <= self.maintenance_margin < 1 / self.leverage
                or not 0 <= self.slippage < 1
                or not all(isfinite(fee) and fee >= 0 for fee in fees)
            ):
                raise ValueError("mark replay requires finite equity, leverage, and usable margin and cost parameters")
            validate_mark_funding_interval(self.funding_interval_ms, self.bar_ms, strict=self.funding_mode == "strict")

    @property
    def bar_ms(self) -> int:
        return TIMEFRAME_MS[self.timeframe]


@dataclass(frozen=True, slots=True)
class TradeRecord:
    """One completed round trip, after every cost."""

    symbol: str
    direction: str                 # "LONG" / "SHORT"
    entry_time_ms: int
    exit_time_ms: int
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fees: float
    funding: float                 # positive = paid, negative = received
    net_pnl: float
    risk_amount: float             # what was at risk at entry (quantity x stop distance)
    r_multiple: float              # net_pnl / risk_amount
    bars_held: int
    exit_reason: str               # TARGET, STOP, EXPIRED, LIQUIDATED, END
    rationale: str = ""
    liquidation_source: str = "trade"
    trigger_source: str | None = None
    trigger_kind: str | None = None
    trigger_price: float | None = None
    execution_reference: float | None = None
    execution_convention: str | None = None
    exit_boundary_ms: int | None = None
    exit_interval_start_ms: int | None = None
    exit_interval_end_ms: int | None = None
    competing_exits: tuple[str, ...] = ()
    confirming_mark_extreme: float | None = None
    mark_to_trade_delta: float | None = None
    mark_to_trade_bps: float | None = None
    proxy_price_pnl: float | None = None
    positive_proxy_price_pnl: bool | None = None
    positive_simulated_liquidation_net: bool | None = None
    stress_price: float | None = None
    stress_price_only_net: float | None = None
    stress_cost_only_net: float | None = None
    stress_joint_net: float | None = None


@dataclass(slots=True)
class BacktestResult:
    config: BacktestConfig
    strategy_name: str
    trades: list[TradeRecord]
    equity_curve: list[tuple[int, float]]          # (bar end time ms, equity)
    signals: int = 0
    skipped: dict[str, int] = field(default_factory=dict)   # reason -> count
    funding_actual: int = 0                        # settlements charged from stored rates
    funding_assumed: int = 0                       # settlements charged at the assumed rate
    funding_actual_amount: float = 0.0             # funding paid (positive) from stored rates
    funding_assumed_amount: float = 0.0            # funding paid (positive) at the assumed rate
    # Provenance, keyed by RateSource / PriceSource name. Amounts are signed (positive = paid).
    # funding_actual / funding_assumed above keep their meaning: stored (exact + snapshot) vs assumed.
    funding_counts: dict[str, int] = field(default_factory=dict)
    funding_amounts: dict[str, float] = field(default_factory=dict)
    funding_price_counts: dict[str, int] = field(default_factory=dict)
    funding_price_amounts: dict[str, float] = field(default_factory=dict)
    funding_coverage: dict[str, dict[str, object]] = field(default_factory=dict)
    funding_excluded: dict[str, str] = field(default_factory=dict)   # strict mode: symbol -> reason
    replayed_symbols: list[str] = field(default_factory=list)        # symbols actually replayed, sorted
    insufficient_data: str = ""                    # non-empty: nothing could be replayed, and why
    data_gaps: int = 0                             # consecutive stored bars that are not adjacent
    symbols: int = 0
    bars: int = 0                                  # bars replayed with trading enabled
    warmup_bars: int = 0                           # earlier bars fed to the strategy only, never traded
    mark_coverage: dict[str, dict[str, object]] = field(default_factory=dict)
    mark_excluded: dict[str, str] = field(default_factory=dict)
    input_classification: str = "legacy_comparison_only"
    diagnostics: ReplayDiagnostics | None = None
