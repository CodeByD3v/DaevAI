"""Independent outcome, full-path cost and artifact publication checks."""

from pathlib import Path

import pytest

from research.contracts import ResearchError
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


def test_manifest_last_and_semantic_reproduction(tmp_path: Path) -> None:
    payload = {"fold_metrics.json": {"net": 4, "count": 2}, "trades.csv": b"symbol,net\nA,4\n"}
    first = publish(tmp_path / "one", {"registration_sha256": PIN}, payload,
                    operation={"utc_ms": 10, "run_id": "one"}, max_bytes=4096)
    second = publish(tmp_path / "two", {"registration_sha256": PIN}, payload,
                     operation={"utc_ms": 20, "run_id": "two"}, max_bytes=4096)
    assert first["projection_sha256"] == second["projection_sha256"]
    assert verify(tmp_path / "one", max_bytes=4096) == first
    with pytest.raises(ResearchError, match="destination_reserved"):
        publish(tmp_path / "one", {}, payload, operation={}, max_bytes=4096)
    (tmp_path / "one" / "trades.csv").write_bytes(b"changed")
    with pytest.raises(ResearchError, match="report_integrity"):
        verify(tmp_path / "one", max_bytes=4096)
