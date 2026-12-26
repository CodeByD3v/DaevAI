"""Fresh-process synthetic resource matrix for approved P1-C targets."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from array import array
from collections import deque
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from pathlib import Path
from statistics import median
from time import perf_counter, perf_counter_ns
from typing import TYPE_CHECKING, Any

import psutil  # type: ignore[import-untyped]

from features.contracts import (
    ApprovedInputs,
    CandleObservation,
    DatasetScope,
    Evidence,
    FundingObservation,
    MarketKey,
    Observation,
    ReadWindow,
    ResearchRequest,
    StreamKey,
)
from features.engine import FeatureEngine, replay
from features.inputs import FAMILIES, admit
from features.manifest import scope_sha256, snapshot_bytes
from features.registry import CANDLE_ONLY, DEFAULT_PARAMETERS, TIMEFRAMES, Parameters
from strategy.base import Bar

if TYPE_CHECKING:
    from features.contracts import FeatureSnapshot

SEED = 20261221
SHAPES = {
    "small": (15, 720, "1h"), "representative": (519, 2190, "4h"), "stress": (817, 2190, "4h"),
    "long": (15, 100_000, "4h"), "scale_1x": (400, 320, "4h"), "scale_2x": (800, 320, "4h"),
    "cap": (2000, 258, "4h"),
}
VARIANTS = {
    "small": ("driver", "compute", "encoded", "incremental"),
    "representative": ("driver", "compute", "encoded", "incremental"),
    "stress": ("driver", "compute", "encoded", "incremental"),
    "long": ("driver", "incremental"),
    "scale_1x": ("driver", "compute", "incremental"),
    "scale_2x": ("driver", "compute", "incremental"),
    "cap": ("incremental",),
}
MIB = 1024 ** 2


class Fixture:
    def __init__(self, shape: str) -> None:
        self.count, self.bars, tf = SHAPES[shape]
        self.width = TIMEFRAMES[tf]
        self.keys = tuple(MarketKey(f"F{index:04d}", tf) for index in range(self.count))
        end = (self.bars + 1) * self.width
        self.scope = DatasetScope(
            f"synthetic-{shape}", "synthetic-engineering", "fixture", "mainnet", "p1c-benchmark.v1",
            "synthetic", "registered-clock.v1", self.keys, 0, end + self.width,
        )
        self.pin = scope_sha256(self.scope)
        self.request = ResearchRequest(self.pin, self.scope.network, self.scope.source, self.scope.evidence_class,
                                       self.keys, self.width, end, self.width, 0)
        self.inputs = ApprovedInputs(self.pin, self.scope.network, self.scope.source, "synthetic", self.read)
        self.records_read = 0

    def _evidence(self, key: MarketKey, event: int, available: int, ref: str) -> Evidence:
        self.records_read += 1
        return Evidence(self.pin, "mainnet", self.scope.source, key, ref, event, available, available, "fixture.trace")

    def read(self, window: ReadWindow) -> Iterator[Observation]:
        key, family = window.stream
        if family == "candle":
            salt = int(key.symbol[1:]) ^ SEED
            for index in range(self.bars):
                mid = 100 + ((index * 19 + salt) % 101) / 20
                opened = index * self.width
                volume = float(80 + (index * 7 + salt) % 71)
                ev = self._evidence(key, opened + self.width, opened + self.width, f"c{index}")
                yield CandleObservation(ev, Bar(opened, mid, mid + 3, mid - 2, mid, volume, .4 * volume),
                                        "COMPLETE", "synthetic")
        elif family == "funding":
            for index in range(8, self.bars, 32):
                due = index * self.width - 100
                yield FundingObservation(self._evidence(key, due - 200, due - 100, f"s{index}"), due, "schedule",
                                         covered_until_ms=min(self.scope.end_ms, due + 32 * self.width))
                yield FundingObservation(self._evidence(key, due, due + 1, f"f{index}"), due, "regular", .0001)
                if index % 96 == 8:
                    yield FundingObservation(self._evidence(key, due + 2, due + 2, f"i{index}"), due, "special")


def _bytes(root: object, seen: set[int] | None = None) -> int:
    if seen is None:
        seen = set()
    if id(root) in seen:
        return 0
    seen.add(id(root))
    size = sys.getsizeof(root)
    if isinstance(root, dict):
        return size + sum(_bytes(key, seen) + _bytes(value, seen) for key, value in root.items())
    if isinstance(root, (tuple, list, deque, set)):
        return size + sum(_bytes(item, seen) for item in root)
    if is_dataclass(root):
        return size + sum(_bytes(getattr(root, f.name), seen) for f in fields(root))
    if isinstance(root, FeatureEngine) or type(root).__module__.startswith("features."):
        slots = getattr(type(root), "__slots__", ())
        return size + _bytes(getattr(root, "__dict__", None), seen) + sum(
            _bytes(getattr(root, name), seen) for name in slots if hasattr(root, name)
        )
    return size


def _rss() -> int:
    info = psutil.Process().memory_info()
    return getattr(info, "peak_wset", getattr(info, "peak_rss", info.rss))


class _Timed(FeatureEngine):
    """Time ingestion plus per-key sealing with a fixed-width histogram."""

    def __init__(self, fixture: Fixture, parameters: Parameters) -> None:
        super().__init__(fixture.scope, fixture.request, parameters=parameters)
        self.hist = array("Q", [0]) * 10_001
        self.batches = array("Q", [0]) * 1001
        self.batch_ns = 0
        self.delivery_ns: dict[MarketKey, int] = {}

    def _seal_market(self, market: Any, decision: int) -> FeatureSnapshot | None:
        started = perf_counter_ns()
        result = super()._seal_market(market, decision)
        tick = (self.delivery_ns[market.key] + perf_counter_ns() - started + 999) // 1000
        self.hist[min(len(self.hist) - 1, tick)] += 1
        return result

    def record_batch(self, duration: int) -> None:
        self.batch_ns += duration
        tick = (duration + 999_999) // 1_000_000
        self.batches[min(len(self.batches) - 1, tick)] += 1

    @staticmethod
    def percentile(histogram: array[int], fraction: float) -> int:
        need = math.ceil(sum(histogram) * fraction)
        for tick, count in enumerate(histogram):
            need -= count
            if need <= 0:
                return tick
        raise AssertionError("empty latency samples")


def _drivers(fixture: Fixture, measure_heap: bool) -> dict[str, Any]:
    windows = admit(fixture.scope, fixture.request, CANDLE_ONLY)
    cursors = {key: iter(fixture.read(window)) for key, window in windows.items()}
    heads = {key: next(cursor, None) for key, cursor in cursors.items()}
    decisions = 0
    for index in range(1, fixture.bars + 1):
        decision = index * fixture.width
        for market in fixture.keys:
            for family in FAMILIES:
                key = StreamKey(market, family)
                head = heads[key]
                while head is not None and head.evidence.available_ms <= decision:  # type: ignore[operator]
                    head = next(cursors[key], None)
                heads[key] = head
            decisions += 1
    return {"decisions": decisions, "retained_bytes": _bytes((windows, cursors, heads)) if measure_heap else None}


def _incremental(fixture: Fixture, parameters: Parameters, shape: str) -> dict[str, Any]:
    engine = _Timed(fixture, parameters)
    cursors = {key: iter(fixture.read(window)) for key, window in engine.windows.items()}
    heads = {key: next(cursor, None) for key, cursor in cursors.items()}
    growth = {}
    decisions = 0
    max_key_bytes = None
    for index, (decision, markets) in enumerate(engine.decisions(), 1):
        fill_cap_slots = shape == "cap" and index == fixture.bars - 1
        batch_started = perf_counter_ns()
        for market in markets:
            started = perf_counter_ns()
            for family in FAMILIES:
                key = StreamKey(market, family)
                head = heads[key]
                through = decision + fixture.width if fill_cap_slots and family == "candle" else decision
                while head is not None and head.evidence.available_ms <= through:  # type: ignore[operator]
                    engine.ingest(key, head)
                    head = next(cursors[key], None)
                heads[key] = head
                engine.watermark(key, decision)
            engine.delivery_ns[market] = perf_counter_ns() - started
        if fill_cap_slots:
            probe_started = perf_counter_ns()
            assert all(len(market.slots) == 2 and market.current is not None for market in engine._markets.values())
            max_key_bytes = max(
                _bytes((market, tuple(engine.windows[StreamKey(key, family)] for family in FAMILIES)))
                for key, market in engine._markets.items()
            )
            batch_started += perf_counter_ns() - probe_started
        decisions += len(engine.seal(decision))
        engine.record_batch(perf_counter_ns() - batch_started)
        if shape == "long" and index in (10_000, 100_000):
            growth[str(index)] = _bytes(engine)
    retained = _bytes((engine, cursors, heads)) if shape.startswith("scale_") else None
    return {
        "decisions": decisions, "p95_us": engine.percentile(engine.hist, .95),
        "p99_us": engine.percentile(engine.hist, .99),
        "timestamp_batch_seconds": engine.batch_ns / 1_000_000_000,
        "timestamp_batch_p95_ms": engine.percentile(engine.batches, .95),
        "timestamp_batch_p99_ms": engine.percentile(engine.batches, .99),
        "retained_bytes": retained, "max_retained_key_bytes": max_key_bytes,
        "state_samples_bytes": growth,
    }


def _worker(shape: str, variant: str) -> dict[str, Any]:
    setup_started = perf_counter()
    fixture = Fixture(shape)
    parameters = Parameters(atr=256, ema=256, adx=256, volume=256, donchian=256) if shape == "cap" else DEFAULT_PARAMETERS
    setup_seconds = perf_counter() - setup_started
    started = perf_counter()
    if variant == "driver":
        result = _drivers(fixture, measure_heap=shape.startswith("scale_"))
    elif variant == "incremental":
        result = _incremental(fixture, parameters, shape)
    else:
        checksum = hashlib.sha256()
        decisions = 0
        for item in replay(fixture.scope, fixture.request, fixture.inputs, parameters=parameters):
            if variant == "encoded":
                checksum.update(hashlib.sha256(snapshot_bytes(item)).digest())
            decisions += 1
        result = {"decisions": decisions}
        if variant == "encoded":
            result["stream_sha256"] = checksum.hexdigest()
    elapsed = perf_counter() - started
    assert result["decisions"] == fixture.count * fixture.bars
    return {**result, "seconds": elapsed, "setup_seconds": setup_seconds,
            "decisions_per_second": result["decisions"] / elapsed,
            "records_read": fixture.records_read, "peak_rss_mib": _rss() / MIB}


def _checks(shape: str, samples: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    timings = {key: median(item["seconds"] for item in trial) for key, trial in samples.items()}
    rss = {key: max(item["peak_rss_mib"] for item in trial) for key, trial in samples.items()}
    rates = {key: median(item["decisions_per_second"] for item in trial) for key, trial in samples.items()}
    checks = {}
    p95 = median(item["p95_us"] for item in samples["incremental"])
    p99 = median(item["p99_us"] for item in samples["incremental"])
    uplift = max(rss.values()) - rss.get("driver", 0)
    if shape == "small":
        checks["compute_seconds"] = timings["compute"] <= .90
    elif shape in ("representative", "stress"):
        checks.update(compute_rate=rates["compute"] >= 12_000, encoded_rate=rates["encoded"] >= 6_000,
                      p95_latency=p95 <= 250, p99_latency=p99 <= 1000,
                      rss_uplift=uplift <= (64 if shape == "representative" else 96))
    elif shape == "long":
        growth = max(item["state_samples_bytes"]["100000"] - item["state_samples_bytes"]["10000"]
                     for item in samples["incremental"])
        checks.update(state_growth=growth <= MIB, rss_uplift=uplift <= 16)
    elif shape == "cap":
        checks["state_per_key"] = max(item["max_retained_key_bytes"] for item in samples["incremental"]) <= 64 * 1024
    if "encoded" in samples:
        checks["deterministic_bytes"] = len({item["stream_sha256"] for item in samples["encoded"]}) == 1
    checks["same_inputs"] = len({item["records_read"] for trial in samples.values() for item in trial}) == 1
    return {"checks": checks, "median_seconds": timings, "median_rates": rates, "max_rss_mib": rss,
            "median_p95_us": p95, "median_p99_us": p99, "rss_uplift_mib": uplift if "driver" in rss else None}


def _save(output: Path, evidence: dict[str, Any]) -> None:
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    temporary.replace(output)


def _run(args: argparse.Namespace) -> None:
    args.out.mkdir(parents=True, exist_ok=False)
    output = args.out / "summary.json"
    evidence: dict[str, Any] = {
        "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "platform": platform.platform(), "python": sys.version, "cpu": platform.processor(),
        "logical_cpus": os.cpu_count(), "seed": SEED, "repeats": args.repeats, "shapes": {},
    }
    for shape in args.shapes:
        variants = VARIANTS[shape]
        cell: dict[str, Any] = {
            "workload": SHAPES[shape], "warmups": {}, "samples": {name: [] for name in variants}, "order": [],
        }
        evidence["shapes"][shape] = cell
        for repeat in range(args.repeats + 1):
            for offset in range(len(variants)):
                variant = variants[(repeat + offset) % len(variants)]
                command = [sys.executable, "-B", "-m", "tools.benchmark_p1c", "--worker", shape, variant]
                raw = subprocess.run(command, check=True, capture_output=True, text=True, timeout=600)
                sample = json.loads(raw.stdout)
                cell["order"].append([repeat, variant])
                if repeat:
                    cell["samples"][variant].append(sample)
                else:
                    cell["warmups"][variant] = sample
                _save(output, evidence)
                print(f"{shape} {variant} {repeat}: {sample['seconds']:.3f}s", flush=True)
        cell.update(_checks(shape, cell["samples"]))
        _save(output, evidence)
    if "scale_1x" in evidence["shapes"] and "scale_2x" in evidence["shapes"]:
        small, big = (evidence["shapes"][shape] for shape in ("scale_1x", "scale_2x"))
        time_ratio = big["median_seconds"]["compute"] / small["median_seconds"]["compute"]
        heaps = [
            max(item["retained_bytes"] for item in cell["samples"]["incremental"])
            - max(item["retained_bytes"] for item in cell["samples"]["driver"])
            for cell in (small, big)
        ]
        assert min(heaps) > 0
        heap_ratio = heaps[1] / heaps[0]
        evidence["scaling"] = {"time_ratio": time_ratio, "heap_ratio": heap_ratio,
                               "driver_adjusted_heap_bytes": heaps,
                               "checks": {"time": time_ratio <= 2.5, "heap": heap_ratio <= 2.25}}
        _save(output, evidence)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--shapes", nargs="+", choices=SHAPES, default=list(SHAPES))
    parser.add_argument("--repeats", type=int, default=5)
    options = parser.parse_args()
    if options.worker:
        print(json.dumps(_worker(*options.worker)))
    elif options.out is not None and options.repeats > 0:
        _run(options)
    else:
        parser.error("--out and a positive --repeats are required")
