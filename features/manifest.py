"""Canonical serialization of static configuration and admitted observations."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from math import isfinite

from features.contracts import (
    DatasetScope,
    Dependency,
    FeatureSnapshot,
    FeatureSnapshotRejected,
    Observation,
)
from features.registry import (
    FEATURE_NAMES,
    FEATURE_SET_VERSION,
    REGISTRY,
    TIMEFRAMES,
    FeatureProfile,
    Parameters,
)

_ENCODER = json.JSONEncoder(sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def canonical_bytes(value: object) -> bytes:
    return _ENCODER.encode(value).encode()


def fingerprint(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def scope_sha256(scope: DatasetScope) -> str:
    body = asdict(scope)
    body["markets"] = sorted(scope.markets)
    body["protected_intervals"] = sorted(scope.protected_intervals)
    return fingerprint(canonical_bytes(body))


def feature_manifest(profile: FeatureProfile, parameters: Parameters, *, prospective: bool = False) -> bytes:
    evidence_classes = ("synthetic", "qualified_development", "exploratory_development")
    return canonical_bytes({
        "schema_version": 2 if prospective else 1, "feature_set_version": FEATURE_SET_VERSION, "registry": REGISTRY,
        "parameters": asdict(parameters), "profile": asdict(profile), "timeframes": TIMEFRAMES,
        "availability_policy": "consumer_visible_sealed.v1", "quality_policy": "complete_closed.v1",
        "numeric_policy": "binary64_exact_volume.v1",
        "evidence_classes": (*evidence_classes, "qualified_prospective") if prospective else evidence_classes,
    })


@dataclass(frozen=True, slots=True)
class BoundManifest:
    profile: FeatureProfile
    parameters: Parameters
    prospective: bool = False
    sha256: str = field(init=False)
    required_indices: tuple[int, ...] = field(init=False)

    def __post_init__(self) -> None:
        if type(self.profile.require_lifetime) is not bool:
            raise FeatureSnapshotRejected("invalid_snapshot_mask")
        object.__setattr__(self, "sha256",
                           fingerprint(feature_manifest(self.profile, self.parameters, prospective=self.prospective)))
        object.__setattr__(self, "required_indices", tuple(FEATURE_NAMES.index(name) for name in self.profile.required))

    def missing(self, reasons: tuple[str | None, ...], lifetime: Dependency | None) -> tuple[str, ...]:
        missing = tuple(FEATURE_NAMES[index] for index in self.required_indices if reasons[index] is not None)
        if self.profile.require_lifetime and lifetime is None:
            return (*missing, "lifetime_unverified")
        return missing


def _availability(dependency: Dependency, family: str, decision: int) -> int:
    if (type(dependency) is not Dependency or dependency.family != family
            or type(dependency.first_event_ms) is not int or type(dependency.last_event_ms) is not int
            or type(dependency.max_available_ms) is not int or type(dependency.sample_count) is not int
            or not 0 <= dependency.first_event_ms <= dependency.last_event_ms <= dependency.max_available_ms
            or dependency.sample_count < 0):
        raise FeatureSnapshotRejected("invalid_snapshot_dependency")
    if dependency.max_available_ms > decision:
        raise FeatureSnapshotRejected("future_snapshot_dependency")
    return dependency.max_available_ms


def _validate_snapshot(snapshot: FeatureSnapshot) -> None:
    if snapshot.feature_set_version != FEATURE_SET_VERSION:
        raise FeatureSnapshotRejected("unsupported_feature_version")
    decision = snapshot.decision_ms
    maximum = snapshot.max_available_ms
    if type(decision) is not int or decision < 0 or (maximum is not None and type(maximum) is not int):
        raise FeatureSnapshotRejected("invalid_snapshot_dependency")
    if maximum is not None and maximum > decision:
        raise FeatureSnapshotRejected("future_snapshot_dependency")
    values, reasons, inputs = snapshot.values, snapshot.reasons, snapshot.input_provenance
    size = len(FEATURE_NAMES)
    if (type(values) is not tuple or type(reasons) is not tuple or type(inputs) is not tuple
            or not len(values) == len(reasons) == len(inputs) == size):
        raise FeatureSnapshotRejected("invalid_snapshot_registry_shape")
    actual = -1
    previous = None
    for index, (value, reason, dep) in enumerate(zip(values, reasons, inputs, strict=True)):
        if (value is None and (not reason or type(reason) is not str)
                or value is not None and (reason is not None or type(value) is not float or not isfinite(value))):
            raise FeatureSnapshotRejected("invalid_snapshot_value_status")
        if dep is not None and (dep is not previous or index == size - 1):
            available = _availability(dep, "funding" if index == size - 1 else "candle", decision)
            actual = max(actual, available)
        previous = dep
    lifetime = snapshot.eligibility_provenance
    if lifetime is not None:
        actual = max(actual, _availability(lifetime, "lifetime", decision))
    if maximum != (actual if actual >= 0 else None):
        raise FeatureSnapshotRejected("snapshot_availability_mismatch")
    manifest = snapshot.bound_manifest
    if (type(manifest) is not BoundManifest or manifest.sha256 != snapshot.manifest_sha256
            or manifest.prospective != (snapshot.evidence_class == "qualified_prospective")):
        raise FeatureSnapshotRejected("feature_manifest_mismatch")
    if (type(snapshot.quality_flags) is not tuple or snapshot.required_missing != manifest.missing(reasons, lifetime)
            or ("lifetime_unverified" in snapshot.quality_flags) != (lifetime is None)):
        raise FeatureSnapshotRejected("invalid_snapshot_mask")


def snapshot_bytes(snapshot: FeatureSnapshot) -> bytes:
    _validate_snapshot(snapshot)
    return canonical_bytes({
        "schema_version": 1, "symbol": snapshot.symbol, "timeframe": snapshot.timeframe,
        "network": snapshot.network, "decision_ms": snapshot.decision_ms,
        "feature_set_version": snapshot.feature_set_version, "manifest_sha256": snapshot.manifest_sha256,
        "dataset_scope_sha256": snapshot.dataset_scope_sha256, "evidence_class": snapshot.evidence_class,
        "values": tuple(0.0 if value == 0 else value for value in snapshot.values), "status": snapshot.status,
        "reasons": snapshot.reasons, "input_provenance": snapshot.input_provenance,
        "eligibility_provenance": snapshot.eligibility_provenance,
        "max_available_ms": snapshot.max_available_ms, "quality_flags": snapshot.quality_flags,
        "required_missing": snapshot.required_missing,
    })


def finite_field(value: object) -> float | None:
    if type(value) is float:
        return (value or 0.0) if isfinite(value) else None
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return (number or 0.0) if isfinite(number) else None


def evidence_commitment(previous: str, record: Observation, payload: tuple[object, ...]) -> str:
    e = record.evidence
    return fingerprint(canonical_bytes((
        previous, e.record_id, e.event_ms, e.observed_ms, e.available_ms, e.availability_ref, payload,
    )))
