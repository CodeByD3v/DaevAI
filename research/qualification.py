"""Coverage admitted from the verified acquisition and the actual fold clock."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from math import isfinite
from typing import cast

from backtest.funding import RateSource
from research.contracts import BAR_MS, Family, ReadWindow, ResearchError, Span
from research.coverage import (
    COVERAGE_SCHEMA,
    LEGACY_COVERAGE_SCHEMA,
    CoverageBuilder,
    WindowCoverage,
)
from research.datasets import VerifiedSnapshot
from research.manifest import canonical_json, digest
from research.replay import ExecutionProjection
from research.robustness import BootstrapSpec, Inference, power_for_variance


@dataclass(frozen=True, slots=True)
class FoldCoverage:
    fold_id: str
    acquisition_id: str
    content_id: str
    coverage_sha256: str
    cutoff_ms: int
    requested_markets: tuple[str, ...]
    eligible_markets: tuple[str, ...]
    exclusions: dict[str, tuple[str, ...]]
    asof_coverage_sha256: str

    @property
    def supported(self) -> bool:
        return bool(self.requested_markets) and not self.exclusions and self.requested_markets == self.eligible_markets


def acquisition_coverage(snapshot: VerifiedSnapshot) -> dict[str, object]:
    """Bind the audited report to its independent manifest and content commitments."""
    audit = snapshot.coverage()
    manifest = snapshot.manifest
    if (not isinstance(audit, dict) or audit.get("schema_version") not in (LEGACY_COVERAGE_SCHEMA, COVERAGE_SCHEMA)
            or (audit.get("acquisition_id"), audit.get("content_id"), audit.get("audit_id"))
            != (manifest.acquisition_id, manifest.content_id, manifest.audit_id)
            or digest(canonical_json(audit)) != manifest.coverage_sha256):
        raise ResearchError("snapshot_integrity")
    return audit


def historical_coverage(
    snapshot: VerifiedSnapshot, execution: ExecutionProjection, *, fold_id: str, markets: tuple[str, ...],
    warm_start: int, funding: Span, cutoff: int, mark: bool,
    execution_exclusions: Mapping[str, set[str]] | None = None,
) -> FoldCoverage:
    """Reconcile complete as-of candle, generation and proved funding coverage."""
    manifest = snapshot.manifest
    trade = Span(start=warm_start, end=execution.window.end)
    earliest = min((window.event.start for window in manifest.windows if window.family == "funding"),
                   default=funding.start)
    evidence = Span(start=0, end=max(cutoff + 1, 1))
    event: dict[Family, Span] = {
        "trade": trade, "funding": Span(start=min(earliest, funding.start), end=funding.end),
    }
    if mark:
        event["mark"] = execution.window
    audit = CoverageBuilder(markets, closed_through_ms=min(manifest.closed_through_ms, cutoff))
    views: dict[Family, WindowCoverage] = {}
    requested = frozenset(markets)
    with closing(snapshot.rows()) as rows:
        for row in rows:
            if row.symbol not in requested or row.available_ms is None or row.available_ms > cutoff:
                continue
            if row.family == "lifetime":
                audit.add_lifetime(row)
                continue
            window = event.get(row.family)
            if window is None or not window.start <= row.event_ms < window.end:
                continue
            if row.family not in views:
                views[row.family] = audit.window(ReadWindow(family=row.family, event=window, evidence=evidence))
            views[row.family].consume(row)
    for family, window in event.items():
        view = views.get(family)
        if view is None:
            view = audit.window(ReadWindow(family=family, event=window, evidence=evidence))
        view.finish()

    execution_exclusions = execution_exclusions or {}
    missing = {market: sorted(execution_exclusions.get(market, ())) for market in markets}
    for market in markets:
        life = audit.candle_lifetime(market)
        if not life or not any(first <= warm_start and execution.window.end <= last for first, last in life):
            missing[market].append("lifetime_or_generation_boundary")
        if not mark:
            missing[market].append("native_mark_required")
        if tuple(bar.open_time_ms for bar in execution.trade.get(market, ())) != tuple(
            range(trade.start, trade.end, BAR_MS),
        ):
            missing[market].append("trade_projection_mismatch")
        if mark and tuple(bar.open_time_ms for bar in execution.marks.get(market, ())) != tuple(
            range(execution.window.start, execution.window.end, BAR_MS),
        ):
            missing[market].append("mark_projection_mismatch")
    for entry in audit.reports:
        market = cast(str, entry["market"])
        family = cast(Family, cast(dict[str, str], entry["window"])["family"])
        window = event[family]
        expected = (window.end - window.start) // BAR_MS
        if entry["expected"] != expected or entry["totals"] != {"verified_complete": expected}:
            missing[market].append(f"{family}_coverage")
    for entry in audit.funding_windows:
        market = cast(str, entry["market"])
        gaps = cast(list[tuple[int, int]], entry["unknown_schedule_intervals"])
        records = cast(list[dict[str, object]], entry["due_records"])
        due = [item for item in records if funding.start <= cast(int, item["due_ms"]) < funding.end]
        if any(start < funding.end and end > funding.start for start, end in gaps):
            missing[market].append("funding_schedule_unproved")
        if any(item["state"] != "exact_rate" for item in due):
            missing[market].append("funding_rate_unproved")
        paid = execution.funding.events(market, funding.start - 1, funding.end - 1)
        if (not execution.funding.strict
                or tuple(item["due_ms"] for item in due) != tuple(item.time_ms for item in paid)
                or any(item.source != RateSource.EXACT_SETTLEMENT for item in paid)):
            missing[market].append("funding_projection_mismatch")
    exclusions = {market: tuple(reasons) for market, reasons in missing.items() if reasons}
    return FoldCoverage(
        fold_id, manifest.acquisition_id, manifest.content_id, manifest.coverage_sha256, cutoff,
        markets, tuple(market for market in markets if market not in exclusions), exclusions,
        digest(canonical_json(audit.report())),
    )


def reconciled_coverage(
    folds: list[FoldCoverage], financial: list[dict[str, object]],
) -> bool:
    """A comparison can use only one predeclared cohort across every cost and arm."""
    support = {fold.fold_id: fold for fold in folds}
    expected = {(fold.fold_id, factor, name) for fold in folds for factor in (1.0, 1.5, 2.0)
                for name in ("candidate", "ema", "take-all", "cash")}
    observed = {(row["fold_id"], row["factor"], row["arm"]) for row in financial}
    if not folds or len(financial) != len(expected) or observed != expected or not all(fold.supported for fold in folds):
        return False
    for arm in financial:
        fold = support[cast(str, arm["fold_id"])]
        if (tuple(cast(tuple[str, ...], arm["requested_markets"])) != fold.requested_markets
                or sorted(cast(tuple[str, ...], arm["replayed_markets"])) != sorted(fold.eligible_markets)
                or arm["exclusions"] != {}):
            return False
    return True


def realized_power_support(
    planning: dict[str, object], inference: Inference, spec: BootstrapSpec, *, target: float, effect: float,
) -> tuple[dict[str, float], dict[str, object]]:
    """Apply development variance to actual supported periods without fitting holdout variance."""
    required = planning.get("required_periods")
    evidence: dict[str, object] = {"periods": inference.periods, "required_periods": required}
    if planning.get("status") != "AVAILABLE":
        return {}, {**evidence, "status": "INSUFFICIENT", "reason": "development_power_unavailable"}
    comparisons = planning.get("comparisons")
    if type(required) is not int or required <= 0 or not isinstance(comparisons, tuple):
        raise ResearchError("power_basis_integrity")
    estimates: dict[tuple[str, int], float] = {}
    for key, length, projection in comparisons:
        if (key, length) in estimates or key not in spec.family or length not in spec.block_lengths:
            raise ResearchError("power_basis_integrity")
        result = power_for_variance(
            gamma0=projection["gamma0"], variance=projection["variance"], periods=inference.periods,
            comparisons=len(spec.family), alpha=spec.alpha, target=target, effect=effect,
        )
        estimates[key, length] = result.mde
    if set(estimates) != {(key, length) for key in spec.family for length in spec.block_lengths}:
        raise ResearchError("power_basis_integrity")
    mdes = {key: max(estimates[key, length] for length in spec.block_lengths) for key in spec.family}
    supported = inference.periods >= required and all(isfinite(value) and 0 < value <= effect for value in mdes.values())
    return mdes, {
        **evidence, "status": "AVAILABLE" if supported else "INSUFFICIENT",
        "reason": None if supported else "realized_power_insufficient", "mde_by_hypothesis": mdes,
    }
