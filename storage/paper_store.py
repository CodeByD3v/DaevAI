"""Postgres implementations of the paper service's stores (interfaces in ``paper/store.py``)."""

from __future__ import annotations

import json
import time
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from core.database import Database
from paper.store import SIGNAL_INVALID, SIGNAL_ORDERED, OutcomeRow, SignalRow
from storage.models import PaperStateRecord, SignalOutcomeRecord, SignalRecord


class PostgresSignalStore:
    def __init__(self, database: Database) -> None:
        self._db = database

    async def insert_signal(self, row: SignalRow) -> None:
        values = {
            "signal_id": row.signal_id, "symbol": row.symbol, "timeframe": row.timeframe,
            "strategy_name": row.strategy_name, "direction": row.direction, "created_ms": row.created_ms,
            "ref_price": row.ref_price, "stop_loss": row.stop_loss, "take_profit": row.take_profit,
            "max_bars": row.max_bars, "expiry_ms": row.expiry_ms, "confidence": row.confidence,
            "rationale": row.rationale, "status": row.status, "reason": row.reason,
        }
        async with self._db.session() as session:
            await session.execute(
                pg_insert(SignalRecord).values(values).on_conflict_do_nothing(index_elements=["signal_id"])
            )

    async def update_signal_status(self, signal_id: str, status: str, reason: str = "") -> None:
        async with self._db.session() as session:
            await session.execute(
                update(SignalRecord).where(SignalRecord.signal_id == signal_id)
                .values(status=status, reason=reason[:64])
            )

    async def upsert_outcome(self, row: OutcomeRow) -> None:
        values = {
            "signal_id": row.signal_id, "outcome": row.outcome, "entry_price": row.entry_price,
            "entry_ms": row.entry_ms, "exit_price": row.exit_price, "exit_ms": row.exit_ms,
            "net_pnl": row.net_pnl, "r_multiple": row.r_multiple, "fees": row.fees, "funding": row.funding,
            "verification_source": row.verification_source, "resolved_ms": row.resolved_ms,
        }
        stmt = pg_insert(SignalOutcomeRecord).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=["signal_id"], set_={k: v for k, v in values.items() if k != "signal_id"},
        )
        async with self._db.session() as session:
            await session.execute(stmt)

    async def unresolved_signals(self, limit: int = 1000) -> list[SignalRow]:
        return await self._unresolved(SignalRecord.status.not_in((SIGNAL_ORDERED, SIGNAL_INVALID)), limit)

    async def ordered_unresolved(self, limit: int = 1000) -> list[SignalRow]:
        return await self._unresolved(SignalRecord.status == SIGNAL_ORDERED, limit)

    async def _unresolved(self, status_filter: Any, limit: int) -> list[SignalRow]:
        stmt = (
            select(SignalRecord)
            .outerjoin(SignalOutcomeRecord, SignalOutcomeRecord.signal_id == SignalRecord.signal_id)
            .where(SignalOutcomeRecord.signal_id.is_(None), status_filter)
            .order_by(SignalRecord.created_ms)
            .limit(limit)
        )
        async with self._db.session() as session:
            records = (await session.execute(stmt)).scalars().all()
        return [
            SignalRow(
                signal_id=r.signal_id, symbol=r.symbol, timeframe=r.timeframe, strategy_name=r.strategy_name,
                direction=r.direction, created_ms=r.created_ms, ref_price=r.ref_price, stop_loss=r.stop_loss,
                take_profit=r.take_profit, max_bars=r.max_bars, expiry_ms=r.expiry_ms, confidence=r.confidence,
                rationale=r.rationale, status=r.status, reason=r.reason,
            )
            for r in records
        ]


_MAX_KEY_LENGTH = 32  # PaperStateRecord.key is String(32)


class PostgresStateStore:
    """One JSON document per ``key`` (1-32 characters; anything else raises ``ValueError``, never truncated).

    A key such as ``ledger:mainnet:1h`` separates networks and timeframes. It does NOT isolate two
    independent accounts that use the same network and timeframe: they would share this row, and the
    signal store is not account-scoped either. Account/run identity and one writer per account are P2-A
    (audit F03)."""

    def __init__(self, database: Database, key: str = "ledger") -> None:
        self._db = database
        if not key or len(key) > _MAX_KEY_LENGTH:
            # Truncating would let two long keys collide on one row and restore each other's positions.
            raise ValueError(f"state key must be 1-{_MAX_KEY_LENGTH} characters, got {len(key)}: {key!r}")
        self._key = key

    async def load(self) -> dict[str, Any] | None:
        async with self._db.session() as session:
            record = await session.get(PaperStateRecord, self._key)
        return None if record is None else json.loads(record.value)

    async def save(self, data: dict[str, Any]) -> None:
        values = {"key": self._key, "value": json.dumps(data), "updated_ms": int(time.time() * 1000)}
        stmt = pg_insert(PaperStateRecord).values(values).on_conflict_do_update(
            index_elements=["key"], set_={"value": values["value"], "updated_ms": values["updated_ms"]},
        )
        async with self._db.session() as session:
            await session.execute(stmt)
