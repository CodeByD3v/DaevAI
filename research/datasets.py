"""Bounded, manifest-last retention of authorized normalized research rows."""

from __future__ import annotations

import asyncio
import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import sys
from collections.abc import AsyncIterator, Callable, Generator, Iterator, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    ExitStack,
    asynccontextmanager,
    closing,
    contextmanager,
)
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from heapq import merge
from itertools import groupby
from math import isfinite
from operator import itemgetter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import BinaryIO, Protocol, Self, TypeAlias, cast
from uuid import uuid4

from research.access import InputCounters, InputTracker, ReadLease, utc_ms
from research.contracts import (
    BAR_MS,
    DAY_MS,
    MAX_MANIFEST_BYTES,
    MAX_RECORD_BYTES,
    MAX_RECORDS,
    MAX_SHARD_BYTES,
    MAX_SHARD_RECORDS,
    MAX_SNAPSHOT_BYTES,
    Family,
    FamilyDictionary,
    ReadWindow,
    ResearchError,
    Shard,
    SnapshotManifest,
    SnapshotRef,
    SourceContractViolation,
    SourceIdentity,
    SourceRecordRejection,
    Span,
)
from research.coverage import COVERAGE_SCHEMA, CoverageBuilder, WindowCoverage
from research.limits import REPLAY_RSS, REPLAY_SECONDS, WorkerGuard
from research.manifest import canonical_json, decode, digest
from research.registry import Registry

_BUCKET_MS = 7 * DAY_MS
_EXPORT_SECONDS = 180
# The approved 1 GiB decoded-byte ceiling is independent of the retained quota.
_DECODED_BYTES = MAX_SNAPSHOT_BYTES
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
_ACQUISITION_ID = re.compile(r"^[0-9a-f]{32}$")
_KINDS: dict[Family, tuple[str, ...]] = {
    "lifetime": ("listing", "delivery", "generation"),
    "trade": ("candle",),
    "mark": ("candle",),
    "funding": ("schedule", "regular", "conflict", "special"),
    "quality": ("gap", "quality"),
    "metadata": ("instrument",),
    "labels": ("outcome",),
}
# Field declarations are positional after the eight v1 envelope values.
# d = finite decimal/float, i = nonnegative integer, s = bounded string, b = bool.
_PAYLOAD: dict[Family, tuple[str, ...]] = {
    "trade": ("d", "d", "d", "d", "d", "d", "d?", "d?", "i", "s", "i?", "i?", "s", "b", "s?", "s?"),
    "mark": ("d", "d", "d", "d", "s", "s?", "s?"),
    # Funding is keyed by due time; its attestation may be known before that event.
    "funding": ("d?", "d?", "s?", "s", "i?", "i", "s?", "s?"),
    "lifetime": ("i?", "i?", "s", "s", "s?", "s?"),
    "quality": ("i?", "s", "s", "s?", "s?"),
    "metadata": ("s", "s", "s", "s?", "s?"),
    "labels": ("i", "i?", "s", "d?", "s?", "s?"),
}
Scalar: TypeAlias = int | float | str | bool | None


def _text(value: object) -> bool:
    return isinstance(value, str) and 0 < len(value) <= 256 and value.isprintable()


def _stamp(value: object) -> bool:
    return type(value) is int and 0 <= value < (1 << 63)


def _number(value: object) -> bool:
    if type(value) in (int, float):
        try:
            return isfinite(cast(float, value))
        except OverflowError:
            return False
    if isinstance(value, str) and 0 < len(value) <= 80 and re.fullmatch(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?", value):
        try:
            return isfinite(float(Decimal(value)))
        except (ValueError, InvalidOperation, OverflowError):
            return False
    return False


def _optional(check: Callable[[object], bool]) -> Callable[[object], bool]:
    return lambda value: value is None or check(value)


_FIELD_CHECKS = {"d": _number, "i": _stamp, "s": _text, "b": lambda item: type(item) is bool}
_PAYLOAD_CHECKS = {family: tuple(_optional(_FIELD_CHECKS[kind[0]]) if kind.endswith("?") else _FIELD_CHECKS[kind]
                                for kind in fields) for family, fields in _PAYLOAD.items()}


@dataclass(frozen=True, slots=True)
class SourceRow:
    family: Family
    symbol: str
    event_ms: int
    kind: str
    record_id: str
    observed_ms: int | None
    received_ms: int | None
    available_ms: int | None
    availability_ref: str | None
    payload: tuple[Scalar, ...]

    def verify(self, window: ReadWindow, markets: dict[str, int]) -> None:
        self.verify_scope(window, markets)
        self._verify_payload()

    def _verify_payload(self) -> None:
        bar = self.family in ("trade", "mark")
        attested = self.event_ms + (BAR_MS if bar else 0)
        if self.family == "funding":
            attested = cast(int, self.payload[5])
        observed, received, available = self.observed_ms, self.received_ms, self.available_ms
        if (self.kind not in _KINDS[self.family] or not _text(self.record_id)
                or (self.availability_ref is not None and not _text(self.availability_ref))
                or observed is None or received is None or not attested <= observed <= received
                or (available is not None and (received > available or not self.availability_ref))):
            raise ResearchError("invalid_record")
        checks = _PAYLOAD_CHECKS[self.family]
        if (len(checks) != len(self.payload) or not all(
                check(value) for check, value in zip(checks, self.payload, strict=True))
                or (available is None and self.payload[-1] is None)):
            raise ResearchError("invalid_record")

    def verify_scope(
        self, window: ReadWindow, markets: dict[str, int], *, funding_attestation: int | None = None,
    ) -> None:
        if (self.family != window.family or type(self.symbol) is not str or self.symbol not in markets
                or not _stamp(self.event_ms)
                or not window.event.start <= self.event_ms < window.event.end):
            raise SourceContractViolation("source_outside_read_window")
        bar = self.family in ("trade", "mark")
        if bar and (self.event_ms % BAR_MS or self.event_ms + BAR_MS > window.event.end):
            raise SourceContractViolation("source_outside_read_window")
        if self.observed_ms is None or self.received_ms is None:
            raise SourceContractViolation("source_version_unproved")
        clocks = (self.observed_ms, self.received_ms, self.available_ms)
        for stamp in clocks:
            if stamp is not None and (not _stamp(stamp) or not window.evidence.start <= stamp < window.evidence.end):
                raise SourceContractViolation("source_outside_read_window")
        if self.family == "funding":
            if funding_attestation is None and (type(self.payload) is not tuple or len(self.payload) < 6):
                raise SourceContractViolation("source_version_unproved")
            event = self.payload[5] if funding_attestation is None else funding_attestation
            if (type(event) is not int or not window.evidence.start <= event < window.evidence.end
                    or self.kind == "regular" and event != self.event_ms):
                raise SourceContractViolation("source_outside_read_window")

    def encode(self, market_id: int) -> bytes:
        line = canonical_json({"v": (
            market_id, self.event_ms, _KINDS[self.family].index(self.kind), self.record_id,
            self.observed_ms, self.received_ms, self.available_ms, self.availability_ref, *self.payload,
        )}) + b"\n"
        if len(line) > MAX_RECORD_BYTES:
            raise ResearchError("record_size_limit")
        return line

    def sort_prefix(self) -> tuple[int, bytes, str, int, bytes]:
        return (self.event_ms, self.symbol.encode(), self.kind, -1 if self.available_ms is None else self.available_ms,
                self.record_id.encode())


class _Ordering:
    """Full canonical bytes break ties only when the indexed columns tie."""

    def __init__(self) -> None:
        self.prefix: tuple[int, bytes, str, int, bytes] | None = None
        self.item: SourceRow | None = None
        self.line = b""

    def offer(self, row: SourceRow, line: bytes, reason: str) -> bool:
        prefix = row.sort_prefix()
        if self.prefix is not None:
            if prefix < self.prefix:
                raise ResearchError(reason)
            if prefix == self.prefix:
                if line == self.line:
                    return False
                assert self.item is not None
                if (canonical_json(row.payload), line) < (canonical_json(self.item.payload), self.line):
                    raise ResearchError(reason)
        self.prefix, self.item, self.line = prefix, row, line
        return True


def _decode_row(raw: bytes, window: ReadWindow, markets: tuple[str, ...], ids: dict[str, int]) -> SourceRow:
    try:
        obj = json.loads(raw)
        values = obj["v"]
        market_id, ms, kind_id, record, observed, received, available, ref, *payload = values
        kinds = _KINDS[window.family]
        if (type(market_id) is not int or not 0 <= market_id < len(markets)
                or type(kind_id) is not int or not 0 <= kind_id < len(kinds)):
            raise ValueError("invalid dictionary index")
        item = SourceRow(window.family, markets[market_id], ms, kinds[kind_id], record,
                         observed, received, available, ref, tuple(payload))
        item.verify(window, ids)
        if item.encode(market_id) != raw:
            raise ValueError("noncanonical")
        return item
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        raise ResearchError("snapshot_integrity") from None


class SourceSession(Protocol):
    def rows(self, window: ReadWindow) -> AsyncIterator[SourceRow]: ...


class SnapshotSource(Protocol):
    @property
    def identity(self) -> SourceIdentity: ...

    def open(self, lease: ReadLease) -> AbstractAsyncContextManager[SourceSession]: ...


def _safe_stat(path: Path, *, directory: bool = False) -> os.stat_result:
    info = path.lstat()
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    if (reparse or (directory and not stat.S_ISDIR(info.st_mode))
            or (not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
        raise ResearchError("snapshot_integrity")
    return info


@contextmanager
def _open_checked(path: Path, info: os.stat_result) -> Iterator[BinaryIO]:
    """Open the checked object and confirm its identity before reading bytes."""
    parent = _safe_stat(path.parent, directory=True)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        opened = os.fstat(source.fileno())
        current_parent = _safe_stat(path.parent, directory=True)
        current = _safe_stat(path)
        if (not opened.st_ino or not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or not os.path.samestat(info, opened) or not os.path.samestat(info, current)
                or not os.path.samestat(parent, current_parent)
                or info.st_size != opened.st_size):
            raise ResearchError("snapshot_integrity")
        yield source


def _write(path: Path, data: bytes) -> None:
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())


def _promote(staging: Path, destination: Path) -> None:
    """Atomically move an entire bundle namespace without replacing a destination."""
    if os.name == "nt":
        staging.rename(destination)
        return
    if sys.platform != "linux":
        raise ResearchError("snapshot_promotion_unsupported")
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise ResearchError("snapshot_promotion_unsupported")
    rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    # AT_FDCWD and RENAME_NOREPLACE, with absolute source and destination.
    if rename(-100, os.fsencode(staging), -100, os.fsencode(destination), 1) != 0:
        error = ctypes.get_errno()
        if error in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise ResearchError("snapshot_promotion_unsupported")
        raise OSError(error, os.strerror(error))
    _flush_directory(destination.parent)
    if staging.parent != destination.parent:
        _flush_directory(staging.parent)


def _flush_directory(path: Path) -> None:
    if sys.platform != "linux":
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read_lines(
    path: Path, window: ReadWindow, markets: tuple[str, ...], *, check: Callable[[], None] | None = None,
) -> Iterator[SourceRow]:
    ids = {market: index for index, market in enumerate(markets)}
    ordering = _Ordering()
    with path.open("rb") as stream:
        while True:
            if check is not None:
                check()
            raw = stream.readline(MAX_RECORD_BYTES + 1)
            if not raw:
                return
            if len(raw) > MAX_RECORD_BYTES:
                raise ResearchError("snapshot_integrity")
            row = _decode_row(raw, window, markets, ids)
            if not ordering.offer(row, raw, "snapshot_integrity"):
                raise ResearchError("snapshot_integrity")
            yield row


def _window_key(window: ReadWindow) -> tuple[int, int, int, int, int]:
    return (tuple(_KINDS).index(window.family), window.event.start, window.event.end,
            window.evidence.start, window.evidence.end)


def _window_groups(windows: tuple[ReadWindow, ...]) -> Iterator[tuple[int, int, ReadWindow]]:
    """Group overlapping event windows; retain the original physical envelopes."""
    start = 0
    while start < len(windows):
        first = windows[start]
        end, right = start + 1, first.event.end
        while end < len(windows) and windows[end].family == first.family and windows[end].event.start < right:
            right = max(right, windows[end].event.end)
            end += 1
        yield start, end, first.model_copy(update={"event": Span(start=first.event.start, end=right)})
        start = end


def _segment_rows(
    directory: Path, shards: Sequence[Shard], markets: tuple[str, ...], lease: ReadLease,
) -> Generator[SourceRow, None, None]:
    for shard in shards:
        lease.require_window(shard.window)
        yield from _read_lines(directory / shard.name, shard.window, markets, check=lease.require_payload)


def _merged_rows(
    directory: Path, shards: Sequence[Shard], markets: tuple[str, ...], lease: ReadLease,
) -> Generator[SourceRow, None, None]:
    groups = tuple(tuple(group) for _, group in groupby(shards, key=lambda shard: shard.segment))
    if len(groups) <= 1:
        yield from _segment_rows(directory, shards, markets, lease)
        return

    ids = {market: index for index, market in enumerate(markets)}

    def keyed(rows: Iterator[SourceRow]) -> Iterator[tuple[tuple[object, ...], SourceRow]]:
        previous: tuple[tuple[int, bytes, str, int, bytes], bytes, bytes] | None = None
        for row in rows:
            key = row.sort_prefix(), canonical_json(row.payload), row.encode(ids[row.symbol])
            if previous is not None and key < previous:
                raise ResearchError("snapshot_integrity")
            previous = key
            yield key, row

    with ExitStack() as stack:
        streams = [keyed(stack.enter_context(closing(_segment_rows(directory, group, markets, lease))))
                   for group in groups]
        prior = None
        for key, row in merge(*streams, key=itemgetter(0)):
            if key != prior:
                lease.require_payload()
                yield row
                prior = key


class _ShardWriter:
    def __init__(
        self, directory: Path, limit: int, deadline: float, tracker: InputTracker,
        *, checkpoint: Callable[[], None] | None = None,
    ) -> None:
        self.directory = directory
        self.limit = limit
        self.deadline = deadline
        self.shards: list[Shard] = []
        self.total_rows = 0
        self.total_bytes = 0
        self.received = 0
        self.decoded = 0
        self.tracker = tracker
        self.checkpoint = checkpoint
        self.guard = WorkerGuard(_EXPORT_SECONDS, REPLAY_RSS)
        self.file: BinaryIO | None = None
        self._hash = hashlib.sha256()
        self._rows = self._size = self._first = self._last = 0

    def finish(self, segment: int, bucket: int, part: int, window: ReadWindow) -> None:
        if self.file is None:
            return
        self.file.flush()
        os.fsync(self.file.fileno())
        self.file.close()
        self.file = None
        span = Span(start=max(window.event.start, bucket * _BUCKET_MS),
                    end=min(window.event.end, (bucket + 1) * _BUCKET_MS))
        footprint = ReadWindow(family=window.family, event=span, evidence=window.evidence)
        self.shards.append(Shard(
            name=f"shard-{len(self.shards):06d}.jsonl", segment=segment, bucket=bucket, part=part,
            window=footprint, rows=self._rows, size=self._size, low_event_ms=self._first,
            high_event_ms=self._last, sha256_hex=self._hash.hexdigest(),
        ))
        if self.checkpoint is not None:
            self.checkpoint()

    async def consume(
        self, lease: ReadLease, source: SourceSession, segment: int, window: ReadWindow, ids: dict[str, int],
        coverage: WindowCoverage | None,
    ) -> None:
        lease.require_window(window)
        counts = self.tracker.families.setdefault(window.family, InputCounters())
        ordering = _Ordering()
        bucket = part = 0
        prefix_order_only = getattr(source, "prefix_order_only", False)
        group_prefix: tuple[int, bytes, str, int, bytes] | None = None
        ties: dict[bytes, SourceRow] = {}

        def retain(row: SourceRow, line: bytes) -> None:
            nonlocal bucket, part
            if not ordering.offer(row, line, "source_order"):
                counts.duplicate_records += 1
                return
            next_bucket = row.event_ms // _BUCKET_MS
            if (self.file is None or bucket != next_bucket or self._size + len(line) > MAX_SHARD_BYTES
                    or self._rows == MAX_SHARD_RECORDS):
                self.finish(segment, bucket, part, window)
                part = part + 1 if self._rows and bucket == next_bucket else 0
                bucket = next_bucket
                self.file = (self.directory / f"shard-{len(self.shards):06d}.jsonl").open("xb")
                self._rows, self._size, self._first = 0, 0, row.event_ms
                self._hash = hashlib.sha256()
            self.total_rows += 1
            self.total_bytes += len(line)
            if self.total_rows > MAX_RECORDS or self.total_bytes > self.limit:
                raise ResearchError("snapshot_size_limit")
            self._hash.update(line)
            self.file.write(line)
            counts.retained_records += 1
            counts.retained_bytes += len(line)
            self._rows += 1
            self._size += len(line)
            self._last = row.event_ms
            if coverage is not None:
                coverage.consume(row)

        def flush_ties() -> None:
            if len(ties) > 1:
                # SQL's JSONB/number ordering does not define canonical byte order.
                for line, row in sorted(ties.items(), key=lambda item: (canonical_json(item[1].payload), item[0])):
                    retain(row, line)
            elif ties:
                line, row = next(iter(ties.items()))
                retain(row, line)
            ties.clear()

        try:
            rows = aiter(source.rows(window))
            while True:
                try:
                    row = await anext(rows)
                except StopAsyncIteration:
                    break
                except (SourceContractViolation, SourceRecordRejection) as error:
                    counts.received_records += 1
                    counts.rejected_records += 1
                    if isinstance(error, SourceContractViolation):
                        self.tracker.violation = error.reason
                    raise
                except ResearchError as error:
                    if error.reason in {"source_read_failed", "invalid_source_record", "statement_timeout",
                                        "source_cursor_in_use", "scope_denied", "freeze_required"}:
                        raise ResearchError(error.reason) from None
                    raise ResearchError("source_read_failed") from None
                except Exception:  # noqa: BLE001 - do not surface a provider's exception payload
                    raise ResearchError("source_read_failed") from None
                counts.received_records += 1
                self.received += 1
                if monotonic() > self.deadline:
                    raise ResearchError("snapshot_timeout")
                if self.received % 4096 == 0:
                    self.guard.check()
                try:
                    if type(row) is not SourceRow:
                        raise SourceContractViolation("source_version_unproved")
                    row.verify_scope(window, ids)
                    if self.received > MAX_RECORDS:
                        raise ResearchError("decoded_rows_limit")
                    row._verify_payload()
                    counts.validated_records += 1
                    line = row.encode(ids[row.symbol])
                    counts.decoded_bytes += len(line)
                    self.decoded += len(line)
                    if self.decoded > _DECODED_BYTES:
                        raise ResearchError("decoded_bytes_limit")
                except SourceContractViolation as error:
                    counts.rejected_records += 1
                    self.tracker.violation = error.reason
                    raise
                except ResearchError:
                    counts.rejected_records += 1
                    raise
                if not prefix_order_only:
                    retain(row, line)
                    continue
                prefix = row.sort_prefix()
                if group_prefix != prefix:
                    if group_prefix is not None and prefix < group_prefix:
                        raise ResearchError("source_order")
                    flush_ties()
                    group_prefix = prefix
                if line in ties:
                    counts.duplicate_records += 1
                else:
                    ties[line] = row
            flush_ties()
            self.finish(segment, bucket, part, window)
            if coverage is not None:
                coverage.finish()
        except ResearchError as error:
            self.tracker.reason = error.reason
            raise
        finally:
            if self.file is not None:
                self.file.close()
                self.file = None
            self._rows = 0


class VerifiedSnapshot:
    """An authorized private copy, verified in full before consumer iteration."""

    def __init__(
        self, manifest: SnapshotManifest, scratch: TemporaryDirectory[str], lease: ReadLease, *,
        index_bytes: int | None = None,
    ) -> None:
        self.manifest = manifest
        self._scratch = scratch
        self.index_bytes = index_bytes
        self._lease = lease
        self._ids = {market: index for index, market in enumerate(manifest.markets)}

    @property
    def lease(self) -> ReadLease:
        return self._lease

    def coverage(self) -> object:
        self._lease.require_payload()
        return json.loads((Path(self._scratch.name) / "coverage.json").read_bytes())

    def rows(self) -> Generator[SourceRow, None, None]:
        directory = Path(self._scratch.name)
        shards = iter(self.manifest.shards)
        pending = next(shards, None)
        for start, end, _window in _window_groups(self.manifest.windows):
            group: list[Shard] = []
            while pending is not None and start <= pending.segment < end:
                group.append(pending)
                pending = next(shards, None)
            yield from _merged_rows(directory, group, self.manifest.markets, self._lease)
        if pending is not None:
            raise ResearchError("snapshot_integrity")

    def references(self, families: frozenset[Family]) -> Iterator[tuple[int, int, SourceRow]]:
        for index, shard in enumerate(self.manifest.shards):
            if shard.window.family not in families:
                continue
            self._lease.require_window(shard.window)
            path = Path(self._scratch.name) / shard.name
            with path.open("rb") as source:
                offset = 0
                while True:
                    self._lease.require_payload()
                    line = source.readline(MAX_RECORD_BYTES + 1)
                    if not line:
                        break
                    yield index, offset, _decode_row(line, shard.window, self.manifest.markets, self._ids)
                    offset += len(line)

    def reference_reader(self, shard_index: int) -> BinaryIO:
        if not 0 <= shard_index < len(self.manifest.shards):
            raise ResearchError("invalid_availability_index")
        shard = self.manifest.shards[shard_index]
        self._lease.require_window(shard.window)
        return (Path(self._scratch.name) / shard.name).open("rb")

    def decode_reference(self, shard_index: int, raw: bytes) -> SourceRow:
        shard = self.manifest.shards[shard_index]
        return _decode_row(raw, shard.window, self.manifest.markets, self._ids)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        self._scratch.cleanup()


class CoverageAuditFailed(ResearchError):
    """An authorized coverage audit failed and its bounded evidence was retained."""

    def __init__(self, reason: str, audit_id: str) -> None:
        super().__init__(reason)
        self.audit_id = audit_id


class DatasetStore:
    """Owner-controlled retained root with independently enrolled acquisitions."""

    def __init__(
        self, registry: Registry, root: Path, root_id: str, *, quota_bytes: int, clock: Callable[[], int] = utc_ms,
    ) -> None:
        if not root.is_absolute() or not _NAME.fullmatch(root_id) or quota_bytes <= 0:
            raise ResearchError("invalid_snapshot_store")
        self.registry, self.root, self.root_id = registry, root, root_id
        self.quota_bytes, self.clock = quota_bytes, clock

    @asynccontextmanager
    async def capture_frozen(
        self, lease: ReadLease, source: SnapshotSource, expected_content: str, *, private_root: Path | None = None,
        work_bytes: int | None = None,
    ) -> AsyncIterator[VerifiedSnapshot]:
        """Acquire and verify one consumed synthetic input bundle in private scratch."""
        lease.require_payload()
        if (lease.operation != "evaluate-frozen" or lease.grant.source.venue != "synthetic"
                or lease.grant.source.retained_root != self.root_id or source.identity != lease.grant.source
                or not lease.windows):
            raise ResearchError("scope_denied")
        _safe_stat(self.root, directory=True)
        limit = min(MAX_SNAPSHOT_BYTES, self.quota_bytes)
        if work_bytes is not None:
            limit = min(limit, (work_bytes - 8192) // 2)
        if limit <= 0:
            raise ResearchError("report_quota")
        if shutil.disk_usage(self.root).free < 2 * limit:
            raise ResearchError("snapshot_quota")
        with TemporaryDirectory(prefix=".frozen-", dir=private_root or self.root) as private:
            staging = Path(private) / "input"
            staging.mkdir()
            tracker = InputTracker()
            audit = CoverageBuilder(tuple(sorted(lease.plan.markets)), closed_through_ms=lease.grant.closed_through_ms)
            lease.track_source(tracker)
            try:
                async with asyncio.timeout(_EXPORT_SECONDS):
                    manifest = await self._build(lease, source, staging, uuid4().hex, limit, self.clock(), None,
                                                 tracker, audit)
            except TimeoutError:
                tracker.reason = "snapshot_timeout"
                raise ResearchError("snapshot_timeout") from None
            except ResearchError as error:
                tracker.reason = error.reason
                raise
            if manifest.content_id != expected_content:
                raise ResearchError("snapshot_integrity")
            scratch = TemporaryDirectory(prefix="verified-", dir=private)
            try:
                verified = self._verify(lease, manifest.reference, staging, Path(scratch.name))
                copied = verified.coverage_bytes + sum(shard.size for shard in verified.shards)
                index_bytes = None if work_bytes is None else work_bytes - 2 * copied - len(manifest.canonical_bytes)
                yield VerifiedSnapshot(verified, scratch, lease, index_bytes=index_bytes)
            finally:
                scratch.cleanup()

    async def extract(
        self, lease: ReadLease, source: SnapshotSource, destination: Path, *, parent: SnapshotRef | None = None,
    ) -> SnapshotRef:
        lease.require_payload()
        if (lease.operation != "snapshot" or lease.grant.purpose == "qualified_prospective"
                or lease.grant.source.retained_root != self.root_id):
            raise ResearchError("scope_denied")
        if source.identity != lease.grant.source:
            raise ResearchError("source_binding_mismatch")
        if parent is not None:
            self.registry.snapshot_location(lease, parent, self.root_id)
        if destination.parent != self.root or not _NAME.fullmatch(destination.name) or not lease.windows:
            raise ResearchError("invalid_snapshot_destination")
        _safe_stat(self.root, directory=True)
        with self.registry.acquisition_worker():
            self.registry.retire_started_acquisitions(self.root_id)
            self._cleanup_pending(lease)
            if os.path.lexists(destination):
                raise ResearchError("destination_reserved")
            return await self._extract_locked(lease, source, destination, parent)

    async def _extract_locked(
        self, lease: ReadLease, source: SnapshotSource, destination: Path, parent: SnapshotRef | None,
    ) -> SnapshotRef:
        key, limit = self.registry.reserve_acquisition(lease, self.root_id, destination.name, self.quota_bytes)
        staging = self.root / f".staged-{key}"
        bundle = staging / key
        prepared = False
        tracker = InputTracker()
        audit = CoverageBuilder(tuple(sorted(lease.plan.markets)), closed_through_ms=lease.grant.closed_through_ms)
        try:
            if shutil.disk_usage(self.root).free < limit:
                raise ResearchError("snapshot_quota")
            staging.mkdir()
            bundle.mkdir()
            self.registry.begin_acquisition_payload(key)
            started = self.clock()
            async with asyncio.timeout(_EXPORT_SECONDS):
                manifest = await self._build(
                    lease, source, bundle, key, limit, started, parent, tracker, audit,
                    checkpoint=lambda: self.registry.checkpoint_acquisition(key, tracker.summary()),
                )
            for directory in (bundle, staging, self.root):
                _flush_directory(directory)
            reference = manifest.reference
            self.registry.prepare_acquisition(
                lease, reference, sum(shard.size for shard in manifest.shards)
                + manifest.coverage_bytes + len(manifest.canonical_bytes),
                audit_id=manifest.audit_id, audit_sha=manifest.coverage_sha256, accounting=tracker.summary(),
            )
            prepared = True
            _promote(staging, destination)
            self.registry.publish_acquisition(lease, reference)
            return reference
        except TimeoutError:
            tracker.reason = "snapshot_timeout"
            raise ResearchError("snapshot_timeout") from None
        except OSError:
            tracker.reason = "snapshot_publication_error"
            raise ResearchError("snapshot_publication_error") from None
        except ResearchError as error:
            tracker.reason = error.reason
            raise
        finally:
            if not prepared:
                reason = tracker.violation or tracker.reason or "snapshot_publication_error"
                diagnostics = canonical_json(audit.diagnostics(reason))
                self.registry.fail_acquisition(key, accounting=tracker.summary(), coverage=diagnostics)
                self._cleanup_pending(lease)

    async def _build(
        self, lease: ReadLease, source: SnapshotSource, staging: Path, key: str, limit: int, started: int,
        parent: SnapshotRef | None, tracker: InputTracker, audit: CoverageBuilder, *, checkpoint: Callable[[], None] | None = None,
    ) -> SnapshotManifest:
        windows = tuple(sorted(lease.windows, key=_window_key))
        markets = tuple(sorted(lease.plan.markets))
        ids = {market: index for index, market in enumerate(markets)}
        deadline = monotonic() + _EXPORT_SECONDS
        writer = _ShardWriter(staging, limit, deadline, tracker, checkpoint=checkpoint)
        lease.require_payload()
        try:
            async with asyncio.timeout(_EXPORT_SECONDS), source.open(lease) as session:
                for start, end, window in _window_groups(windows):
                    first_shard = len(writer.shards)
                    for segment in range(start, end):
                        original = windows[segment]
                        await writer.consume(lease, session, segment, original, ids,
                                             audit.window(original) if end == start + 1 else None)
                    if end > start + 1:
                        combined = audit.window(window, windows[start:end])
                        with closing(_merged_rows(staging, writer.shards[first_shard:], markets, lease)) as rows:
                            for count, row in enumerate(rows):
                                if count % 4096 == 0 and monotonic() > deadline:
                                    raise ResearchError("snapshot_timeout")
                                combined.consume(row)
                        combined.finish()
                    if monotonic() > deadline:
                        raise ResearchError("snapshot_timeout")
        except TimeoutError:
            raise ResearchError("snapshot_timeout") from None
        if tracker.violation:
            raise SourceContractViolation(tracker.violation)
        if tracker.reason:
            raise ResearchError(tracker.reason)
        tracker.complete = True
        if checkpoint is not None:
            checkpoint()
        audit_id = uuid4().hex
        manifest = SnapshotManifest(
            acquisition_id=key, content_id="0" * 64, source=source.identity,
            source_revision=getattr(source, "source_revision", "synthetic-v1"),
            schema_revision=getattr(source, "schema_revision", "evidence-v1"), runtime=sys.version,
            purpose=lease.plan.purpose, evaluation=lease.plan.evaluation,
            closed_through_ms=lease.grant.closed_through_ms, markets=markets, windows=windows,
            families=tuple(FamilyDictionary(family=family, kinds=kinds) for family, kinds in _KINDS.items()
                           if any(window.family == family for window in windows)),
            shards=tuple(writer.shards), started_ms=started, finished_ms=self.clock(),
            grant_sha256=lease.grant.sha256, plan_sha256=lease.plan.sha256,
            audit_id=audit_id, coverage_sha256="0" * 64, coverage_bytes=0, parent=parent,
        )
        content = manifest.computed_content_id()
        coverage = canonical_json({"audit_id": audit_id, "acquisition_id": key, "content_id": content,
                                   "first_discovery_ms": started, "last_verified_ms": manifest.finished_ms,
                                   **audit.report(discovered=started, verified=manifest.finished_ms)})
        manifest = manifest.model_copy(update={
            "content_id": content, "coverage_sha256": digest(coverage), "coverage_bytes": len(coverage),
        })
        if writer.total_bytes + len(coverage) + len(manifest.canonical_bytes) > limit:
            raise ResearchError("snapshot_size_limit")
        lease.require_payload()
        _write(staging / "coverage.json", coverage)
        _write(staging / "snapshot-manifest.json", manifest.canonical_bytes)
        return manifest

    def open_snapshot(
        self, lease: ReadLease, reference: SnapshotRef, *, private_root: Path | None = None,
        work_bytes: int | None = None,
    ) -> VerifiedSnapshot:
        lease.require_snapshot(reference)
        name = self.registry.snapshot_location(lease, reference, self.root_id)
        _safe_stat(self.root, directory=True)
        scratch = TemporaryDirectory(prefix="verified-", dir=private_root or self.root)
        try:
            if work_bytes is not None and work_bytes <= 8192:
                raise ResearchError("report_quota")
            copy_limit = None if work_bytes is None else work_bytes - 8192
            manifest = self._verify(lease, reference, self.root / name / reference.acquisition_id, Path(scratch.name),
                                    copy_limit=copy_limit)
            copied = manifest.coverage_bytes + sum(shard.size for shard in manifest.shards)
            index_bytes = None if work_bytes is None else work_bytes - copied
            return VerifiedSnapshot(manifest, scratch, lease, index_bytes=index_bytes)
        except BaseException as error:
            scratch.cleanup()
            if isinstance(error, OSError):
                raise ResearchError("snapshot_integrity") from None
            raise

    def audit(self, lease: ReadLease, reference: SnapshotRef) -> dict[str, object]:
        """Recompute coverage from a verified development acquisition."""
        if lease.operation != "run-development":
            raise ResearchError("scope_denied")
        started = self.clock()
        audit_id = uuid4().hex
        audit: CoverageBuilder | None = None
        try:
            with self.open_snapshot(lease, reference) as snapshot:
                guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
                guard.check()
                manifest = snapshot.manifest
                audit = CoverageBuilder(manifest.markets, closed_through_ms=manifest.closed_through_ms)
                shards = enumerate(manifest.shards)
                next_shard = next(shards, None)
                for start, end, window in _window_groups(manifest.windows):
                    coverage = audit.window(window, manifest.windows[start:end] if end > start + 1 else ())
                    group = []
                    while next_shard is not None and start <= next_shard[1].segment < end:
                        group.append(next_shard[1])
                        next_shard = next(shards, None)
                    with closing(_merged_rows(Path(snapshot._scratch.name), group, manifest.markets, lease)) as rows:
                        for count, row in enumerate(rows):
                            if count % 4096 == 0:
                                guard.check()
                            coverage.consume(row)
                    coverage.finish()
                if next_shard is not None:
                    raise ResearchError("snapshot_integrity")
                verified = self.clock()
                result = {
                    "audit_id": audit_id, "snapshot": reference.model_dump(mode="json"),
                    "audit_policy": COVERAGE_SCHEMA, "started_ms": started, "verified_ms": verified,
                    "coverage": audit.report(discovered=manifest.started_ms, verified=verified),
                }
        except ResearchError as error:
            if error.reason in ("scope_denied", "protected_overlap"):
                raise
            result = {
                "audit_id": audit_id, "snapshot": reference.model_dump(mode="json"),
                "audit_policy": COVERAGE_SCHEMA, "started_ms": started, "verified_ms": None,
                "coverage": {"schema_version": COVERAGE_SCHEMA, "diagnostics": (
                    audit or CoverageBuilder(())).diagnostics(error.reason)},
            }
            self.registry.retain_audit(lease, reference, self.root_id, audit_id, canonical_json(result), self.quota_bytes)
            raise CoverageAuditFailed(error.reason, audit_id) from None
        self.registry.retain_audit(lease, reference, self.root_id, audit_id, canonical_json(result), self.quota_bytes)
        return result

    def read_audit(self, lease: ReadLease, reference: SnapshotRef, audit_id: str) -> dict[str, object]:
        if lease.operation != "run-development":
            raise ResearchError("scope_denied")
        sha, body = self.registry.audit_entry(lease, reference, self.root_id, audit_id)
        if body is not None:
            return cast(dict[str, object], json.loads(body))
        with self.open_snapshot(lease, reference) as snapshot:
            if (snapshot.manifest.audit_id, snapshot.manifest.coverage_sha256) != (audit_id, sha):
                raise ResearchError("snapshot_integrity")
            return cast(dict[str, object], snapshot.coverage())

    def _cleanup_pending(self, lease: ReadLease) -> None:
        try:
            pending = self.registry.pending_acquisition_cleanup(lease, self.root_id)
        except ResearchError as error:
            if error.reason in ("scope_denied", "protected_overlap"):
                return
            raise
        for key in pending:
            if not _ACQUISITION_ID.fullmatch(key):
                raise ResearchError("registry_integrity")
            staged = self.root / f".staged-{key}"
            try:
                lease.require_payload()
                if os.path.lexists(staged):
                    _safe_stat(staged, directory=True)
                    shutil.rmtree(staged)
            except (OSError, ResearchError):
                # Keep the terminal journal and pending cleanup. An inaccessible
                # abandoned stage must not prevent a separate authorized attempt.
                continue
            self.registry.finish_acquisition_cleanup(key)

    def recover_development(
        self, lease: ReadLease, reference: SnapshotRef | str,
    ) -> SnapshotRef:
        key = reference if isinstance(reference, str) else reference.acquisition_id
        if not _ACQUISITION_ID.fullmatch(key) or lease.grant.purpose == "qualified_prospective":
            raise ResearchError("scope_denied")
        # Admit the exact original scope before any discovery, or retiring another attempt.
        self.registry.acquisition_recovery(lease, key, self.root_id)
        with self.registry.acquisition_worker():
            self.registry.retire_started_acquisitions(self.root_id)
            state, name, pinned, reason = self.registry.acquisition_recovery(lease, key, self.root_id)
            if isinstance(reference, SnapshotRef) and reference != pinned:
                raise ResearchError("snapshot_integrity")
            _safe_stat(self.root, directory=True)
            self._cleanup_pending(lease)
            if state in ("INTERRUPTED", "ERROR"):
                raise ResearchError(reason or "snapshot_integrity")
            if pinned is None or state not in ("PREPARED", "PUBLISHED") or not _NAME.fullmatch(name):
                raise ResearchError("snapshot_integrity")
            try:
                self._recover_bundle(lease, pinned, self.root / name, published=state == "PUBLISHED")
            except (FileNotFoundError, FileExistsError):
                if state == "PREPARED":
                    self.registry.reject_prepared_acquisition(lease, pinned, self.root_id)
                raise ResearchError("snapshot_integrity") from None
            except ResearchError as error:
                if error.reason in ("snapshot_integrity", "invalid_contract", "contract_size_limit", "snapshot_order"):
                    if state == "PREPARED":
                        self.registry.reject_prepared_acquisition(lease, pinned, self.root_id)
                    raise ResearchError("snapshot_integrity") from None
                raise
            except OSError:
                raise ResearchError("snapshot_publication_error") from None
            return pinned

    def _recover_bundle(self, lease: ReadLease, reference: SnapshotRef, destination: Path, *, published: bool) -> None:
        key = reference.acquisition_id
        promoted = destination / key
        staged = self.root / f".staged-{key}"
        legacy_wrapper = self.root / f".promotion-{key}"
        with self._recovery_scratch(lease, key) as scratch:
            if os.path.lexists(destination):
                if os.path.lexists(staged) or os.path.lexists(legacy_wrapper):
                    raise ResearchError("snapshot_integrity")
                self._verify(lease, reference, promoted, scratch)
                _flush_directory(destination.parent)
            elif published:
                raise ResearchError("snapshot_integrity")
            else:
                wrapper = staged
                original_present = os.path.lexists(staged)
                alternate_present = os.path.lexists(legacy_wrapper)
                if original_present:
                    _safe_stat(staged, directory=True)
                if alternate_present:
                    _safe_stat(legacy_wrapper, directory=True)
                if (original_present and alternate_present
                        and (os.path.lexists(staged / key) or next(legacy_wrapper.iterdir(), None) is not None)):
                    raise ResearchError("snapshot_integrity")
                if os.path.lexists(staged / key):
                    self._verify(lease, reference, staged / key, scratch)
                elif os.path.lexists(legacy_wrapper / key):
                    self._verify(lease, reference, legacy_wrapper / key, scratch)
                    wrapper = legacy_wrapper
                else:
                    # The previous format staged the verified bundle directly.
                    self._verify(lease, reference, staged, scratch)
                    if not os.path.lexists(legacy_wrapper):
                        legacy_wrapper.mkdir()
                    _safe_stat(legacy_wrapper, directory=True)
                    if next(legacy_wrapper.iterdir(), None) is not None:
                        raise ResearchError("snapshot_integrity")
                    _promote(staged, legacy_wrapper / key)
                    wrapper = legacy_wrapper
                if {path.name for path in wrapper.iterdir()} != {key}:
                    raise ResearchError("snapshot_integrity")
                lease.require_payload()
                _promote(wrapper, destination)
            self.registry.publish_acquisition(lease, reference, recovered=True)

    @contextmanager
    def _recovery_scratch(self, lease: ReadLease, key: str) -> Iterator[Path]:
        """Reclaim a dead verifier's private copies under its acquisition lock."""
        lease.require_payload()
        scratch = self.root / f".recovery-{key}"
        if os.path.lexists(scratch):
            _safe_stat(scratch, directory=True)
            for item in scratch.iterdir():
                if item.name != "coverage.json" and not re.fullmatch(r"shard-[0-9]{6}\.jsonl", item.name):
                    raise ResearchError("snapshot_integrity")
                _safe_stat(item)
            shutil.rmtree(scratch)
        scratch.mkdir()
        try:
            yield scratch
        finally:
            shutil.rmtree(scratch)

    def _verify(
        self, lease: ReadLease, reference: SnapshotRef, folder: Path, scratch: Path, *, copy_limit: int | None = None,
    ) -> SnapshotManifest:
        guard = WorkerGuard(REPLAY_SECONDS, REPLAY_RSS)
        guard.check()
        _safe_stat(folder.parent, directory=True)
        _safe_stat(folder, directory=True)
        meta = folder / "snapshot-manifest.json"
        info = _safe_stat(meta)
        if info.st_size > MAX_MANIFEST_BYTES:
            raise ResearchError("snapshot_integrity")
        with _open_checked(meta, info) as source:
            raw = source.read(MAX_MANIFEST_BYTES + 1)
        if digest(raw) != reference.manifest_sha256:
            raise ResearchError("snapshot_integrity")
        manifest = decode(SnapshotManifest, raw)
        if (manifest.reference != reference or manifest.computed_content_id() != reference.content_id
                or manifest.source != lease.plan.source or manifest.purpose != lease.plan.purpose
                or manifest.windows != tuple(sorted(manifest.windows, key=_window_key))
                or not set(manifest.markets).issubset(lease.plan.markets)
                or sum(shard.rows for shard in manifest.shards) > MAX_RECORDS
                or sum(shard.size for shard in manifest.shards) + manifest.coverage_bytes + len(raw)
                > MAX_SNAPSHOT_BYTES):
            raise ResearchError("snapshot_integrity")
        for window in manifest.windows:
            lease.require_window(window)
        for index, shard in enumerate(manifest.shards):
            lease.require_window(shard.window)
            if (shard.name != f"shard-{index:06d}.jsonl" or shard.segment >= len(manifest.windows)
                    or not manifest.windows[shard.segment].contains(shard.window)):
                raise ResearchError("snapshot_integrity")
        if {path.name for path in folder.iterdir()} != {"coverage.json", "snapshot-manifest.json",
                                                       *(shard.name for shard in manifest.shards)}:
            raise ResearchError("snapshot_integrity")
        if copy_limit is not None and sum(shard.size for shard in manifest.shards) + manifest.coverage_bytes > copy_limit:
            raise ResearchError("report_quota")
        self._checked_copy(folder / "coverage.json", scratch / "coverage.json",
                           manifest.coverage_bytes, manifest.coverage_sha256)
        for shard in manifest.shards:
            lease.require_window(shard.window)
            target = scratch / shard.name
            self._checked_copy(folder / shard.name, target, shard.size, shard.sha256_hex)
            if sum(1 for _ in _read_lines(target, shard.window, manifest.markets)) != shard.rows:
                raise ResearchError("snapshot_integrity")
            guard.check()
        return manifest

    @staticmethod
    def _checked_copy(path: Path, destination: Path, size: int, sha: str) -> None:
        info = _safe_stat(path)
        if info.st_size != size:
            raise ResearchError("snapshot_integrity")
        checksum = hashlib.sha256()
        seen = 0
        with _open_checked(path, info) as source, destination.open("xb") as out:
            while block := source.read(min(1 << 20, size + 1 - seen)):
                seen += len(block)
                if seen > size:
                    raise ResearchError("snapshot_integrity")
                checksum.update(block)
                out.write(block)
        if seen != size or checksum.hexdigest() != sha:
            raise ResearchError("snapshot_integrity")
