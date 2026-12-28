# IR27 independent fold membership oracle

Passed at `537b14757d5ea89e191e6ac9a220be617a535e02` with CPython 3.11.9.
Explicit half-open membership sets matched 124 expanding and 60 rolling memberships
with two symbols per cutoff. The checks also reject missing folds, overlapping
validation, phase reversal, an off-grid boundary, protection and duplicate equity
timestamps. The cash fixture returns an aligned zero for every period.

Copy the following code to a temporary file and run with the project interpreter
from the repository root, with the repository on `PYTHONPATH`.

```python
"""Independent sets for 4h walk-forward membership in both plan modes."""

from research.contracts import ResearchError
from research.folds import IndexedLabel, admit_labels, plan_folds
from research.robustness import aligned_differences
from tests.test_p1d_folds import W, design, planning_scope, registration, span


def rejects(reason, action):
    try:
        action()
    except ResearchError as error:
        assert error.reason == reason, error.reason
    else:
        raise AssertionError(f"expected {reason}")


scope = planning_scope()
base = design()
for mode, starts in (("expanding", (0, 0, 0)), ("rolling", (0, 12, 20))):
    folds = tuple(fold.model_copy(update={"train": span(start, end)})
                  for fold, start, end in zip(base.folds, starts, (4, 16, 24), strict=True))
    registered = base.model_copy(update={"mode": mode, "folds": folds})
    study = registration().model_copy(update={"folds": registered, "deadline_ms": 40 * W})
    plan = plan_folds(study, scope)
    rows = [IndexedLabel(label_id=f"{symbol}-{slot}", symbol=symbol, decision_ms=slot * W,
                         execution_ms=slot * W, endpoint_ms=(slot + 1) * W, available_ms=(slot + 1) * W,
                         outcome="resolved")
            for slot in range(32) for symbol in ("AAA", "BBB")]
    actual = {(item.fold_id, item.partition, item.label.decision_ms // W, item.label.symbol)
              for item in admit_labels(plan, rows)}
    expected = {(fold_id, phase, slot, symbol) for fold_id, pairs in zip(
        ("one", "two", "three"),
        (((starts[0],4),(5,7),(8,12)), ((starts[1],16),(17,19),(20,24)), ((starts[2],24),(25,27),(28,32))),
        strict=True,
    ) for phase, (left, right) in zip(("train", "calibration", "validation"), pairs, strict=True)
                for slot in range(left, right) for symbol in ("AAA", "BBB")}
    assert actual == expected
    print(mode, len(actual), "partition memberships")

study = registration().model_copy(update={"folds": base, "deadline_ms": 40 * W})
for folds in (base.folds[:2],
              (base.folds[0], base.folds[1].model_copy(update={"validation": span(11, 12)}), base.folds[2]),
              (base.folds[0].model_copy(update={"train": span(6, 8)}), *base.folds[1:])):
    rejects("invalid_fold_plan", lambda: plan_folds(
        study.model_copy(update={"folds": base.model_copy(update={"folds": folds})}), scope))
bad = base.folds[0].calibration.model_copy(update={"start": 5 * W + 1})
off_grid = base.folds[0].model_copy(update={"calibration": bad})
rejects("invalid_fold_plan", lambda: plan_folds(
    study.model_copy(update={"folds": base.model_copy(update={"folds": (off_grid, *base.folds[1:])})}), scope))
rejects("protected_overlap", lambda: plan_folds(study, scope.model_copy(update={"protected": (span(9, 10),)})))
cash = tuple((slot * W, 100.0) for slot in range(4))
assert aligned_differences(span(0, 3), cash, cash) == (0.0, 0.0, 0.0)
rejects("unaligned_equity", lambda: aligned_differences(span(0, 3), cash, (cash[0], cash[1], cash[1], cash[3])))
```
