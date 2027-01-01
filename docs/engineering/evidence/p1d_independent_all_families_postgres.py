"""Independent all-family canonical-byte oracle for a pinned disposable view."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Iterator
from math import copysign
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeAlias

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

import research.postgres
from docs.engineering.evidence.p1d_postgres_coverage_probe import CREATE, bind
from research.contracts import (
    ActivePolicy,
    EnrolledDatabaseIdentity,
    PostgresRelation,
    ResearchError,
    SourceIdentity,
)
from research.postgres import PostgresSource, relation_commitment
from research.registry import Registry
from research.runner import Coordinator

W = 14_400_000
Scalar: TypeAlias = int | float | str | bool | None
Witness: TypeAlias = tuple[dict[str, Scalar], tuple[int, list[Scalar]]]
SortKey: TypeAlias = tuple[int, bytes, str, int, bytes, bytes, bytes]

INSERT = text("""
INSERT INTO public.research_evidence_v1 VALUES (
:family, :symbol, :event, :kind, :record, 'synthetic', 'testnet', 'all-families',
:observation, :receipt, :available, :attestation, :reference, CAST(:payload AS jsonb)
)
""")


def canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def record(
    family: str, kind: str, kind_id: int, payload: list[Scalar], *, symbol: str = "AAA",
    record: str = "original", available: int | None = 2 * W, event: int = 0,
    observed: int | None = None, receipt: int | None = None, reference: str | None = "z-clock",
) -> Witness:
    observed = observed if observed is not None else (event + W if family in ("trade", "mark") else event)
    receipt = observed if receipt is None else receipt
    return (
        {"family": family, "symbol": symbol, "event": event, "kind": kind, "record": record,
         "observation": observed, "receipt": receipt, "available": available,
         "attestation": payload[5] if family == "funding" else None,
         "reference": reference, "payload": json.dumps(payload, ensure_ascii=False)},
        (kind_id, payload),
    )


def source_records() -> Iterator[Witness]:
    trade: list[Scalar] = [100, 104, 99, 101, "-0.0", "123456.000000000000000001", None, None, 3, "COMPLETE", 1, 1,
             "fixture", False, None, None]
    marks: list[Scalar] = [100, 104, 99, 101, "native", None, None]
    funding: list[Scalar] = ["0.0001000000000000000001", 101, "reported", "regular_settlement",
                             None, 0, None, None]
    payloads: dict[str, tuple[str, int, list[Scalar], int, Scalar]] = {
        "trade": ("candle", 0, trade, 3, 102),
        "mark": ("candle", 0, marks, 3, 102),
        "funding": ("regular", 1, funding, 0, "0.0002"),
        "lifetime": ("listing", 0, [0, 4 * W, "g1", "proved", None, None], 1, 5 * W),
        "quality": ("quality", 1, [W, "complete", "fixture", None, None], 1, "unknown"),
        "metadata": ("instrument", 0, ["synthetic", "g1", "listed", None, None], 2, "updated"),
        "labels": ("outcome", 0, [2 * W, W, "resolved", 0.125, None, None], 3, -0.25),
    }
    for family, (kind, kid, old, column, new) in payloads.items():
        changed = list(old)
        changed[column] = new
        changed[-2] = "original"
        original = record(family, kind, kid, old)
        same_id = list(old)
        same_id[column] = new
        unknown = list(old)
        unknown[-1] = "consumer_visibility_missing"
        yield from (
            original, original,
            record(family, kind, kid, changed, record="revision", reference="a-clock"),
            record(family, kind, kid, same_id, reference="b-clock"),
            record(family, kind, kid, unknown, symbol="BBB", available=None, reference=None),
        )


def gold(witnesses: list[Witness]) -> dict[str, bytes]:
    groups: dict[str, dict[bytes, SortKey]] = {}
    for row, (kind_id, payload) in witnesses:
        symbol, family, kind = str(row["symbol"]), str(row["family"]), str(row["kind"])
        event, available, identity = row["event"], row["available"], str(row["record"])
        assert type(event) is int and (available is None or type(available) is int)
        market = ("AAA", "BBB", "CCC").index(symbol)
        line = canonical({"v": [market, event, kind_id, identity, row["observation"], row["receipt"],
                                available, row["reference"], *payload]})
        order = (event, symbol.encode(), kind, -1 if available is None else available, identity.encode(),
                 canonical(payload), line)
        groups.setdefault(family, {})[line] = order
    encoded: dict[str, bytes] = {}
    for family, lines in groups.items():
        sorted_lines: list[bytes] = sorted(lines, key=lines.__getitem__)
        encoded[family] = b"\n".join(sorted_lines) + b"\n"
    return encoded


async def run(root: Path) -> dict[str, object]:
    url = make_url(os.environ["DATABASE_URL"])
    assert url.host == "127.0.0.1" and url.database == "daevai_p1d_independent_allfamilies"
    assert url.port and url.username == "fixture_owner"
    engine = create_async_engine(url)
    try:
        async with engine.begin() as connection:
            await connection.execute(CREATE)
            pin = await relation_commitment(connection, "public", "research_evidence_v1")
        identity = SourceIdentity(
            name="all-families", venue="synthetic", network="testnet", retained_root="coverage-root",
            database=EnrolledDatabaseIdentity(
                database=url.database, host=url.host, port=url.port,
                relation=PostgresRelation(schema_name="public", relation_name="research_evidence_v1",
                                          principal=url.username, descriptor_sha256=pin),
            ),
        )
        grant = bind(identity, "snapshot").grant
        def policy() -> ActivePolicy:
            return ActivePolicy(requester=grant.requester, grants=(grant,), protected=())

        registry = Registry(root / "registry.sqlite", clock=lambda: 20 * W)
        provider = PostgresSource(engine, identity, source_revision="independent-fixture")
        coordinator = Coordinator(registry, root, "coverage-root", policy, quota_bytes=1 << 27,
                                  clock=lambda: 20 * W, sources={identity: provider})
        research.postgres._PAGE = 2
        witnessed = list(source_records())
        oracle = gold(witnessed)
        passes: list[dict[str, object]] = []
        for order, rows in (("forward", witnessed), ("reverse", witnessed[::-1])):
            async with engine.begin() as connection:
                await connection.execute(text("TRUNCATE public.research_evidence_v1"))
                await connection.execute(INSERT, [row for row, _ in rows])
            destination = root / f"canonical-{order}"
            acquired = await coordinator.snapshot(grant.grant_id, destination)
            path = destination / acquired.acquisition_id
            manifest = json.loads((path / "snapshot-manifest.json").read_bytes())
            by_family = {file["window"]["family"]: (path / file["name"]).read_bytes() for file in manifest["shards"]}
            assert oracle == by_family
            first = json.loads(by_family["trade"].splitlines()[0])["v"]
            assert copysign(1., float(first[12])) == -1.
            assert first[13:16] == ["123456.000000000000000001", None, None]
            label_values = {float(json.loads(line)["v"][11]).hex() for line in by_family["labels"].splitlines()}
            assert label_values == {"0x1.0000000000000p-3", "-0x1.0000000000000p-2"}
            counts = registry.acquisition_input_accounting(acquired.acquisition_id).families
            assert all((count.received_records, count.duplicate_records, count.retained_records) == (5, 1, 4)
                       for count in counts.values()) and set(counts) == set(oracle)
            passes.append(
                {"order": order, "content_id": acquired.content_id, "manifest_sha256": acquired.manifest_sha256,
                 "canonical_lines": sum(len(raw.splitlines()) for raw in by_family.values())},
            )
        assert passes[0]["content_id"] == passes[1]["content_id"]
        assert passes[0]["manifest_sha256"] != passes[1]["manifest_sha256"]
        errors: dict[str, str] = {}
        for tag, payload in (
            ("oversize", json.dumps(["synthetic", "g1", "x" * 17_000, None, None])),
            ("nonfinite", '[100, 104, 99, 101, 1e999, 100, null, null, 1, "COMPLETE", 1, 1, "fixture", false, null, null]'),
            ("wrong_type", '["synthetic", "g1", 100, null, null]'),
        ):
            family, kind = ("trade", "candle") if tag == "nonfinite" else ("metadata", "instrument")
            item, _ = record(family, kind, 0, [])
            item["payload"] = payload
            async with engine.begin() as connection:
                await connection.execute(text("TRUNCATE public.research_evidence_v1"))
                await connection.execute(INSERT, item)
            path = root / tag.replace("_", "-")
            try:
                await coordinator.snapshot(grant.grant_id, path)
            except ResearchError as error:
                errors[tag] = error.reason
            else:
                raise AssertionError(f"{tag} unexpectedly published")
            assert not path.exists()
        assert errors == {"oversize": "invalid_source_record", "nonfinite": "invalid_record",
                          "wrong_type": "invalid_record"}
        return {"canonical_families": sorted(oracle), "order_page_is_two": True, "results": passes,
                "refused_without_manifest": errors, "real_data": 0, "official_seeds": 0}
    finally:
        await engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="all-families-pg-") as directory:
        print(json.dumps(asyncio.run(run(Path(directory))), indent=2))
