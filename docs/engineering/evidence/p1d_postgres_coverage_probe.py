"""Same-view F07/F12 repair and immutable parent assertions on disposable PostgreSQL."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from research.access import ReadLease, authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    EnrolledDatabaseIdentity,
    Operation,
    PostgresRelation,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SnapshotRef,
    SourceIdentity,
    Span,
)
from research.datasets import DatasetStore, SourceRow, SourceSession
from research.manifest import canonical_json, digest
from research.postgres import PostgresSource, relation_commitment
from research.registry import Registry
from research.runner import Coordinator

W = BAR_MS
CREATE = text(
    "CREATE TABLE research_evidence_v1 (family text, symbol text, event_ms bigint, kind text, record_id text,"
    " venue text, network text, source text, observed_ms bigint, received_ms bigint, available_ms bigint,"
    " attestation_ms bigint, availability_ref text, payload jsonb)"
)
INSERT = text(
    "INSERT INTO research_evidence_v1 VALUES (:family, :symbol, :event, :kind, :id, 'synthetic', 'testnet',"
    " 'coverage-probe', :observed, :observed, :observed, :attested, 'synthetic-clock', CAST(:payload AS jsonb))"
)


def fixture(family: str, symbol: str, i: int, kind: str, payload: tuple, n: str = "") -> dict[str, object]:
    event = i * W
    return {"family": family, "symbol": symbol, "event": event, "kind": kind,
            "id": f"{family}-{symbol}-{i}{n}", "observed": event + (W if family in ("trade", "mark") else 0),
            "attested": event if family == "funding" else None, "payload": json.dumps(payload)}


def trade(symbol: str, period: int, quality: str) -> dict[str, object]:
    return fixture("trade", symbol, period, "candle",
                   (100, 103, 99, 101, 2, 200, None, None, 1, quality, 1, 1, "synthetic", False, None, None))


async def insert(engine: AsyncEngine, rows: Iterable[dict[str, object]]) -> None:
    async with engine.begin() as connection:
        await connection.execute(INSERT, list(rows))


def bind(identity: SourceIdentity, operation: Operation, reference: SnapshotRef | None = None) -> ReadLease:
    events = Span(start=0, end=4 * W)
    evidence = Span(start=0, end=8 * W)
    windows = tuple(ReadWindow(family=family, event=events, evidence=evidence)
                    for family in ("lifetime", "trade", "mark", "funding", "quality", "metadata", "labels"))
    grant = ScopeGrant(grant_id="coverage", requester="synthetic-reviewer", purpose="synthetic", source=identity,
                       operations=("snapshot", "run-development"), markets=("AAA", "BBB", "CCC"), evaluation=events,
                       windows=windows, closed_through_ms=4 * W, development_end_ms=8 * W, valid_until_ms=40 * W,
                       snapshots=() if reference is None else (reference,))
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester=grant.requester,
                    source=identity, purpose=grant.purpose, markets=grant.markets, evaluation=grant.evaluation,
                    windows=windows, snapshot=reference)
    return authorize(plan, lambda: policy, operation, clock=lambda: 20 * W)


class RepairingSession:
    def __init__(self, inner: SourceSession, engine: AsyncEngine, patch: dict[str, object]) -> None:
        self.inner, self.engine, self.patch = inner, engine, patch
        self.repaired = False

    async def rows(self, window: ReadWindow) -> AsyncIterator[SourceRow]:
        async for row in self.inner.rows(window):
            yield row
        if window.family == "lifetime":
            await insert(self.engine, (self.patch,))
            self.repaired = True


class RepairingSource:
    def __init__(self, engine: AsyncEngine, identity: SourceIdentity, patch: dict[str, object]) -> None:
        self.identity, self.engine, self.patch = identity, engine, patch
        self.source_revision = "coverage-probe"
        self.source = PostgresSource(engine, identity, source_revision=self.source_revision)
        self.schema_revision = self.source.schema_revision

    @asynccontextmanager
    async def open(self, lease: ReadLease) -> AsyncIterator[RepairingSession]:
        async with self.source.open(lease) as inner:
            assert await inner.transaction_read_only()
            session = RepairingSession(inner, self.engine, self.patch)
            yield session
            assert session.repaired


async def run() -> dict[str, object]:
    if os.getenv("DAEVAI_W10_COVERAGE_FIXTURE") != "1":
        raise ResearchError("disposable_database_required")
    url = make_url(os.environ["DATABASE_URL"])
    if (url.host != "127.0.0.1" or url.port is None or url.database != "daevai_p1d_coverage_probe"
            or url.username is None):
        raise ResearchError("disposable_database_required")
    engine = create_async_engine(url)
    initial = (
        fixture("lifetime", "AAA", 0, "listing", (0, 4 * W, "generation-a", "synthetic", None, None)),
        trade("AAA", 0, "COMPLETE"), trade("AAA", 0, "COMPLETE"),
        trade("AAA", 2, "UNKNOWN"), trade("AAA", 3, "COMPLETE"),
        trade("BBB", 0, "COMPLETE"),
        fixture("lifetime", "CCC", 0, "listing", (0, 4 * W, "generation-c", "synthetic", None, None)),
        trade("CCC", 2, "INCOMPLETE"),
        *(fixture("mark", "AAA", i, "candle", (100, 103, 99, 101, "native", None, None)) for i in range(4)),
        fixture("funding", "AAA", 2, "regular", (.002, 120, "reported", "regular_settlement", None, 2 * W, None, None)),
        fixture("funding", "BBB", 2, "regular", (.001, None, "estimated", "regular_settlement", None, 2 * W, None, None)),
        fixture("quality", "AAA", 2, "quality", (2 * W, "UNKNOWN", "synthetic", None, None)),
        fixture("metadata", "AAA", 0, "instrument", ("synthetic", "generation-a", "enrolled", None, None)),
        fixture("labels", "AAA", 0, "outcome", (0, W, "resolved", .01, None, None)),
    )
    repair = trade("AAA", 1, "COMPLETE")
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(CREATE)
            schema_pin = await relation_commitment(connection, "public", "research_evidence_v1")
        created = True
        relation = PostgresRelation(schema_name="public", relation_name="research_evidence_v1",
                                    principal=url.username, descriptor_sha256=schema_pin)
        db = EnrolledDatabaseIdentity(database=url.database, host=url.host, port=url.port, relation=relation)
        identity = SourceIdentity(name="coverage-probe", venue="synthetic", network="testnet",
                                  database=db, retained_root="coverage-root")
        source = PostgresSource(engine, identity, source_revision="coverage-probe")
        await insert(engine, initial)
        with TemporaryDirectory(prefix="w10-postgres-coverage-") as tmp:
            root = Path(tmp)
            registry = Registry(root / "registry.sqlite", clock=lambda: 20 * W)
            grant = bind(identity, "snapshot").grant
            policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=())
            coordinator = Coordinator(registry, root, "coverage-root", lambda: policy, quota_bytes=32 << 20,
                                      clock=lambda: 20 * W, sources={identity: RepairingSource(engine, identity, repair)})
            store = coordinator.store
            first = await coordinator.snapshot(grant.grant_id, root / "old")
            first_lease = bind(identity, "run-development", first)
            with store.open_snapshot(first_lease, first) as snapshot:
                baseline_audit = digest(canonical_json(snapshot.coverage()))
            repaired = await store.extract(bind(identity, "snapshot", first), source, root / "repaired", parent=first)
            async with engine.begin() as connection:
                await connection.execute(text("TRUNCATE research_evidence_v1"))
            await insert(engine, reversed((*initial, repair)))
            reordered = await store.extract(bind(identity, "snapshot"), source, root / "reordered")
            assert first.content_id != repaired.content_id == reordered.content_id
            assert len({first.manifest_sha256, repaired.manifest_sha256, reordered.manifest_sha256}) == 3
            counts = registry.acquisition_input_accounting(first.acquisition_id).families["trade"]
            assert counts.duplicate_records == 1 and counts.received_records == counts.retained_records + 1
            restarted = DatasetStore(Registry(root / "registry.sqlite"), root, "coverage-root", quota_bytes=32 << 20)
            recomputed = restarted.audit(first_lease, first)
            old_report = json.loads(canonical_json(recomputed["coverage"]))
            with store.open_snapshot(first_lease, first) as before, store.open_snapshot(
                bind(identity, "run-development", repaired), repaired,
            ) as after:
                before_body, after_body = (json.loads(canonical_json(s.coverage())) for s in (before, after))
                assert digest(canonical_json(before_body)) == baseline_audit
                assert before_body["first_discovery_ms"] - W > 48 * 60 * 60 * 1000
                assert after.manifest.parent == first
                assert set(before_body["records"]) == set(after_body["records"]) == {
                    "trade", "mark", "funding", "lifetime", "quality", "metadata", "labels",
                }
                old, new = ({(r["window"]["family"], r["market"]): r for r in body["candle_coverage"]}
                            for body in (before_body, after_body))
                assert old_report["candle_coverage"] == before_body["candle_coverage"]
                assert old["trade", "AAA"]["totals"] == {"verified_complete": 2, "missing": 1, "unknown_quality": 1}
                assert new["trade", "AAA"]["totals"] == {"verified_complete": 3, "unknown_quality": 1}
                assert old["trade", "BBB"]["expected"] is None and new["trade", "BBB"]["expected"] is None
                assert old["trade", "CCC"] == new["trade", "CCC"]
                assert new["trade", "CCC"]["totals"] == {"incomplete": 1, "missing": 3}
                assert old["mark", "AAA"]["totals"] == new["mark", "AAA"]["totals"] == {"verified_complete": 4}
                assert before_body["funding_evidence"] == after_body["funding_evidence"] == {
                    "regular": 2, "reported_price": 1, "estimated_price": 1,
                }
                return {"database": db.database, "old": first.model_dump(mode="json"),
                        "repaired": repaired.model_dump(mode="json"), "reordered": reordered.model_dump(mode="json"),
                        "old_coverage": old["trade", "AAA"], "new_coverage": new["trade", "AAA"],
                        "unknown_lifetime": new["trade", "BBB"], "incomplete": new["trade", "CCC"],
                        "funding": after_body["funding_evidence"],
                        "original_coverage_sha256": baseline_audit,
                        "old_rows_by_family": before_body["records"], "new_rows_by_family": after_body["records"]}
    finally:
        if created:
            async with engine.begin() as connection:
                await connection.execute(text("DROP TABLE research_evidence_v1"))
        await engine.dispose()


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run()), indent=2))
