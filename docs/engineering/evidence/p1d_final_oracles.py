"""Retained synthetic W10 numerical and cross-process replay evidence."""

from __future__ import annotations

import asyncio
import json
import math
import os
import subprocess
import sys
from dataclasses import asdict, replace
from fractions import Fraction
from pathlib import Path
from statistics import NormalDist
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backtest.funding import FundingSchedule, PriceSource, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.metrics import sharpe_ratio
from backtest.models import BacktestConfig
from features.contracts import MarketKey, StreamKey
from features.manifest import snapshot_bytes
from features.registry import FeatureProfile
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
    TrialPlan,
)
from research.controls import ControlScenario, Replication, screen
from research.manifest import canonical_json, decode, digest
from research.postgres import PostgresSource
from research.registry import Registry
from research.replay import (
    ExecutionProjection,
    SealedDecisionInput,
    decisions,
    run_fold_arm,
    seal_decisions,
    snapshot_decisions,
    stress_costs,
)
from research.robustness import (
    BootstrapSpec,
    PairedFold,
    PowerPlan,
    aligned_differences,
    aligned_returns,
    plan_power,
)
from research.runner import Coordinator, StudyDesign, _SyntheticSource, runtime_identity
from shared.models import Direction
from strategy.base import Bar, TradeIntent
from tests.p1c_cases import authorized, candle, feed

PIN = "b" * 64
W = BAR_MS
FAMILY = ("cash-base", "ema-base", "take-all-base", "cash-stress", "ema-stress", "take-all-stress")


def span(start: int, end: int) -> Span:
    return Span(start=start * W, end=end * W)


def reject(reason: str, callback, *args, **kwargs) -> None:
    try:
        callback(*args, **kwargs)
    except ResearchError as error:
        assert error.reason == reason
    else:
        raise AssertionError(f"expected {reason}")


def numerical() -> dict[str, object]:
    window = span(0, 3)
    candidate = tuple((i * W, float(n)) for i, n in enumerate((100, 104, 104, 103)))
    control = tuple((i * W, float(n)) for i, n in enumerate((100, 101, 101, 102)))
    golden = (Fraction(3, 100), Fraction(), Fraction(103, 104) - Fraction(102, 101))
    actual = aligned_differences(window, candidate, control)
    assert all(abs(value - float(exact)) < 1e-15 for value, exact in zip(actual, golden, strict=True))
    unaligned = (candidate[:-1], (candidate[0], candidate[1], candidate[1], candidate[3]),
                 (*candidate[:2], (2 * W + 1, 104.), candidate[3]), tuple(reversed(candidate)),
                 ((0., 100.), *candidate[1:]))
    for rows in unaligned:
        reject("unaligned_equity", aligned_returns, window, rows)
    invalid = (0., -1., math.nan, math.inf)
    for level in invalid:
        reject("invalid_equity", aligned_returns, window, ((0, level), *candidate[1:]))
    flat_window = span(0, 240)
    flat = tuple((i * W, 100.) for i in range(241))
    assert aligned_returns(flat_window, flat) == (0.,) * 240
    assert sharpe_ratio(list(flat)) is None

    spec = BootstrapSpec(family=("cash",), block_lengths=(1, 4), resamples=999, alpha=.05,
                         seed=6, plausibility_sha256=PIN)
    folds = tuple(PairedFold(f"f{i}", i * 128 * W, spec.family,
                            tuple((.005 if j % 8 < 4 else -.005,) for j in range(96))) for i in range(3))
    holdout_start = 400 * W

    def plan(rows: tuple[PairedFold, ...]) -> PowerPlan:
        return plan_power(rows, spec, effects={"cash": .001}, target=.8, holdout_start_ms=holdout_start,
                          deadline_ms=430 * W, retention=.8)

    power = plan(folds)
    grid = tuple(Fraction(1 if j % 8 < 4 else -1, 200) for j in range(96))
    gamma = tuple(sum(a * b for a, b in zip(grid[:96 - lag], grid[lag:], strict=True)) / 96 for lag in range(4))
    for _, length, result in power.comparisons:
        variance = gamma[0] + 2 * sum((1 - Fraction(lag, length)) * gamma[lag] for lag in range(1, length))
        assert abs(result.variance - float(variance)) < 1e-15
    required = max(80, *(comparison.required_periods for _, _, comparison in power.comparisons))
    assert power.required_periods == required and not power.meets_deadline
    assert power.earliest_end_ms == holdout_start + math.ceil(Fraction(required * 5, 4)) * W
    reject("power_uses_holdout", plan, (*folds[:2], replace(folds[2], start_ms=holdout_start)))
    reject("invalid_power_basis", plan, tuple(replace(f, rows=((0.,),) * 96) for f in folds))
    reject("insufficient_blocks", plan, tuple(replace(f, rows=f.rows[:12]) for f in folds))

    null = ControlScenario(scenario_id="null-fixture", kind="null", proof_sha256=PIN)
    edge = ControlScenario(scenario_id="edge-fixture", kind="alternative", hypothesis_id="cash", proof_sha256=PIN)
    sample = lambda n: tuple(Replication(i, i < n) for i in range(600))
    screens = []
    for scenario, n, accepted, diagnosis in (
        (null, 30, True, False), (null, 45, False, False), (null, 120, False, True),
        (edge, 480, True, False), (edge, 453, False, False), (edge, 300, False, True),
    ):
        status = screen(scenario, sample(n), activated=True)
        assert (status.accepted, status.systematic_evidence) == (accepted, diagnosis)
        screens.append((scenario.kind, n, asdict(status)))
    reject("control_incomplete", screen, null, sample(0)[:-1], activated=True)
    normal = NormalDist()
    cutoff = normal.inv_cdf(1 - .05 / 6) * .0015
    effects = (0., .004, .004853401550087, .005, .007)
    chances = [(normal.cdf((effect - cutoff) / .0015), normal.cdf((effect - .005) / .0015))
               for effect in effects]
    expected = ((.008333, .000429), (.607453, .252493), (.800000, .461072),
                (.826225, .500000), (.988477, .908789))
    assert all(abs(a - b) < .0000006 for row, target in zip(chances, expected, strict=True)
               for a, b in zip(row, target, strict=True))
    return {"paired_returns": actual, "rejected_alignment_cases": len(unaligned) + len(invalid),
            "flat_returns": len(flat) - 1, "flat_sharpe": None, "power": asdict(power),
            "screen_oracles": screens, "normal_power_grid": chances}


def unexpected_read(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("offline reproduction opened a source")


def real_lag_queue() -> list[dict[str, object]]:
    window = span(2, 6)
    key = MarketKey("A", "4h")
    scope, raw_request = authorized(key)
    intent = TradeIntent(Direction.LONG, 95., 110., 2, rationale="fixed-causal-fixture")
    config = BacktestConfig(timeframe="4h", liquidation_source="trade", funding_mode="strict")
    funding = FundingSchedule(0, stored={"A": [
        Settlement(i * W, 0., RateSource.EXACT_SETTLEMENT, 100.) for i in (0, 2, 4, 6)
    ]}, strict=True)

    class FixedPolicy:
        def observe(self, item: SealedDecisionInput) -> TradeIntent | None:
            if item.close_ms == 2 * W:
                assert item.candle is not None
                assert (item.candle.bar.high, item.candle.bar.low) == (101., 99.)
                return intent
            return intent if item.close_ms == 5 * W else None

        def reset(self, _symbol: str) -> None:
            pass

    observations: list[dict[str, object]] = []
    bound_bytes = []
    for label, high, low in (("TARGET", 113., 99.), ("STOP", 101., 93.)):
        series = tuple(candle(raw_request, i, key=key, values=(100., high, low, 100., 100.) if i == 3 else None)
                       for i in range(6))
        execution = ExecutionProjection({"A": [row.bar for row in series]}, {}, funding, window)
        for lag in (0, 1):
            request = replace(raw_request, start_ms=W + lag, warmup_start_ms=W + lag, end_ms=window.end)
            profile = FeatureProfile("fixed-lag", (), decision_lag_ms=lag, timing_evidence_ref="synthetic")
            sealed = seal_decisions(scope, request, feed(request, {StreamKey(key, "candle"): series}), profile)
            projected = tuple(decisions(sealed, FixedPolicy(), window))
            opening = next(item for item in projected if item.cutoff_ms == window.start + lag)
            orders = tuple((item.release_ms, item.symbol, item.intent) for item in projected if item.intent is not None)
            result = run_fold_arm(config, execution, orders, name="fixed-lag")
            if lag:
                assert orders == ((3 * W, "A", intent),)
                terminal = next(item for item in projected if item.cutoff_ms == 5 * W + 1)
                assert terminal.reason == "no_next_bar" and terminal.release_ms == window.end
                trade, = result.trades
                assert trade.entry_time_ms == 3 * W and trade.exit_reason == label
                bound_bytes.append(canonical_json(asdict(opening)))
            else:
                assert opening.reason == "fold_start_warmup_only"
                zero_lag, = result.trades
                assert zero_lag.entry_time_ms == 5 * W and zero_lag.exit_reason == "END"
            observations.append({"outcome_variant": label, "lag_ms": lag, "opening_cutoff": opening.cutoff_ms,
                                 "opening_release": opening.release_ms, "opening_reason": opening.reason,
                                 "fills": [(trade.entry_time_ms, trade.exit_reason) for trade in result.trades]})
    assert bound_bytes[0] == bound_bytes[1]
    return observations


def funding_price_projection() -> list[dict[str, object]]:
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict",
                            initial_equity=10_000., risk_per_trade=.01, leverage=1,
                            maker_fee=.002, taker_fee=.002, slippage=.001)
    bars = [Bar(i * W, 100., 111. if i == 5 else 101., 99., 110. if i == 5 else 100., 9.) for i in range(6)]
    marks = [MarkBar(bar.open_time_ms, bar.open, bar.high, bar.low, bar.close) for bar in bars]
    orders = ((W, "A", TradeIntent(Direction.LONG, 95., 1_000., 30)),)
    outcomes: list[dict[str, object]] = []
    for sample, expected in ((Fraction(1), Fraction("18.34004")), (Fraction(3, 2), Fraction("17.71009"))):
        slip, fee = sample / 1000, sample / 500
        entry, exit_price = 100 * (1 + slip), 110 * (1 - slip)
        fixed = 2 * (exit_price - entry - (exit_price + entry) * fee) - Fraction(2, 5)
        assert fixed == expected
        for settlement_mark, price_source in ((110., PriceSource.SETTLEMENT_MARK),
                                              (None, PriceSource.ESTIMATED_BAR_CLOSE)):
            settlements = [Settlement(i * W, .002 if i == 2 else 0., RateSource.EXACT_SETTLEMENT,
                                      settlement_mark if i == 2 else 100.) for i in (0, 2, 4, 6)]
            funding = FundingSchedule(0, stored={"A": settlements}, strict=True)
            execution = ExecutionProjection({"A": bars}, {"A": marks}, funding, span(0, 6))
            scenario = stress_costs(config, float(sample))
            result = run_fold_arm(scenario, execution, orders, name="funding-price", diagnostics=True)
            trade, = result.trades
            quantity = Fraction(100) / (entry - 95)
            funding_cash = quantity * Fraction(1, 500) * (110 if settlement_mark else 100)
            gross = (exit_price - entry) * quantity
            fees = (exit_price + entry) * fee * quantity
            net = gross - fees - funding_cash
            assert trade.exit_reason == "END"
            assert all(abs(a - float(b)) < 1e-10 for a, b in (
                (trade.quantity, quantity), (trade.entry_price, entry), (trade.exit_price, exit_price),
                (trade.gross_pnl, gross), (trade.fees, fees), (trade.funding, funding_cash), (trade.net_pnl, net),
                (result.equity_curve[-1][1], Fraction(10_000) + net),
            ))
            assert result.funding_counts.get("ASSUMED", 0) == 0
            assert abs(result.funding_price_amounts[price_source.value] - float(funding_cash)) < 1e-10
            assert scenario.liquidation_fee == config.liquidation_fee
            outcomes.append({"factor": float(sample), "price_basis": price_source.value, "fixed_net": float(fixed),
                             "sized_trade": asdict(trade), "price_counts": result.funding_price_counts,
                             "price_amounts": result.funding_price_amounts})
    return outcomes


def worker(root: Path, trial: str) -> dict[str, str]:
    policy = decode(ActivePolicy, (root / "active.json").read_bytes())
    registry = Registry(root / "registry.sqlite", clock=lambda: 3 * W)
    coordinator = Coordinator(registry, root, "owner-root", lambda: policy, quota_bytes=1 << 30,
                              clock=lambda: 3 * W)
    grant = policy.grants[0]
    reference, = grant.snapshots
    with patch.object(_SyntheticSource, "rows", unexpected_read), patch.object(PostgresSource, "open", unexpected_read):
        out = root / trial
        run = coordinator.run_development("oracle", trial, reference.acquisition_id, out)
        manifest = coordinator.verify("oracle", run.run_id)
        lease = coordinator._lease(grant, "run-development", reference)
        with coordinator.store.open_snapshot(lease, reference) as snapshot:
            sealed = snapshot_decisions(snapshot, span(6, 12), warmup_start_ms=6 * W, funding_start_ms=6 * W,
                                        profile=FeatureProfile("oracle", ()), private_root=root)
            features = tuple(digest(snapshot_bytes(item.snapshot)) for item in sealed)
    assert features
    return {"semantic": run.projection_sha256, "operation": digest(canonical_json(manifest)),
            "feature_projection": digest(canonical_json(features)), "inputs": reference.manifest_sha256,
            "artifacts": digest(canonical_json(manifest["artifacts"]))}


async def acquire(root: Path) -> None:
    source = SourceIdentity(name="synthetic-oracle", venue="synthetic", network="testnet", retained_root="owner-root")
    windows = (ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 38)),
               ReadWindow(family="trade", event=span(0, 34), evidence=span(0, 38)),
               ReadWindow(family="mark", event=span(0, 34), evidence=span(0, 38)),
               ReadWindow(family="funding", event=span(0, 36), evidence=span(0, 38)))
    grant = ScopeGrant(grant_id="capture", requester="independent-fixture", purpose="synthetic", source=source,
                       operations=("snapshot",), markets=("AAA",), evaluation=span(0, 34),
                       windows=windows, closed_through_ms=34 * W, development_end_ms=38 * W,
                       valid_until_ms=39 * W)
    active = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
    registry = Registry(root / "registry.sqlite", clock=lambda: 3 * W)
    coordinator = Coordinator(registry, root, "owner-root", lambda: active, quota_bytes=1 << 30, clock=lambda: 3 * W)
    reference = await coordinator.snapshot(grant.grant_id, root / "bundle")
    accepted = grant.model_copy(update={"grant_id": "offline", "operations": ("run-development", "verify"),
                                        "snapshots": (reference,)})
    active = ActivePolicy(requester=grant.requester, grants=(accepted,), protected=())
    (root / "active.json").write_bytes(active.canonical_bytes)
    design = StudyDesign(runtime_sha256=runtime_identity(), adjudication_ms=37 * W,
                         profile_id="oracle", timing_evidence_ref=None, required_features=(),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                 alpha=.05, seed=6, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20)
    folds = FoldDesign(mode="expanding", reuse_validation=True, embargo_ms=0, folds=(
        Fold(fold_id="first", train=span(0, 4), validation=span(6, 12)),
        Fold(fold_id="second", train=span(0, 12), validation=span(14, 20)),
        Fold(fold_id="third", train=span(0, 20), validation=span(22, 28)),
    ))
    record = Registration(
        registration_id="oracle", owner_approval="synthetic-fixture", independent_reviewer="arithmetic-oracle",
        hypothesis="independent offline reproduction", registered_ms=0, purpose="synthetic",
        grant_sha256=accepted.sha256, dataset_sha256=reference.manifest_sha256, replay_sha256=design.sha256,
        policy_sha256=active.sha256, specification_sha256=PIN, endpoint="paired-return", deadline_ms=40 * W,
        candidate_budget=Budget(configurations=2, fits=0, evaluations=54),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0, folds=folds,
    )
    registry.register(record)
    registry.enroll_design(record.registration_id, design.canonical_bytes)
    for trial in ("trial-one", "trial-two"):
        registry.enroll_trial(TrialPlan(trial_id=trial, registration_id=record.registration_id,
                                       configuration_sha256=design.sha256, kind="candidate",
                                       units=Budget(configurations=1, fits=0, evaluations=27)))


def cross_process() -> dict[str, object]:
    with TemporaryDirectory(prefix="w10-oracle-") as temporary:
        root = Path(temporary)
        asyncio.run(acquire(root))
        rows = [json.loads(subprocess.check_output(
            [sys.executable, "-B", "-m", "docs.engineering.evidence.p1d_final_oracles", str(root), title],
            env={**os.environ, "PYTHONHASHSEED": seed}, text=True,
        )) for seed, title in (("17", "trial-one"), ("999", "trial-two"))]
        assert rows[0]["operation"] != rows[1]["operation"]
        assert all(rows[0][key] == rows[1][key] for key in ("semantic", "feature_projection", "inputs", "artifacts"))
        return {"hash_seeds": [17, 999], "runs": rows, "raw_source_attempts": 0}


if __name__ == "__main__":
    if len(sys.argv) == 3:
        print(json.dumps(worker(Path(sys.argv[1]), sys.argv[2])))
    else:
        print(json.dumps({"application_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                          "numerical": numerical(), "offline": cross_process(), "lag_queue": real_lag_queue(),
                          "funding_price": funding_price_projection()}, indent=2))
