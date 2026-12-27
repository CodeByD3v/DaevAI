"""Resolve a bounded source revision chain after authorization and clock filtering."""

from __future__ import annotations

from typing import TYPE_CHECKING

from research.contracts import ResearchError

if TYPE_CHECKING:
    from research.datasets import Scalar, SourceRow

_MAX_IDENTITIES = 4


def _proof(row: SourceRow) -> tuple[int, str, int, int, str]:
    assert row.available_ms is not None
    return row.available_ms, row.record_id, row.observed_ms or 0, row.received_ms or 0, row.availability_ref or ""


class RevisionChain:
    """Retain up to four proved identities, including aliases named by revisions."""

    def __init__(self) -> None:
        self.identities: dict[str, SourceRow] = {}
        self.conflict = False
        self.overflow = False

    def add(self, row: SourceRow, cutoff: int | None = None) -> None:
        if row.available_ms is None or (cutoff is not None and row.available_ms > cutoff) or self.overflow:
            return
        old = self.identities.get(row.record_id)
        if old is None:
            if len(self.identities) == _MAX_IDENTITIES:
                self.overflow = True
                return
        elif row.payload != old.payload:
            self.conflict = True
            return
        elif _proof(old) <= _proof(row):
            return
        self.identities[row.record_id] = row

    def select(self) -> SourceRow | None:
        if self.overflow:
            raise ResearchError("execution_revision_limit")
        if self.conflict:
            raise ResearchError("execution_conflict")
        candidates: dict[tuple[Scalar, ...], SourceRow] = {}
        for row in self.identities.values():
            equivalent = candidates.get(row.payload)
            if equivalent is None or _proof(row) < _proof(equivalent):
                candidates[row.payload] = row
        if not candidates:
            return None
        parents: dict[tuple[Scalar, ...], tuple[Scalar, ...]] = {}
        for payload, row in candidates.items():
            parent_id = payload[-2]
            if parent_id is None:
                continue
            parent = self.identities.get(parent_id) if isinstance(parent_id, str) else None
            if parent is None or parent.payload == payload or _proof(parent)[0] > _proof(row)[0]:
                raise ResearchError("execution_conflict")
            parents[payload] = parent.payload
        heads = candidates.keys() - parents.values()
        if len(heads) != 1:
            raise ResearchError("execution_conflict")
        selected, = heads
        cursor = selected
        for _ in range(len(candidates) - 1):
            previous = parents.get(cursor)
            if previous is None:
                raise ResearchError("execution_conflict")
            cursor = previous
        if cursor in parents:
            raise ResearchError("execution_conflict")
        return candidates[selected]
