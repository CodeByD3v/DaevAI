"""Scope admission for the coordinator before a source is opened."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from time import time_ns
from typing import TypeVar

from pydantic import ValidationError

from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Family,
    InputAccounting,
    Operation,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceCounts,
    Span,
)

T = TypeVar("T")


def utc_ms() -> int:
    return time_ns() // 1_000_000


def _scope(
    plan: ReadPlan, policy: ActivePolicy, operation: Operation, now: int,
) -> tuple[ScopeGrant, tuple[ReadWindow, ...]]:
    grant = next((item for item in policy.grants if item.grant_id == plan.grant_id), None)
    if (grant is None or plan.grant_id in policy.revoked or operation not in grant.operations
            or not grant.valid_from_ms <= now < grant.valid_until_ms
            or plan.requester != policy.requester or plan.grant_sha256 != grant.sha256
            or (plan.source, plan.purpose, plan.timeframe) != (grant.source, grant.purpose, grant.timeframe)
            or not set(plan.markets).issubset(grant.markets)
            or not grant.evaluation.contains(plan.evaluation)
            or plan.evaluation.end > grant.closed_through_ms
            or (plan.snapshot is not None and plan.snapshot not in grant.snapshots)):
        raise ResearchError("scope_denied")

    frozen = operation == "evaluate-frozen"
    if frozen and (plan.evaluation != grant.evaluation
                   or not any(span.contains(plan.evaluation) for span in policy.protected)):
        raise ResearchError("scope_denied")

    def denied(span: Span) -> bool:
        if (frozen and grant.development_end_ms < plan.evaluation.start
                and span.start < plan.evaluation.start and grant.development_end_ms < span.end):
            return True
        for protected in policy.protected:
            if not protected.overlaps(span):
                continue
            if not frozen:
                return True
            overlap = Span(start=max(protected.start, span.start), end=min(protected.end, span.end))
            if not plan.evaluation.contains(overlap):
                return True
        return False

    if denied(plan.evaluation) or (not frozen and plan.evaluation.end > grant.development_end_ms):
        raise ResearchError("protected_overlap")
    windows: list[ReadWindow] = []
    for item in plan.windows:
        if not any(allowed.contains(item) for allowed in grant.windows):
            raise ResearchError("scope_denied")
        if (denied(item.event) or denied(item.evidence)
                or (not frozen and max(item.event.end, item.evidence.end) > grant.development_end_ms)):
            raise ResearchError("protected_overlap")
        if item.family in ("trade", "mark"):
            start = ((item.event.start + BAR_MS - 1) // BAR_MS) * BAR_MS
            end = (min(item.event.end, grant.closed_through_ms) // BAR_MS) * BAR_MS
            if start >= end:
                continue
            item = ReadWindow(family=item.family, event=Span(start=start, end=end), evidence=item.evidence)
        if item not in windows:
            windows.append(item)
    return grant, tuple(windows)


@dataclass(slots=True)
class InputCounters:
    received_records: int = 0
    validated_records: int = 0
    rejected_records: int = 0
    duplicate_records: int = 0
    retained_records: int = 0
    decoded_bytes: int = 0
    retained_bytes: int = 0


@dataclass(slots=True)
class InputTracker:
    families: dict[Family, InputCounters] = field(default_factory=dict)
    complete: bool = False
    violation: str | None = None
    reason: str | None = None

    def summary(self) -> InputAccounting:
        return InputAccounting(
            families={family: SourceCounts.model_validate(asdict(counts)) for family, counts in self.families.items()},
            completeness="complete" if self.complete else "incomplete",
            contamination="possible" if self.violation else "none_observed",
            reason=self.violation or self.reason,
        )


@dataclass(slots=True)
class _FrozenRead:
    open: bool = True
    tracker: InputTracker | None = None


@dataclass(frozen=True, slots=True)
class ReadLease:
    """Verified scope held by the trusted coordinator on an enrolled read path.

    The coordinator process and its policy provider are trusted. Python objects
    do not isolate callers that already have filesystem or database privileges.
    """

    plan: ReadPlan
    grant: ScopeGrant
    operation: Operation
    windows: tuple[ReadWindow, ...]
    _provider: Callable[[], ActivePolicy]
    _clock: Callable[[], int]
    _issued_policy: ActivePolicy | None = None
    _frozen_read: _FrozenRead | None = None

    def recheck(self) -> None:
        policy = self._provider()
        now = self._clock()
        # The authenticated policy and its nested contracts are frozen.
        if (self._issued_policy is not None and policy is self._issued_policy
                and self.grant.valid_from_ms <= now < self.grant.valid_until_ms):
            return
        try:
            grant, windows = _scope(self.plan, ActivePolicy.model_validate(policy), self.operation, now)
        except ValidationError:
            raise ResearchError("scope_denied") from None
        if (grant, windows) != (self.grant, self.windows):
            raise ResearchError("scope_denied")

    def require_payload(self) -> None:
        self.recheck()
        if self.operation in ("plan", "verify"):
            raise ResearchError("scope_denied")
        if self.operation == "evaluate-frozen" and (self._frozen_read is None or not self._frozen_read.open):
            raise ResearchError("freeze_required")
        if self._frozen_read is not None and self._frozen_read.tracker is not None and self._frozen_read.tracker.violation:
            raise ResearchError("contaminated_grant")

    def require_window(self, window: ReadWindow) -> None:
        self.require_payload()
        if not any(allowed.contains(window) for allowed in self.windows):
            raise ResearchError("scope_denied")
        if window.family in ("trade", "mark") and (window.event.start % BAR_MS or window.event.end % BAR_MS):
            raise ResearchError("scope_denied")

    def require_snapshot(self, reference: SnapshotRef) -> None:
        self.require_payload()
        if reference != self.plan.snapshot or reference not in self.grant.snapshots:
            raise ResearchError("scope_denied")

    def read(self, window: ReadWindow, callback: Callable[[ReadWindow], T]) -> T:
        self.require_window(window)
        return callback(window)

    def track_source(self, tracker: InputTracker) -> None:
        if self._frozen_read is None or not self._frozen_read.open or self._frozen_read.tracker is not None:
            raise ResearchError("freeze_required")
        self._frozen_read.tracker = tracker


def authorize(
    request: ReadPlan, active_policy: Callable[[], ActivePolicy], operation: Operation, *,
    clock: Callable[[], int] = utc_ms,
) -> ReadLease:
    """Compute full authorized read windows using policy metadata only."""
    try:
        plan = ReadPlan.model_validate(request)
        current = active_policy()
        policy = ActivePolicy.model_validate(current)
        grant, windows = _scope(plan, policy, operation, clock())
    except ValidationError:
        raise ResearchError("scope_denied") from None
    return ReadLease(plan, grant, operation, windows, active_policy, clock,
                     current if isinstance(current, ActivePolicy) else None)
