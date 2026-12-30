"""Chronological portfolio folds and conservative label membership."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from itertools import groupby, pairwise
from math import isfinite
from typing import TYPE_CHECKING, Annotated, Literal, Self

from pydantic import Field, ValidationError, model_validator

from research.contracts import (
    BAR_MS,
    MAX_ARM_CANDLES,
    MAX_MARKETS,
    MAX_RECORDS,
    Contract,
    Family,
    Fold,
    FoldDesign,
    Hash,
    Identifier,
    ReadWindow,
    Registration,
    ResearchError,
    Span,
    Stamp,
)
from research.revisions import RevisionChain

if TYPE_CHECKING:
    from research.datasets import SourceRow

Partition = Literal["train", "calibration", "validation"]


class PlanningScope(Contract):
    """Coordinator-supplied plan metadata. Does not load any outcomes."""

    evaluation: Span
    windows: Annotated[tuple[ReadWindow, ...], Field(min_length=1, max_length=256)]
    markets: Annotated[tuple[Identifier, ...], Field(min_length=1, max_length=MAX_MARKETS)]
    timeframe: Literal["4h"] = "4h"
    development_end_ms: Stamp
    frozen: bool = False
    protected: Annotated[tuple[Span, ...], Field(max_length=256)]
    adjudication_ms: Stamp | None = None

    @model_validator(mode="after")
    def check_scope(self) -> Self:
        if len(set(self.markets)) != len(self.markets):
            raise ValueError("duplicate markets")
        if self.adjudication_ms is not None and (
            self.adjudication_ms < self.evaluation.start
            or (not self.frozen and self.adjudication_ms >= self.development_end_ms)
        ):
            raise ValueError("adjudication outside authorized time")
        return self


class FoldPlan(Contract):
    registration_sha256: Hash
    design: FoldDesign
    scope: PlanningScope

    @property
    def folds(self) -> tuple[Fold, ...]:
        return self.design.folds


class IndexedLabel(Contract):
    label_id: Identifier
    symbol: Identifier
    decision_ms: Stamp
    execution_ms: Stamp | None
    endpoint_ms: Stamp | None
    available_ms: Stamp | None
    outcome: Literal["resolved", "timeout", "ambiguous", "censored", "terminal", "unresolved"]
    raw_outcome: Identifier | None = None
    net_r: float | None = None

    @model_validator(mode="after")
    def check_finite(self) -> Self:
        if self.net_r is not None and not isfinite(self.net_r):
            raise ValueError("nonfinite label")
        return self


class Membership(Contract):
    fold_id: Identifier
    partition: Partition
    label: IndexedLabel
    reason: str | None = None


def partitions(fold: Fold) -> tuple[tuple[Partition, Span], ...]:
    calibration: tuple[tuple[Partition, Span], ...] = (
        () if fold.calibration is None else (("calibration", fold.calibration),)
    )
    return (("train", fold.train), *calibration, ("validation", fold.validation))


def arm_candles(markets: int, periods: int, *, warmup: int, padding: int, mark: bool) -> int:
    if (type(markets) is not int or not 1 <= markets <= MAX_MARKETS
            or any(type(value) is not int or value < 0 for value in (periods, warmup, padding))
            or periods == 0 or type(mark) is not bool):
        raise ResearchError("invalid_replay_size")
    rows = markets * (periods + warmup + padding) * (2 if mark else 1)
    if rows > MAX_ARM_CANDLES:
        raise ResearchError("replay_candle_limit")
    return rows


def plan_folds(registration: Registration, metadata: PlanningScope, *, fit: bool = False) -> FoldPlan:
    try:
        record = Registration.model_validate(registration)
        scope = PlanningScope.model_validate(metadata)
    except ValidationError:
        raise ResearchError("invalid_fold_plan") from None
    design = record.folds
    if (design is None or design.embargo_ms % BAR_MS
            or len({fold.fold_id for fold in design.folds}) != len(design.folds)):
        raise ResearchError("invalid_fold_plan")
    if scope.frozen and (
        design.folds[0].validation.start != scope.evaluation.start
        or design.folds[-1].validation.end != scope.evaluation.end
        or any(left.validation.end != right.validation.start for left, right in pairwise(design.folds))
    ):
        raise ResearchError("invalid_fold_plan")
    for earlier, later in pairwise(design.folds):
        if earlier.validation.end > later.validation.start or earlier.train.end >= later.train.end:
            raise ResearchError("invalid_fold_plan")
        if design.mode == "expanding":
            valid = earlier.train.start == later.train.start
        else:
            valid = (earlier.train.start < later.train.start
                     and earlier.train.end - earlier.train.start == later.train.end - later.train.start)
        if not valid:
            raise ResearchError("invalid_fold_plan")
    for fold in design.folds:
        phases = partitions(fold)
        if any(left.end + design.embargo_ms > right.start for (_, left), (_, right) in pairwise(phases)):
            raise ResearchError("invalid_fold_plan")
        for partition, phase in phases:
            if phase.start % BAR_MS or phase.end % BAR_MS or phase.end > record.deadline_ms:
                raise ResearchError("invalid_fold_plan")
            _check_boundary(scope, phase)
            if scope.frozen and partition != "validation":
                if phase.end > scope.development_end_ms:
                    raise ResearchError("protected_overlap")
            elif not scope.evaluation.contains(phase):
                raise ResearchError("scope_denied")
            _check_window(scope, "trade", phase, phase.end + design.decision_lag_ms + 1, BAR_MS)
            if fit and partition != "validation":
                warm = phase.start - design.warmup_periods * BAR_MS
                funding = phase.start - design.funding_padding_ms
                if min(warm, funding) < 0:
                    raise ResearchError("scope_denied")
                _check_window(scope, "trade", Span(start=warm, end=phase.end),
                              phase.end + design.decision_lag_ms + 1, BAR_MS)
                _check_window(scope, "funding", Span(start=funding, end=phase.end + 1),
                              phase.end + design.decision_lag_ms + 1)
            if any(window.family == "labels" for window in scope.windows):
                cutoff = scope.adjudication_ms if partition == "validation" else None
                _check_window(scope, "labels", phase, (cutoff if cutoff is not None else phase.end) + 1)
        run = fold.validation
        left = run.start - design.warmup_periods * BAR_MS
        right = run.end + design.candle_padding_periods * BAR_MS
        funding_start = run.start - design.funding_padding_ms
        funding_end = max(run.end + design.funding_padding_ms, run.end + 1)
        adjudication_end = (scope.adjudication_ms if scope.adjudication_ms is not None else right) + 1
        if min(left, funding_start) < 0 or max(right, funding_end, adjudication_end) >= (1 << 63):
            raise ResearchError("scope_denied")
        arm_candles(len(scope.markets), (run.end - run.start) // BAR_MS, warmup=design.warmup_periods,
                    padding=design.candle_padding_periods, mark=design.liquidation_source == "mark")
        event = Span(start=left, end=right)
        _check_window(scope, "trade", event, max(adjudication_end, run.end + design.decision_lag_ms + 1), BAR_MS)
        if design.liquidation_source == "mark":
            _check_window(scope, "mark", event, adjudication_end, BAR_MS)
        _check_window(scope, "funding", Span(start=funding_start, end=funding_end),
                      max(adjudication_end, funding_end))
    return FoldPlan(registration_sha256=record.sha256, design=design, scope=scope)


def _check_boundary(scope: PlanningScope, span: Span) -> None:
    if not scope.frozen and span.end > scope.development_end_ms:
        raise ResearchError("protected_overlap")
    if (scope.frozen and scope.development_end_ms < scope.evaluation.start
            and span.start < scope.evaluation.start and scope.development_end_ms < span.end):
        raise ResearchError("protected_overlap")
    for protected in scope.protected:
        if span.overlaps(protected) and (not scope.frozen or not scope.evaluation.contains(
            Span(start=max(span.start, protected.start), end=min(span.end, protected.end))
        )):
            raise ResearchError("protected_overlap")


def _check_window(scope: PlanningScope, family: Family, event: Span, evidence_end: int, delay: int = 0) -> None:
    """Sweep actual event edges and cover each slice's independent evidence interval."""
    _check_boundary(scope, event)
    last_clock = event.end if delay else event.end - 1
    if evidence_end >= (1 << 63) or evidence_end <= last_clock:
        raise ResearchError("scope_denied")
    _check_boundary(scope, Span(start=event.start + delay, end=evidence_end))
    windows = tuple(sorted((item for item in scope.windows if item.family == family and event.overlaps(item.event)),
                           key=lambda item: item.evidence.start))
    edges = {event.start, event.end}
    for item in windows:
        edges.update((max(event.start, item.event.start), min(event.end, item.event.end)))
    for left, right in pairwise(sorted(edges)):
        reach = left + delay
        if reach >= evidence_end:
            raise ResearchError("scope_denied")
        for item in windows:
            if item.event.start <= left and right <= item.event.end and item.evidence.start <= reach:
                reach = max(reach, item.evidence.end)
                if reach >= evidence_end:
                    break
        if reach < evidence_end:
            raise ResearchError("scope_denied")


def _label_reason(
    row: IndexedLabel, phase: Span, visibility_cutoff: int, embargoes: tuple[Span, ...], *,
    timeout_negative: bool,
) -> str | None:
    if row.outcome != "resolved" and (row.outcome != "timeout" or not timeout_negative):
        return f"label_{row.outcome}"
    start, end, available = row.execution_ms, row.endpoint_ms, row.available_ms
    if start is None or end is None or available is None:
        return "label_unproved"
    if not row.decision_ms <= start < end <= available:
        return "label_invalid_clock"
    if end > phase.end:
        return "label_purged"
    footprint = Span(start=row.decision_ms, end=end)
    if any(footprint.overlaps(embargo) for embargo in embargoes):
        return "label_embargoed"
    if available > visibility_cutoff:
        return "label_unavailable_at_cutoff"
    return None


def _historical_embargo(plan: FoldPlan) -> dict[str, tuple[Span, ...]]:
    embargo: dict[str, tuple[Span, ...]] = {}
    previous: list[Span] = []
    for fold in plan.folds:
        embargo[fold.fold_id] = tuple(previous)
        if not plan.design.reuse_validation:
            previous.append(fold.validation)
        if plan.design.embargo_ms:
            previous.append(Span(start=fold.validation.end, end=fold.validation.end + plan.design.embargo_ms))
    return embargo


def _guard_label_key(plan: FoldPlan, allowed: frozenset[str], decision_ms: int, symbol: str) -> None:
    if (symbol not in allowed or decision_ms % BAR_MS != plan.design.decision_lag_ms
            or not plan.scope.evaluation.start <= decision_ms < plan.scope.evaluation.end
            or any(item.start <= decision_ms < item.end for item in plan.scope.protected)):
        raise ResearchError("label_outside_scope")


def _indexed(row: SourceRow) -> IndexedLabel:
    return IndexedLabel.model_validate({
        "label_id": row.record_id, "symbol": row.symbol, "decision_ms": row.event_ms,
        "execution_ms": row.payload[0], "endpoint_ms": row.payload[1], "available_ms": row.available_ms,
        "outcome": row.payload[2], "net_r": None if row.payload[3] is None else float(str(row.payload[3])),
    })


def admit_retained_labels(plan: FoldPlan, source: Iterable[SourceRow]) -> Iterator[Membership]:
    """Resolve one eligible source revision per decision and partition as of its cutoff."""
    allowed = frozenset(plan.scope.markets)
    embargo = _historical_embargo(plan)
    current: tuple[int, str] | None = None
    count = 0
    for (decision_ms, symbol), versions in groupby(
        (row for row in source if row.family == "labels"), key=lambda row: (row.event_ms, row.symbol),
    ):
        _guard_label_key(plan, allowed, decision_ms, symbol)
        if current is not None and (decision_ms, symbol) <= current:
            raise ResearchError("label_order")
        current = decision_ms, symbol
        selections = []
        for fold in plan.folds:
            for partition, phase in partitions(fold):
                if phase.start <= decision_ms < phase.end:
                    cutoff = plan.scope.adjudication_ms if partition == "validation" else None
                    selections.append((fold.fold_id, partition, phase,
                                       phase.end if cutoff is None else cutoff, RevisionChain()))
        first = None
        for version in versions:
            count += 1
            if count > MAX_RECORDS:
                raise ResearchError("label_row_limit")
            if first is None:
                first = version
            for _, _, _, cutoff, chain in selections:
                chain.add(version, cutoff)
        assert first is not None
        for fold_id, partition, phase, cutoff, chain in selections:
            try:
                selected = chain.select()
            except ResearchError as error:
                if error.reason != "execution_conflict":
                    raise
                yield Membership(fold_id=fold_id, partition=partition, label=_indexed(first),
                                 reason="label_conflicting_versions")
                continue
            row = _indexed(selected or first)
            reason = _label_reason(row, phase, cutoff, embargo[fold_id] if partition != "validation" else (),
                                   timeout_negative=plan.design.timeout_negative)
            if selected is None and reason is None:
                reason = "label_unavailable_at_cutoff"
            yield Membership(fold_id=fold_id, partition=partition, label=row, reason=reason)


def admit_labels(plan: FoldPlan, indexed_labels: Iterable[IndexedLabel]) -> Iterator[Membership]:
    """Emit membership one label at a time; only admitted values may feed fits."""
    current: tuple[int, str, str] | None = None
    allowed = frozenset(plan.scope.markets)
    embargo = _historical_embargo(plan)
    for count, label in enumerate(indexed_labels, 1):
        if count > MAX_RECORDS:
            raise ResearchError("label_row_limit")
        row = IndexedLabel.model_validate(label)
        key = row.decision_ms, row.symbol, row.label_id
        _guard_label_key(plan, allowed, row.decision_ms, row.symbol)
        if current is not None and key <= current:
            raise ResearchError("label_order")
        current = key
        for fold in plan.folds:
            for partition, phase in partitions(fold):
                if not phase.start <= row.decision_ms < phase.end:
                    continue
                cutoff = phase.end
                if partition == "validation" and plan.scope.adjudication_ms is not None:
                    cutoff = plan.scope.adjudication_ms
                reason = _label_reason(row, phase, cutoff, embargo[fold.fold_id] if partition != "validation" else (),
                                       timeout_negative=plan.design.timeout_negative)
                yield Membership(fold_id=fold.fold_id, partition=partition, label=row, reason=reason)
