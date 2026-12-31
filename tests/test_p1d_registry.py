"""Registry tests use temporary local SQLite files, never application storage."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from research.access import authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Budget,
    Freeze,
    Purpose,
    ReadPlan,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
    TrialPlan,
)
from research.manifest import decode
from research.registry import Registry

PIN = "1" * 64
W = BAR_MS


def registration(*, purpose: Purpose = "synthetic") -> Registration:
    return Registration(
        registration_id="study", owner_approval="directive", independent_reviewer="reviewer",
        hypothesis="candidate exceeds comparator", registered_ms=W, purpose=purpose,
        grant_sha256=PIN, dataset_sha256=PIN, replay_sha256=PIN, policy_sha256=PIN,
        specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=20 * W,
        candidate_budget=Budget(configurations=1, fits=1, evaluations=1),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )


def test_report_release_requires_prepared_journal(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "registry.sqlite")
    registry.register(registration())
    with pytest.raises(ResearchError, match="report_integrity"):
        registry.record_release("unprepared", "study", "owner", "fresh-report", PIN, PIN)
    with pytest.raises(ResearchError, match="scope_denied"):
        registry.released_run("unprepared", "study", "owner")


def test_registration_immutable_and_canonical(tmp_path: Path) -> None:
    registry = Registry(tmp_path / "registry.sqlite")
    original = registration()
    registry.register(original)
    assert Registry(tmp_path / "registry.sqlite").registration("study") == original
    with pytest.raises(ResearchError, match="registration_conflict"):
        registry.register(original.model_copy(update={"hypothesis": "different"}))
    for invalid in (b" " + original.canonical_bytes,
                    original.canonical_bytes.replace(b'"study"', b'"study","extra":1', 1)):
        with pytest.raises(ResearchError, match="invalid_contract"):
            decode(Registration, invalid)


def test_concurrent_attempts_cannot_overspend_and_exposed_error_keeps_charge(tmp_path: Path) -> None:
    path = tmp_path / "registry.sqlite"
    Registry(path, clock=lambda: W).register(registration())
    barrier = Barrier(2)

    def allocate(index: int) -> str:
        registry = Registry(path, clock=lambda: W)
        plan = TrialPlan(trial_id=f"trial{index}", registration_id="study", configuration_sha256=PIN,
                         kind="candidate", units=Budget(configurations=1, fits=1, evaluations=1))
        barrier.wait(timeout=5)
        try:
            attempt = registry.reserve(plan)
        except ResearchError as exc:
            return exc.reason
        registry.expose(attempt)
        registry.finish(attempt, "ERROR", "fixture_failure")
        return "reserved"

    with ThreadPoolExecutor(2) as workers:
        assert sorted(workers.map(allocate, (1, 2))) == ["budget_exhausted", "reserved"]
    history = Registry(path).trials("study")
    assert [row.state for row in history] == ["STARTED", "EXPOSED", "ERROR"]


def test_prospective_access_is_journaled_once_and_cannot_retry_after_failure(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "registry.sqlite"
    registry = Registry(path)
    source = SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="holdout")
    scope = Span(start=4 * W, end=8 * W)
    window = ReadWindow(family="trade", event=scope, evidence=scope)
    grant = ScopeGrant(
        grant_id="holdout", requester="evaluator", purpose="qualified_prospective", source=source,
        operations=("evaluate-frozen",), markets=("AAA",), evaluation=scope,
        windows=(window,), development_end_ms=scope.start, closed_through_ms=scope.end,
        valid_until_ms=20 * W,
    )
    record = registration(purpose="qualified_prospective").model_copy(update={"grant_sha256": grant.sha256})
    freeze = Freeze(
        freeze_id="frozen", registration_id=record.registration_id, registration_sha256=record.sha256,
        grant_sha256=grant.sha256, evaluation=scope, frozen_ms=3 * W, candidate_sha256=PIN,
        evaluation_code_sha256=PIN, release_sha256=PIN, unseen_evidence_sha256=PIN,
    )
    registry.register(record)
    registry.approve_freeze(freeze)
    plan = ReadPlan(
        grant_id=grant.grant_id, grant_sha256=grant.sha256, requester="evaluator",
        source=source, purpose=grant.purpose, markets=grant.markets, evaluation=scope, windows=(window,),
    )
    policy = ActivePolicy(requester="evaluator", grants=(grant,), protected=(scope,))
    lease = authorize(plan, lambda: policy, "evaluate-frozen", clock=lambda: 9 * W)
    with pytest.raises(ResearchError, match="freeze_required"):
        lease.read(window, lambda _: pytest.fail("premature read"))
    with monkeypatch.context() as patch:
        def unavailable():
            raise ResearchError("registry_unavailable")

        patch.setattr(registry, "_write", unavailable)
        with pytest.raises(ResearchError, match="registry_unavailable"), registry.frozen_access(lease, freeze):
            pytest.fail("read capability issued before durable consumption")
    assert registry.access_events(freeze.freeze_id) == ()

    def compete() -> str:
        other = Registry(path)
        with pytest.raises(ResearchError, match="grant_consumed"), other.frozen_access(lease, freeze):
            pytest.fail("second evaluator obtained a concurrent read capability")
        return other.access_events(freeze.freeze_id)[-1].state

    with pytest.raises(RuntimeError, match="interrupted"), registry.frozen_access(lease, freeze) as frozen:
        assert registry.access_events(freeze.freeze_id)[0].state == "STARTED"
        assert frozen.read(window, lambda _: "synthetic-protected-sentinel") == "synthetic-protected-sentinel"
        with ThreadPoolExecutor(1) as worker:
            assert worker.submit(compete).result(timeout=5) == "DENIED"
        raise RuntimeError("interrupted")
    with pytest.raises(ResearchError, match="grant_consumed"), registry.frozen_access(lease, freeze):
        pytest.fail("interrupted frozen attempt was retried")
    assert [row.state for row in registry.access_events(freeze.freeze_id)] == [
        "STARTED", "DENIED", "INTERRUPTED", "DENIED",
    ]
    assert registry.access_events(freeze.freeze_id)[-1].reason == "grant_consumed"
    with pytest.raises(ResearchError, match="freeze_required"):
        frozen.read(window, lambda _: pytest.fail("expired evaluation capability"))


def test_one_replay_worker_per_registry_without_losing_the_ledger(tmp_path: Path) -> None:
    path = tmp_path / "registry.sqlite"
    registry = Registry(path)
    registry.register(registration())

    def compete() -> None:
        contender = Registry(path)
        assert contender.registration("study") == registration()
        with pytest.raises(ResearchError, match="replay_worker_busy"), contender.replay_worker():
            pytest.fail("two coordinators entered the replay worker together")

    with registry.replay_worker(), ThreadPoolExecutor(1) as worker:
        worker.submit(compete).result(timeout=5)
    with Registry(path).replay_worker():
        assert registry.registration("study") == registration()
