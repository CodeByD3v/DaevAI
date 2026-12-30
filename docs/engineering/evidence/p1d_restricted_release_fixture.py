"""Enroll and execute a synthetic frozen coordinator in separate Windows principals."""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from docs.engineering.evidence.p1d_postgres_coverage_probe import CREATE
from research.access import utc_ms
from research.contracts import (
    ActivePolicy,
    Budget,
    EnrolledDatabaseIdentity,
    Fold,
    FoldDesign,
    Freeze,
    PostgresRelation,
    ReadWindow,
    Registration,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
)
from research.datasets import _KINDS
from research.deployment import deployment_record
from research.manifest import canonical_json, digest
from research.postgres import relation_commitment
from research.registry import Registry
from research.robustness import BootstrapSpec
from research.runner import StudyDesign, _configured, _SyntheticSource, runtime_identity
from research.runner import main as coordinator_main
from tests.test_p1d_runner import FAMILY, PIN, W, frozen_fixture_content, span


def scope(source: SourceIdentity) -> ScopeGrant:
    evaluation = span(6, 30)
    windows = (
        ReadWindow(family="lifetime", event=span(0, 1), evidence=span(0, 32)),
        ReadWindow(family="trade", event=span(0, 30), evidence=span(0, 32)),
        ReadWindow(family="mark", event=span(0, 30), evidence=span(0, 32)),
        ReadWindow(family="funding", event=span(0, 32), evidence=span(0, 32)),
    )
    return ScopeGrant(grant_id="restricted", requester="restricted-fixture", purpose="qualified_prospective",
                      source=source, operations=("evaluate-frozen",), markets=("AAA",), evaluation=evaluation,
                      windows=windows, development_end_ms=6 * W, closed_through_ms=30 * W, valid_until_ms=utc_ms() + 15 * 60_000)


async def postgres_fixture(directory: Path, source: SourceIdentity) -> tuple[ScopeGrant, str]:
    owner = make_url(os.environ["DAEVAI_P1D_DISPOSABLE_OWNER"])
    if (owner.host != "127.0.0.1" or owner.port is None or owner.database != "daevai_p1d_restricted_fixture"
            or os.environ.get("DAEVAI_W10_RESTRICTED_DB_FIXTURE") != "1"):
        raise ResearchError("disposable_database_required")
    role, password = "w10_fixture_reader", uuid4().hex
    engine = create_async_engine(owner, poolclass=NullPool)
    try:
        async with engine.begin() as connection:
            await connection.execute(CREATE)
            await connection.execute(text(f"CREATE ROLE {role} LOGIN NOINHERIT PASSWORD '{password}'"))
            await connection.execute(text(f"GRANT SELECT ON public.research_evidence_v1 TO {role}"))
            await connection.execute(text("CREATE TABLE public.forbidden_fixture (sentinel int)"))
            await connection.execute(text("INSERT INTO public.forbidden_fixture VALUES (314159)"))
            await connection.execute(text("REVOKE ALL ON public.forbidden_fixture FROM PUBLIC"))
            descriptor = await relation_commitment(connection, "public", "research_evidence_v1")
        relation = PostgresRelation(schema_name="public", relation_name="research_evidence_v1",
                                    principal=role, descriptor_sha256=descriptor)
        identity = EnrolledDatabaseIdentity(database=owner.database, host=owner.host, port=owner.port,
                                            relation=relation)
        grant = scope(source.model_copy(update={"database": identity}))
        batches: list[dict[str, object]] = []
        shards, families = [], []
        for segment, window in enumerate(grant.windows):
            rows = [row async for row in _SyntheticSource(grant).rows(window)]
            raw = b"".join(row.encode(0) for row in rows)
            assert rows and all(row.event_ms < 7 * 24 * 60 * 60 * 1_000 for row in rows)
            shards.append({
                "segment": segment, "bucket": 0, "part": 0, "window": window.model_dump(mode="json"),
                "rows": len(rows), "size": len(raw), "low_event_ms": rows[0].event_ms,
                "high_event_ms": rows[-1].event_ms, "sha256_hex": digest(raw),
            })
            families.append({"family": window.family, "version": 1, "kinds": _KINDS[window.family]})
            batches.extend({
                "family": row.family, "symbol": row.symbol, "event": row.event_ms, "kind": row.kind,
                "id": row.record_id, "observed": row.observed_ms, "received": row.received_ms,
                "available": row.available_ms, "attested": row.payload[5] if row.family == "funding" else None,
                "ref": row.availability_ref, "payload": json.dumps(row.payload), "source": grant.source.name,
            } for row in rows)
        async with engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO public.research_evidence_v1 VALUES (:family, :symbol, :event, :kind, :id,"
                " 'synthetic', 'testnet', :source, :observed, :received, :available, :attested, :ref,"
                " CAST(:payload AS jsonb))",
            ), batches)
        dataset = digest(canonical_json({
            "schema_version": "daevai.research.content.v1", "codec": "canonical-json-lines.v1",
            "purpose": grant.purpose, "source_revision": "restricted-scram-fixture",
            "schema_revision": descriptor, "evaluation": grant.evaluation.model_dump(mode="json"),
            "closed_through_ms": grant.closed_through_ms, "markets": grant.markets,
            "windows": [window.model_dump(mode="json") for window in grant.windows],
            "families": families, "shards": shards,
            "source": source.model_dump(mode="json", include={"name", "venue", "network"}),
        }))
        worker_url = owner.set(username=role, password=password)
        (directory / "coordinator-sql.txt").write_text(worker_url.render_as_string(hide_password=False),
                                                       encoding="utf-8")
        return grant, dataset
    finally:
        await engine.dispose()


def enroll(directory: Path) -> str:
    root = directory / "coordinator-state"
    registry = Registry(root / "registry.sqlite", clock=lambda: 40 * W)
    source = SourceIdentity(name="restricted-synthetic", venue="synthetic", network="testnet",
                            retained_root="restricted-root")
    if os.environ.get("DAEVAI_W10_RESTRICTED_DB_FIXTURE") == "1":
        grant, content = asyncio.run(postgres_fixture(directory, source))
    else:
        grant = scope(source)
        content = frozen_fixture_content(source, grant.windows)
    evaluation = grant.evaluation
    policy = ActivePolicy(requester=grant.requester, grants=(grant,), protected=(evaluation,))
    code = runtime_identity()
    design = StudyDesign(runtime_sha256=code, adjudication_ms=31 * W, profile_id="restricted-fixture",
                         timing_evidence_ref="fixture-lag", required_features=(),
                         inference=BootstrapSpec(family=FAMILY, block_lengths=(1,), resamples=999, alpha=.05,
                                                 seed=9, plausibility_sha256=PIN),
                         minimum_effect=.001, target_power=.8, max_report_bytes=8 << 20)
    folds = FoldDesign(mode="expanding", reuse_validation=False, embargo_ms=0, folds=(
        Fold(fold_id="a", train=span(0, 2), validation=span(6, 14)),
        Fold(fold_id="b", train=span(0, 3), validation=span(14, 22)),
        Fold(fold_id="c", train=span(0, 4), validation=span(22, 30)),
    ))
    record = Registration(
        registration_id="restricted-fixture", owner_approval="fixture", independent_reviewer="fixture-review",
        hypothesis="synthetic restricted execution", registered_ms=2 * W, purpose=grant.purpose,
        grant_sha256=grant.sha256, dataset_sha256=content,
        replay_sha256=design.sha256, policy_sha256=policy.sha256, specification_sha256=PIN,
        endpoint="mean-paired-return", deadline_ms=31 * W, folds=folds,
        candidate_budget=Budget(configurations=0, fits=0, evaluations=27),
        control_budget=Budget(configurations=0, fits=0, evaluations=0), retry_limit=0,
    )
    registry.register(record)
    registry.enroll_design(record.registration_id, design.canonical_bytes)
    registry.approve_freeze(Freeze(
        freeze_id="restricted-release", registration_id=record.registration_id, registration_sha256=record.sha256,
        grant_sha256=grant.sha256, evaluation=evaluation, frozen_ms=5 * W,
        candidate_sha256=digest(canonical_json(("engineering-fixture.v1", code))), evaluation_code_sha256=code,
        unseen_evidence_sha256=digest(canonical_json(("synthetic-unseen-fixture.v1", grant.sha256, 5 * W))),
        release_sha256=digest(canonical_json(("decision.json", "synthetic-frozen-replay.v1"))),
    ))
    (directory / "coordinator-policy.json").write_bytes(policy.canonical_bytes)
    launch = deployment_record(registry.path, directory / "coordinator-state", "restricted-root", 1 << 30)
    (directory / "coordinator-deployment.json").write_bytes(launch)
    return f"{policy.sha256}:{digest(launch)}"


async def verify_reader_role(engine: AsyncEngine, relation: PostgresRelation) -> None:
    async with engine.connect() as connection:
        assert await connection.scalar(text("SELECT current_user")) == relation.principal
        try:
            await connection.execute(text("SELECT sentinel FROM public.forbidden_fixture"))
        except DBAPIError as error:
            assert getattr(error.orig, "sqlstate", None) == "42501"
        else:
            raise AssertionError("The enrolled database reader could see excluded data")


def _run_cli(*args: str) -> tuple[int, str, str]:
    # Coordinator writes canonical bytes to stdout.buffer.
    with io.TextIOWrapper(io.BytesIO(), encoding="utf-8") as stdout, io.StringIO() as stderr:
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = coordinator_main(list(args))
        stdout.flush()
        stdout.seek(0)
        return code, stdout.read(), stderr.getvalue()


def execute(directory: Path, enrollment_pins: str) -> dict[str, object]:
    policy_sha, launch_sha = enrollment_pins.split(":")
    policy = directory / "coordinator-policy.json"
    launch = directory / "coordinator-deployment.json"
    for protected in (policy, launch):
        try:
            with protected.open("r+b"):
                raise AssertionError("Low-integrity worker can change an enrolled configuration")
        except PermissionError:
            pass
    root = directory / "coordinator-state"
    registry_path = root / "registry.sqlite"
    environment = {
        "DAEVAI_RESEARCH_ROOT": str(root),
        "DAEVAI_RESEARCH_ROOT_ID": "restricted-root",
        "DAEVAI_RESEARCH_REGISTRY": str(registry_path),
        "DAEVAI_RESEARCH_POLICY": str(policy),
        "DAEVAI_RESEARCH_POLICY_SHA256": policy_sha,
        "DAEVAI_RESEARCH_DEPLOYMENT": str(launch),
        "DAEVAI_RESEARCH_DEPLOYMENT_SHA256": launch_sha,
        "DAEVAI_RESEARCH_QUOTA_BYTES": str(1 << 30),
    }
    release = root / "published"
    sqlite_copy = root / "shadow.sqlite"
    sqlite_copy.write_bytes(registry_path.read_bytes())
    args = ("evaluate-frozen", "--freeze", "restricted-release", "--out", str(release))
    with patch.dict(os.environ, environment):
        with patch.dict(os.environ, {"DAEVAI_RESEARCH_REGISTRY": str(sqlite_copy)}):
            assert _run_cli(*args) == (1, "", "deployment_identity_mismatch\n")
        bound = _configured()
        assert not bound.registry.access_events("restricted-release")
        source = bound.active_policy().grants[0].source
        network = isinstance(source.database, EnrolledDatabaseIdentity)
        if isinstance(source.database, EnrolledDatabaseIdentity):
            worker_url = (directory / "coordinator-sql.txt").read_text(encoding="utf-8")
            engine = create_async_engine(worker_url, poolclass=NullPool)
            try:
                asyncio.run(verify_reader_role(engine, source.database.relation))
            finally:
                asyncio.run(engine.dispose())
            os.environ["DAEVAI_RESEARCH_DATABASE_URL"] = worker_url
            os.environ["DAEVAI_RESEARCH_SOURCE_REVISION"] = "restricted-scram-fixture"
            wrong = make_url(worker_url).set(database="daevai_p1d_wrong_fixture").render_as_string(hide_password=False)
            with patch.dict(os.environ, {"DAEVAI_RESEARCH_DATABASE_URL": wrong}):
                assert _run_cli(*args) == (1, "", "source_binding_mismatch\n")
            assert not bound.registry.access_events("restricted-release")
        status, raw, error = _run_cli(*args)
        assert status == 0, error
        result = json.loads(raw)
        status, raw, error = _run_cli("verify", "--registration", "restricted-fixture", "--run", result["run_id"])
        assert status == 0, error
        manifest = json.loads(raw)
        with patch("research.runner.Coordinator._source", side_effect=AssertionError("Consumed grant reopened source")):
            assert _run_cli(*args[:-1], str(root / "denied-retry")) == (1, "", "grant_consumed\n")
    artifacts = sorted(file.name for file in release.iterdir())
    decision = json.loads((release / "decision.json").read_bytes())
    assert manifest["projection_sha256"] == result["projection_sha256"]
    assert artifacts == ["decision.json", "run-manifest.json"]
    assert decision["status"] == "RECORDED" and decision["inference_status"] == "available"
    with patch.dict(os.environ, environment):
        assert [event.state for event in bound.registry.access_events(result["run_id"])] == [
            "STARTED", "RECORDED", "DENIED",
        ]
    assert not list(root.glob(".frozen-*"))
    return {"release": decision["status"], "files": artifacts, "registered_policy_write": "denied",
            "projected_report_verified": True, "consumed_retry": "denied_before_source",
            "bound_cli": True, "shadow_registry": "denied_before_access",
            "incorrect_database": "denied_before_access" if network else "not_exercised",
            "official_seeds": 0, "real_protected_inputs": 0,
            "restricted_database": "enrolled_read_and_other_relation_denied" if network else "not_exercised"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(enroll(args.directory.resolve()))
