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

from research.access import ReadLease
from research.contracts import (
    BAR_MS,
    MAX_RECORD_BYTES,
    ReadWindow,
    ResearchError,
    SourceContractViolation,
    SourceIdentity,
    SourceRecordRejection,
)
from research.datasets import SourceRow

_PAGE = 4096
_QUERY = text("""
SELECT family, symbol, event_ms,
       CASE WHEN octet_length(kind) <= 256 THEN kind END AS kind,
       CASE WHEN octet_length(record_id) <= 256 THEN record_id END AS record_id,
       observed_ms, received_ms, available_ms, attestation_ms,
       CASE WHEN octet_length(availability_ref) <= 256 THEN availability_ref END AS availability_ref,
       CASE WHEN octet_length(payload::text) <= :row_bytes THEN payload END AS payload
  FROM research_evidence_v1
 WHERE venue = :venue AND network = :network AND source = :source
   AND family = :family AND symbol = ANY(CAST(:markets AS text[]))
   AND event_ms >= :opened AND event_ms < :ended AND event_ms <= :last_complete
   AND observed_ms >= :evidence_start AND observed_ms < :evidence_end
   AND received_ms >= observed_ms AND received_ms < :evidence_end
   AND observed_ms >= CASE WHEN family IN ('trade', 'mark') THEN event_ms + :bar_ms
                           WHEN family = 'funding' THEN attestation_ms ELSE event_ms END
   AND (available_ms IS NULL OR (available_ms >= received_ms AND available_ms < :evidence_end
                                AND availability_ref <> ''))
   AND (family <> 'funding' OR attestation_ms >= :evidence_start AND attestation_ms < :evidence_end)
 ORDER BY event_ms, symbol COLLATE "C", kind COLLATE "C", available_ms NULLS FIRST,
          record_id COLLATE "C", payload::text COLLATE "C", observed_ms, received_ms, availability_ref COLLATE "C"
""").execution_options(yield_per=_PAGE)


class PostgresRead:
    def __init__(self, connection: AsyncConnection, lease: ReadLease) -> None:
        self._connection = connection
        self._lease = lease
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
            async with self._connection.stream(_QUERY, {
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
        self, engine: AsyncEngine, identity: SourceIdentity, *, source_revision: str, schema_revision: str,
    ) -> None:
        self._engine = engine
        self.identity = identity
        self.source_revision = source_revision
        self.schema_revision = schema_revision

    @asynccontextmanager
    async def open(self, lease: ReadLease) -> AsyncIterator[PostgresRead]:
        lease.require_payload()
        if lease.operation not in ("snapshot", "evaluate-frozen"):
            raise ResearchError("scope_denied")
        url = self._engine.url
        bound = lease.grant.source.database
        if (lease.grant.source != self.identity or bound is None or url.get_backend_name() != "postgresql"
                or url.query or (url.database, url.host, url.port) != (bound.database, bound.host, bound.port)):
            raise ResearchError("source_binding_mismatch")
        try:
            async with self._engine.begin() as connection:
                # Select the repeatable-read view before any family read. The identity
                # query supplies the transaction's first snapshot-taking statement.
                await connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
                await connection.execute(text("SET LOCAL statement_timeout = '30s'"))
                current = (await connection.execute(text(
                    "SELECT current_database(), host(inet_server_addr()), inet_server_port()"
                ))).one()
                if tuple(current) != (bound.database, bound.host, bound.port):
                    raise ResearchError("source_binding_mismatch")
                yield PostgresRead(connection, lease)
        except SQLAlchemyError as exc:
            reason = "statement_timeout" if getattr(getattr(exc, "orig", None), "sqlstate", "") == "57014" else "source_read_failed"
            raise ResearchError(reason) from None
