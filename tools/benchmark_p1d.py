"""Fresh-process W10 resource workloads. All inputs are generated locally."""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from backtest.funding import FundingSchedule, RateSource, Settlement
from backtest.mark import MarkBar
from backtest.models import BacktestConfig
from research.access import ReadLease, authorize
from research.availability import AvailabilityIndex
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
    Span,
)
from research.control_generator import pilot_programme
from research.controls import (
    ControlWork,
    ProgrammeBudget,
    engineering_envelope,
    run_control_pilot,
)
from research.datasets import DatasetStore, Scalar, SourceRow
from research.folds import arm_candles
from research.limits import (
    INFERENCE_RSS,
    INFERENCE_SECONDS,
    REPLAY_RSS,
    REPLAY_SECONDS,
    WorkerStorage,
    measure_module,
)
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.replay import ExecutionProjection, cash_equity, run_fold_arm, stress_costs
from research.robustness import BootstrapSpec, PairedFold, aligned_differences, infer
from shared.models import Direction
from strategy.base import Bar, TradeIntent

W = BAR_MS
SEED = 20261227
STOCHASTIC_SEED = 20261229
WORKLOADS = {
    "small-snapshot": (540, REPLAY_RSS),
    "representative": (540, REPLAY_RSS),
    "joint-arm": (REPLAY_SECONDS, REPLAY_RSS),
    "inference": (INFERENCE_SECONDS, INFERENCE_RSS),
    "controls-pilot": (REPLAY_SECONDS, REPLAY_RSS),
    "overflow": (15, INFERENCE_RSS),
}
BASE_WORKLOADS = tuple(WORKLOADS)
WORKLOADS["stochastic-controls-pilot"] = (REPLAY_SECONDS, INFERENCE_RSS)


class SyntheticEvidence:
    def __init__(self, markets: tuple[str, ...], end: int) -> None:
        self.identity = SourceIdentity(name="w10-benchmark", venue="synthetic",
                                       network="testnet", retained_root="w10-store")
        self.markets = markets
        self.end = end

    @asynccontextmanager
    async def open(self, lease: ReadLease) -> AsyncIterator[SyntheticEvidence]:
        lease.require_payload()
        yield self

    async def rows(self, window: ReadWindow) -> AsyncIterator[SourceRow]:
        if window.family == "lifetime":
            for market in self.markets:
                yield SourceRow("lifetime", market, 0, "listing", "life", 0, 0, 0,
                                "synthetic-clock", (0, self.end, "g1", "synthetic", None, None))
            return
        for opened in range(window.event.start, window.event.end, W):
            close = opened + W
            for index, market in enumerate(self.markets):
                price = 100 + (index + opened // W + SEED) % 19 / 10
                prices = (price, price + 1, price - 1, price)
                data: tuple[Scalar, ...]
                if window.family == "trade":
                    data = (*prices, 12, 1200, 6, 600, 1, "COMPLETE", 1, 1, "proof", False, None, None)
                else:
                    data = (*prices, "native", None, None)
                yield SourceRow(window.family, market, opened, "candle", f"c{opened}", close, close, close,
                                "synthetic-clock", data)


def _lease(source: SyntheticEvidence, reference: SnapshotRef | None = None) -> ReadLease:
    event = Span(start=0, end=source.end)
    clocks = Span(start=0, end=source.end + W)
    windows = (ReadWindow(family="lifetime", event=Span(start=0, end=W), evidence=clocks),
               ReadWindow(family="trade", event=event, evidence=clocks),
               ReadWindow(family="mark", event=event, evidence=clocks))
    grant = ScopeGrant(grant_id="snapshot-run", requester="benchmark", purpose="synthetic", source=source.identity,
                       operations=("snapshot", "run-development"), markets=source.markets, evaluation=event,
                       windows=windows, development_end_ms=clocks.end, closed_through_ms=source.end,
                       valid_until_ms=clocks.end + W, snapshots=() if reference is None else (reference,))
    policy = ActivePolicy(requester="benchmark", grants=(grant,), protected=())
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester,
                    source=grant.source, purpose=grant.purpose, markets=grant.markets, evaluation=event, windows=windows,
                    snapshot=reference)
    return authorize(plan, lambda: policy, "snapshot" if reference is None else "run-development",
                     clock=lambda: source.end)


async def _snapshot(workload: str) -> dict[str, object]:
    markets, periods = (519, 2190) if workload == "representative" else (6, 64)
    source = SyntheticEvidence(tuple(f"M{i:03}" for i in range(markets)), periods * W)
    with TemporaryDirectory(prefix="p1d-matrix-") as directory:
        root = Path(directory)
        registry = Registry(root / "registry.sqlite")
        store = DatasetStore(registry, root, "w10-store", quota_bytes=1 << 30)
        started = perf_counter()
        reference = await store.extract(_lease(source), source, root / "bundle")
        exported = perf_counter() - started
        started = perf_counter()
        with store.open_snapshot(_lease(source, reference), reference) as result:
            verified = perf_counter() - started
            rows = sum(shard.rows for shard in result.manifest.shards)
            size = sum(shard.size for shard in result.manifest.shards) + result.manifest.coverage_bytes
            count = len(result.manifest.shards)
            index_started = perf_counter()
            with AvailabilityIndex(result, root) as index:
                index_bytes = index.size_bytes
            index_elapsed = perf_counter() - index_started
        assert rows == markets * (periods * 2 + 1)
        processing = registry.acquisition_input_accounting(reference.acquisition_id)
        return {"markets": markets, "periods": periods, "rows": rows, "export_seconds": exported,
                "verify_seconds": verified, "rows_per_second": rows / exported, "bundle_bytes": size,
                "shards": count, "content_id": reference.content_id, "export_gate": exported <= 180,
                "index_seconds": index_elapsed, "index_bytes": index_bytes,
                "processing": processing.model_dump(mode="json")}


def _portfolio(markets: int, periods: int) -> tuple[BacktestConfig, ExecutionProjection]:
    symbols = tuple(f"M{i:03}" for i in range(markets))
    trade = {symbol: [Bar(j * W, 100, 101, 99, 100, 6) for j in range(periods)] for symbol in symbols}
    marks = {symbol: [MarkBar(j * W, 100, 101, 99, 100) for j in range(periods)] for symbol in symbols}
    history = {symbol: [Settlement(j * W, 0.0, RateSource.EXACT_SETTLEMENT, 100.0)
                        for j in range(0, periods + 2, 2)] for symbol in symbols}
    funding = FundingSchedule(0, stored=history, strict=True)
    config = BacktestConfig(timeframe="4h", liquidation_source="mark", funding_mode="strict")
    return config, ExecutionProjection(trade, marks, funding, Span(start=0, end=periods * W))


def _arm() -> dict[str, object]:
    config, execution = _portfolio(57, 2190)
    candles = arm_candles(57, 2190, warmup=0, padding=0, mark=True)
    started = perf_counter()
    result = run_fold_arm(config, execution, (), name="cash")
    elapsed = perf_counter() - started
    assert len(result.equity_curve) == 2191
    return {"candles": candles, "replay_seconds": elapsed, "candles_per_second": candles / elapsed,
            "equity_sha256": digest(canonical_json(result.equity_curve))}


def _inference(periods: int = 320) -> dict[str, object]:
    family = tuple(f"H{i}" for i in range(6))
    spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=4999,
                         alpha=.05, seed=SEED, plausibility_sha256="a" * 64)
    folds = tuple(PairedFold(f"fold{index}", index * (periods + 4) * W, family, tuple(
        tuple((i * 7 % 19 - 9) / 10_000 + h / 100_000 for h in range(6)) for i in range(periods)
    )) for index in range(3))
    started = perf_counter()
    result = infer(folds, spec)
    elapsed = perf_counter() - started
    return {"inference_seconds": elapsed, "periods": periods * 3, "resamples": 4999,
            "inference_sha256": digest(canonical_json(asdict(result)))}


def _pilot() -> dict[str, object]:
    config, execution = _portfolio(2, 64)
    family = tuple(f"{arm}-{cost}" for cost in ("base", "stress") for arm in ("cash", "ema", "take-all"))
    spec = BootstrapSpec(family=family, block_lengths=(4, 6, 8), resamples=4999,
                         alpha=.05, seed=SEED, plausibility_sha256="a" * 64)
    budget = ProgrammeBudget(programme_sha256="0" * 64, approval_ref="engineering-pilot",
                             engine_calls=18, inference_calls=1, fit_calls=0, elapsed_ms=180_000,
                             artifact_bytes=64 << 10, peak_rss_bytes=INFERENCE_RSS)
    work = ControlWork(budget)
    engine_ms: list[float] = []
    orders = tuple((step * W, symbol, TradeIntent(Direction.LONG, 98, 104, 4))
                   for step in range(1, 64, 7) for symbol in sorted(execution.trade))
    folds = []
    for fold in range(3):
        differences: list[tuple[float, ...]] = []
        for factor in (1.0, 1.5):
            matched = {}
            # The flat fixture has no EMA crossings. The two non-cash intent schedules are fixed.
            for name, signals in (("candidate", orders[2 * fold::4]), ("ema", ()), ("take-all", orders)):
                started = perf_counter()
                result = work.replay(stress_costs(config, factor), execution, signals, name=name)
                engine_ms.append((perf_counter() - started) * 1000)
                matched[name] = result.equity_curve
            matched["cash"] = list(cash_equity(config.initial_equity, execution.window))
            differences.extend(aligned_differences(execution.window, matched["candidate"], matched[control])
                               for control in ("cash", "ema", "take-all"))
        folds.append(PairedFold(f"pilot-{fold}", fold * 64 * W, family, tuple(zip(*differences, strict=True))))
    started = perf_counter()
    inference = work.inference(folds, spec)
    per_infer_ms = (perf_counter() - started) * 1000
    retained = {"inference": asdict(inference), "paired_folds": [asdict(fold) for fold in folds]}
    payload = work.retain(canonical_json(retained))
    work.check()
    projected = 97_200 * max(engine_ms) / 1000 + 5_400 * per_infer_ms / 1000
    return {"planned_replicates": 5400, "programme_replicates_executed": 0, "pilot_engine_calls": len(engine_ms),
            "pilot_replications": {"scheduled": 1, "started": 1, "completed": 1, "invalid": 0},
            "engine_sample_ms": engine_ms, "inference_seconds": per_infer_ms / 1000,
            "periods": 192, "resamples": spec.resamples, "actual_resources": asdict(work.usage),
            "retained_projection": retained, "retained_sha256": digest(payload), "projected_seconds": projected,
            "projection_basis": "max measured arm plus inference on six matched pilot comparisons"}


def _overflow() -> dict[str, object]:
    try:
        arm_candles(519, 2190, warmup=256, padding=0, mark=True)
    except ResearchError as error:
        assert error.reason == "replay_candle_limit"
        return {"blocked_rows": 2_538_948, "reported_reason": error.reason}
    raise AssertionError("over-cap joint replay admitted")


def run_worker(
    workload: str, pilot_ledger: Path | None = None, pilot_id: str | None = None,
) -> dict[str, object]:
    if workload in ("small-snapshot", "representative"):
        return asyncio.run(_snapshot(workload))
    if workload == "stochastic-controls-pilot":
        if pilot_ledger is None or not pilot_ledger.is_file() or pilot_id is None:
            raise ResearchError("invalid_pilot_ledger")
        started = perf_counter()
        registry = Registry(pilot_ledger, max_bytes=32 << 20)
        plan = pilot_programme(STOCHASTIC_SEED, pilot_id)
        result = run_control_pilot(plan, registry)
        return {**result, "master_seed": plan.seed, "source_pins": {s.scenario_id: s.proof_sha256 for s in plan.scenarios},
                "registry_bytes": pilot_ledger.stat().st_size, "ledger_sha256": digest(pilot_ledger.read_bytes()),
                "peak_temporary_index_bytes": 0, "official_replications": 0,
                "elapsed_seconds": perf_counter() - started}
    return {"joint-arm": _arm, "inference": _inference, "controls-pilot": _pilot, "overflow": _overflow}[workload]()


def run_matrix(out: Path, workloads: list[str], repeats: int) -> None:
    out.mkdir(parents=True, exist_ok=False)
    meta: dict[str, object] = {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "python": sys.version, "platform": platform.platform(), "seed": SEED, "repeats": repeats,
        "workers": [],
    }
    records: list[dict[str, object]] = []
    meta["workers"] = records
    ledger = (out / "pilot-engineering.sqlite").absolute()
    if "stochastic-controls-pilot" in workloads:
        programmes = tuple(pilot_programme(STOCHASTIC_SEED, f"pilot-synthetic-controls-{i}") for i in range(repeats))
        envelope = engineering_envelope(programmes, approval_ref="synthetic-resource-benchmark",
                                        registry_bytes=32 << 20, transient_bytes=16 << 20)
        Registry(ledger, max_bytes=envelope.registry_bytes).enroll_control_engineering(envelope)
        meta["engineering_envelope_sha256"] = envelope.sha256
    for workload in workloads:
        for repeat in range(repeats):
            stdout = out / f"{workload}-{repeat}.json"
            error = out / f"{workload}-{repeat}.err"
            seconds, rss = WORKLOADS[workload]
            command: tuple[str, ...] = ("--worker", workload)
            storage = None
            if workload == "stochastic-controls-pilot":
                scratch = (out / f"scratch-{repeat}").absolute()
                scratch.mkdir()
                storage = WorkerStorage(ledger, scratch, 32 << 20, 8 << 20, 8 << 20)
                command += ("--pilot-ledger", str(ledger), "--pilot-id", f"pilot-synthetic-controls-{repeat}")
            result = measure_module("tools.benchmark_p1d", command, seconds=seconds, rss=rss,
                                    directory=Path.cwd(), stdout=stdout, stderr=error,
                                    output_limit=(128 << 10) if workload.endswith("controls-pilot") else None,
                                    storage=storage, kernel_tree_limit=storage is not None and sys.platform == "win32")
            detail = json.loads(stdout.read_bytes()) if result.state == "completed" else None
            records.append({"workload": workload, "repeat": repeat, **asdict(result), "measurements": detail})
            (out / "summary.json").write_bytes(canonical_json(meta) + b"\n")
            print(workload, repeat, result.state, f"{result.elapsed_seconds:.3f}s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--workloads", nargs="+", choices=tuple(WORKLOADS), default=BASE_WORKLOADS)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--worker", choices=tuple(WORKLOADS))
    parser.add_argument("--pilot-ledger", type=Path)
    parser.add_argument("--pilot-id")
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(run_worker(args.worker, args.pilot_ledger, args.pilot_id), allow_nan=False))
    elif args.out is not None and args.repeats > 0:
        run_matrix(args.out, args.workloads, args.repeats)
    else:
        parser.error("--out and positive --repeats are required")
