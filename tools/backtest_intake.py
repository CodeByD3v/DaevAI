"""Owner-controlled dataset admission for the P1-A command and its non-executing intake."""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncSession

from backtest.data import FUNDING_READ_PAD_MS
from backtest.mark import MarkHistoryError

_RECORD_LIMIT = 65_536
_EVIDENCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")


class DatasetEvidence(BaseModel):
    """A scoped record provisioned by the owner outside the replay command."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset_id: str = Field(min_length=1, max_length=120)
    source_kind: Literal["synthetic", "mainnet"]
    network: Literal["mainnet"] = "mainnet"
    host: str
    port: StrictInt
    database: str
    server_ip: str
    timeframe: str
    universe: str
    symbols: tuple[str, ...] | None
    authorized_start_ms: StrictInt
    authorized_end_ms_exclusive: StrictInt
    closed_through_ms: StrictInt
    attestation_ref: str = Field(min_length=1, max_length=240)
    venue_verification_ref: str | None = Field(default=None, max_length=240)
    inputs_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    intake_scope_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @property
    def classification(self) -> str:
        return "engineering_only" if self.source_kind == "synthetic" else "bound_mainnet_development"

    def public_record(self, evidence_id: str) -> dict[str, object]:
        return {
            "evidence_id": evidence_id,
            "dataset_id": self.dataset_id,
            "network": self.network,
            "source_kind": self.source_kind,
            "attestation_ref": self.attestation_ref,
            "venue_verification_ref": self.venue_verification_ref,
            "venue_independently_verified_by_replay": False,
        }

    def check_connection(self, url: str, *, testnet: bool) -> None:
        try:
            target = make_url(url)
            address = ipaddress.ip_address(self.server_ip)
        except (ArgumentError, ValueError) as exc:
            raise _unverified("Invalid approved database identity") from exc
        if (
            target.drivername != "postgresql+asyncpg" or target.query
            or (target.host, target.port or 5432, target.database) != (self.host, self.port, self.database)
            or (self.source_kind == "mainnet" and (testnet or not self.venue_verification_ref))
            or (self.source_kind == "synthetic" and not address.is_loopback)
        ):
            raise _unverified("Configured database or network does not match the approved evidence")

    def check_scope(
        self, *, timeframe: str, universe: str, symbols: list[str] | None,
        start: int, end: int, warmup_start: int, closed_through: int,
    ) -> None:
        stated = sorted(set(self.symbols)) if self.symbols is not None else None
        if (
            timeframe != self.timeframe or universe != self.universe or stated != symbols
            or min(warmup_start, start - FUNDING_READ_PAD_MS) < self.authorized_start_ms
            or end + FUNDING_READ_PAD_MS >= self.authorized_end_ms_exclusive
            or not 0 <= start < end <= closed_through
        ):
            raise _unverified("Requested symbol, timeframe or padded research window is outside authorized scope")

    def verify_pins(self, content: str, scope: str) -> None:
        if self.inputs_sha256 != content or self.intake_scope_sha256 != scope:
            raise _unverified("Loaded history or intake scope does not match the owner-approved pins")


def _unverified(detail: str) -> MarkHistoryError:
    return MarkHistoryError("mark_source_unverified", detail)


def load_evidence(identifier: str | None, *, intake: bool) -> DatasetEvidence:
    root = os.getenv("DAEVAI_P1A_EVIDENCE_DIR")
    if not root or identifier is None or not _EVIDENCE_ID.fullmatch(identifier):
        raise _unverified("Select an evidence record by ID from the owner-managed DAEVAI_P1A_EVIDENCE_DIR")
    registry = Path(root)
    if not registry.is_absolute():
        raise _unverified("The owner-managed evidence registry must be an absolute directory")
    try:
        registry = registry.resolve(strict=True)
        record = (registry / f"{identifier}.json").resolve(strict=True)
        if record.parent != registry:
            raise _unverified("Evidence record is outside the approved registry")
        with record.open("rb") as source:
            raw = source.read(_RECORD_LIMIT + 1)
        if len(raw) > _RECORD_LIMIT:
            raise _unverified("Evidence record exceeds its allowed size")
        evidence = DatasetEvidence.model_validate_json(raw)
    except (OSError, ValidationError) as exc:
        raise _unverified("Cannot read a valid record from the approved evidence registry") from exc
    if not intake and (not evidence.inputs_sha256 or not evidence.intake_scope_sha256):
        raise _unverified("Replay requires both owner-approved digest pins")
    return evidence


class BoundRead:
    """One read-only transaction for intake/replay extraction, including identity verification."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def verify_identity(self, evidence: DatasetEvidence) -> None:
        await self._session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        await self._session.execute(text("SET LOCAL statement_timeout = '30s'"))
        row = (await self._session.execute(text(
            "SELECT current_database(), host(inet_server_addr()), inet_server_port()"
        ))).one()
        if tuple(row) != (evidence.database, evidence.server_ip, evidence.port):
            raise _unverified("Active database identity does not match the owner evidence record")

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        # Preserve the caller's optional-table fallback without poisoning the read transaction.
        async with self._session.begin_nested():
            yield self._session
