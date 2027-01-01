"""Source-pinned deterministic fit/calibrate fixture for the registered research runner."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Literal

from research.contracts import BAR_MS, Contract, Hash, ResearchError, Span
from research.folds import IndexedLabel
from research.limits import REPLAY_RSS, REPLAY_SECONDS, WorkerGuard
from research.manifest import canonical_json, digest
from research.replay import SealedDecisionInput


class CandidateRegistration(Contract):
    method: Literal["synthetic-parity-fit.v1"]
    source_sha256: Hash


def candidate_code_identity() -> str:
    return digest(Path(__file__).read_bytes())


@dataclass(frozen=True, slots=True)
class FitEvidence:
    samples: int
    exclusions: tuple[tuple[str, int], ...]
    parity_votes: tuple[int, int]
    cohort_sha256: str


@dataclass(frozen=True, slots=True)
class FittedCandidate:
    source_sha256: str
    selection_parity: int
    enabled: bool
    training: FitEvidence
    calibration: FitEvidence | None

    @property
    def commitment(self) -> str:
        return digest(canonical_json(asdict(self)))


def fit_phase(
    seals: Iterable[SealedDecisionInput], labels: Iterable[IndexedLabel], span: Span,
) -> FitEvidence:
    """Perform real fixture fitting from admitted, immutable labels and P1-C seals."""
    eligible = {(label.decision_ms, label.symbol): label for label in labels}
    exclusions = {"required_features_unavailable": 0, "decision_candle_unavailable": 0, "label_unavailable": 0,
                  "label_payoff_unavailable": 0}
    votes = [0, 0]
    count = 0
    commitment = sha256()
    guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
    for index, decision in enumerate(seals):
        if index % 128 == 0:
            guard.check()
        if not span.start <= decision.cutoff_ms < span.end:
            continue
        label = eligible.pop((decision.cutoff_ms, decision.symbol), None)
        if label is None:
            continue
        if decision.candle is None:
            exclusions["decision_candle_unavailable"] += 1
            continue
        if decision.snapshot.abstain:
            exclusions["required_features_unavailable"] += 1
            continue
        if label.net_r is None and label.outcome != "timeout":
            exclusions["label_payoff_unavailable"] += 1
            continue
        payoff = -1.0 if label.outcome == "timeout" else label.net_r
        assert payoff is not None
        votes[(decision.cutoff_ms // BAR_MS) % 2] += int(payoff > 0) - int(payoff < 0)
        count += 1
        commitment.update(canonical_json((decision.cutoff_ms, decision.symbol, decision.candle.evidence.record_id,
                                           decision.snapshot.snapshot_sha256, label.sha256)) + b"\n")
    guard.check()
    exclusions["label_unavailable"] = len(eligible)
    return FitEvidence(count, tuple(exclusions.items()), (votes[0], votes[1]), commitment.hexdigest())


def bind_fit(
    candidate: CandidateRegistration, training: FitEvidence, calibration: FitEvidence | None,
) -> FittedCandidate:
    if training.samples == 0 or calibration is not None and calibration.samples == 0:
        raise ResearchError("insufficient_candidate_fit")
    parity = int(training.parity_votes[1] > training.parity_votes[0])
    enabled = calibration is None or calibration.parity_votes[parity] >= 0
    return FittedCandidate(candidate.source_sha256, parity, enabled, training, calibration)
