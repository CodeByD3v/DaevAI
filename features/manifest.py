"""Canonical serialization of static configuration and admitted observations."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from math import isfinite

from features.contracts import (
    DatasetScope,
    FeatureSnapshot,
    FeatureSnapshotRejected,
    Observation,
)
from features.registry import (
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


def feature_manifest(profile: FeatureProfile, parameters: Parameters) -> bytes:
    return canonical_bytes({
        "schema_version": 1, "feature_set_version": FEATURE_SET_VERSION, "registry": REGISTRY,
        "parameters": asdict(parameters), "profile": asdict(profile), "timeframes": TIMEFRAMES,
        "availability_policy": "consumer_visible_sealed.v1", "quality_policy": "complete_closed.v1",
        "numeric_policy": "binary64_exact_volume.v1",
        "evidence_classes": ("synthetic", "qualified_development", "exploratory_development"),
    })


def snapshot_bytes(snapshot: FeatureSnapshot) -> bytes:
    if snapshot.feature_set_version != FEATURE_SET_VERSION:
        raise FeatureSnapshotRejected("unsupported_feature_version")
    if snapshot.max_available_ms is not None and snapshot.max_available_ms > snapshot.decision_ms:
        raise FeatureSnapshotRejected("future_snapshot_dependency")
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
