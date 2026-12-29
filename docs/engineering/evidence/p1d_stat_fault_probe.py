"""Dispose of two real synthetic child processes at durable journal boundaries."""

from __future__ import annotations

import json
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

import psutil  # type: ignore[import-untyped]

from research.access import ReadLease, authorize
from research.contracts import (
    ActivePolicy,
    Freeze,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
)
from research.control_generator import pilot_programme
from research.controls import engineering_envelope
from research.folds import arm_candles
from research.registry import Registry
from research.robustness import seed_for
from tests.test_p1d_registry import PIN, W, registration


def frozen_case(registry: Registry, *, enroll: bool) -> tuple[ReadLease, Freeze]:
    scope = Span(start=4 * W, end=8 * W)
    window = ReadWindow(family="trade", event=scope, evidence=scope)
    grant = ScopeGrant(
        grant_id="synthetic-crash", requester="evaluator", purpose="qualified_prospective",
        source=SourceIdentity(name="fixture", venue="synthetic", network="testnet", retained_root="fixture"),
        operations=("evaluate-frozen",), markets=("AAA",), evaluation=scope, windows=(window,),
        development_end_ms=scope.start, closed_through_ms=scope.end, valid_until_ms=20 * W,
    )
    record = registration(purpose="qualified_prospective").model_copy(update={"grant_sha256": grant.sha256})
    freeze = Freeze(freeze_id="crash", registration_id=record.registration_id, registration_sha256=record.sha256,
                    grant_sha256=grant.sha256, evaluation=scope, frozen_ms=3 * W, candidate_sha256=PIN,
                    evaluation_code_sha256=PIN, release_sha256=PIN, unseen_evidence_sha256=PIN)
    if enroll:
        registry.register(record)
        registry.approve_freeze(freeze)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=(scope,))
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester, source=grant.source,
                    purpose=grant.purpose, markets=grant.markets, evaluation=scope, windows=(window,))
    return authorize(plan, lambda: policy, "evaluate-frozen", clock=lambda: 9 * W), freeze


def run_child(root: Path, mode: str) -> None:
    registry = Registry(root / "registry.sqlite", max_bytes=32 << 20)
    if mode == "frozen":
        lease, freeze = frozen_case(registry, enroll=False)
        with registry.frozen_access(lease, freeze) as active:
            assert active.read(active.windows[0], lambda _window: "synthetic") == "synthetic"
            (root / "ready").touch()
            sleep(30)
    else:
        programme = pilot_programme(20261229, "pilot-hard-termination-fixture")
        registry.enroll_control_engineering(engineering_envelope(
            (programme,), approval_ref="synthetic-interruption-probe", registry_bytes=32 << 20, transient_bytes=16 << 20,
        ))
        registry.begin_control_pilot(programme)
        first = programme.scenarios[0]
        registry.log_control_attempt(programme.programme_id, first.scenario_id, 0,
                                     seed_for(programme.seed, f"pilot-{first.scenario_id}", 0))
        (root / "ready").touch()
        sleep(30)


def kill_at_ready(root: Path, mode: str) -> int:
    with subprocess.Popen([sys.executable, "-B", "-m", "docs.engineering.evidence.p1d_stat_fault_probe",
                           str(root), mode], stdin=subprocess.DEVNULL) as child:
        try:
            limit = monotonic() + 12
            while not (root / "ready").exists():
                if child.poll() is not None or monotonic() > limit:
                    raise AssertionError("child did not reach its durable boundary")
                sleep(.025)
        finally:
            if child.poll() is None:
                descendants = psutil.Process(child.pid).children(recursive=True)
                for process in reversed(descendants):
                    with suppress(psutil.NoSuchProcess):
                        process.kill()
                child.kill()
                _, remaining = psutil.wait_procs(descendants, timeout=5)
                assert not remaining
            exit_code = child.wait(timeout=5)
    assert exit_code != 0
    return exit_code


def run() -> dict[str, object]:
    with TemporaryDirectory(prefix="w10-stat-faults-") as directory:
        root = Path(directory)
        frozen_root, pilot_root = root / "frozen", root / "pilot"
        frozen_root.mkdir()
        pilot_root.mkdir()
        registry = Registry(frozen_root / "registry.sqlite")
        lease, freeze = frozen_case(registry, enroll=True)
        frozen_exit = kill_at_ready(frozen_root, "frozen")
        fresh = Registry(registry.path)
        assert [event.state for event in fresh.access_events(freeze.freeze_id)] == ["STARTED"]
        fresh.mark_frozen_interrupted(freeze.freeze_id)
        accounting = fresh.frozen_input_accounting(freeze.freeze_id)
        assert accounting.completeness == accounting.contamination == "unknown"
        try:
            with fresh.frozen_access(lease, freeze):
                raise AssertionError("consumed freeze reopened")
        except ResearchError as error:
            assert error.reason == "grant_consumed"
        pilot_exit = kill_at_ready(pilot_root, "pilot")
        programme = pilot_programme(20261229, "pilot-hard-termination-fixture")
        ledger = Registry(pilot_root / "registry.sqlite")
        assert ledger.control_progress(programme.programme_id)["unfinished"] == 1
        ledger.interrupt_controls(programme.programme_id)
        first = programme.scenarios[0]
        try:
            ledger.log_control_attempt(programme.programme_id, first.scenario_id, 0,
                                       seed_for(programme.seed, f"pilot-{first.scenario_id}", 0))
            raise AssertionError("interrupted pilot seed reopened")
        except ResearchError as error:
            assert error.reason == "control_programme_consumed"
        assert arm_candles(57, 2190, warmup=2, padding=0, mark=True) == 249_888
        assert arm_candles(57, 2190, warmup=0, padding=2, mark=True) == 249_888
        for warmup, padding in ((3, 0), (1, 2)):
            try:
                arm_candles(57, 2190, warmup=warmup, padding=padding, mark=True)
                raise AssertionError("oversized arm admitted")
            except ResearchError as error:
                assert error.reason == "replay_candle_limit"
        return {"frozen_exit": frozen_exit, "frozen_events": [e.state for e in fresh.access_events(freeze.freeze_id)],
                "accounting": accounting.model_dump(mode="json"), "pilot_exit": pilot_exit,
                "pilot": ledger.control_progress(programme.programme_id), "asymmetric_boundary": 249_888}


if __name__ == "__main__":
    if len(sys.argv) == 3:
        run_child(Path(sys.argv[1]), sys.argv[2])
    else:
        print(json.dumps(run(), indent=2))
