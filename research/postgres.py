"""Read an enrolled, typed evidence relation in a single PostgreSQL view.

The relation is an input contract for the separately qualified research source.
The application tables do not prove historic availability and are not queried
as a fallback. Integration tests create this relation in a disposable database.

The enrolled relation must attest the observation and receipt clocks for each
specific version. A missing consumer clock is distinct from a missing receipt.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.sql.elements import TextClause

from research.access import ReadLease
from research.contracts import (
    BAR_MS,
    MAX_RECORD_BYTES,
    EnrolledDatabaseIdentity,
    PostgresRelation,
    ReadWindow,
    ResearchError,
    SourceContractViolation,
    SourceIdentity,
    SourceRecordRejection,
)
from research.datasets import SourceRow
from research.manifest import canonical_json, digest

_PAGE = 4096
_RELATION_DESCRIPTOR = text("""
SELECT c.oid::bigint, n.oid::bigint, n.nspname::text, c.relname::text, c.relkind::text,
       c.relowner::bigint, c.relrowsecurity, c.relforcerowsecurity,
       CASE WHEN c.relkind IN ('v', 'm') THEN pg_catalog.pg_get_viewdef(c.oid) ELSE NULL END,
       a.attnum, a.attname::text, a.atttypid::bigint, a.atttypmod, a.attnotnull, a.attcollation::bigint
  FROM pg_catalog.pg_class c
  JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
 WHERE n.nspname = :schema AND c.relname = :relation
   AND c.relkind IN ('r', 'p', 'v', 'm') AND a.attnum > 0 AND NOT a.attisdropped
 ORDER BY a.attnum
 LIMIT 65
""")
_PAYLOAD_QUERY = """
SELECT family, symbol, event_ms,
       CASE WHEN octet_length(kind) <= 256 THEN kind END AS kind,
       CASE WHEN octet_length(record_id) <= 256 THEN record_id END AS record_id,
       observed_ms, received_ms, available_ms, attestation_ms,
       CASE WHEN octet_length(availability_ref) <= 256 THEN availability_ref END AS availability_ref,
       CASE WHEN octet_length(payload::text) <= :row_bytes THEN payload END AS payload
  FROM {relation}
 WHERE venue = :venue AND network = :network AND source = :source
   AND family = :family AND symbol = ANY(CAST(:markets AS text[]))
   AND event_ms >= :opened AND event_ms < :ended AND event_ms <= :last_complete
   AND (family NOT IN ('trade', 'mark') OR mod(event_ms, :bar_ms) = 0)
   AND observed_ms >= :evidence_start AND observed_ms < :evidence_end
   AND received_ms >= observed_ms AND received_ms < :evidence_end
   AND observed_ms >= CASE WHEN family IN ('trade', 'mark') THEN event_ms + :bar_ms
                           WHEN family = 'funding' THEN attestation_ms ELSE event_ms END
   AND (available_ms IS NULL OR (available_ms >= received_ms AND available_ms < :evidence_end
                                AND availability_ref <> ''))
   AND (family <> 'funding' OR attestation_ms >= :evidence_start AND attestation_ms < :evidence_end)
 ORDER BY event_ms, symbol COLLATE "C", kind COLLATE "C", available_ms NULLS FIRST,
          record_id COLLATE "C"
"""


async def relation_commitment(connection: AsyncConnection, schema_name: str, relation_name: str) -> str:
    """Fingerprint only the enrollment metadata. This function never opens a family cursor."""
    rows = (await connection.execute(_RELATION_DESCRIPTOR, {"schema": schema_name, "relation": relation_name})).all()
    if not 0 < len(rows) <= 64:
        raise ResearchError("source_relation_mismatch")
    return digest(canonical_json(("daevai.research.postgres-relation.v1", [tuple(row) for row in rows])))


def _qualified_relation(connection: AsyncConnection, relation: PostgresRelation) -> str:
    quote = connection.dialect.identifier_preparer.quote_identifier
    return f"{quote(relation.schema_name)}.{quote(relation.relation_name)}"


class PostgresRead:
    # The snapshot writer canonicalizes equal indexed prefixes after source accounting.
    prefix_order_only = True

    def __init__(self, connection: AsyncConnection, lease: ReadLease, query: TextClause) -> None:
        self._connection = connection
        self._lease = lease
        self._query = query
        self._reading = False

    async def transaction_read_only(self) -> bool:
        """Test the connected transaction setting without reading a source row."""
        return await self._connection.scalar(text("SHOW transaction_read_only")) == "on"

    async def rows(self, window: ReadWindow) -> AsyncIterator[SourceRow]:
        self._lease.require_window(window)
        if self._reading:
            raise ResearchError("source_cursor_in_use")
        self._reading = True
        identity = self._lease.grant.source
        market_ids = dict.fromkeys(self._lease.plan.markets, 0)
        try:
            async with self._connection.stream(self._query, {
                "family": window.family, "markets": list(self._lease.plan.markets), "venue": identity.venue,
                "source": identity.name, "network": identity.network, "opened": window.event.start,
                "ended": window.event.end,
                "last_complete": window.event.end - BAR_MS if window.family in ("trade", "mark")
                else window.event.end - 1,
                "evidence_start": window.evidence.start, "evidence_end": window.evidence.end,
                "row_bytes": MAX_RECORD_BYTES, "bar_ms": BAR_MS,
            }) as stream:
                async for partition in stream.mappings().partitions(_PAGE):
                    self._lease.require_window(window)
                    for item in partition:
                        if item.family != window.family or window.family == "funding" and item.attestation_ms is None:
                            raise SourceContractViolation("source_outside_read_window")
                        row = SourceRow(window.family, item.symbol, item.event_ms, item.kind, item.record_id,
                                        item.observed_ms, item.received_ms, item.available_ms, item.availability_ref, ())
                        row.verify_scope(window, market_ids, funding_attestation=item.attestation_ms)
                        if (not isinstance(item.payload, list) or item.kind is None or item.record_id is None):
                            raise SourceRecordRejection("invalid_source_record")
                        row = replace(row, payload=tuple(item.payload))
                        if window.family == "funding":
                            row.verify_scope(window, market_ids)
                            if row.payload[5] != item.attestation_ms:
                                raise SourceRecordRejection("invalid_source_record")
                        yield row
        except SQLAlchemyError as exc:
            reason = "statement_timeout" if getattr(getattr(exc, "orig", None), "sqlstate", "") == "57014" else "source_read_failed"
            raise ResearchError(reason) from None
        finally:
            self._reading = False


class PostgresSource:
    def __init__(
        self, engine: AsyncEngine, identity: SourceIdentity, *, source_revision: str,
    ) -> None:
        self._engine = engine
        self.identity = identity
        self.source_revision = source_revision

    @property
    def schema_revision(self) -> str:
        binding = self.identity.database
        if not isinstance(binding, EnrolledDatabaseIdentity):
            raise ResearchError("source_relation_unenrolled")
        return binding.relation.descriptor_sha256

    def check_configured(self, identity: SourceIdentity) -> EnrolledDatabaseIdentity:
        url = self._engine.url
        bound = identity.database
        if (identity != self.identity or bound is None or url.get_backend_name() != "postgresql"
                or url.query or (url.database, url.host, url.port) != (bound.database, bound.host, bound.port)):
            raise ResearchError("source_binding_mismatch")
        if not isinstance(bound, EnrolledDatabaseIdentity):
            raise ResearchError("source_relation_unenrolled")
        relation = bound.relation
        if url.username != relation.principal:
            raise ResearchError("source_principal_mismatch")
        return bound

    @asynccontextmanager
    async def open(self, lease: ReadLease) -> AsyncIterator[PostgresRead]:
        lease.require_payload()
        if lease.operation not in ("snapshot", "evaluate-frozen"):
            raise ResearchError("scope_denied")
        bound = self.check_configured(lease.grant.source)
        relation = bound.relation
        try:
            async with self._engine.connect() as connection:
                # Verify the physical connection before resolving any enrolled relation.
                # The separate payload transaction locks the relation before taking its view.
                await connection.execute(text("SET TRANSACTION READ ONLY"))
                await connection.execute(text("SET LOCAL statement_timeout = '30s'"))
                await connection.execute(text("SET LOCAL search_path = pg_catalog"))
                current = (await connection.execute(text(
                    "SELECT current_database(), host(inet_server_addr()), inet_server_port(),"
                    " session_user::text, current_user::text"
                ))).one()
                if tuple(current[:3]) != (bound.database, bound.host, bound.port):
                    raise ResearchError("source_binding_mismatch")
                if tuple(current[3:]) != (relation.principal, relation.principal):
                    raise ResearchError("source_principal_mismatch")
                lease.require_payload()
                await connection.rollback()
                async with connection.begin():
                    await connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                    await connection.execute(text("SET LOCAL statement_timeout = '30s'"))
                    await connection.execute(text("SET LOCAL search_path = pg_catalog"))
                    qualified = _qualified_relation(connection, relation)
                    await connection.execute(text(f"LOCK TABLE {qualified} IN ACCESS SHARE MODE"))
                    if await relation_commitment(
                        connection, relation.schema_name, relation.relation_name,
                    ) != self.schema_revision:
                        raise ResearchError("source_relation_mismatch")
                    lease.require_payload()
                    query = text(_PAYLOAD_QUERY.format(relation=qualified)).execution_options(yield_per=_PAGE)
                    yield PostgresRead(connection, lease, query)
        except SQLAlchemyError as exc:
            state = getattr(getattr(exc, "orig", None), "sqlstate", "")
            if state == "57014":
                reason = "statement_timeout"
            elif state in ("42P01", "3F000", "42501"):
                reason = "source_relation_mismatch"
            else:
                reason = "source_read_failed"
            raise ResearchError(reason) from None
