"""Credential-free development and frozen lifecycle checks."""

import asyncio
import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from backtest.diagnostics import DiagnosticRecorder
from research import reports
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    Budget,
    Fold,
    FoldDesign,
    Freeze,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
    TrialPlan,
)
from research.funding_sensitivity import FundingPriceRegistration
from research.manifest import canonical_json, digest
from research.registry import Registry
from research.robustness import (
    BootstrapSpec,
    Comparison,
    Inference,
    LengthInference,
    plan_power,
)
from research.runner import (
    Coordinator,
    DevelopmentPowerBasis,
    StudyDesign,
    StudyQualification,
    _SyntheticSource,
    runtime_identity,
)

W = BAR_MS
PIN = "c" * 64
FAMILY = ("cash-base", "ema-base", "take-all-base", "cash-stress", "ema-stress", "take-all-stress")


def span(a: int, b: int) -> Span:
    return Span(start=a * W, end=b * W)


def frozen_fixture_content(source: SourceIdentity, windows: tuple[ReadWindow, ...]) -> str:
    """Independent one-bucket encoding of the artificial 30-bar fixture."""
    kinds = (("listing", "delivery", "generation"), ("candle",), ("candle",),
             ("schedule", "regular", "conflict", "special"))
    shards, descriptors = [], []
    for segment, (window, declaration) in enumerate(zip(windows, kinds, strict=True)):
        family = window.family
        descriptors.append({"family": family, "version": 1, "kinds": declaration})
        slots = (0,) if family == "lifetime" else range(0, 32, 2) if family == "funding" else range(30)
        encoded = []
        for slot in slots:
            price = 100 + (slot % 17) / 5
            prices = (price, price + 1.5, price - 1, price)
            payload: tuple[object, ...]
            if family == "lifetime":
                kind, payload = "listing", (0, 30 * W, "g1", "synthetic", None, None)
            elif family == "funding":
                kind, payload = "regular", (0.0, 100.0, "reported", "regular_settlement", None, slot * W, None, None)
            elif family == "mark":
                kind, payload = "candle", (*prices, "native", None, None)
            else:
                kind, payload = "candle", (*prices, 10, 1000, 5, 500, 1, "COMPLETE", 1, 1,
                                           "synthetic", False, None, None)
            event = slot * W
            stamp = event + W if family in ("trade", "mark") else event
            row = (0, event, declaration.index(kind), f"{kind}-{event}", stamp, stamp, stamp,
                   "synthetic-clock", *payload)
            encoded.append(json.dumps({"v": row}, separators=(",", ":"), allow_nan=False).encode() + b"\n")
        raw = b"".join(encoded)
        shards.append({"segment": segment, "bucket": 0, "part": 0, "window": window.model_dump(mode="json"),
                       "rows": len(encoded), "size": len(raw), "low_event_ms": 0,
                       "high_event_ms": slots[-1] * W, "sha256_hex": sha256(raw).hexdigest()})
    descriptor = {
        "schema_version": "daevai.research.content.v1", "codec": "canonical-json-lines.v1",
        "purpose": "qualified_prospective", "source_revision": "synthetic-v1", "schema_revision": "evidence-v1",
        "evaluation": {"start": 6 * W, "end": 30 * W}, "closed_through_ms": 30 * W, "markets": ("AAA",),
        "windows": [item.model_dump(mode="json") for item in windows], "families": descriptors, "shards": shards,
        "source": {"name": source.name, "venue": source.venue, "network": source.network},
    }
    return sha256(json.dumps(descriptor, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()).hexdigest()


@pytest.mark.parametrize("fault", (
    None, "contamination", "pin", "interruption", "source-event", "source-clock",
    "source-market", "source-family", "source-malformed", "source-failure", "journal",
    "power-preflight", "hard-report-promotion", "hard-report-required", "hard-report-manifest",
    "hard-report-generation", "hard-report-released", "hard-report-before-work",
    "hard-report-prebind-work", "hard-report-prebind-stage", "hard-report-verification", "hard-report-release-write",
))
def test_full_synthetic_frozen_replay_has_only_a_verified_approved_release(tmp_path: Path, monkeypatch, fault) -> None:
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 40 * W)
    source = SourceIdentity(name="synthetic-full-fixture", venue="synthetic", network="testnet",
                            retained_root="owner-root")
    evaluation = span(6, 30)
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 32)),
        ReadWindow(family="trade", event=span(0, 30), evidence=span(0, 32)),
        ReadWindow(family="mark", event=span(0, 30), evidence=span(0, 32)),
        ReadWindow(family="funding", event=span(0, 32), evidence=span(0, 32)),
    )
    grant = ScopeGrant(grant_id="full", requester="fixture-evaluator", purpose="qualified_prospective",
                       source=source, operations=("evaluate-frozen",), markets=("AAA",), evaluation=evaluation,
                       windows=windows, development_end_ms=6 * W, closed_through_ms=30 * W, valid_until_ms=45 * W)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=(evaluation,))
    code = runtime_identity()
    design = StudyDesign(runtime_sha256=code, adjudication_ms=31 * W,
                         profile_id="frozen-fixture", timing_evidence_ref="fixture-lag", required_features=(),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                 alpha=.05, seed=9, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20)
    folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 2), validation=span(6, 14)),
        Fold(fold_id="b", train=span(0, 3), validation=span(14, 22)),
        Fold(fold_id="c", train=span(0, 4), validation=span(22, 30)),
    ))
    record = Registration(
        registration_id="full-fixture", owner_approval="fixture", independent_reviewer="fixture-review",
        hypothesis="synthetic only", registered_ms=2 * W, purpose=grant.purpose, grant_sha256=grant.sha256,
        dataset_sha256="0" * 64 if fault == "pin" else frozen_fixture_content(source, windows),
        replay_sha256=design.sha256, policy_sha256=policy.sha256,
        specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=31 * W, folds=folds,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )
    registry.register(record)
    registry.enroll_design(record.registration_id, design.canonical_bytes)
    freeze = Freeze(
        freeze_id="full-run", registration_id=record.registration_id, registration_sha256=record.sha256,
        grant_sha256=grant.sha256, evaluation=evaluation, frozen_ms=5 * W,
        candidate_sha256=digest(canonical_json(("engineering-fixture.v1", code))), evaluation_code_sha256=code,
        unseen_evidence_sha256=digest(canonical_json(("synthetic-unseen-fixture.v1", grant.sha256, 5 * W))),
        release_sha256=digest(canonical_json(("decision.json", "synthetic-frozen-replay.v1"))),
    )
    registry.approve_freeze(freeze)
    coordinator = Coordinator(registry, tmp_path, "owner-root", lambda: policy,
                              quota_bytes=1 << 30, clock=lambda: 40 * W)
    output = tmp_path / "full-release"
    if fault is not None and fault.startswith("hard-report-"):
        (tmp_path / "fixture-policy.json").write_bytes(policy.canonical_bytes)
        script = """
import os
import sys
from contextlib import contextmanager
from pathlib import Path
import research.reports
import research.runner
from research.contracts import BAR_MS, ActivePolicy
from research.registry import Registry
from research.runner import Coordinator

root = Path(sys.argv[1])
registry = Registry(root / "registry.sqlite", clock=lambda: 40 * BAR_MS)
coordinator = Coordinator(registry, root, "owner-root",
                          lambda: ActivePolicy.model_validate_json((root / "fixture-policy.json").read_bytes()),
                          quota_bytes=1 << 30, clock=lambda: 40 * BAR_MS)
def die(stage, destination):
    assert (stage / "decision.json").is_file()
    assert (stage / "run-manifest.json").is_file()
    assert not destination.exists()
    os._exit(91)
mode = sys.argv[2]
if mode == "hard-report-promotion":
    research.reports._promote = die
elif mode == "hard-report-generation":
    research.runner._study_outputs = lambda *args, **kwargs: os._exit(91)
elif mode == "hard-report-before-work":
    coordinator._report_workspace = lambda *args: os._exit(91)
elif mode == "hard-report-prebind-work":
    registry.bind_report_work = lambda *args: os._exit(91)
elif mode == "hard-report-prebind-stage":
    registry.bind_report_stage = lambda *args: os._exit(91)
elif mode == "hard-report-verification":
    def stop_verification(path, **kwargs):
        assert (path / "run-manifest.json").is_file()
        os._exit(91)
    research.reports.verify = stop_verification
elif mode == "hard-report-release-write":
    normal_connection = registry._connection
    with normal_connection() as connection:
        connection.execute("CREATE TRIGGER stop_release BEFORE INSERT ON released_runs BEGIN SELECT stop(); END")
    @contextmanager
    def killing_connection():
        with normal_connection() as connection:
            connection.create_function("stop", 0, lambda: os._exit(91))
            yield connection
    registry._connection = killing_connection
elif mode == "hard-report-released":
    commit = registry.record_release
    def stop_after_release(*args, **kwargs):
        commit(*args, **kwargs)
        os._exit(91)
    registry.record_release = stop_after_release
else:
    write = research.reports._write
    def stop_after_write(path, raw):
        write(path, raw)
        if (path.name == "run-manifest.json") == (mode == "hard-report-manifest"):
            os._exit(91)
    research.reports._write = stop_after_write
coordinator.evaluate_frozen("full-run", root / "full-release")
"""
        executed = subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path), fault],
                                  capture_output=True, check=False, timeout=45)
        assert executed.returncode == 91, (executed.stdout, executed.stderr)
        if fault == "hard-report-released":
            baseline = coordinator.verify(record.registration_id, freeze.freeze_id)
            for _ in range(2):
                assert coordinator.recover_report(record.registration_id, freeze.freeze_id) == "RELEASED"
            assert coordinator.verify(record.registration_id, freeze.freeze_id) == baseline
            assert not list(tmp_path.glob(".research-run-*"))
            return
        promoted = fault in ("hard-report-verification", "hard-report-release-write")
        assert output.exists() == promoted
        work_phase = fault in ("hard-report-before-work", "hard-report-prebind-work", "hard-report-generation")
        expected = ["STARTED"] if work_phase else ["STARTED", "RECORDED"]
        assert [event.state for event in registry.access_events(freeze.freeze_id)] == expected
        unbound_stage = fault == "hard-report-prebind-stage"
        unbound_work = fault == "hard-report-prebind-work"
        assert bool(list(tmp_path.glob(".research-run-*"))) == (not work_phase and not promoted)
        assert bool(list(tmp_path.glob(".research-work-*"))) == (unbound_work or fault == "hard-report-generation")
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") == 1 << 30
        monkeypatch.setattr(coordinator, "_source", lambda *_: pytest.fail("reopened a consumed source"))
        for _ in range(2):
            assert coordinator.recover_report(record.registration_id, freeze.freeze_id) == "INTERRUPTED"
        assert not output.exists()
        retired = tuple(tmp_path.glob(".research-run-*")) + tuple(tmp_path.glob(".research-work-*"))
        assert len(retired) == int(unbound_stage or unbound_work)
        assert all(path.is_dir() and not list(path.iterdir()) for path in retired)
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") == 0
            assert not connection.execute("SELECT 1 FROM released_runs").fetchone()
            tombstones = connection.execute("SELECT kind FROM report_unbound_empty_v1").fetchall()
        assert tombstones == ([("stage",)] if unbound_stage else [("workspace",)] if unbound_work else [])
        with pytest.raises(ResearchError, match="report_interrupted"):
            registry.record_release(freeze.freeze_id, record.registration_id, grant.requester, output.name,
                                    PIN, PIN, frozen_grant_sha=grant.sha256)
        with pytest.raises(ResearchError, match="grant_consumed"):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        return
    if fault == "power-preflight":
        monkeypatch.setattr(coordinator, "_development_power", lambda *_args, **_kwargs: {
            "status": "INSUFFICIENT", "reason": "registered_folds_underpowered",
            "required_periods": 80, "planned_usable_periods": 24,
        })
        monkeypatch.setattr(coordinator, "_source", lambda *_: pytest.fail("underpowered freeze opened a source"))
        with pytest.raises(ResearchError, match="registered_folds_underpowered"):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        events = registry.access_events(freeze.freeze_id)
        assert len(events) == 1 and events[0].state == "DENIED" and events[0].rows == 0
        assert not output.exists()
        return
    if fault == "contamination":
        registry.mark_frozen_contaminated(freeze.freeze_id)
        monkeypatch.setattr(coordinator.store, "capture_frozen", lambda *_: pytest.fail("contaminated data opened"))
        with pytest.raises(ResearchError, match="contaminated_grant"):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        assert [item.state for item in registry.access_events(freeze.freeze_id)] == ["CONTAMINATED", "DENIED"]
        return
    if fault and (fault.startswith("source-") or fault == "journal"):
        original = _SyntheticSource.rows
        received = []
        sentinel = "PROHIBITED-RAW-TEST-VALUE"

        class ProhibitedPayload:
            def __len__(self) -> int:
                raise AssertionError("inspected prohibited payload")

        async def faulty(self, window):
            async for index, row in async_enumerate(original(self, window)):
                received.append(window.family)
                if window.family != "trade" or index == 0:
                    yield row
                    continue
                assert index == 1, "provider was advanced after rejecting its response"
                if fault == "source-failure":
                    received.pop()
                    raise RuntimeError(sentinel)
                if fault == "source-malformed":
                    yield replace(row, payload=())
                else:
                    changes = {
                        "source-event": {"event_ms": window.event.end},
                        "source-clock": {"available_ms": window.evidence.end},
                        "source-market": {"symbol": sentinel},
                        "source-family": {"family": "quality"},
                        "journal": {"event_ms": window.event.end},
                    }
                    yield replace(row, **changes[fault], payload=ProhibitedPayload())

        async def async_enumerate(rows):
            index = 0
            async for row in rows:
                yield index, row
                index += 1

        monkeypatch.setattr(_SyntheticSource, "rows", faulty)
        if fault == "journal":
            with sqlite3.connect(registry.path) as db:
                db.execute("CREATE TRIGGER stop_journal BEFORE INSERT ON contamination"
                           " BEGIN SELECT RAISE(ABORT, 'test write failure'); END")
        violation = fault not in ("source-malformed", "source-failure")
        error = ("registry_unavailable" if fault == "journal" else
                 "source_outside_read_window" if violation else
                 "invalid_record" if fault == "source-malformed" else "source_read_failed")
        with pytest.raises(ResearchError, match=f"^{error}$") as rejected:
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        assert sentinel not in str(rejected.value)
        assert not output.exists() and not list(tmp_path.glob(".frozen-*"))
        access = registry.access_events(freeze.freeze_id)
        if fault == "journal":
            assert [item.state for item in access] == ["STARTED"]
            with pytest.raises(ResearchError, match="access_accounting_incomplete"):
                registry.record_release(freeze.freeze_id, record.registration_id, grant.requester, output.name,
                                        PIN, PIN, frozen_grant_sha=grant.sha256)
            registry.mark_frozen_interrupted(freeze.freeze_id)
        else:
            state = "CONTAMINATED" if violation else "INTERRUPTED"
            assert [item.state for item in access] == ["STARTED", state]
        accounting = registry.frozen_input_accounting(freeze.freeze_id)
        assert accounting.received_bytes is None
        assert accounting.completeness == ("unknown" if fault == "journal" else "incomplete")
        if fault != "journal":
            counts = accounting.families["trade"]
            assert counts.received_records == received.count("trade")
            assert counts.validated_records == counts.retained_records == 1
            assert counts.rejected_records == int(fault != "source-failure")
            assert accounting.contamination == ("possible" if violation else "none_observed")
        assert sentinel.encode() not in registry.path.read_bytes()
        terminal = coordinator.recover_report(record.registration_id, freeze.freeze_id)
        assert terminal == ("CONTAMINATED" if violation and fault != "journal" else "INTERRUPTED")
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") == 0
        retry = "contaminated_grant" if violation and fault != "journal" else "grant_consumed"
        with pytest.raises(ResearchError, match=retry):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        return
    if fault in ("pin", "interruption"):
        def interrupt(*_args, **_kwargs):
            raise ResearchError("synthetic_worker_interrupted")

        if fault == "interruption":
            monkeypatch.setattr("research.runner._run_study", interrupt)
        error = "snapshot_integrity" if fault == "pin" else "synthetic_worker_interrupted"
        with pytest.raises(ResearchError, match=error):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        assert not output.exists() and not list(tmp_path.glob(".frozen-*"))
        access = registry.access_events(freeze.freeze_id)
        assert [item.state for item in access] == ["STARTED", "INTERRUPTED"]
        assert access[-1].rows == 77
        with pytest.raises(ResearchError, match="grant_consumed"):
            coordinator.evaluate_frozen(freeze.freeze_id, output)
        return
    run = coordinator.evaluate_frozen(freeze.freeze_id, output)
    assert {entry.name for entry in output.iterdir()} == {"run-manifest.json", "decision.json"}
    assert not list(tmp_path.glob(".frozen-*"))
    result = json.loads((output / "decision.json").read_bytes())
    assert result["status"] == "RECORDED"
    assert result["inference_status"] == "available"
    assert [item.state for item in registry.access_events(run.run_id)] == ["STARTED", "RECORDED"]
    assert registry.access_events(run.run_id)[-1].rows == 77
    monkeypatch.setattr(coordinator.store, "capture_frozen", lambda *_: pytest.fail("protected inputs reopened"))
    assert coordinator.verify(record.registration_id, run.run_id)["projection_sha256"] == run.projection_sha256
    with pytest.raises(ResearchError, match="grant_consumed"):
        coordinator.evaluate_frozen(freeze.freeze_id, tmp_path / "forbidden")


@pytest.mark.asyncio
@pytest.mark.parametrize("inference_fault", (
    None, "worker_timeout", "worker_rss_limit", "inference_work_limit", "binding-sensitivity", "funding_coverage",
    "funding-ledger-integrity", "prior-coverage-ineligible", "terminal-journal",
    "multi-missing-mark", "multi-revision-conflict", "multi-invalid-volume", "hard-release-crash",
    "optional-diagnostics", "optional-aggregation", "publication-revocation",
))
async def test_synthetic_lifecycle_reproduces_without_source_fallback(
    tmp_path: Path, monkeypatch, inference_fault,
) -> None:
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 3 * W)
    source = SourceIdentity(name="staged", venue="synthetic", network="testnet", retained_root="owner-root")
    expected_coverage_failure = {
        "multi-missing-mark": "mark_coverage",
        "multi-revision-conflict": "execution_conflict",
        "multi-invalid-volume": "execution_coverage",
    }.get(inference_fault)
    coverage_fault = expected_coverage_failure is not None
    markets = ("AAA", "BBB") if coverage_fault else ("AAA",)
    if coverage_fault:
        source_rows = _SyntheticSource.rows

        async def adverse_rows(self, window):
            async for row in source_rows(self, window):
                damaged = row.symbol == "BBB" and row.event_ms == 7 * W
                if damaged and row.family == "mark" and inference_fault == "multi-missing-mark":
                    continue
                if damaged and row.family == "trade" and inference_fault == "multi-invalid-volume":
                    row = replace(row, payload=(*row.payload[:5], -1000, *row.payload[6:]))
                yield row
                if damaged and row.family == "trade" and inference_fault == "multi-revision-conflict":
                    payload = (*row.payload[:3], float(row.payload[3]) + .25, *row.payload[4:])
                    yield replace(row, record_id="z-conflicting-version", payload=payload)

        monkeypatch.setattr(_SyntheticSource, "rows", adverse_rows)
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="mark", event=span(0, 34), evidence=span(0, 38)),
        ReadWindow(family="funding", event=span(0, 36), evidence=span(0, 38)),
    )
    grant = ScopeGrant(grant_id="snapshot", requester="fixture-owner", source=source,
                       purpose="qualified_development" if inference_fault == "prior-coverage-ineligible" else "synthetic",
                       operations=("snapshot",), markets=markets, evaluation=span(0, 34), windows=windows,
                       development_end_ms=38 * W, closed_through_ms=34 * W, valid_until_ms=50 * W)
    active = [ActivePolicy(requester=grant.requester, grants=(grant,), protected=())]
    coordinator = Coordinator(registry, tmp_path, "owner-root", lambda: active[0],
                              quota_bytes=1 << 30, clock=lambda: 38 * W)
    snapshot = await coordinator.snapshot("snapshot", tmp_path / "bundle")
    run_grant = grant.model_copy(update={"grant_id": "replay", "operations": ("plan", "run-development", "verify"),
                                         "snapshots": (snapshot,)})
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, run_grant), protected=())
    registered_price = StudyQualification(
        control_programme_id="unrun-fixture", control_programme_sha256=PIN, max_drawdown=.20,
        funding_price=FundingPriceRegistration(method="native_mark_close_fixed_path.v1", source_sha256=source.sha256,
                                              evidence_ref="fixture-price-rule"),
    )
    design = StudyDesign(runtime_sha256=runtime_identity(), adjudication_ms=37 * W,
                         profile_id="synthetic", required_features=(),
                         timing_evidence_ref=("fixture-timing" if inference_fault == "prior-coverage-ineligible"
                                              else None),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1, 2) if inference_fault == "binding-sensitivity"
                                                 else (1,), resamples=999,
                                                 alpha=.05, seed=6, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.80, max_report_bytes=8 << 20,
                         trade_diagnostics=inference_fault in ("optional-diagnostics", "optional-aggregation"), power_window=span(34, 44),
                         qualification=registered_price if inference_fault == "funding-ledger-integrity" else None)
    folds = FoldDesign(mode="expanding", reuse_validation=True, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 4), validation=span(6, 12)),
        Fold(fold_id="b", train=span(0, 12), validation=span(14, 20)),
        Fold(fold_id="c", train=span(0, 20), validation=span(22, 28)),
    ))
    registration = Registration(
        registration_id="fixture", owner_approval="directive", independent_reviewer="reviewer",
        hypothesis="engineering-only", registered_ms=0, purpose=grant.purpose, grant_sha256=run_grant.sha256,
        dataset_sha256=snapshot.manifest_sha256, replay_sha256=design.sha256, policy_sha256=active[0].sha256,
        specification_sha256=PIN, endpoint="mean-paired-return", deadline_ms=40 * W,
        candidate_budget=Budget(configurations=2, fits=0, evaluations=54),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0, folds=folds,
    )
    registry.register(registration)
    registry.enroll_design(registration.registration_id, design.canonical_bytes)
    for index in range(2):
        registry.enroll_trial(TrialPlan(trial_id=f"trial{index}", registration_id="fixture",
                                       configuration_sha256=design.sha256, kind="candidate",
                                       units=Budget(configurations=1, fits=0, evaluations=27)))
    assert len(coordinator.plan("fixture").folds) == 3
    gap_windows = tuple(window for window in windows if window.family != "trade") + (
        ReadWindow(family="trade", event=span(0, 8), evidence=span(0, 38)),
        ReadWindow(family="trade", event=span(10, 34), evidence=span(0, 38)),
    )
    gap_grant = run_grant.model_copy(update={"windows": gap_windows})
    original_policy = active[0]
    active[0] = ActivePolicy(requester=grant.requester, grants=(grant, gap_grant), protected=())
    gap_lease = coordinator._lease(gap_grant, "plan")
    with monkeypatch.context() as patch:
        patch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("planner opened an input"))
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator._plan(registration, gap_lease, design)
    active[0] = original_policy
    with monkeypatch.context() as patch, registry.replay_worker():
        patch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("busy worker opened an input"))
        with pytest.raises(ResearchError, match="replay_worker_busy"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert registry.trials("fixture") == ()
    monkeypatch.setattr("research.runner.plan_power", lambda *args, **kwargs: pytest.fail(
        "Power calculator received the current replay without independently pinned development evidence",
    ))
    if coverage_fault:
        monkeypatch.setattr("research.runner.decisions", lambda *_: pytest.fail("unsupported fold reached strategy"))
        run = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        events = registry.trials("fixture")
        expected = expected_coverage_failure
        assert events[-1].state == "INSUFFICIENT" and events[-1].reason == expected
        manifest = coordinator.verify("fixture", run.run_id)
        assert "financial.json" not in manifest["artifacts"]
        audit = json.loads((tmp_path / "run0" / "qualification.json").read_bytes())
        first, second, third = audit["historical_coverage"]
        assert [item["fold_id"] for item in (first, second, third)] == ["a", "b", "c"]
        assert first["requested_markets"] == ["AAA", "BBB"]
        assert first["acquisition_id"] == snapshot.acquisition_id
        assert expected in first["exclusions"]["BBB"] or (
            expected == "mark_coverage" and "mark_projection_mismatch" in first["exclusions"]["BBB"]
        )
        assert expected not in first["exclusions"].get("AAA", ())
        assert second["exclusions"] == third["exclusions"]
        return
    if inference_fault == "funding_coverage":
        def missing_funding(*args, **kwargs):
            raise ResearchError("funding_coverage")

        monkeypatch.setattr("research.runner.execution_projection", missing_funding)
        result = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert registry.trials("fixture")[-1].state == "INSUFFICIENT"
        assert registry.trials("fixture")[-1].reason == "funding_coverage"
        manifest = coordinator.verify("fixture", result.run_id)
        semantic, artifacts = manifest["semantic"], manifest["artifacts"]
        assert isinstance(semantic, dict) and semantic["status"] == "INSUFFICIENT"
        assert isinstance(artifacts, dict) and "financial.json" not in artifacts
        return
    if inference_fault == "funding-ledger-integrity":
        def inconsistent_funding(*args, **kwargs):
            raise ResearchError("funding_price_reconciliation")

        monkeypatch.setattr("research.runner.reprice_fixed_path", inconsistent_funding)
        with pytest.raises(ResearchError, match="funding_price_reconciliation"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert registry.trials("fixture")[-1].state == "ERROR"
        assert registry.trials("fixture")[-1].reason == "funding_price_reconciliation"
        assert not (tmp_path / "run0").exists()
        return
    if inference_fault in ("optional-diagnostics", "optional-aggregation"):
        run0 = tmp_path / "run0"
        run1 = tmp_path / "run1"
        original = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, run0)
        first = coordinator.verify("fixture", original.run_id)
        diagnostic = json.loads((run0 / "trade-diagnostics.json").read_bytes())
        assert diagnostic["schema_version"] == 1 and len(diagnostic["arms"]) == 27

        def fail_aggregation(*_args):
            raise ValueError("test optional diagnostic aggregation")

        write = reports._write

        def fail_optional_write(path, raw):
            if path.name == "trade-diagnostics.json":
                write(path, raw[:20])
                raise OSError("test partial optional diagnostic write")
            write(path, raw)

        monkeypatch.setattr(DiagnosticRecorder, "finish", fail_aggregation)
        if inference_fault == "optional-diagnostics":
            monkeypatch.setattr(reports, "_write", fail_optional_write)
        degraded = coordinator.run_development("fixture", "trial1", snapshot.acquisition_id, run1)
        second = coordinator.verify("fixture", degraded.run_id)
        assert first["semantic"]["trade_diagnostics"] == "recorded"
        assert second["semantic"]["trade_diagnostics"] == "unavailable"
        for artifact in set(second["artifacts"]) - {"trade-diagnostics.json"}:
            assert (run1 / artifact).read_bytes() == (run0 / artifact).read_bytes()
        if inference_fault == "optional-diagnostics":
            assert {"trade-diagnostics.json"} == set(first["artifacts"]) - set(second["artifacts"])
            assert not (run1 / "trade-diagnostics.json").exists()
        else:
            unavailable = json.loads((run1 / "trade-diagnostics.json").read_bytes())
            assert unavailable["status"] == "unavailable"
            assert all(row["status"] == "unavailable" and row["rows"] is None for row in unavailable["arms"])
        assert registry.trials("fixture")[-1].state == "RECORDED"
        return
    if inference_fault == "hard-release-crash":
        fixture_policy = tmp_path / "fixture-policy.json"
        fixture_policy.write_bytes(active[0].canonical_bytes)
        script = """
import os
import sys
from pathlib import Path
from research.contracts import BAR_MS, ActivePolicy
from research.registry import Registry
from research.runner import Coordinator

root = Path(sys.argv[1])
registry = Registry(root / "registry.sqlite", clock=lambda: 3 * BAR_MS)
coordinator = Coordinator(registry, root, "owner-root",
                          lambda: ActivePolicy.model_validate_json((root / "fixture-policy.json").read_bytes()),
                          quota_bytes=1 << 30, clock=lambda: 38 * BAR_MS)
transition = registry._append_trial_transition
def die(connection, attempt_id, state, reason):
    transition(connection, attempt_id, state, reason)
    if state == "RECORDED":
        os._exit(91)
registry._append_trial_transition = die
coordinator.run_development("fixture", "trial0", sys.argv[2], root / "run0")
"""
        executed = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-B", "-c", script, str(tmp_path), snapshot.acquisition_id],
            capture_output=True, check=False, timeout=45,
        )
        assert executed.returncode == 91, (executed.stdout, executed.stderr)
        events = registry.trials("fixture")
        assert [event.state for event in events] == ["STARTED", "EXPOSED"]
        assert (tmp_path / "run0" / "run-manifest.json").exists()
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("fixture", events[-1].attempt_id)
        recovery_program = """
import os
import sys
from pathlib import Path
from research.contracts import BAR_MS, ActivePolicy
from research.registry import Registry
from research.runner import Coordinator

root = Path(sys.argv[1])
registry = Registry(root / "registry.sqlite", clock=lambda: 3 * BAR_MS)
coordinator = Coordinator(registry, root, "owner-root",
                          lambda: ActivePolicy.model_validate_json((root / "fixture-policy.json").read_bytes()),
                          quota_bytes=1 << 30, clock=lambda: 38 * BAR_MS)
unlink = Path.unlink
def die(self, *args, **kwargs):
    unlink(self, *args, **kwargs)
    if self.name == "run-manifest.json":
        os._exit(92)
Path.unlink = die
coordinator.recover_trial("fixture", "trial0")
"""
        interrupted = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-B", "-c", recovery_program, str(tmp_path)],
            capture_output=True, check=False, timeout=30,
        )
        assert interrupted.returncode == 92, (interrupted.stdout, interrupted.stderr)
        assert not (tmp_path / "run0").exists()
        private, = tmp_path.glob(".research-run-*")
        assert not (private / "run-manifest.json").exists() and (private / "decision.json").exists()
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") > design.max_report_bytes
        with monkeypatch.context() as patch:
            patch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("recovery opened input"))
            for _ in range(2):
                assert coordinator.recover_trial("fixture", "trial0") == (events[-1].attempt_id, "INTERRUPTED")
        assert not private.exists()
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") == 0
        assert [event.state for event in registry.trials("fixture")] == ["STARTED", "EXPOSED", "INTERRUPTED"]
        with pytest.raises(ResearchError, match="trial_already_registered"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "unspent")
        return
    if inference_fault == "publication-revocation":
        from research.runner import verify as verify_report

        out = tmp_path / "run0"
        revocations = []

        def revoke_after_verify(path, **kwargs):
            verified = verify_report(path, **kwargs)
            assert path == out
            active[0] = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
            revocations.append(path)
            return verified

        with monkeypatch.context() as patch:
            patch.setattr(reports, "verify", revoke_after_verify)
            with pytest.raises(ResearchError, match="scope_denied"):
                coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, out)
        assert revocations == [out]
        events = registry.trials("fixture")
        assert [(item.state, item.reason) for item in events] == [
            ("STARTED", None), ("EXPOSED", None), ("ERROR", "scope_denied"),
        ]
        active[0] = original_policy
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("fixture", events[-1].attempt_id)
        assert out.is_dir()
        assert coordinator.recover_trial("fixture", "trial0") == (events[-1].attempt_id, "ERROR")
        assert not out.exists()
        return
    if inference_fault == "terminal-journal":
        with sqlite3.connect(registry.path) as db:
            db.execute("CREATE TRIGGER fail_recorded BEFORE INSERT ON trial_events"
                       " WHEN NEW.state = 'RECORDED' BEGIN SELECT RAISE(ABORT, 'fixture fault'); END")
        with pytest.raises(ResearchError, match="registry_unavailable"):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        events = registry.trials("fixture")
        assert [event.state for event in events] == ["STARTED", "EXPOSED", "ERROR"]
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("fixture", events[-1].attempt_id)
        return
    if inference_fault == "binding-sensitivity":
        primary = tuple(Comparison(id_, .02, .001, .006, .001, .025) for id_ in FAMILY)
        alternate = (replace(primary[0], adjusted_p=.5), *primary[1:])
        statistics = Inference(18, 999, .05, 6, "fixture", (
            LengthInference(1, primary, PIN), LengthInference(2, alternate, PIN),
        ))
        monkeypatch.setattr("research.runner.infer", lambda *_args, **_kwargs: statistics)
        run = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert registry.trials("fixture")[-1].state == "RECORDED"
        sensitivity = json.loads((tmp_path / "run0" / "sensitivity.json").read_bytes())
        assert sensitivity["blocks"] == {"status": "INSUFFICIENT", "failed_hypotheses": ["cash-base"]}
        qualification = json.loads((tmp_path / "run0" / "qualification.json").read_bytes())
        assert qualification["gates"]["sensitivity"] is False
        assert coordinator.verify("fixture", run.run_id)["projection_sha256"] == run.projection_sha256
        return
    if inference_fault in ("worker_timeout", "worker_rss_limit", "inference_work_limit"):
        def fail_inference(*args, **kwargs):
            raise ResearchError(inference_fault)

        monkeypatch.setattr("research.runner.infer", fail_inference)
        with pytest.raises(ResearchError, match=inference_fault):
            coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
        assert not (tmp_path / "run0").exists()
        events = registry.trials("fixture")
        assert [(event.state, event.reason) for event in events] == [("STARTED", None), ("ERROR", inference_fault)]
        return
    first = coordinator.run_development("fixture", "trial0", snapshot.acquisition_id, tmp_path / "run0")
    second = coordinator.run_development("fixture", "trial1", snapshot.acquisition_id, tmp_path / "run1")
    assert first.projection_sha256 == second.projection_sha256
    assert json.loads((tmp_path / "run0" / "power.json").read_bytes()) == {
        "status": "INSUFFICIENT", "reason": "development_power_evidence_missing",
    }
    first_path = tmp_path / "run0" / "run-manifest.json"
    second_path = tmp_path / "run1" / "run-manifest.json"
    original, replacement = first_path.read_bytes(), second_path.read_bytes()
    assert digest(original) != digest(replacement)
    basis = DevelopmentPowerBasis(registration_id=registration.registration_id, run_id=first.run_id,
                                 dataset_sha256=registration.dataset_sha256,
                                 report_projection_sha256=first.projection_sha256,
                                 paired_returns_sha256=digest((first_path.parent / "paired-returns.json").read_bytes()),
                                 reviewed_ms=38 * W, independent_review_ref="development-oracle",
                                 plausibility_sha256=PIN, stationarity="supported")
    later_study = registration.model_copy(update={"registration_id": "next-study", "registered_ms": 39 * W})
    later_design = design.model_copy(update={"power_basis": basis, "power_window": span(40, 48)})
    later_lease = coordinator._lease(run_grant, "run-development", snapshot)
    with monkeypatch.context() as patch:
        patch.setattr("research.runner.plan_power", plan_power)
        power = coordinator._development_power(later_study, later_design, later_lease)
        reason = ("development_power_coverage_unverified" if inference_fault == "prior-coverage-ineligible"
                  else "insufficient_blocks")
        assert power == {"status": "INSUFFICIENT", "reason": reason, "basis_sha256": basis.sha256}
        if inference_fault == "prior-coverage-ineligible":
            other = run_grant.model_copy(update={
                "source": source.model_copy(update={"venue": "non-synthetic-admission-canary"}),
            })
            unseen = replace(later_lease, grant=other)
            with monkeypatch.context() as guard:
                guard.setattr(registry, "released_run", lambda *_: pytest.fail("synthetic prior release was read"))
                with pytest.raises(ResearchError, match="invalid_power_basis"):
                    coordinator._development_power(later_study, later_design, unseen)
        after_registration = basis.model_copy(update={"reviewed_ms": 40 * W})
        patch.setattr("research.runner.verify", lambda *args, **kwargs: pytest.fail("Late evidence opened a report"))
        with pytest.raises(ResearchError, match="invalid_power_basis"):
            coordinator._development_power(
                later_study, later_design.model_copy(update={"power_basis": after_registration}), later_lease,
            )
        nonstationary = basis.model_copy(update={"stationarity": "nonstationary"})
        assert coordinator._development_power(
            later_study, later_design.model_copy(update={"power_basis": nonstationary}), later_lease,
        )["reason"] == "development_power_stationarity"
    monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("verify opened an input"))
    assert coordinator.verify("fixture", first.run_id)["projection_sha256"] == first.projection_sha256
    for field, value in (("snapshot", {"acquisition_id": "altered"}), ("trial_id", "altered"),
                         ("access_scope_sha256", "0" * 64), ("utc_ms", 0)):
        manifest = json.loads(original)
        manifest["operation"][field] = value
        first_path.write_bytes(canonical_json(manifest))
        with pytest.raises(ResearchError, match="report_integrity"):
            coordinator.verify("fixture", first.run_id)
    first_path.write_bytes(replacement)
    with pytest.raises(ResearchError, match="report_integrity"):
        coordinator.verify("fixture", first.run_id)


@pytest.mark.parametrize("failure", (None, "before_commit", "after_commit", "legacy_accounting"))
def test_frozen_entrypoint_releases_only_the_authorized_fixture_report(tmp_path: Path, monkeypatch, failure) -> None:
    registry = Registry(tmp_path / "registry.sqlite", clock=lambda: 9 * W)
    source = SourceIdentity(name="synthetic-holdout", venue="synthetic", network="testnet",
                            retained_root="owner-root")
    period = span(5, 8)
    window = ReadWindow(family="trade", event=period, evidence=period)
    grant = ScopeGrant(grant_id="frozen", requester="fixture-evaluator", purpose="qualified_prospective",
                       source=source, operations=("evaluate-frozen",), markets=("AAA",), evaluation=period,
                       windows=(window,), development_end_ms=5 * W, closed_through_ms=8 * W, valid_until_ms=12 * W)
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=(period,))
    registry.register(record := Registration(
        registration_id="frozen-study", owner_approval="fixture", independent_reviewer="fixture-review",
        hypothesis="synthetic fixture", purpose=grant.purpose, registered_ms=2 * W, grant_sha256=grant.sha256,
        dataset_sha256=PIN, replay_sha256=PIN, policy_sha256=policy.sha256, specification_sha256=PIN,
        endpoint="mean-paired-return", deadline_ms=11 * W,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=0),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    ))
    registry.approve_freeze(Freeze(
        freeze_id="one-shot", registration_id=record.registration_id, registration_sha256=record.sha256,
        grant_sha256=grant.sha256, evaluation=period, frozen_ms=4 * W, candidate_sha256=PIN,
        evaluation_code_sha256=PIN, unseen_evidence_sha256=PIN,
        release_sha256=digest(canonical_json(("decision.json", "synthetic-frozen-release.v1"))),
    ))
    coordinator = Coordinator(registry, tmp_path, "owner-root", lambda: policy,
                              quota_bytes=1 << 30, clock=lambda: 9 * W)
    original = registry.record_release
    with monkeypatch.context() as patch:
        def interrupted(*args, **kwargs):
            if failure == "after_commit":
                original(*args, **kwargs)
            raise RuntimeError("release interruption")

        if failure in ("before_commit", "after_commit"):
            patch.setattr(registry, "record_release", interrupted)
            with pytest.raises(RuntimeError, match="release interruption"):
                coordinator.evaluate_frozen("one-shot", tmp_path / "release")
        else:
            assert coordinator.evaluate_frozen("one-shot", tmp_path / "release").run_id == "one-shot"
    monkeypatch.setattr(coordinator.store, "open_snapshot", lambda *_: pytest.fail("verify opened an input"))
    if failure == "before_commit":
        with pytest.raises(ResearchError, match="scope_denied"):
            coordinator.verify("frozen-study", "one-shot")
        with sqlite3.connect(registry.path) as connection:
            connection.execute("INSERT INTO released_runs VALUES (?, ?, ?, ?, ?)",
                               ("one-shot", "frozen-study", grant.requester, "release", PIN))
        with pytest.raises(ResearchError, match="release_manifest_unpinned"):
            coordinator.verify("frozen-study", "one-shot")
    else:
        manifest = coordinator.verify("frozen-study", "one-shot")
        artifacts = manifest["artifacts"]
        assert isinstance(artifacts, dict)
        assert set(artifacts) == {"decision.json"}
    if failure == "legacy_accounting":
        release = tmp_path / "release"
        original_files = {path.name: path.read_bytes() for path in release.iterdir()}
        with registry._write() as connection:
            connection.execute("DELETE FROM report_publications_v1 WHERE run_id='one-shot'")
            assert Registry._report_usage(connection, "owner-root") == 0
            with pytest.raises(ResearchError, match="historical_report_accounting_required"):
                Registry._require_accounted_reports(connection)
        decision = release / "decision.json"
        decision.write_bytes(b"{}")
        with pytest.raises(ResearchError, match="report_integrity"):
            coordinator.account_legacy_report("frozen-study", "one-shot")
        decision.write_bytes(original_files[decision.name])
        size = sum(map(len, original_files.values()))
        for _ in range(2):
            assert coordinator.account_legacy_report("frozen-study", "one-shot") == size
        assert {path.name: path.read_bytes() for path in release.iterdir()} == original_files
        with registry._connection() as connection:
            assert Registry._report_usage(connection, "owner-root") == size
            Registry._require_accounted_reports(connection)
    with pytest.raises(ResearchError, match="grant_consumed"):
        coordinator.evaluate_frozen("one-shot", tmp_path / "second")
    assert [item.state for item in registry.access_events("one-shot")] == ["STARTED", "RECORDED", "DENIED"]
