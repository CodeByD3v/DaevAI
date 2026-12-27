"""Independent outcome, full-path cost and artifact publication checks."""

from dataclasses import replace
from pathlib import Path

import pytest

from research.contracts import ResearchError
from research.manifest import digest
from research.reports import GateEvidence, QualificationCheck, publish, qualify, verify

PIN = "a" * 64


def check(outcome: str, *, estimate: float = .01, lower: float = .005, upper: float = .02,
          risk_veto: bool = False, synthetic: bool = False) -> None:
    values = (QualificationCheck("cash-base", estimate, .01, lower, upper, .005, .004),
              QualificationCheck("cash-stress", estimate, .01, lower, upper, .005, .004))
    evidence = GateEvidence(synthetic=synthetic, frozen=True, approval_sha256=PIN,
                            coverage=True, controls=True, power=True, risk_veto=risk_veto)
    assert qualify(evidence, values, ("cash-base", "cash-stress"), alpha=.05).status == outcome


def test_inference_materiality_and_release_statuses_are_independent() -> None:
    check("PASS")
    check("INSUFFICIENT", estimate=.0045)
    check("INSUFFICIENT", lower=-.001)
    check("FAIL", estimate=-.01, lower=-.03, upper=-.001)
    check("FAIL", risk_veto=True)
    check("RECORDED", synthetic=True)


def test_all_six_binding_comparisons_and_evidence_gates_are_required() -> None:
    family = tuple(f"{arm}-{cost}" for cost in ("base", "stress") for arm in ("cash", "ema", "take-all"))
    checks = tuple(QualificationCheck(key, .005, .01, .001, .012, .005, .004) for key in family)
    evidence = GateEvidence(False, True, PIN, True, True, True)
    assert qualify(evidence, checks, family, alpha=.05).status == "PASS"
    assert qualify(replace(evidence, approval_sha256=None), checks, family, alpha=.05).status == "REJECTED"
    assert qualify(replace(evidence, frozen=False), checks, family, alpha=.05).status == "RECORDED"
    assert qualify(replace(evidence, risk_veto=True), checks, family, alpha=.05).reason == "registered_risk_veto"
    for incomplete in (replace(evidence, coverage=False), replace(evidence, controls=False),
                       replace(evidence, power=False), replace(evidence, sensitivity=False)):
        assert qualify(incomplete, checks, family, alpha=.05).status == "INSUFFICIENT"
    assert qualify(evidence, checks[:-1], family, alpha=.05).reason == "missing_inference_family"
    for last in (replace(checks[-1], estimate=.004999), replace(checks[-1], lower=0),
                 replace(checks[-1], estimate=-.003999, lower=-.012, upper=0)):
        assert qualify(evidence, (*checks[:-1], last), family, alpha=.05).status == "INSUFFICIENT"
    adverse = replace(checks[-1], estimate=-.004, lower=-.012, upper=0)
    assert qualify(evidence, (*checks[:-1], adverse), family, alpha=.05).reason == "adverse_binding_comparison"


def test_manifest_last_and_semantic_reproduction(tmp_path: Path) -> None:
    payload = {"fold_metrics.json": {"net": 4, "count": 2}, "trades.csv": b"symbol,net\nA,4\n"}
    first = publish(tmp_path / "one", {"registration_sha256": PIN}, payload,
                    operation={"utc_ms": 10, "run_id": "one"}, max_bytes=4096)
    second = publish(tmp_path / "two", {"registration_sha256": PIN}, payload,
                     operation={"utc_ms": 20, "run_id": "two"}, max_bytes=4096)
    assert first["projection_sha256"] == second["projection_sha256"]
    assert verify(tmp_path / "one", max_bytes=4096) == first
    full_first = digest((tmp_path / "one" / "run-manifest.json").read_bytes())
    full_second = digest((tmp_path / "two" / "run-manifest.json").read_bytes())
    assert full_first != full_second
    assert verify(tmp_path / "one", max_bytes=4096, expected_manifest=full_first) == first
    with pytest.raises(ResearchError, match="report_integrity"):
        verify(tmp_path / "one", max_bytes=4096, expected_manifest=full_second)
    with pytest.raises(ResearchError, match="destination_reserved"):
        publish(tmp_path / "one", {}, payload, operation={}, max_bytes=4096)
    (tmp_path / "one" / "trades.csv").write_bytes(b"changed")
    with pytest.raises(ResearchError, match="report_integrity"):
        verify(tmp_path / "one", max_bytes=4096, expected_manifest=full_first)


def test_manifest_promotion_failure_leaves_no_verifiable_partial_result(tmp_path: Path, monkeypatch) -> None:
    original = Path.rename

    def interrupted(path: Path, target: Path):
        if path.name == "run-manifest.json":
            raise OSError("synthetic promotion failure")
        return original(path, target)

    monkeypatch.setattr(Path, "rename", interrupted)
    output = tmp_path / "interrupted"
    with pytest.raises(ResearchError, match="report_publication"):
        publish(output, {}, {"decision.json": {"status": "RECORDED"}}, operation={}, max_bytes=4096)
    assert not (output / "run-manifest.json").is_file()
    with pytest.raises(ResearchError, match="report_integrity"):
        verify(output, max_bytes=4096)
