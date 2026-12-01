"""Storage interfaces for the paper service, with in-memory implementations used by tests and by runs
that do not want a database. The Postgres implementations live in ``storage/paper_store.py``.

* ``SignalRow`` / ``OutcomeRow``: the "signals and outcomes" records (ROADMAP Phase 4). A signal stores
  what was proposed (entry reference, stop, target, expiry); a LATER outcome row stores what happened
  (result, exit price) and where that verdict came from (``verification_source``: ``paper_exchange`` for
  trades the paper exchange executed, ``candles`` for signals that were scored from price history), so
  signals are judged honestly, including the ones that were never traded.
* ``StateStore``: one JSON document holding the paper ledger, so open paper positions survive a restart.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Protocol

# Signal statuses.
SIGNAL_NEW = "NEW"            # recorded, not yet decided
SIGNAL_ORDERED = "ORDERED"    # an order was sent to the exchange
SIGNAL_REJECTED = "REJECTED"  # risk or the exchange refused it (reason says why)
SIGNAL_INVALID = "INVALID"    # new strategy intent failed protection validation, audit only
SIGNAL_LOST = "LOST"          # was ORDERED but its pending order vanished in a restart (scored from candles)
SIGNAL_SKIPPED = "SKIPPED"    # not acted on (e.g. a position in that symbol was already open)

# Outcome values written by the paper path (TARGET/STOP/EXPIRED/LIQUIDATED/MANUAL/KILL_SWITCH come from
# execution.base); the candle resolver adds NO_ENTRY and OPEN.
OUTCOME_NO_ENTRY = "NO_ENTRY"

SOURCE_PAPER = "paper_exchange"
SOURCE_CANDLES = "candles"


@dataclass(slots=True)
class SignalRow:
    signal_id: str
    symbol: str
    timeframe: str
    strategy_name: str
    direction: str
    created_ms: int                  # close time of the bar that produced the signal
    ref_price: Decimal               # that bar's close
    stop_loss: Decimal
    take_profit: Decimal | None
    max_bars: int | None
    expiry_ms: int | None            # created_ms + max_bars * bar length
    confidence: float
    rationale: str
    status: str = SIGNAL_NEW
    reason: str = ""


@dataclass(slots=True)
class OutcomeRow:
    signal_id: str
    outcome: str
    entry_price: Decimal | None
    entry_ms: int | None
    exit_price: Decimal | None
    exit_ms: int | None
    net_pnl: Decimal | None          # None when the verdict came from candles (no sizing, no costs)
    r_multiple: float | None
    fees: Decimal | None
    funding: Decimal | None
    verification_source: str
    resolved_ms: int


class SignalStore(Protocol):
    async def insert_signal(self, row: SignalRow) -> None: ...
    async def update_signal_status(self, signal_id: str, status: str, reason: str = "") -> None: ...
    async def upsert_outcome(self, row: OutcomeRow) -> None: ...
    async def unresolved_signals(self, limit: int = 1000) -> list[SignalRow]:
        """Signals with no outcome row that were never sent to the exchange (status not ORDERED): the
        ones whose verdict has to come from candles. An ORDERED signal gets its outcome from the paper
        exchange when the position closes."""
        ...
    async def ordered_unresolved(self, limit: int = 1000) -> list[SignalRow]:
        """ORDERED signals with no outcome yet: either a live order/position, or one lost in a restart."""
        ...


class StateStore(Protocol):
    async def load(self) -> dict[str, Any] | None: ...
    async def save(self, data: dict[str, Any]) -> None: ...


class InMemorySignalStore:
    def __init__(self) -> None:
        self.signals: dict[str, SignalRow] = {}
        self.outcomes: dict[str, OutcomeRow] = {}

    async def insert_signal(self, row: SignalRow) -> None:
        self.signals.setdefault(row.signal_id, replace(row))

    async def update_signal_status(self, signal_id: str, status: str, reason: str = "") -> None:
        row = self.signals.get(signal_id)
        if row is not None:
            row.status, row.reason = status, reason

    async def upsert_outcome(self, row: OutcomeRow) -> None:
        self.outcomes[row.signal_id] = replace(row)

    async def unresolved_signals(self, limit: int = 1000) -> list[SignalRow]:
        pending = [
            s for sid, s in self.signals.items()
            if sid not in self.outcomes and s.status not in (SIGNAL_ORDERED, SIGNAL_INVALID)
        ]
        return sorted(pending, key=lambda s: s.created_ms)[:limit]


    async def ordered_unresolved(self, limit: int = 1000) -> list[SignalRow]:
        rows = [s for sid, s in self.signals.items() if sid not in self.outcomes and s.status == SIGNAL_ORDERED]
        return sorted(rows, key=lambda s: s.created_ms)[:limit]


class InMemoryStateStore:
    def __init__(self) -> None:
        self.data: dict[str, Any] | None = None

    async def load(self) -> dict[str, Any] | None:
        return self.data

    async def save(self, data: dict[str, Any]) -> None:
        self.data = data
