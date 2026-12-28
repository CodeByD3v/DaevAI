"""Opt-in extraction checks against an explicit disposable PostgreSQL URL."""

import os
from unittest.mock import Mock
from uuid import uuid4

import pytest
from asyncpg import connect  # type: ignore[import-untyped]
from asyncpg.exceptions import InvalidPasswordError  # type: ignore[import-untyped]
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine

from research.access import authorize
from research.contracts import (
    BAR_MS,
    ActivePolicy,
    DatabaseIdentity,
    Operation,
    ReadPlan,
    ReadWindow,
    ResearchError,
    ScopeGrant,
    SourceIdentity,
    Span,
)
from research.postgres import PostgresSource

W = BAR_MS


@pytest.mark.asyncio
async def test_ordinary_login_cannot_read_disposable_protected_relation() -> None:
    if os.getenv("DAEVAI_RUN_DB_TESTS") != "1":
        pytest.skip("opt-in disposable PostgreSQL role isolation")
    url = make_url(os.environ["DATABASE_URL"])
    if url.host != "127.0.0.1" or url.database is None or not url.database.startswith("daevai_p1d_"):
        pytest.skip("requires an explicitly named disposable loopback database")
    account, password = f"w10_worker_{uuid4().hex}", uuid4().hex
    table = f"w10_protected_{uuid4().hex}"
    owner = create_async_engine(url)
    ordinary = create_async_engine(url.set(username=account, password=password))
    try:
        async with owner.begin() as connection:
            await connection.execute(text(f"CREATE ROLE {account} LOGIN PASSWORD '{password}' NOINHERIT"))
            await connection.execute(text(f"CREATE TABLE {table} (value INT)"))
            await connection.execute(text(f"INSERT INTO {table} VALUES (314159)"))
            await connection.execute(text(f"REVOKE ALL ON {table} FROM PUBLIC"))
            assert await connection.scalar(text(f"SELECT value FROM {table}")) == 314159
        if os.getenv("DAEVAI_W10_SCRAM_TEST") == "1":
            with pytest.raises(InvalidPasswordError, match="password authentication failed"):
                unexpected = await connect(host=url.host, port=url.port, database=url.database, user=account,
                                           password="deliberately-invalid-test-password", timeout=3)
                await unexpected.close()
                pytest.fail("disposable role accepted the wrong password")
        async with ordinary.connect() as connection:
            assert await connection.scalar(text("SELECT current_user")) == account
            with pytest.raises(DBAPIError) as rejection:
                await connection.scalar(text(f"SELECT value FROM {table}"))
            assert getattr(rejection.value.orig, "sqlstate", None) == "42501"
    finally:
        await ordinary.dispose()
        async with owner.begin() as connection:
            await connection.execute(text(f"DROP TABLE IF EXISTS {table}"))
            await connection.execute(text(f"DROP ROLE IF EXISTS {account}"))
        await owner.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(("operation", "database", "reason"), (
    ("run-development", "enrolled", "scope_denied"),
    ("snapshot", "wrong", "source_binding_mismatch"),
))
async def test_rejects_offline_replay_and_wrong_configured_identity_before_connect(
    operation: Operation, database: str, reason: str,
) -> None:
    span = Span(start=0, end=2 * W)
    window = ReadWindow(family="trade", event=span, evidence=span)
    identity = SourceIdentity(name="disposable", network="testnet", venue="synthetic", database=DatabaseIdentity(
        database="enrolled", host="127.0.0.1", port=5432,
    ))
    grant = ScopeGrant(grant_id="database", requester="tester", purpose="synthetic", source=identity,
                       operations=("snapshot", "run-development"), markets=("AAA",), evaluation=span,
                       windows=(window,), closed_through_ms=2 * W, development_end_ms=2 * W, valid_until_ms=3 * W)
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester="tester", source=identity,
                    purpose="synthetic", markets=("AAA",), evaluation=span, windows=(window,))
    policy = ActivePolicy(requester="tester", grants=(grant,), protected=())
    lease = authorize(plan, lambda: policy, operation, clock=lambda: W)
    engine = Mock(url=make_url(f"postgresql+asyncpg://127.0.0.1:5432/{database}"))
    source = PostgresSource(engine, identity, source_revision="fixture", schema_revision="fixture")
    with pytest.raises(ResearchError, match=reason):
        async with source.open(lease):
            pytest.fail("unauthorized source opened")
    engine.begin.assert_not_called()


@pytest.mark.asyncio
async def test_repair_between_family_queries_is_one_read_only_view() -> None:
    if os.getenv("DAEVAI_RUN_DB_TESTS") != "1":
        pytest.skip("opt-in disposable PostgreSQL snapshot transaction test")
    url = make_url(os.environ["DATABASE_URL"])
    if (url.host != "127.0.0.1" or url.database is None or not url.database.startswith("daevai_p1d_")
            or url.port is None):
        pytest.skip("requires a disposable loopback database explicitly named for P1-D")
    engine = create_async_engine(url)
    span = Span(start=0, end=2 * W)
    end_of_permission = W + W // 2
    windows = tuple(ReadWindow(family=family, event=span, evidence=span) for family in ("trade", "mark"))
    identity = SourceIdentity(name="disposable", network="testnet", venue="synthetic",
                              database=DatabaseIdentity(database=url.database, host=url.host, port=url.port))
    grant = ScopeGrant(grant_id="database", requester="tester", purpose="synthetic", source=identity,
                       operations=("snapshot",), markets=("AAA",), evaluation=span, windows=windows,
                       closed_through_ms=2 * W, development_end_ms=2 * W, valid_until_ms=3 * W)
    policy = ActivePolicy(requester="tester", grants=(grant,), protected=())
    plan = ReadPlan(grant_id=grant.grant_id, grant_sha256=grant.sha256, requester="tester", source=identity,
                    purpose="synthetic", markets=("AAA",), evaluation=span, windows=windows)
    lease = authorize(plan, lambda: policy, "snapshot", clock=lambda: W)
    try:
        async with engine.begin() as connection:
            await connection.execute(text("""
                CREATE TABLE research_evidence_v1 (
                    family text, symbol text, event_ms bigint, kind text, record_id text,
                    venue text, network text, source text,
                    observed_ms bigint, received_ms bigint, available_ms bigint, attestation_ms bigint,
                    availability_ref text, payload jsonb
                )
            """))
            await connection.execute(text("""
                INSERT INTO research_evidence_v1 VALUES
                    ('trade','AAA',0,'candle','t','synthetic','testnet','disposable',14400000,14400000,14400000,NULL,
                     'visible','[100,103,99,101,2,200,null,null,1,"COMPLETE",1,1,"fixture",false,null,null]'),
                    ('mark','AAA',0,'candle','m','synthetic','testnet','disposable',14400000,14400000,14400000,NULL,
                     'visible','[100,103,99,101,"native",null,null]'),
                    ('trade','AAA',14400000,'candle','protected','synthetic','testnet','disposable',28800000,28800000,
                     28800000,NULL,'visible','null'),
                    ('trade','AAA',14400000,'candle','crosses-protection','synthetic','testnet','disposable',
                     15000000,15000000,15000000,NULL,'visible','null')
            """))
        source = PostgresSource(engine, identity, source_revision="fixture", schema_revision="fixture")
        bounded_events = Span(start=0, end=end_of_permission)
        bounded = ReadWindow(family="trade", event=bounded_events, evidence=bounded_events)
        bounded_grant = grant.model_copy(update={"evaluation": Span(start=0, end=W), "windows": (bounded,),
                                                 "development_end_ms": end_of_permission,
                                                 "closed_through_ms": end_of_permission})
        bounded_plan = plan.model_copy(update={"grant_sha256": bounded_grant.sha256,
                                               "evaluation": bounded_grant.evaluation, "windows": (bounded,)})
        bounded_policy = ActivePolicy(requester="tester", grants=(bounded_grant,),
                                      protected=(Span(start=end_of_permission, end=2 * W),))
        bounded_lease = authorize(bounded_plan, lambda: bounded_policy, "snapshot", clock=lambda: W)
        async with source.open(bounded_lease) as reader:
            window, = bounded_lease.windows
            assert [row.record_id async for row in reader.rows(window)] == ["t"]

        # Remove only the crossing sentinel before testing the wider authorized transaction.
        async with engine.begin() as connection:
            await connection.execute(text("DELETE FROM research_evidence_v1 WHERE record_id='crosses-protection'"))
        async with source.open(lease) as reader:
            assert [row.record_id async for row in reader.rows(windows[0])] == ["t"]
            async with engine.begin() as writer:
                await writer.execute(text("""
                    UPDATE research_evidence_v1 SET payload='[100,103,99,102,"native",null,null]' WHERE record_id='m'
                """))
            assert [row.payload[3] async for row in reader.rows(windows[1])] == [101]
            assert await reader.transaction_read_only() is True
        async with source.open(lease) as reader:
            assert [row.payload[3] async for row in reader.rows(windows[1])] == [102]
        async with source.open(lease) as reader:
            with pytest.raises(DBAPIError) as write_error:
                await reader._connection.execute(text("UPDATE research_evidence_v1 SET record_id='unexpected'"))
            assert getattr(write_error.value.orig, "sqlstate", None) == "25006"
        async with engine.begin() as writer:
            await writer.execute(text("LOCK TABLE research_evidence_v1 IN ACCESS EXCLUSIVE MODE"))
            with pytest.raises(ResearchError, match="statement_timeout"):
                async with source.open(lease) as reader:
                    assert await reader._connection.scalar(text("SHOW statement_timeout")) == "30s"
                    # Use a short deadline for the deliberate concurrent lock in this test.
                    await reader._connection.execute(text("SET LOCAL statement_timeout = '25ms'"))
                    async for _row in reader.rows(windows[0]):
                        pytest.fail("lock-blocked query returned an input row")
        async with source.open(lease) as reader:
            assert [row.record_id async for row in reader.rows(windows[0])] == ["t"]
        forged_name = "daevai_p1d_configured_only"
        routed = create_async_engine(url.set(database=forged_name), connect_args={"database": url.database})
        try:
            mismatched = SourceIdentity(name="disposable", network="testnet", venue="synthetic",
                                       database=DatabaseIdentity(database=forged_name, host=url.host, port=url.port))
            routed_grant = grant.model_copy(update={"source": mismatched})
            routed_policy = ActivePolicy(requester="tester", grants=(routed_grant,), protected=())
            routed_plan = plan.model_copy(update={"source": mismatched, "grant_sha256": routed_grant.sha256})
            routed_lease = authorize(routed_plan, lambda: routed_policy, "snapshot", clock=lambda: W)
            redirected = PostgresSource(routed, mismatched, source_revision="fixture", schema_revision="fixture")
            with pytest.raises(ResearchError, match="source_binding_mismatch"):
                async with redirected.open(routed_lease):
                    pytest.fail("connected database did not match the configured identity")
        finally:
            await routed.dispose()
        async with engine.begin() as writer:
            await writer.execute(text("""
                INSERT INTO research_evidence_v1 VALUES
                    ('trade','AAA',0,'candle','known-receipt','synthetic','testnet','disposable',
                     14400000,15000000,NULL,NULL,NULL,
                     '[100,103,99,101,2,200,null,null,1,"COMPLETE",1,1,"fixture",false,null,"consumer-clock-unproved"]'),
                    ('trade','AAA',0,'candle','no-version-proof','synthetic','testnet','disposable',
                     NULL,NULL,NULL,NULL,NULL,'null'),
                    ('trade','AAA',0,'candle','no-receipt','synthetic','testnet','disposable',
                     14400000,NULL,15000000,NULL,'visible','null'),
                    ('trade','AAA',0,'candle','no-observation','synthetic','testnet','disposable',
                     NULL,14400000,15000000,NULL,'visible','null'),
                    ('trade','AAA',0,'candle','protected-repair','synthetic','testnet','disposable',
                     14400000,21600000,NULL,NULL,NULL,'null'),
                    ('trade','AAA',0,'candle','late-consumer','synthetic','testnet','disposable',
                     14400000,15000000,21600000,NULL,'visible','null'),
                    ('trade','AAA',0,'candle','misordered','synthetic','testnet','disposable',
                     15000000,14400000,NULL,NULL,NULL,'null')
            """))
        async with source.open(bounded_lease) as reader:
            rows = [row async for row in reader.rows(bounded_lease.windows[0])]
        assert [(row.record_id, row.available_ms) for row in rows] == [("known-receipt", None), ("t", W)]
        assert rows[0].received_ms == 15000000
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE research_evidence_v1"))
        with pytest.raises(ResearchError, match="source_read_failed"):
            async with source.open(bounded_lease) as reader:
                async for _row in reader.rows(bounded_lease.windows[0]):
                    pytest.fail("missing enrolled evidence unexpectedly fell back to another relation")
    finally:
        async with engine.begin() as connection:
            await connection.execute(text("DROP TABLE IF EXISTS research_evidence_v1"))
        await engine.dispose()
