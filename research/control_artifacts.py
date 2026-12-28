"""Typed v3 control artifacts and bounded registered-experiment verification."""

from __future__ import annotations

from math import fsum, isclose
from typing import TYPE_CHECKING, Literal

import numpy as np

from backtest.funding import PriceSource, RateSource
from backtest.models import TradeRecord
from research import control_generator as g
from research.contracts import (
    BAR_MS,
    Contract,
    Count,
    Hash,
    Identifier,
    ResearchError,
    Stamp,
)
from research.controls import block_permute
from research.folds import FoldPlan
from research.manifest import canonical_json, decode, digest
from research.robustness import Inference, PairedFold, holm, seed_for

if TYPE_CHECKING:
    from research.controls import ControlProgramme, ControlScenario

Arm = tuple[Count, float, Literal["candidate", "ema", "take-all"], Count, tuple[TradeRecord, ...],
            dict[str, Count], dict[str, Count]]
ClockKey = tuple[Stamp, Identifier]


class FoldCommitment(Contract):
    fold: Identifier
    train_sha256: Hash
    warmup_sha256: Hash
    validation_sha256: Hash
    decisions_sha256: Hash


class Availability(Contract):
    delayed: ClockKey | None
    masked: tuple[ClockKey, ...]
    eligible_active: Count
    optional_funding_unavailable: Count


class Fit(Contract):
    fold: Identifier
    clocks: tuple[Stamp, ...]
    features: g.Matrix
    labels: g.Matrix
    permuted: g.Matrix
    slope: float
    seed: Hash
    membership: tuple[tuple[Identifier, str | None, Stamp | None], ...]
    permutation_sha256: Hash
    validation_prediction_sha256: Hash


class ControlArtifact(Contract):
    schema_version: Literal["synthetic-control-replication.v3"]
    scenario: Identifier
    replication: Count
    proof: Hash
    seed: Hash
    dataset_sha256: Hash
    runtime_sha256: Hash
    detected: bool
    ledger: tuple[Arm, ...]
    inference: Inference
    fold_plan: FoldPlan
    fits: tuple[Fit, ...]
    availability: tuple[Availability, ...]
    commitments: tuple[FoldCommitment, ...]
    paired_returns: tuple[PairedFold, ...]


def _require(valid: bool) -> None:
    if not valid:
        raise ResearchError("control_artifact_integrity")


def _near(x: float, y: float) -> bool:
    return isclose(x, y, rel_tol=1e-11, abs_tol=1e-12)


def _planned_entries(
    dataset: g.ReplicationDataset, fold_start: int, slope: float,
) -> tuple[ClockKey, ...]:
    result = []
    for offset in range(g.PERIODS):
        if offset % g.GROUP not in g.SLOTS:
            continue
        stamp = fold_start + offset * BAR_MS
        indicators = [m.candles[stamp // BAR_MS - 1].bar.volume - 15. for m in dataset.markets]
        chosen, = (m.symbol for m, x in zip(dataset.markets, indicators, strict=True)
                   if (slope * x > 0 or slope == 0 and x > 0))
        result.append((stamp, chosen))
    return tuple(result)


def _financial_returns(
    arm: Arm, dataset: g.ReplicationDataset, index: int, factor: float, name: str,
    start: int, orders: tuple[ClockKey, ...],
) -> tuple[float, ...]:
    row_index, row_factor, row_name, requested, trades, rates, prices = arm
    _require((row_index, row_factor, row_name) == (index, factor, name))
    _require(requested == len(orders) * (2 if name == "take-all" else 1))
    _require(tuple((trade.entry_time_ms, trade.symbol) for trade in trades) == orders)
    _require(rates == dict.fromkeys((member.value for member in RateSource), 0))
    _require(prices == dict.fromkeys((member.value for member in PriceSource), 0))
    equity = g.CONFIG.initial_equity
    returns = [0.] * g.PERIODS
    slip = g.CONFIG.slippage * factor
    fee = g.CONFIG.taker_fee * factor
    entry = g.PRICE * (1 + slip)
    for trade in trades:
        opened = trade.entry_time_ms
        bar, = dataset.candles(trade.symbol, opened, opened + BAR_MS)
        won = bar.bar.high >= g.TARGET
        reference = g.TARGET if won else g.STOP
        exit_price = reference if won else reference * (1 - slip)
        risk = equity * g.CONFIG.risk_per_trade
        quantity = risk / (entry - g.STOP)
        gross = (exit_price - entry) * quantity
        fees = (entry + exit_price) * fee * quantity
        net = gross - fees
        _require(trade.exit_time_ms == opened + BAR_MS and trade.bars_held == 1
                 and trade.exit_interval_start_ms == opened and trade.exit_interval_end_ms == opened + BAR_MS
                 and trade.direction == "LONG" and trade.liquidation_source == "mark"
                 and trade.exit_reason == ("TARGET" if won else "STOP")
                 and trade.execution_reference == reference and trade.trigger_price == reference
                 and trade.trigger_source == "trade" and trade.trigger_kind == "intrabar_barrier"
                 and trade.execution_convention == ("trade_limit" if won else "trade_stop")
                 and trade.rationale == g.INTENT.rationale and not trade.competing_exits)
        _require(all(value is None for value in (
            trade.exit_boundary_ms, trade.confirming_mark_extreme, trade.mark_to_trade_delta, trade.mark_to_trade_bps,
            trade.proxy_price_pnl, trade.positive_proxy_price_pnl, trade.positive_simulated_liquidation_net,
            trade.stress_cost_only_net, trade.stress_joint_net, trade.stress_price, trade.stress_price_only_net,
        )))
        _require(all(_near(actual, expected) for actual, expected in (
            (trade.quantity, quantity), (trade.entry_price, entry), (trade.exit_price, exit_price),
            (trade.gross_pnl, gross), (trade.fees, fees), (trade.funding, 0.), (trade.net_pnl, net),
            (trade.risk_amount, risk), (trade.r_multiple, net / risk),
        )))
        balance = equity + net
        returns[(opened - start) // BAR_MS] = balance / equity - 1.
        equity = balance
    return tuple(returns)


def _statistics(
    artifact: ControlArtifact, scenario: ControlScenario, programme: ControlProgramme, seed: int,
) -> bool:
    result = artifact.inference
    periods = g.PERIODS * programme.folds
    _require((result.periods, result.resamples, result.alpha, result.seed, result.numpy_version) == (
        periods, g.RESAMPLES, g.ALPHA, seed_for(seed, "inference", 0) % (1 << 63), np.__version__,
    ))
    _require(tuple(item.block_length for item in result.lengths) == g.BLOCKS)
    for item in result.lengths:
        _require(len(item.index_sha256) == 64 and all(c in "0123456789abcdef" for c in item.index_sha256))
        _require(tuple(c.hypothesis_id for c in item.comparisons) == programme.family)
        raw = {c.hypothesis_id: c.raw_p for c in item.comparisons}
        _require(all(0 < p <= 1 and _near(p * (g.RESAMPLES + 1), round(p * (g.RESAMPLES + 1))) for p in raw.values()))
        adjusted = holm(raw)
        for index, c in enumerate(item.comparisons):
            mean = fsum(row[index] for paired in artifact.paired_returns for row in paired.rows) / periods
            _require(c.lower <= c.upper and _near(c.estimate, mean) and _near(c.adjusted_p, adjusted[c.hypothesis_id]))
    return any(c.adjusted_p <= g.ALPHA for c in result.lengths[0].comparisons
               if scenario.hypothesis_id is None or c.hypothesis_id == scenario.hypothesis_id)


def verify_control_artifact(
    body: bytes, sha: str, programme: ControlProgramme, scenario: ControlScenario,
    index: int, seed_hex: str, detected: bool,
) -> None:
    """Validate one bounded artifact without rerunning replay or bootstrap draws."""
    from research.control_generator import (
        _check_availability,
        _fit_slope,
        _folds,
        _seal_series,
        _training_rows,
    )

    _require(digest(body) == sha)
    try:
        item = decode(ControlArtifact, body)
        seed = int(seed_hex, 16)
    except (ResearchError, ValueError, RecursionError):
        raise ResearchError("control_artifact_integrity") from None
    _require((item.scenario, item.replication, item.seed, item.proof, item.detected) == (
        scenario.scenario_id, index, seed_hex, scenario.proof_sha256, detected,
    ))
    dataset = g.replication_dataset(scenario, programme.folds, seed, replication=index)
    _require((item.dataset_sha256, item.runtime_sha256) == (dataset.sha256, dataset.runtime_sha256))
    fitted = scenario.scenario_id == "permuted-label"
    plan = _folds(programme.folds, scenario.proof_sha256, fitted, dataset.sha256)
    _require(item.fold_plan == plan and len(item.fits) == (programme.folds if fitted else 0))
    _require(len(item.ledger) == 6 * programme.folds)
    _require(len(item.commitments) == len(item.availability) == len(item.paired_returns) == programme.folds)
    for i, fold in enumerate(plan.folds):
        span = fold.validation
        warm = span.start - g.WARMUP * BAR_MS
        sealed = _seal_series(dataset, span, g._PROFILE, warm=warm)
        commitment = item.commitments[i]
        _require((commitment.fold, commitment.train_sha256, commitment.warmup_sha256,
                  commitment.validation_sha256, commitment.decisions_sha256) == (
            fold.fold_id, dataset.slice_sha256(fold.train.start, fold.train.end),
            dataset.slice_sha256(warm, span.start), dataset.slice_sha256(span.start, span.end),
            digest(canonical_json(tuple((row.symbol, row.cutoff_ms, row.snapshot.snapshot_sha256) for row in sealed))),
        ))
        _require(item.availability[i].model_dump() == _check_availability(sealed, dataset, span))
        slope = 1.
        if fitted:
            fit = item.fits[i]
            clocks, features, labels, membership = _training_rows(dataset, plan, fold)
            permutation_seed = seed_for(seed_for(seed, "fit", i), "joint-permutation", 0)
            permuted = block_permute(labels, g.GROUP, permutation_seed)
            slope = _fit_slope(features, permuted)
            _require((fit.fold, fit.clocks, fit.features, fit.labels, fit.membership, fit.permuted, fit.seed,
                      fit.permutation_sha256, fit.slope) == (
                fold.fold_id, clocks, features, labels, membership, permuted, f"{permutation_seed:064x}",
                digest(canonical_json(permuted)), slope,
            ))
        candidate = _planned_entries(dataset, span.start, slope)
        if fitted:
            _require(item.fits[i].validation_prediction_sha256 == digest(canonical_json(candidate)))
        take_all = tuple((stamp, g.MARKETS[0]) for stamp, _ in candidate)
        expected: list[tuple[float, ...]] = []
        for j, factor in enumerate(g.FACTORS):
            a, b, c = item.ledger[6 * i + 3 * j:6 * i + 3 * j + 3]
            study = _financial_returns(a, dataset, i, factor, "candidate", span.start, candidate)
            ema = _financial_returns(b, dataset, i, factor, "ema", span.start, ())
            all_entries = _financial_returns(c, dataset, i, factor, "take-all", span.start, take_all)
            expected.extend((study, tuple(x - y for x, y in zip(study, ema, strict=True)),
                             tuple(x - y for x, y in zip(study, all_entries, strict=True))))
        paired = item.paired_returns[i]
        _require((paired.fold_id, paired.start_ms, paired.family, len(paired.rows))
                 == (fold.fold_id, span.start, programme.family, g.PERIODS))
        for actual, target in zip(paired.rows, zip(*expected, strict=True), strict=True):
            _require(len(actual) == len(target) and all(_near(x, y) for x, y in zip(actual, target, strict=True)))
    _require(_statistics(item, scenario, programme, seed) == detected)
