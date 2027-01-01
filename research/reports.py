"""Research qualification and immutable manifest-last run artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from research.contracts import MAX_MANIFEST_BYTES, Outcome, ResearchError
from research.datasets import (
    _flush_directory,
    _open_checked,
    _promote,
    _safe_stat,
    _write,
)
from research.manifest import canonical_json, digest
from research.report_storage import identity
from research.robustness import BootstrapSpec, Inference

_MANIFEST = "run-manifest.json"
_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,63}\.(json|csv|txt|md)$")
_SHA = re.compile(r"^[a-f0-9]{64}$")
_SCHEMA = "daevai.research.run.v1"


@dataclass(frozen=True, slots=True)
class GateEvidence:
    synthetic: bool
    frozen: bool
    approval_sha256: str | None
    coverage: bool
    controls: bool
    power: bool
    risk_veto: bool = False
    sensitivity: bool = True


@dataclass(frozen=True, slots=True)
class QualificationCheck:
    hypothesis_id: str
    estimate: float
    adjusted_p: float
    lower: float
    upper: float
    materiality: float
    mde: float


@dataclass(frozen=True, slots=True)
class Decision:
    status: Outcome
    reason: str | None = None


def binding_sensitivity_failures(result: Inference, spec: BootstrapSpec) -> tuple[str, ...]:
    """A positive primary result can survive only with the same direction and significance."""
    if (tuple(item.block_length for item in result.lengths) != spec.block_lengths
            or any(tuple(row.hypothesis_id for row in item.comparisons) != spec.family for item in result.lengths)):
        raise ResearchError("missing_inference_family")
    primary, *sensitivities = result.lengths
    return tuple(
        row.hypothesis_id for index, row in enumerate(primary.comparisons)
        if row.estimate > 0 and row.adjusted_p <= spec.alpha
        and any(length.comparisons[index].estimate <= 0 or length.comparisons[index].adjusted_p > spec.alpha
                for length in sensitivities)
    )


def qualify(
    evidence: GateEvidence, checks: Sequence[QualificationCheck], family: tuple[str, ...], *, alpha: float,
) -> Decision:
    if evidence.synthetic or not evidence.frozen:
        return Decision("RECORDED", "non_confirmatory_evidence")
    if evidence.approval_sha256 is None or not _SHA.fullmatch(evidence.approval_sha256):
        return Decision("REJECTED", "freeze_unapproved")
    if not (evidence.coverage and evidence.controls and evidence.power and evidence.sensitivity):
        return Decision("INSUFFICIENT", "qualification_dependencies")
    if (not family or len(set(family)) != len(family) or tuple(item.hypothesis_id for item in checks) != family):
        return Decision("INSUFFICIENT", "missing_inference_family")
    if not 0 < alpha < 1 or any(
        not all(isfinite(value) for value in (row.estimate, row.lower, row.upper, row.adjusted_p,
                                             row.materiality, row.mde))
        or not (0 <= row.adjusted_p <= 1 and row.lower <= row.upper and 0 < row.mde <= row.materiality)
        for row in checks
    ):
        return Decision("INSUFFICIENT", "inference_support")
    if evidence.risk_veto:
        return Decision("FAIL", "registered_risk_veto")
    if all(item.adjusted_p <= alpha and item.lower > 0 and item.estimate >= item.materiality for item in checks):
        return Decision("PASS")
    if any(item.upper <= 0 and item.estimate <= -item.mde for item in checks):
        return Decision("FAIL", "adverse_binding_comparison")
    return Decision("INSUFFICIENT", "economic_support")


def publish(
    out: Path, semantic: Mapping[str, object], artifacts: Mapping[str, object], *,
    operation: Mapping[str, object], max_bytes: int, before_promotion: Callable[[], None] | None = None,
    managed_stage: Path | None = None, bind_stage: Callable[[str], None] | None = None,
    prepare: Callable[[int, str, str], None] | None = None,
    optional_diagnostics: object | None = None,
) -> dict[str, object]:
    """Commit artifacts before the standalone research v1 manifest."""
    if os.path.lexists(out):
        raise ResearchError("destination_reserved")
    if not out.is_absolute() or max_bytes <= 0 or any(
        name == _MANIFEST or not _NAME.fullmatch(name) for name in artifacts
    ) or optional_diagnostics is not None and "trade-diagnostics.json" in artifacts:
        raise ResearchError("invalid_report_output")
    _safe_stat(out.parent, directory=True)
    remaining = max_bytes
    inventory: dict[str, dict[str, str | int]] = {}
    workspace = TemporaryDirectory(prefix=".research-run-", dir=out.parent) if managed_stage is None else nullcontext(out.parent)
    with workspace as private:
        stage = Path(private) / "bundle" if managed_stage is None else managed_stage
        try:
            stage.mkdir(mode=0o700)
            if bind_stage is not None:
                _flush_directory(stage.parent)
                bind_stage(identity(stage))
            for name, value in sorted(artifacts.items()):
                raw = value if isinstance(value, bytes) else canonical_json(value)
                remaining -= len(raw)
                if remaining < 0:
                    raise ResearchError("report_size_limit")
                inventory[name] = {"size": len(raw), "sha256": digest(raw)}
                _write(stage / name, raw)
            evidence: dict[str, object] = dict(semantic)

            def manifest_bytes() -> tuple[dict[str, object], bytes]:
                projection = {"schema_version": _SCHEMA, "semantic": evidence, "artifacts": inventory}
                manifest: dict[str, object] = {**projection,
                                               "projection_sha256": digest(canonical_json(projection)),
                                               "operation": dict(operation)}
                return manifest, canonical_json(manifest)

            if optional_diagnostics is not None:
                name = "trade-diagnostics.json"
                path = stage / name
                try:
                    raw = canonical_json(optional_diagnostics)
                    inventory[name] = {"size": len(raw), "sha256": digest(raw)}
                    status = (optional_diagnostics.get("status") if isinstance(optional_diagnostics, dict) else None)
                    if status not in ("recorded", "partial", "unavailable"):
                        raise ResearchError("report_integrity")
                    evidence["trade_diagnostics"] = status
                    _, plus_optional = manifest_bytes()
                    if len(raw) + len(plus_optional) > remaining or len(plus_optional) > MAX_MANIFEST_BYTES:
                        raise ResearchError("report_size_limit")
                    _write(path, raw)
                    remaining -= len(raw)
                except (OSError, ValueError, TypeError):
                    # Optional telemetry must not change the booked financial report.
                    if os.path.lexists(path):
                        _safe_stat(path)
                        path.unlink()
                    inventory.pop(name, None)
                    evidence["trade_diagnostics"] = "unavailable"
            manifest, meta = manifest_bytes()
            if len(meta) > min(remaining, MAX_MANIFEST_BYTES):
                raise ResearchError("report_size_limit")
            _write(stage / _MANIFEST, meta)
            _flush_directory(stage)
            if prepare is not None:
                prepare(max_bytes - remaining + len(meta), str(manifest["projection_sha256"]), digest(meta))
            if before_promotion is not None:
                before_promotion()
            _promote(stage, out)
            return manifest
        except FileExistsError:
            raise ResearchError("destination_reserved") from None
        except (OSError, ValueError, TypeError) as error:
            if isinstance(error, ResearchError):
                raise
            raise ResearchError("report_publication") from None


def verify(
    out: Path, *, max_bytes: int, expected_projection: str | None = None, expected_manifest: str | None = None,
) -> dict[str, object]:
    """Verify released report artifacts without accessing the source snapshot."""
    try:
        _safe_stat(out, directory=True)
        manifest = out / _MANIFEST
        info = _safe_stat(manifest)
        length = info.st_size
        if length > min(max_bytes, MAX_MANIFEST_BYTES) or max_bytes <= 0:
            raise ResearchError("report_integrity")
        with _open_checked(manifest, info) as stream:
            raw = stream.read(length + 1)
        if len(raw) != length or (expected_manifest is not None and digest(raw) != expected_manifest):
            raise ResearchError("report_integrity")
        document = json.loads(raw)
        if (not isinstance(document, dict) or set(document) != {
            "schema_version", "semantic", "operation", "projection_sha256", "artifacts",
        } or document["schema_version"] != _SCHEMA or canonical_json(document) != raw):
            raise ResearchError("report_integrity")
        inventory = document["artifacts"]
        if not isinstance(inventory, dict) or {path.name for path in out.iterdir()} != {_MANIFEST, *inventory}:
            raise ResearchError("report_integrity")
        projection = {key: document[key] for key in ("schema_version", "semantic", "artifacts")}
        commitment = digest(canonical_json(projection))
        if commitment != document["projection_sha256"] or expected_projection not in (None, commitment):
            raise ResearchError("report_integrity")
        remaining = max_bytes - len(raw)
        for name, entry in inventory.items():
            if name == _MANIFEST or not _NAME.fullmatch(name):
                raise ResearchError("report_integrity")
            size = entry["size"]
            file = out / name
            info = _safe_stat(file)
            if type(size) is not int or not 0 <= size <= remaining or info.st_size != size:
                raise ResearchError("report_integrity")
            with _open_checked(file, info) as stream:
                sha = hashlib.sha256()
                seen = 0
                while content := stream.read(1 << 20):
                    seen += len(content)
                    if seen > size:
                        raise ResearchError("report_integrity")
                    sha.update(content)
            if seen != size or sha.hexdigest() != entry["sha256"]:
                raise ResearchError("report_integrity")
            remaining -= size
        return dict(document)
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ResearchError("report_integrity") from None


def verified_release_size(document: Mapping[str, object], *, run_id: str, registration_sha: str) -> int:
    """Measure a verified report and bind its manifest to the exact attempt."""
    semantic, operation, artifacts = (document[name] for name in ("semantic", "operation", "artifacts"))
    if (not isinstance(semantic, dict) or semantic.get("registration_sha256") != registration_sha
            or not isinstance(operation, dict) or operation.get("run_id") != run_id
            or not isinstance(artifacts, dict)):
        raise ResearchError("report_integrity")
    return len(canonical_json(document)) + sum(entry["size"] for entry in artifacts.values())


def read_verified_artifact(
    out: Path, manifest: Mapping[str, object], name: str, *, expected_sha256: str, max_bytes: int,
) -> bytes:
    """Read a bounded artifact and recheck the exact bytes presented to the caller."""
    try:
        inventory = manifest["artifacts"]
        if not isinstance(inventory, dict) or not _NAME.fullmatch(name):
            raise ResearchError("report_integrity")
        item = inventory[name]
        size = item["size"]
        path = out / name
        info = _safe_stat(path)
        if (type(size) is not int or not 0 <= size <= max_bytes or item["sha256"] != expected_sha256
                or info.st_size != size):
            raise ResearchError("report_integrity")
        with _open_checked(path, info) as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or digest(raw) != expected_sha256:
            raise ResearchError("report_integrity")
        return raw
    except (OSError, ValueError, TypeError, KeyError):
        raise ResearchError("report_integrity") from None
