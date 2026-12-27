"""Independent boundary cases for the W10 coordinator."""

from collections.abc import Callable

import pytest

from research.access import authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    DatabaseIdentity,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
)

W = BAR_MS


def development() -> tuple[ScopeGrant, ReadPlan, ActivePolicy]:
    source = SourceIdentity(
        name="fixture", venue="synthetic", network="testnet",
        database=DatabaseIdentity(database="research", host="127.0.0.1", port=5432),
        retained_root="dev-store",
    )
    # The boundary is 06:00. The whole 04:00–08:00 candle is outside the read.
    authorized = Span(start=0, end=W + W // 2)
    windows = (ReadWindow(family="trade", event=authorized, evidence=authorized),)
    grant = ScopeGrant(
        grant_id="dev", requester="researcher", purpose="synthetic", source=source,
        operations=("snapshot", "run-development", "plan"), markets=("AAA",),
        evaluation=Span(start=0, end=W), windows=windows, closed_through_ms=authorized.end,
        development_end_ms=authorized.end, valid_until_ms=20 * W,
    )
    plan = ReadPlan(
        grant_id="dev", grant_sha256=grant.sha256, requester="researcher",
        source=source, purpose=grant.purpose, markets=("AAA",),
        evaluation=grant.evaluation, windows=windows,
    )
    policy = ActivePolicy(grants=(grant,), protected=(Span(start=authorized.end, end=10 * W),))
    return grant, plan, policy


def _not_called(*_args: object) -> None:
    pytest.fail("denied read reached the source callback")


@pytest.mark.parametrize(
    ("field", "value"),
    [("requester", "substitute"), ("markets", ("BBB",)), ("grant_sha256", "0" * 64),
     ("purpose", "qualified_prospective"), ("grant_id", "missing")],
)
def test_denial_precedes_source_open(field: str, value: object) -> None:
    _, plan, policy = development()
    with pytest.raises(ResearchError, match="scope_denied"):
        authorize(plan.model_copy(update={field: value}), lambda: policy, "snapshot", clock=lambda: W)


def test_complete_candle_and_evidence_bounds_precede_payload_reads() -> None:
    _, plan, policy = development()
    lease = authorize(plan, lambda: policy, "snapshot", clock=lambda: W)
    window, = lease.windows
    assert (window.event.start, window.event.end) == (0, W)
    assert lease.read(window, lambda allowed: allowed.event.end) == W
    with pytest.raises(ResearchError, match="scope_denied"):
        lease.read(plan.windows[0], _not_called)
    forged = ReadWindow(family="trade", event=window.event, evidence=Span(start=0, end=2 * W))
    with pytest.raises(ResearchError, match="scope_denied"):
        lease.read(forged, _not_called)


def test_recheck_policy_revocation_before_open() -> None:
    _, plan, policy = development()
    current = [policy]
    active: Callable[[], ActivePolicy] = lambda: current[0]  # noqa: E731
    lease = authorize(plan, active, "snapshot", clock=lambda: W)
    current[0] = ActivePolicy(grants=(), protected=policy.protected)
    with pytest.raises(ResearchError, match="scope_denied"):
        lease.read(lease.windows[0], _not_called)


def test_metadata_operations_cannot_use_payload_lease() -> None:
    _, plan, policy = development()
    lease = authorize(plan, lambda: policy, "plan", clock=lambda: W)
    with pytest.raises(ResearchError, match="scope_denied"):
        lease.read(lease.windows[0], _not_called)


def test_source_binding_rejects_content_equivalent_endpoint() -> None:
    _, plan, policy = development()
    different = plan.source.model_copy(update={"retained_root": "other-store"})
    with pytest.raises(ResearchError, match="scope_denied"):
        authorize(plan.model_copy(update={"source": different}), lambda: policy, "snapshot", clock=lambda: W)
