"""Private bounded index of availability-ordered references into verified shards."""

from __future__ import annotations

import sqlite3
from collections import OrderedDict
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO, Literal, Self, cast

from features.contracts import (
    CandleObservation,
    Evidence,
    FundingObservation,
    LifetimeObservation,
    Observation,
    ReadWindow,
)
from research.contracts import (
    BAR_MS,
    MAX_RECORD_BYTES,
    MAX_RECORDS,
    Family,
    ResearchError,
)
from research.datasets import SourceRow, VerifiedSnapshot
from research.limits import REPLAY_RSS, REPLAY_SECONDS, WorkerGuard
from strategy.base import Bar

_INDEX_BYTES = 512 << 20
_FEATURE_FAMILIES: frozenset[Family] = frozenset(("trade", "lifetime", "funding"))


def _event(row: SourceRow) -> int:
    if row.family == "trade":
        return row.event_ms + BAR_MS
    if row.family == "funding":
        return int(str(row.payload[5]))
    return row.event_ms


class AvailabilityIndex:
    def __init__(self, snapshot: VerifiedSnapshot, private_root: Path) -> None:
        self.snapshot = snapshot
        self._directory = TemporaryDirectory(prefix="availability-", dir=private_root)
        self._db = sqlite3.connect(Path(self._directory.name) / "index.sqlite")
        self._files: OrderedDict[int, BinaryIO] = OrderedDict()
        self._guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
        try:
            self._db.execute("PRAGMA journal_mode=OFF")
            self._db.execute("PRAGMA temp_store=MEMORY")
            page_size, = self._db.execute("PRAGMA page_size").fetchone()
            limit = _INDEX_BYTES if snapshot.index_bytes is None else min(_INDEX_BYTES, snapshot.index_bytes)
            if limit < 2 * page_size:
                raise ResearchError("availability_index_limit")
            self._db.execute(f"PRAGMA max_page_count={limit // page_size}")
            self._db.execute("CREATE TABLE positions (market TEXT, family TEXT, available INTEGER, record TEXT,"
                             " event INTEGER, shard INTEGER, offset INTEGER,"
                             " PRIMARY KEY(market,family,available,record,event,shard,offset)) WITHOUT ROWID")
            self._db.executemany("INSERT INTO positions VALUES (?, ?, ?, ?, ?, ?, ?)", self._positions())
            self._db.commit()
            self._guard.check()
        except BaseException as error:
            self.close()
            if isinstance(error, sqlite3.Error):
                raise ResearchError("availability_index_failed") from None
            raise

    def _positions(self) -> Iterator[tuple[str, str, int, str, int, int, int]]:
        for count, (index, offset, row) in enumerate(self.snapshot.references(_FEATURE_FAMILIES), 1):
            if count % 4096 == 0:
                self._guard.check()
            if count > MAX_RECORDS:
                raise ResearchError("availability_index_limit")
            if row.available_ms is not None:
                family = "candle" if row.family == "trade" else row.family
                event = row.event_ms if family == "candle" else _event(row)
                yield row.symbol, family, row.available_ms, row.record_id, event, index, offset

    @property
    def size_bytes(self) -> int:
        return (Path(self._directory.name) / "index.sqlite").stat().st_size

    def _file(self, index: int) -> BinaryIO:
        existing = self._files.pop(index, None)
        if existing is None:
            if len(self._files) == 32:
                self._files.popitem(last=False)[1].close()
            existing = self.snapshot.reference_reader(index)
        self._files[index] = existing
        return existing

    def rows(self, window: ReadWindow, scope_sha: str, *, funding_not_before: int | None = None) -> Iterator[Observation]:
        self.snapshot.lease.require_payload()
        source = self.snapshot.manifest.source
        floor = funding_not_before if window.stream.family == "funding" else None
        start_ms = window.start_ms if floor is None else max(window.start_ms, floor)
        if start_ms >= window.end_ms:
            return
        query = self._db.execute(
            "SELECT available, record, event, shard, offset FROM positions"
            " WHERE market=? AND family=? AND event>=? AND event<?"
            " ORDER BY available, record, event, shard, offset",
            (window.stream.market.symbol, window.stream.family, start_ms, window.end_ms),
        )
        try:
            for available, identity, event, index, offset in query:
                if type(index) is not int or not 0 <= index < len(self.snapshot.manifest.shards):
                    raise ResearchError("invalid_availability_index")
                shard = self.snapshot.manifest.shards[index]
                if not 0 <= offset < shard.size:
                    raise ResearchError("invalid_availability_index")
                self.snapshot.lease.require_payload()
                stream = self._file(index)
                stream.seek(offset)
                row = self.snapshot.decode_reference(index, stream.readline(MAX_RECORD_BYTES + 1))
                key_event = row.event_ms if row.family == "trade" else _event(row)
                family = "candle" if row.family == "trade" else row.family
                if (row.symbol, family, row.available_ms, row.record_id, key_event) != (
                    window.stream.market.symbol, window.stream.family, available, identity, event,
                ):
                    raise ResearchError("invalid_availability_index")
                if floor is not None and row.event_ms < floor:
                    continue
                evidence = Evidence(scope_sha, source.network, source.name, window.stream.market, identity,
                                    _event(row), row.observed_ms, row.available_ms, row.availability_ref)
                yield _observation(row, evidence)
        finally:
            query.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        for file in self._files.values():
            file.close()
        self._db.close()
        self._directory.cleanup()


def _observation(row: SourceRow, evidence: Evidence) -> Observation:
    payload = row.payload
    previous = None if payload[-2] is None else str(payload[-2])
    if row.family == "trade":
        opening, high, low, close, volume = [float(str(value)) for value in payload[:5]]
        buy = None if payload[6] is None else float(str(payload[6]))
        return CandleObservation(evidence, Bar(row.event_ms, opening, high, low, close, volume, buy),
                                 str(payload[9]), str(payload[12]), bool(payload[13]), previous)
    if row.family == "lifetime":
        listed = None if payload[0] is None else int(str(payload[0]))
        until = None if payload[1] is None else int(str(payload[1]))
        return LifetimeObservation(evidence, str(payload[2]), listed, until)
    if row.kind not in ("schedule", "regular", "special", "conflict"):
        raise ResearchError("invalid_funding_evidence")
    until = None if payload[4] is None else int(str(payload[4]))
    kind = cast(Literal["schedule", "regular", "special", "conflict"], row.kind)
    return FundingObservation(evidence, row.event_ms, kind,
                              None if payload[0] is None else float(str(payload[0])),
                              str(payload[3]), previous, until)
