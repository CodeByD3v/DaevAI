"""Run log: records every collector run in ``collection_runs``.

A Service (start/stop/health/ready) registered right after the database
and event bus, before the storage and market services, so a run row
exists before any data is written and is closed after the last flush.

Never raises into the app: if the table is missing (migration not run)
or the database hiccups, it logs a warning and the collector carries on.
Run logging is bookkeeping -- it must not be able to stop data collection.

Run end states:
    clean    stop() ran (Ctrl+C / SIGTERM)
    crashed  found still open by the next start; closed at the last
             heartbeat (power loss, kill -9, laptop crash)
"""

from __future__ import annotations

import asyncio
import re
import socket
import subprocess
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sqlalchemy import insert, update

from core.database import Database
from core.health import HealthStatus
from core.logging import get_logger
from storage.models import CollectionRunRecord

log = get_logger(__name__)

HEARTBEAT_INTERVAL_S = 60.0
END_CLEAN = "clean"
END_CRASHED = "crashed"
_REVISION = re.compile(r"[0-9a-f]{7,40}|[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class CodeProvenance:
    source: Literal["git", "release_stamp", "unknown"]
    revision: str | None = None
    dirty: bool | None = None

    @property
    def version(self) -> str:
        if self.revision is None:
            return "unknown"
        if self.source == "git" and self.dirty is None:
            return f"{self.revision}-unknown"
        return f"{self.revision}-dirty" if self.dirty else self.revision


def detect_code_provenance(*, full: bool = False, root: Path | None = None) -> CodeProvenance:
    """Establish checkout provenance or read the identity of an extracted release."""
    root = root if root is not None else Path(__file__).resolve().parents[1]
    try:
        (root / ".git").lstat()
    except FileNotFoundError:
        try:
            version = (root / "VERSION").read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return CodeProvenance("unknown")
        return CodeProvenance("release_stamp", version) if _REVISION.fullmatch(version) else CodeProvenance("unknown")
    except OSError:
        return CodeProvenance("unknown")

    revision = ["git", "rev-parse", "HEAD"] if full else ["git", "rev-parse", "--short", "HEAD"]
    try:
        head = subprocess.run(revision, cwd=root, capture_output=True, timeout=5, check=True)
        sha = head.stdout.strip().decode("ascii")
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return CodeProvenance("unknown")
    if not _REVISION.fullmatch(sha):
        return CodeProvenance("unknown")
    try:
        changes = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, timeout=5, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return CodeProvenance("git", sha)
    return CodeProvenance("git", sha, bool(changes))


def detect_code_version(*, full: bool = False, root: Path | None = None) -> str:
    return detect_code_provenance(full=full, root=root).version


class RunLog:
    def __init__(
        self,
        database: Database,
        *,
        network: str,
        environment: str = "",
        code_version: str | None = None,
        heartbeat_interval_s: float = HEARTBEAT_INTERVAL_S,
        clock_ms: Callable[[], int] = lambda: int(time.time() * 1000),
    ) -> None:
        self._database = database
        self._network = network
        self._environment = environment
        self._code_version = code_version
        self._interval = heartbeat_interval_s
        self._clock_ms = clock_ms
        self._run_id: str | None = None
        self._task: asyncio.Task[None] | None = None
        self._failed = False

    @property
    def run_id(self) -> str | None:
        return self._run_id

    async def start(self) -> None:
        now = self._clock_ms()
        run_id = str(uuid.uuid4())
        try:
            provenance = await asyncio.to_thread(detect_code_provenance) if self._code_version is None else None
            version = provenance.version if provenance is not None else self._code_version
            async with self._database.session() as session:
                # Close runs a previous process never closed.
                await session.execute(
                    update(CollectionRunRecord)
                    .where(CollectionRunRecord.ended_ms.is_(None))
                    .values(
                        ended_ms=CollectionRunRecord.last_heartbeat_ms,
                        end_reason=END_CRASHED,
                    )
                )
                await session.execute(
                    insert(CollectionRunRecord).values(
                        run_id=run_id,
                        network=self._network,
                        environment=self._environment,
                        code_version=(version if version is not None else "unknown")[:64],
                        host=socket.gethostname()[:128],
                        started_ms=now,
                        last_heartbeat_ms=now,
                        ended_ms=None,
                        end_reason="",
                    )
                )
        except Exception as exc:  # noqa: BLE001 - bookkeeping must never stop collection
            self._failed = True
            log.warning("run_log.start_failed", error=str(exc),
                        hint="has `alembic upgrade head` been run?")
            return
        self._run_id = run_id
        log.info("run_log.started", run_id=run_id, network=self._network, code_version=version,
                 code_version_source=provenance.source if provenance is not None else "explicit",
                 code_dirty=provenance.dirty if provenance is not None else None)
        self._task = asyncio.create_task(self._heartbeat_loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        if self._run_id is None:
            return
        now = self._clock_ms()
        try:
            async with self._database.session() as session:
                await session.execute(
                    update(CollectionRunRecord)
                    .where(CollectionRunRecord.run_id == self._run_id)
                    .values(last_heartbeat_ms=now, ended_ms=now, end_reason=END_CLEAN)
                )
            log.info("run_log.finished", run_id=self._run_id)
        except Exception as exc:  # noqa: BLE001 - bookkeeping must never stop collection
            log.warning("run_log.finish_failed", error=str(exc))

    async def heartbeat(self) -> None:
        if self._run_id is None:
            return
        try:
            async with self._database.session() as session:
                await session.execute(
                    update(CollectionRunRecord)
                    .where(CollectionRunRecord.run_id == self._run_id)
                    .values(last_heartbeat_ms=self._clock_ms())
                )
        except Exception as exc:  # noqa: BLE001 - bookkeeping must never stop collection
            log.warning("run_log.heartbeat_failed", error=str(exc))

    async def _heartbeat_loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            await self.heartbeat()

    async def health(self) -> HealthStatus:
        # Bookkeeping only: never reports unhealthy, so it can't flip the
        # app's overall health. A failed start is visible in the log.
        detail = "run log unavailable (see warnings)" if self._failed else ""
        return HealthStatus(name="run_log", healthy=True, detail=detail)

    async def ready(self) -> bool:
        return True
