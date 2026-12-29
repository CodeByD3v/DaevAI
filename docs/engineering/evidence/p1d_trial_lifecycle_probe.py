"""Isolated lifecycle and registration oracle using fresh local processes."""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from research.contracts import Budget, Registration, ResearchError, TrialPlan
from research.manifest import decode
from research.registry import Registry
from tests.test_p1d_registry import PIN, W, registration

MODULE = "docs.engineering.evidence.p1d_trial_lifecycle_probe"
UNIT = Budget(configurations=1, fits=1, evaluations=1)


def opened(root: Path) -> Registry:
    return Registry(root / "registry.sqlite", clock=lambda: 2 * W)


def request(name: str, study: str = "study", *, kind: str = "candidate", retry: str | None = None) -> TrialPlan:
    return TrialPlan.model_validate({"trial_id": name, "registration_id": study, "kind": kind,
                                     "configuration_sha256": PIN, "units": UNIT, "retry_of": retry})


def wait_for(path: Path) -> None:
    end = monotonic() + 15
    while not path.exists():
        if monotonic() >= end:
            raise AssertionError(f"missing fixture witness {path.name}")
        sleep(.025)


def child(root: Path, mode: str, name: str) -> None:
    registry = opened(root)
    if mode == "race":
        (root / name).touch()
        wait_for(root / "start")
        try:
            registry.reserve(request(name))
        except ResearchError as exc:
            print(exc.reason, flush=True)
        else:
            print("reserved", flush=True)
    else:
        attempt = registry.reserve(request(name))
        witness = root / "started.pending"
        witness.write_text(attempt, encoding="ascii")
        witness.rename(root / "started")
        sleep(30)


def launch(root: Path, mode: str, name: str) -> subprocess.Popen[str]:
    return subprocess.Popen([sys.executable, "-B", "-m", MODULE, str(root), mode, name],
                            cwd=Path.cwd(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def must_reject(registry: Registry, plan: TrialPlan, reason: str) -> None:
    try:
        registry.reserve(plan)
    except ResearchError as exc:
        assert exc.reason == reason, exc.reason
    else:
        raise AssertionError(f"unexpected admission of {plan.trial_id}")


def audit(root: Path) -> dict[str, object]:
    race = root / "race"
    race.mkdir()
    opened(race).register(registration())
    with launch(race, "race", "one") as left, launch(race, "race", "two") as right:
        try:
            wait_for(race / "one")
            wait_for(race / "two")
            (race / "start").touch()
            allocations = sorted(worker.communicate(timeout=15)[0].strip() for worker in (left, right))
            assert left.returncode == right.returncode == 0
            assert allocations == ["budget_exhausted", "reserved"]
        finally:
            for worker in (left, right):
                if worker.poll() is None:
                    worker.kill()
    race_results = opened(race)
    (race_attempt,) = race_results.trials("study")
    race_results.expose(race_attempt.attempt_id)
    race_results.finish(race_attempt.attempt_id, "ERROR", "fixture_exposed")
    must_reject(opened(race), request("manual-variant"), "budget_exhausted")

    crash = root / "crash"
    crash.mkdir()
    opened(crash).register(registration())
    with launch(crash, "crash", "interrupted") as worker:
        try:
            wait_for(crash / "started")
            interrupted = (crash / "started").read_text(encoding="ascii")
        finally:
            worker.kill()
            worker.communicate(timeout=15)
    recovered = opened(crash)
    recovered.mark_interrupted(interrupted)
    must_reject(recovered, request("new-after-crash"), "budget_exhausted")

    other = root / "variants"
    other.mkdir()
    registry = opened(other)
    parent = registration().model_copy(update={
        "candidate_budget": Budget(configurations=3, fits=3, evaluations=3),
        "control_budget": UNIT, "retry_limit": 1,
    })
    registry.register(parent)
    amendment = parent.model_copy(update={
        "registration_id": "exploration", "registered_ms": 2 * W, "purpose": "exploratory_development",
        "parent_sha256": parent.sha256, "amendment_reason": "endpoint_revision",
    })
    registry.register(amendment)
    assert decode(Registration, opened(other).registration("study").canonical_bytes) == parent
    assert opened(other).registration("exploration").parent_sha256 == parent.sha256

    first = registry.reserve(request("infrastructure"))
    registry.finish(first, "ERROR", "infrastructure_before_result")
    changed = request("changed-pin", retry=first).model_copy(update={"configuration_sha256": "b" * 64})
    must_reject(registry, changed, "retry_not_permitted")
    replay = registry.reserve(request("same-exact-retry", retry=first))
    registry.expose(replay)
    registry.finish(replay, "ERROR", "fixture_exposed")
    must_reject(registry, request("exposed-retry", retry=replay), "retry_not_permitted")
    cancelled = registry.reserve(request("cancelled"))
    registry.finish(cancelled, "REJECTED", "cancelled_before_execution")
    must_reject(registry, request("replacement"), "budget_exhausted")
    control = registry.reserve(request("control", kind="control"))
    registry.finish(control, "RECORDED")
    must_reject(registry, request("control-replacement", kind="control"), "budget_exhausted")
    with closing(sqlite3.connect(registry.path)) as ledger:
        funds = ledger.execute(
            "SELECT kind, SUM(configurations), SUM(fits), SUM(evaluations) FROM attempts GROUP BY kind ORDER BY kind",
        ).fetchall()
    assert funds == [("candidate", 3, 3, 3), ("control", 1, 1, 1)]
    return {"process_allocations": allocations,
            "race_events": [event.state for event in race_results.trials("study")],
            "crash_events": [event.state for event in recovered.trials("study")],
            "variant_events": [(event.state, event.reason) for event in registry.trials("study")],
            "charged_configurations_fits_evaluations": funds, "immutable_amendment": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("mode", choices=("race", "crash"), nargs="?")
    parser.add_argument("name", nargs="?")
    args = parser.parse_args()
    if args.root is not None:
        child(args.root, args.mode, args.name)
    else:
        with TemporaryDirectory(prefix="p1d-trial-oracle-") as directory:
            print(json.dumps(audit(Path(directory)), indent=2))
