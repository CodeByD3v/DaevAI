"""Run the synthetic W10 registration rejection and amendment matrix."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from research.contracts import BAR_MS, Contract, Freeze, Registration, ResearchError
from research.manifest import canonical_json, decode
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import StudyDesign, StudyQualification, runtime_identity
from tests.test_p1d_registry import registration
from tests.test_p1d_runner import FAMILY, PIN, span

W = BAR_MS


def main() -> None:
    parent = registration()
    design = StudyDesign(
        runtime_sha256=runtime_identity(), adjudication_ms=12 * W, profile_id="fixture", timing_evidence_ref=None,
        required_features=(), inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999,
                                                    alpha=.05, seed=17, plausibility_sha256=PIN),
        minimum_effect=.01, target_power=.8, max_report_bytes=1 << 20,
        qualification=StudyQualification(control_programme_id="fixture", control_programme_sha256=PIN,
                                         max_drawdown=.2),
    )
    freeze = Freeze(freeze_id="fixture", registration_id=parent.registration_id, registration_sha256=parent.sha256,
                    grant_sha256=PIN, evaluation=span(15, 18), frozen_ms=14 * W, candidate_sha256=PIN,
                    evaluation_code_sha256=PIN, release_sha256=PIN, unseen_evidence_sha256=PIN)
    data = parent.model_dump(mode="json")
    design_data = design.model_dump(mode="json")
    freeze_data = freeze.model_dump(mode="json")
    cases: dict[str, tuple[type[Contract], dict[str, object], tuple[str, ...]]] = {
        "registration": (Registration, data, ("owner_approval", "independent_reviewer", "endpoint", "candidate_budget",
                                             "control_budget", "dataset_sha256", "deadline_ms")),
        "design": (StudyDesign, design_data, ("inference", "adjudication_ms", "minimum_effect", "target_power")),
        "freeze": (Freeze, freeze_data, ("frozen_ms", "candidate_sha256", "release_sha256", "unseen_evidence_sha256")),
    }
    output: dict[str, object] = {}
    for name, (contract, content, fields) in cases.items():
        denied = []
        for field in fields:
            try:
                decode(contract, canonical_json({key: value for key, value in content.items() if key != field}))
            except ResearchError as error:
                assert error.reason == "invalid_contract"
                denied.append(field)
            else:
                raise AssertionError(field)
        output[name] = denied
    assert design.qualification is not None
    for contract, data in ((BootstrapSpec, design.inference.model_dump(mode="json")),
                           (StudyQualification, design.qualification.model_dump(mode="json"))):
        checks = ("family", "seed", "block_lengths") if contract is BootstrapSpec else ("max_drawdown",)
        for name in checks:
            changed = {key: value for key, value in data.items() if key != name}
            try:
                contract.model_validate_json(canonical_json(changed))
            except ValidationError:
                pass
            else:
                raise AssertionError(name)
        output[contract.__name__] = checks

    with TemporaryDirectory(prefix="w10-registration-") as directory:
        registry = Registry(Path(directory) / "registry.sqlite")
        registry.register(parent)
        amendment = parent.model_copy(update={"registration_id": "amendment", "registered_ms": 2 * W,
                                              "parent_sha256": parent.sha256, "amendment_reason": "owner_revision"})
        registry.register(amendment)
        assert registry.registration("amendment") == amendment and registry.registration("study") == parent
        variants = (
            ({"registration_id": "wrong-parent", "parent_sha256": "b" * 64}, "invalid_registration_lineage"),
            ({"registration_id": "same-clock", "registered_ms": W}, "invalid_registration_lineage"),
            ({"registration_id": "future-amendment", "purpose": "qualified_prospective"}, "invalid_registration_lineage"),
            ({"hypothesis": "rewritten"}, "registration_conflict"),
        )
        for edits, reason in variants:
            try:
                registry.register(amendment.model_copy(update=edits))
            except ResearchError as error:
                assert error.reason == reason
            else:
                raise AssertionError(edits)
        output["amendment"] = {"valid": 1, "rejected": len(variants), "original_sha256": parent.sha256}
    print(json.dumps(output, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
