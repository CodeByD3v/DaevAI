"""Chronology fixtures use independently enumerated event and availability clocks."""

import pytest

from research.contracts import BAR_MS, Fold, FoldDesign, ReadWindow, ResearchError, Span
from research.folds import (
    IndexedLabel,
    PlanningScope,
    admit_labels,
    arm_candles,
    plan_folds,
)
from tests.test_p1d_registry import registration

W = BAR_MS


def span(start: int, end: int) -> Span:
    return Span(start=start * W, end=end * W)


def design() -> FoldDesign:
    return FoldDesign(
        mode="expanding", reuse_validation=True, embargo_ms=W,
        folds=(Fold(fold_id="one", train=span(0, 4), calibration=span(5, 7), validation=span(8, 12)),
               Fold(fold_id="two", train=span(0, 16), calibration=span(17, 19), validation=span(20, 24)),
               Fold(fold_id="three", train=span(0, 24), calibration=span(25, 27), validation=span(28, 32))),
    )


def planning_scope() -> PlanningScope:
    return PlanningScope(
        evaluation=span(0, 32), markets=("AAA", "BBB"), protected=(), development_end_ms=40 * W,
        windows=(ReadWindow(family="trade", event=span(0, 32), evidence=span(0, 33)),
                 ReadWindow(family="mark", event=span(0, 32), evidence=span(0, 33)),
                 ReadWindow(family="funding", event=span(0, 33), evidence=span(0, 33))),
    )


def test_three_ordered_folds_and_pre_read_scope() -> None:
    record = registration().model_copy(update={"folds": design(), "deadline_ms": 40 * W})
    scope = planning_scope().model_copy(update={"protected": (span(33, 40),)})
    plan = plan_folds(record, scope)
    assert [fold.validation.start for fold in plan.folds] == [8 * W, 20 * W, 28 * W]
    protected = scope.model_copy(update={"protected": (span(31, 40),)})
    with pytest.raises(ResearchError, match="protected_overlap"):
        plan_folds(record, protected)
    overlap = design().folds[1].model_copy(update={"validation": span(11, 12)})
    invalid = design().model_copy(update={"folds": (design().folds[0], overlap, design().folds[2])})
    with pytest.raises(ResearchError, match="invalid_fold_plan"):
        plan_folds(record.model_copy(update={"folds": invalid}), scope)


def test_purge_and_embargo_use_footprint_and_independent_visibility() -> None:
    record = registration().model_copy(update={"folds": design(), "deadline_ms": 40 * W})
    scope = planning_scope()
    plan = plan_folds(record, scope)
    rows = (
        IndexedLabel(label_id="ok", symbol="AAA", decision_ms=3 * W, execution_ms=3 * W,
                     endpoint_ms=4 * W, available_ms=4 * W, outcome="resolved"),
        IndexedLabel(label_id="late", symbol="BBB", decision_ms=3 * W, execution_ms=3 * W,
                     endpoint_ms=4 * W, available_ms=4 * W + 1, outcome="resolved"),
        IndexedLabel(label_id="embargoed", symbol="AAA", decision_ms=12 * W, execution_ms=12 * W,
                     endpoint_ms=13 * W, available_ms=13 * W, outcome="resolved"),
        IndexedLabel(label_id="terminal", symbol="BBB", decision_ms=13 * W, execution_ms=13 * W,
                     endpoint_ms=14 * W, available_ms=14 * W, outcome="terminal"),
    )
    actual = {(item.fold_id, item.label.label_id): (item.partition, item.reason)
              for item in admit_labels(plan, iter(rows))}
    assert actual["one", "ok"] == ("train", None)
    assert actual["one", "late"] == ("train", "label_unavailable_at_cutoff")
    assert actual["two", "late"] == ("train", None)
    assert actual["two", "embargoed"] == ("train", "label_embargoed")
    assert actual["two", "terminal"] == ("train", "label_terminal")


def test_family_windows_cover_contiguous_event_and_evidence_slices() -> None:
    scope = planning_scope()
    record = registration().model_copy(update={"folds": design(), "deadline_ms": 40 * W})
    trade, mark, funding = scope.windows
    adjacent = (
        ReadWindow(family="trade", event=span(0, 10), evidence=span(0, 13)),
        ReadWindow(family="trade", event=span(0, 10), evidence=span(13, 33)),
        ReadWindow(family="trade", event=span(10, 32), evidence=span(0, 33)),
    )
    assert plan_folds(record, scope.model_copy(update={"windows": (*adjacent, mark, funding)})).folds == design().folds
    for windows in (
        (trade, funding),  # An authorized trade family cannot authorize marks.
        (trade.model_copy(update={"evidence": span(0, 32)}), mark, funding),
        (adjacent[0], adjacent[2], mark, funding),  # Evidence for another event slice cannot fill this gap.
        (trade.model_copy(update={"event": span(0, 31)}), mark, funding),
        (trade, mark, funding.model_copy(update={"event": span(0, 32)})),
    ):
        with pytest.raises(ResearchError, match="scope_denied"):
            plan_folds(record, scope.model_copy(update={"windows": windows}))
    no_warmup_bars = mark.model_copy(update={"event": span(8, 32)})
    warmed = design().model_copy(update={"warmup_periods": 1})
    with pytest.raises(ResearchError, match="scope_denied"):
        plan_folds(record.model_copy(update={"folds": warmed}),
                   scope.model_copy(update={"windows": (trade, no_warmup_bars, funding)}))
    padded = design().model_copy(update={"funding_padding_ms": W})
    with pytest.raises(ResearchError, match="protected_overlap"):
        plan_folds(record.model_copy(update={"folds": padded}),
                   scope.model_copy(update={"protected": (Span(start=32 * W + 1, end=36 * W),)}))
    clock = Span(start=0, end=32 * W + 1)
    bounded = scope.model_copy(update={"windows": tuple(window.model_copy(update={"evidence": clock})
                                                       for window in scope.windows)})
    assert plan_folds(record, bounded).folds == design().folds
    lagged = design().model_copy(update={"decision_lag_ms": 1})
    with pytest.raises(ResearchError, match="scope_denied"):
        plan_folds(record.model_copy(update={"folds": lagged}), bounded)


def test_joint_replay_cap_is_distinct_from_snapshot_capacity() -> None:
    assert arm_candles(57, 2190, warmup=0, padding=0, mark=True) == 249_660
    assert arm_candles(51, 2190, warmup=256, padding=0, mark=True) == 249_492
    assert arm_candles(519, 240, warmup=0, padding=0, mark=True) == 249_120
    for markets, periods, warmup in ((519, 2190, 0), (52, 2190, 256), (519, 240, 1)):
        with pytest.raises(ResearchError, match="replay_candle_limit"):
            arm_candles(markets, periods, warmup=warmup, padding=0, mark=True)
