"""Coordinator-local durable ledger, separate from the application database."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from research.access import ReadLease, _FrozenRead, utc_ms
from research.contracts import (
    MAX_SNAPSHOT_BYTES,
    AccessEvent,
    Freeze,
    InputAccounting,
    Outcome,
    ReadPlan,
    Registration,
    ResearchError,
    SnapshotRef,
    TrialEvent,
    TrialPlan,
)
from research.manifest import canonical_json, decode, digest

_COVERAGE_FAILURE_BYTES = 64 << 10

if TYPE_CHECKING:
    from research.controls import (
        ControlProgramme,
        ControlUsage,
        EngineeringEnvelope,
        OfficialHostEnvelope,
        PolicyActivation,
        ProgrammeBudget,
        Screen,
    )

_SCHEMA = """
CREATE TABLE IF NOT EXISTS registrations (
    id TEXT PRIMARY KEY,
    sha TEXT NOT NULL UNIQUE,
    body BLOB NOT NULL,
    parent_sha TEXT REFERENCES registrations(sha)
);
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY,
    trial_id TEXT NOT NULL UNIQUE,
    registration_id TEXT NOT NULL REFERENCES registrations(id),
    kind TEXT NOT NULL,
    body BLOB NOT NULL,
    configurations INTEGER NOT NULL,
    fits INTEGER NOT NULL,
    evaluations INTEGER NOT NULL,
    retry_of TEXT UNIQUE REFERENCES attempts(id)
);
CREATE INDEX IF NOT EXISTS attempts_by_registration ON attempts(registration_id, kind);
CREATE TABLE IF NOT EXISTS trial_events (
    sequence INTEGER PRIMARY KEY,
    attempt_id TEXT NOT NULL REFERENCES attempts(id),
    state TEXT NOT NULL,
    utc_ms INTEGER NOT NULL,
    reason TEXT
);
CREATE INDEX IF NOT EXISTS events_by_attempt ON trial_events(attempt_id, sequence);
CREATE TABLE IF NOT EXISTS freezes (
    id TEXT PRIMARY KEY,
    registration_id TEXT NOT NULL REFERENCES registrations(id),
    sha TEXT NOT NULL UNIQUE,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS consumed (
    freeze_id TEXT PRIMARY KEY REFERENCES freezes(id),
    grant_sha TEXT NOT NULL UNIQUE,
    access_id TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS contamination (
    grant_sha TEXT PRIMARY KEY,
    utc_ms INTEGER NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS access_events (
    sequence INTEGER PRIMARY KEY,
    freeze_id TEXT NOT NULL REFERENCES freezes(id),
    body BLOB NOT NULL,
    audit BLOB
);
CREATE TABLE IF NOT EXISTS access_input_accounting_v1 (
    freeze_id TEXT PRIMARY KEY REFERENCES consumed(freeze_id),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisitions (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL,
    destination TEXT NOT NULL,
    grant_sha TEXT NOT NULL,
    plan_sha TEXT NOT NULL,
    plan BLOB NOT NULL,
    reserved_bytes INTEGER NOT NULL,
    UNIQUE (root_id, destination)
);
CREATE TABLE IF NOT EXISTS acquisition_events (
    sequence INTEGER PRIMARY KEY,
    id TEXT NOT NULL REFERENCES acquisitions(id),
    state TEXT NOT NULL,
    content_id TEXT,
    manifest_sha TEXT,
    actual_bytes INTEGER,
    utc_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS acquisition_history ON acquisition_events(id, sequence);
CREATE TABLE IF NOT EXISTS acquisition_input_accounting_v1 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_coverage_failures_v1 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    sha TEXT NOT NULL,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_checkpoints_v1 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_staging_v2 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    payload_possible INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_outcomes_v1 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    reason TEXT NOT NULL,
    cleanup_pending INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS acquisition_recovery_pins_v1 (
    id TEXT PRIMARY KEY REFERENCES acquisitions(id),
    grant_sha TEXT NOT NULL,
    plan_sha TEXT NOT NULL,
    utc_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS coverage_audits (
    id TEXT PRIMARY KEY,
    acquisition_id TEXT NOT NULL REFERENCES acquisitions(id),
    manifest_sha TEXT NOT NULL,
    sha TEXT NOT NULL,
    body BLOB
);
CREATE TABLE IF NOT EXISTS control_policy (
    sha TEXT PRIMARY KEY,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS control_budgets (
    programme_sha TEXT PRIMARY KEY,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS control_enrollments_v1 (
    id TEXT PRIMARY KEY,
    programme_sha TEXT NOT NULL UNIQUE,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS control_host_envelopes_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_enrollments_v1(id),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS control_programmes (
    id TEXT PRIMARY KEY,
    sha TEXT NOT NULL UNIQUE REFERENCES control_budgets(programme_sha),
    body BLOB NOT NULL,
    utc_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS control_official_admissions_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id),
    host_sha TEXT NOT NULL,
    schedule_sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_attempts (
    programme_id TEXT NOT NULL REFERENCES control_programmes(id),
    scenario_id TEXT NOT NULL,
    replication INTEGER NOT NULL,
    seed TEXT NOT NULL,
    utc_ms INTEGER NOT NULL,
    PRIMARY KEY(programme_id, scenario_id, replication)
);
CREATE TABLE IF NOT EXISTS control_results (
    programme_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    replication INTEGER NOT NULL,
    detected INTEGER,
    utc_ms INTEGER NOT NULL,
    PRIMARY KEY(programme_id, scenario_id, replication),
    FOREIGN KEY(programme_id, scenario_id, replication)
        REFERENCES control_attempts(programme_id, scenario_id, replication)
);
CREATE TABLE IF NOT EXISTS control_interruptions_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id),
    utc_ms INTEGER NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_terminals_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id),
    state TEXT NOT NULL,
    utc_ms INTEGER NOT NULL,
    reason TEXT
);
CREATE TABLE IF NOT EXISTS control_pilot_caps_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id)
);
CREATE TABLE IF NOT EXISTS control_engineering_envelope_v1 (
    singleton INTEGER PRIMARY KEY CHECK (singleton=1),
    sha TEXT NOT NULL,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS control_engineering_charges_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id),
    envelope_sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_result_usage_v1 (
    programme_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    replication INTEGER NOT NULL,
    engine_calls INTEGER,
    inference_calls INTEGER,
    fit_calls INTEGER,
    elapsed_ms INTEGER,
    peak_rss_bytes INTEGER,
    artifact_bytes INTEGER,
    reason TEXT,
    PRIMARY KEY(programme_id, scenario_id, replication),
    FOREIGN KEY(programme_id, scenario_id, replication)
        REFERENCES control_results(programme_id, scenario_id, replication)
);
CREATE TABLE IF NOT EXISTS control_result_artifacts_v1 (
    programme_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    replication INTEGER NOT NULL,
    sha TEXT NOT NULL,
    body BLOB NOT NULL,
    PRIMARY KEY(programme_id, scenario_id, replication),
    FOREIGN KEY(programme_id, scenario_id, replication)
        REFERENCES control_results(programme_id, scenario_id, replication)
);
CREATE TABLE IF NOT EXISTS control_terminal_proofs_v1 (
    programme_id TEXT PRIMARY KEY REFERENCES control_programmes(id),
    ledger_sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS control_artifact_rejections_v1 (
    programme_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    replication INTEGER NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY(programme_id, scenario_id, replication),
    FOREIGN KEY(programme_id, scenario_id, replication)
        REFERENCES control_results(programme_id, scenario_id, replication)
);
CREATE TABLE IF NOT EXISTS study_designs (
    registration_id TEXT PRIMARY KEY REFERENCES registrations(id),
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS trial_plans (
    id TEXT PRIMARY KEY,
    registration_id TEXT NOT NULL REFERENCES registrations(id),
    sha TEXT NOT NULL,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS released_runs (
    id TEXT PRIMARY KEY,
    registration_id TEXT NOT NULL REFERENCES registrations(id),
    requester TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    projection_sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS release_manifest_pins_v1 (
    run_id TEXT PRIMARY KEY REFERENCES released_runs(id),
    manifest_sha TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS legacy_report_accounting_v1 (
    run_id TEXT PRIMARY KEY REFERENCES released_runs(id),
    root_id TEXT NOT NULL,
    root_identity TEXT NOT NULL,
    manifest_sha TEXT NOT NULL,
    bytes INTEGER NOT NULL CHECK (bytes > 0)
);
CREATE TABLE IF NOT EXISTS report_publications_v1 (
    run_id TEXT PRIMARY KEY,
    registration_id TEXT NOT NULL REFERENCES registrations(id),
    requester TEXT NOT NULL,
    grant_sha TEXT NOT NULL,
    root_id TEXT NOT NULL,
    root_identity TEXT NOT NULL,
    destination TEXT NOT NULL,
    stage_token TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL,
    stage_identity TEXT,
    reserved_bytes INTEGER NOT NULL,
    actual_bytes INTEGER,
    projection TEXT,
    manifest_sha TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS active_report_destination_v1
 ON report_publications_v1(root_id, destination COLLATE NOCASE) WHERE state != 'CLEANED';
CREATE TABLE IF NOT EXISTS report_workspace_reservations_v1 (
    run_id TEXT PRIMARY KEY REFERENCES report_publications_v1(run_id),
    bytes INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS report_workspaces_v1 (
    run_id TEXT PRIMARY KEY REFERENCES report_publications_v1(run_id),
    identity TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS report_unbound_empty_v1 (
    run_id TEXT NOT NULL REFERENCES report_publications_v1(run_id),
    kind TEXT NOT NULL CHECK (kind IN ('workspace', 'stage')),
    identity TEXT NOT NULL,
    PRIMARY KEY (run_id, kind)
);
CREATE TABLE IF NOT EXISTS frozen_report_interruptions_v1 (
    freeze_id TEXT PRIMARY KEY REFERENCES consumed(freeze_id),
    utc_ms INTEGER NOT NULL
);
"""


@dataclass(frozen=True, slots=True)
class ReportTarget:
    requester: str
    grant_sha: str
    root_id: str
    root_identity: str
    destination: str
    quota_bytes: int
    max_bytes: int
    needs_workspace: bool


@dataclass(frozen=True, slots=True)
class ReportStage:
    destination: str
    token: str
    state: str
    identity: str | None
    reserved_bytes: int
    projection: str | None
    manifest_sha: str | None
    work_identity: str | None
    work_bytes: int


class Registry:
    """Atomic reservations and append-only transitions on bounded SQLite locks."""

    def __init__(
        self, path: Path, *, clock: Callable[[], int] = utc_ms, max_bytes: int | None = None,
        check_binding: Callable[[], None] | None = None,
    ) -> None:
        self.path = path
        self._clock = clock
        self._max_bytes = max_bytes
        self._check_binding = check_binding
        if check_binding is None:
            with self._connection() as connection:
                connection.executescript(_SCHEMA)
        else:
            check_binding()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        try:
            check = self._check_binding
            if check is not None:
                check()
            target = self.path.as_uri() + "?mode=rw" if check is not None else self.path
            with closing(sqlite3.connect(target, uri=check is not None, timeout=3, isolation_level=None)) as connection:
                if check is not None:
                    check()
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA synchronous = FULL")
                if self._max_bytes is not None:
                    page_bytes, = connection.execute("PRAGMA page_size").fetchone()
                    allowed = self._max_bytes // page_bytes
                    current, = connection.execute("PRAGMA page_count").fetchone()
                    if allowed < 1 or current > allowed:
                        raise ResearchError("registry_storage_limit")
                    connection.execute(f"PRAGMA max_page_count = {allowed}")
                yield connection
        except sqlite3.Error as error:
            reason = ("registry_storage_limit" if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
                      else "registry_unavailable")
            raise ResearchError(reason) from None

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            yield connection

    @contextmanager
    def replay_worker(self) -> Iterator[None]:
        """Reserve one replay slot without blocking the audit or trial ledger."""
        with self._worker_lock(".replay-lock", "replay_worker_busy"):
            yield

    @contextmanager
    def control_worker(self) -> Iterator[None]:
        """Keep official recovery mutually exclusive with the running worker."""
        with self._worker_lock(".control-lock", "control_worker_busy"):
            yield

    @contextmanager
    def acquisition_worker(self) -> Iterator[None]:
        """Serialize acquisition and recovery; the OS releases the lock on exit."""
        with self._worker_lock(".acquisition-lock", "acquisition_in_progress"):
            yield

    @contextmanager
    def _worker_lock(self, suffix: str, busy: str) -> Iterator[None]:
        if self._check_binding is not None:
            self._check_binding()
        location = self.path.resolve()
        lock_file = location.with_name(location.name + suffix)
        try:
            connection = sqlite3.connect(lock_file, timeout=0, isolation_level=None)
        except sqlite3.Error:
            raise ResearchError("registry_unavailable") from None
        with closing(connection):
            try:
                connection.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as error:
                reason = (busy if error.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                          else "registry_unavailable")
                raise ResearchError(reason) from None
            yield

    @staticmethod
    def _registration(connection: sqlite3.Connection, registration_id: str) -> Registration:
        row = connection.execute("SELECT sha, body FROM registrations WHERE id = ?", (registration_id,)).fetchone()
        if row is None:
            raise ResearchError("unknown_registration")
        sha, body = row
        record = decode(Registration, body)
        if digest(body) != sha or record.registration_id != registration_id:
            raise ResearchError("registry_integrity")
        return record

    def registration(self, registration_id: str) -> Registration:
        with self._connection() as connection:
            return self._registration(connection, registration_id)

    def register(self, registration: Registration) -> None:
        record = decode(Registration, registration.canonical_bytes)
        with self._write() as connection:
            row = connection.execute("SELECT sha FROM registrations WHERE id = ?", (record.registration_id,)).fetchone()
            if row is not None:
                if self._registration(connection, record.registration_id) != record:
                    raise ResearchError("registration_conflict")
                return
            if record.parent_sha256 is not None:
                parent = connection.execute("SELECT id FROM registrations WHERE sha = ?", (record.parent_sha256,)).fetchone()
                if (parent is None or self._registration(connection, parent[0]).registered_ms >= record.registered_ms
                        or record.purpose == "qualified_prospective"):
                    raise ResearchError("invalid_registration_lineage")
            connection.execute("INSERT INTO registrations VALUES (?, ?, ?, ?)", (
                record.registration_id, record.sha256, record.canonical_bytes, record.parent_sha256,
            ))

    def reserve(self, plan: TrialPlan, *, report: ReportTarget | None = None) -> str:
        request = decode(TrialPlan, plan.canonical_bytes)
        attempt_id = uuid4().hex
        with self._write() as connection:
            record = self._registration(connection, request.registration_id)
            now = self._clock()
            if not record.registered_ms <= now <= record.deadline_ms:
                raise ResearchError("registration_deadline")
            if connection.execute("SELECT 1 FROM attempts WHERE trial_id = ?", (request.trial_id,)).fetchone():
                raise ResearchError("trial_already_registered")
            if request.retry_of is not None:
                self._check_retry(connection, request, record)
            used = connection.execute(
                "SELECT COALESCE(SUM(configurations),0), COALESCE(SUM(fits),0),"
                " COALESCE(SUM(evaluations),0) FROM attempts WHERE registration_id=? AND kind=?",
                (request.registration_id, request.kind),
            ).fetchone()
            budget = record.candidate_budget if request.kind == "candidate" else record.control_budget
            requested = (request.units.configurations, request.units.fits, request.units.evaluations)
            maximum = (budget.configurations, budget.fits, budget.evaluations)
            if any(before + need > cap for before, need, cap in zip(used, requested, maximum, strict=True)):
                raise ResearchError("budget_exhausted")
            connection.execute("INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (
                attempt_id, request.trial_id, request.registration_id, request.kind,
                request.canonical_bytes, *requested, request.retry_of,
            ))
            connection.execute("INSERT INTO trial_events VALUES (NULL, ?, 'STARTED', ?, NULL)", (attempt_id, now))
            if report is not None:
                self._reserve_report(connection, attempt_id, record, report)
        return attempt_id

    @staticmethod
    def _check_retry(connection: sqlite3.Connection, plan: TrialPlan, registration: Registration) -> None:
        ancestor = connection.execute("SELECT body FROM attempts WHERE id = ?", (plan.retry_of,)).fetchone()
        if ancestor is None:
            raise ResearchError("retry_not_permitted")
        previous = decode(TrialPlan, ancestor[0])
        history = connection.execute(
            "SELECT state, reason FROM trial_events WHERE attempt_id=? ORDER BY sequence", (plan.retry_of,),
        ).fetchall()
        count, = connection.execute(
            "SELECT COUNT(*) FROM attempts WHERE registration_id=? AND retry_of IS NOT NULL",
            (plan.registration_id,),
        ).fetchone()
        if (history != [("STARTED", None), ("ERROR", "infrastructure_before_result")]
                or previous.model_dump(exclude={"trial_id", "retry_of"})
                != plan.model_dump(exclude={"trial_id", "retry_of"})
                or count >= registration.retry_limit
                or connection.execute("SELECT 1 FROM attempts WHERE retry_of=?", (plan.retry_of,)).fetchone()):
            raise ResearchError("retry_not_permitted")

    def expose(self, attempt_id: str) -> None:
        self._transition(attempt_id, "EXPOSED", None)

    def finish(self, attempt_id: str, status: Outcome, reason: str | None = None) -> None:
        if status not in ("REJECTED", "ERROR", "INSUFFICIENT", "RECORDED", "PASS", "FAIL"):
            raise ResearchError("invalid_trial_transition")
        self._transition(attempt_id, status, reason)

    def mark_interrupted(self, attempt_id: str) -> None:
        """Called after the coordinator has verified a worker is no longer active."""
        self._transition(attempt_id, "INTERRUPTED", "worker_interrupted")

    def report_attempt_id(self, registration_id: str, trial_id: str) -> str:
        with self._connection() as connection:
            row = connection.execute("SELECT id FROM attempts WHERE registration_id=? AND trial_id=?",
                                     (registration_id, trial_id)).fetchone()
            if row is None:
                raise ResearchError("scope_denied")
            return str(row[0])

    def recover_trial_report(self, registration_id: str, attempt_id: str) -> str:
        """Called under the coordinator's exclusive replay lock."""
        with self._write() as connection:
            row = connection.execute(
                "SELECT e.state FROM trial_events e JOIN attempts a ON e.attempt_id=a.id"
                " WHERE a.id=? AND a.registration_id=? ORDER BY e.sequence DESC LIMIT 1",
                (attempt_id, registration_id),
            ).fetchone()
            if row is None:
                raise ResearchError("scope_denied")
            state = str(row[0])
            if state in ("STARTED", "EXPOSED"):
                self._append_trial_transition(connection, attempt_id, "INTERRUPTED", "worker_interrupted")
                return "INTERRUPTED"
            return state

    def _transition(self, attempt_id: str, state: str, reason: str | None) -> None:
        with self._write() as connection:
            self._append_trial_transition(connection, attempt_id, state, reason)

    def _append_trial_transition(
        self, connection: sqlite3.Connection, attempt_id: str, state: str, reason: str | None,
    ) -> None:
        row = connection.execute(
            "SELECT state FROM trial_events WHERE attempt_id = ? ORDER BY sequence DESC LIMIT 1", (attempt_id,),
        ).fetchone()
        if (row is None or row[0] not in ("STARTED", "EXPOSED")
                or state == "EXPOSED" and row[0] != "STARTED"
                or reason == "infrastructure_before_result" and row[0] != "STARTED"):
            raise ResearchError("invalid_trial_transition")
        event = TrialEvent.model_validate({
            "attempt_id": attempt_id, "state": state, "utc_ms": self._clock(), "reason": reason,
        })
        connection.execute("INSERT INTO trial_events VALUES (NULL, ?, ?, ?, ?)",
                           (event.attempt_id, event.state, event.utc_ms, event.reason))

    def trials(self, registration_id: str) -> tuple[TrialEvent, ...]:
        with self._connection() as connection:
            return tuple(TrialEvent(attempt_id=key, state=state, utc_ms=when, reason=reason)
                         for key, state, when, reason in connection.execute(
                             "SELECT e.attempt_id, e.state, e.utc_ms, e.reason FROM trial_events e"
                             " JOIN attempts a ON e.attempt_id=a.id WHERE a.registration_id=? ORDER BY e.sequence",
                             (registration_id,)))

    def approve_freeze(self, freeze: Freeze) -> None:
        approved = decode(Freeze, freeze.canonical_bytes)
        with self._write() as connection:
            registration = self._registration(connection, approved.registration_id)
            if (registration.purpose != "qualified_prospective"
                    or registration.sha256 != approved.registration_sha256
                    or registration.grant_sha256 != approved.grant_sha256
                    or not registration.registered_ms <= approved.frozen_ms <= registration.deadline_ms
                    or approved.evaluation.end > registration.deadline_ms):
                raise ResearchError("freeze_mismatch")
            row = connection.execute("SELECT body FROM freezes WHERE id = ?", (approved.freeze_id,)).fetchone()
            if row is not None:
                if row[0] != approved.canonical_bytes:
                    raise ResearchError("freeze_mismatch")
                return
            connection.execute("INSERT INTO freezes VALUES (?, ?, ?, ?)", (
                approved.freeze_id, approved.registration_id, approved.sha256, approved.canonical_bytes,
            ))

    def _consume(self, lease: ReadLease, freeze: Freeze, report: ReportTarget | None = None) -> str:
        lease.recheck()
        if (lease.operation != "evaluate-frozen" or lease.grant.sha256 != freeze.grant_sha256
                or lease.plan.evaluation != freeze.evaluation or lease.grant.source.venue != "synthetic"
                or lease._clock() < freeze.evaluation.end):
            raise ResearchError("freeze_mismatch")
        access_id = uuid4().hex
        with self._write() as connection:
            row = connection.execute("SELECT sha, body FROM freezes WHERE id=?", (freeze.freeze_id,)).fetchone()
            if row is None or row != (freeze.sha256, freeze.canonical_bytes):
                raise ResearchError("freeze_mismatch")
            self._check_frozen_clean(connection, freeze.grant_sha256)
            if connection.execute("SELECT 1 FROM consumed WHERE grant_sha=?", (freeze.grant_sha256,)).fetchone():
                raise ResearchError("grant_consumed")
            connection.execute("INSERT INTO consumed VALUES (?, ?, ?)", (freeze.freeze_id, freeze.grant_sha256, access_id))
            event = AccessEvent(access_id=access_id, state="STARTED", utc_ms=self._clock())
            audit = canonical_json({
                "requester": lease.plan.requester, "operation": lease.operation,
                "registration_sha256": freeze.registration_sha256, "freeze_sha256": freeze.sha256,
                "scope_sha256": lease.plan.sha256, "families": sorted({window.family for window in lease.windows}),
            })
            connection.execute("INSERT INTO access_events VALUES (NULL, ?, ?, ?)",
                               (freeze.freeze_id, event.canonical_bytes, audit))
            if report is not None:
                self._reserve_report(connection, freeze.freeze_id, self._registration(connection, freeze.registration_id),
                                     report)
        return access_id

    @contextmanager
    def frozen_access(
        self, lease: ReadLease, freeze: Freeze, *, report: ReportTarget | None = None,
    ) -> Iterator[ReadLease]:
        """Consume before yielding a read capability; interruption is never refunded."""
        try:
            access_id = self._consume(lease, freeze, report)
        except ResearchError as error:
            if error.reason != "registry_unavailable":
                self._log_denial(freeze.freeze_id, error.reason)
            raise
        session = _FrozenRead()
        status: str = "INTERRUPTED"
        try:
            yield replace(lease, _frozen_read=session)
            lease.recheck()
            status = "RECORDED"
        finally:
            session.open = False
            tracker = session.tracker
            summary = (tracker.summary() if tracker is not None else
                       InputAccounting(families={}, completeness="unknown", contamination="unknown"))
            if tracker is not None and tracker.violation:
                status = "CONTAMINATED"
            complete = summary.completeness == "complete"
            event = AccessEvent.model_validate({
                "access_id": access_id, "state": status, "utc_ms": self._clock(),
                "reason": summary.reason or (None if status == "RECORDED" else "evaluation_interrupted"),
                "rows": sum(counts.received_records for counts in summary.families.values()) if complete else None,
                "byte_count": summary.received_bytes,
            })
            with self._write() as connection:
                if status == "CONTAMINATED":
                    connection.execute("INSERT OR IGNORE INTO contamination VALUES (?, ?, ?)",
                                       (freeze.grant_sha256, event.utc_ms, event.reason))
                connection.execute("INSERT INTO access_events VALUES (NULL, ?, ?, ?)", (
                    freeze.freeze_id, event.canonical_bytes, None,
                ))
                connection.execute("INSERT INTO access_input_accounting_v1 VALUES (?, ?)",
                                   (freeze.freeze_id, summary.canonical_bytes))

    def _log_denial(self, freeze_id: str, reason: str) -> None:
        event = AccessEvent(access_id=uuid4().hex, state="DENIED", utc_ms=self._clock(), reason=reason,
                            rows=0, byte_count=0)
        with self._write() as connection:
            connection.execute(
                "INSERT INTO access_events (freeze_id, body) SELECT id, ? FROM freezes WHERE id=?",
                (event.canonical_bytes, freeze_id),
            )

    def mark_frozen_interrupted(self, freeze_id: str) -> None:
        """Recover a dead evaluation without claiming a final payload count."""
        with self._write() as connection:
            row = connection.execute("SELECT access_id FROM consumed WHERE freeze_id=?", (freeze_id,)).fetchone()
            if row is None:
                raise ResearchError("freeze_mismatch")
            events = [decode(AccessEvent, body) for body, in connection.execute(
                "SELECT body FROM access_events WHERE freeze_id=? ORDER BY sequence", (freeze_id,),
            )]
            if any(event.access_id == row[0] and event.state != "STARTED" for event in events):
                return
            event = AccessEvent(access_id=row[0], state="INTERRUPTED", utc_ms=self._clock(),
                                reason="worker_interrupted")
            connection.execute("INSERT INTO access_events (freeze_id, body) VALUES (?, ?)",
                               (freeze_id, event.canonical_bytes))
            unknown = InputAccounting(families={}, completeness="unknown", contamination="unknown",
                                      reason="worker_interrupted")
            connection.execute("INSERT INTO access_input_accounting_v1 VALUES (?, ?)",
                               (freeze_id, unknown.canonical_bytes))

    def recover_frozen_report(self, freeze: Freeze) -> str:
        """Record a consumed but unpublished freeze under the exclusive replay lock."""
        self.mark_frozen_interrupted(freeze.freeze_id)
        with self._write() as connection:
            contaminated = connection.execute("SELECT 1 FROM contamination WHERE grant_sha=?",
                                              (freeze.grant_sha256,)).fetchone() is not None
            if connection.execute("SELECT 1 FROM released_runs WHERE id=?", (freeze.freeze_id,)).fetchone():
                return "CONTAMINATED" if contaminated else "RELEASED"
            connection.execute("INSERT OR IGNORE INTO frozen_report_interruptions_v1 VALUES (?, ?)",
                               (freeze.freeze_id, self._clock()))
            return "CONTAMINATED" if contaminated else "INTERRUPTED"

    def access_events(self, freeze_id: str) -> tuple[AccessEvent, ...]:
        with self._connection() as connection:
            return tuple(decode(AccessEvent, body) for body, in connection.execute(
                "SELECT body FROM access_events WHERE freeze_id=? ORDER BY sequence", (freeze_id,),
            ))

    def frozen_input_accounting(self, freeze_id: str) -> InputAccounting:
        with self._connection() as connection:
            row = connection.execute("SELECT body FROM access_input_accounting_v1 WHERE freeze_id=?",
                                     (freeze_id,)).fetchone()
            if row is None:
                return InputAccounting(families={}, completeness="unknown", contamination="unknown")
            return decode(InputAccounting, row[0])

    def mark_frozen_contaminated(self, freeze_id: str) -> None:
        freeze = self.freeze(freeze_id)
        with self._write() as connection:
            event = AccessEvent(access_id=uuid4().hex, state="CONTAMINATED", utc_ms=self._clock(),
                                reason="contaminated_grant")
            write = connection.execute("INSERT OR IGNORE INTO contamination VALUES (?, ?, ?)",
                                       (freeze.grant_sha256, event.utc_ms, event.reason))
            if write.rowcount:
                connection.execute("INSERT INTO access_events (freeze_id, body) VALUES (?, ?)",
                                   (freeze_id, event.canonical_bytes))

    def require_frozen_clean(self, freeze: Freeze) -> None:
        with self._connection() as connection:
            self._check_frozen_clean(connection, freeze.grant_sha256)

    @staticmethod
    def _check_frozen_clean(connection: sqlite3.Connection, grant_sha: str) -> None:
        if connection.execute("SELECT 1 FROM contamination WHERE grant_sha=?", (grant_sha,)).fetchone():
            raise ResearchError("contaminated_grant")

    @staticmethod
    def _snapshot_usage(connection: sqlite3.Connection, root_id: str) -> list[tuple[str, int]]:
        return connection.execute(
            "SELECT e.state, COALESCE(e.actual_bytes,"
            " CASE WHEN e.state='STARTED' OR (o.cleanup_pending=1 AND COALESCE(s.payload_possible,1)=1)"
            " THEN a.reserved_bytes-COALESCE(length(f.body),0) ELSE 0 END)"
            " FROM acquisitions a JOIN acquisition_events e ON"
            " e.sequence=(SELECT MAX(sequence) FROM acquisition_events WHERE id=a.id)"
            " LEFT JOIN acquisition_outcomes_v1 o ON o.id=a.id"
            " LEFT JOIN acquisition_staging_v2 s ON s.id=a.id"
            " LEFT JOIN acquisition_coverage_failures_v1 f ON f.id=a.id WHERE a.root_id=?",
            (root_id,),
        ).fetchall()

    @staticmethod
    def _report_usage(connection: sqlite3.Connection, root_id: str) -> int:
        (used,) = connection.execute(
            "SELECT COALESCE(SUM(CASE WHEN r.state='RELEASED' THEN r.actual_bytes"
            " ELSE r.reserved_bytes+COALESCE(w.bytes,0) END),0)"
            " FROM report_publications_v1 r LEFT JOIN report_workspace_reservations_v1 w ON w.run_id=r.run_id"
            " WHERE r.root_id=? AND r.state!='CLEANED'", (root_id,),
        ).fetchone()
        (legacy,) = connection.execute(
            "SELECT COALESCE(SUM(bytes),0) FROM legacy_report_accounting_v1 WHERE root_id=?", (root_id,),
        ).fetchone()
        return int(used) + int(legacy)

    @staticmethod
    def _require_accounted_reports(connection: sqlite3.Connection) -> None:
        if connection.execute(
            "SELECT 1 FROM released_runs r"
            " WHERE NOT EXISTS(SELECT 1 FROM report_publications_v1 p WHERE p.run_id=r.id)"
            " AND NOT EXISTS(SELECT 1 FROM legacy_report_accounting_v1 a WHERE a.run_id=r.id) LIMIT 1"
        ).fetchone():
            raise ResearchError("historical_report_accounting_required")

    def _reserve_report(
        self, connection: sqlite3.Connection, run_id: str, record: Registration, target: ReportTarget,
    ) -> None:
        if record.grant_sha256 != target.grant_sha:
            raise ResearchError("scope_denied")
        self._require_accounted_reports(connection)
        retained = sum(size for _, size in self._snapshot_usage(connection, target.root_id))
        retained += self._audit_bytes(connection, target.root_id) + self._report_usage(connection, target.root_id)
        remaining = target.quota_bytes - retained
        available = min(target.max_bytes, remaining)
        work_bytes = remaining - available if target.needs_workspace else 0
        if available <= 0 or target.needs_workspace and work_bytes <= 8192:
            raise ResearchError("report_quota")
        if (connection.execute("SELECT 1 FROM acquisitions WHERE root_id=? AND destination=? COLLATE NOCASE",
                               (target.root_id, target.destination)).fetchone()
                or connection.execute("SELECT 1 FROM released_runs WHERE path=? COLLATE NOCASE",
                                      (target.destination,)).fetchone()
                or connection.execute(
                    "SELECT 1 FROM report_publications_v1 WHERE root_id=? AND destination=? COLLATE NOCASE"
                    " AND state!='CLEANED'", (target.root_id, target.destination),
                ).fetchone()):
            raise ResearchError("destination_reserved")
        connection.execute(
            "INSERT INTO report_publications_v1 VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'RESERVED', NULL, ?, NULL, NULL, NULL)",
            (run_id, record.registration_id, target.requester, target.grant_sha, target.root_id, target.root_identity,
             target.destination, uuid4().hex, available),
        )
        if target.needs_workspace:
            connection.execute("INSERT INTO report_workspace_reservations_v1 VALUES (?, ?)", (run_id, work_bytes))

    def report_stage(
        self, run_id: str, registration_id: str, lease: ReadLease, root_id: str, root_identity: str,
    ) -> ReportStage | None:
        lease.recheck()
        with self._connection() as connection:
            row = connection.execute(
                "SELECT registration_id, requester, grant_sha, root_id, root_identity, destination, stage_token,"
                " state, stage_identity, reserved_bytes, projection, manifest_sha, w.identity, COALESCE(q.bytes,0)"
                " FROM report_publications_v1 r LEFT JOIN report_workspaces_v1 w ON w.run_id=r.run_id"
                " LEFT JOIN report_workspace_reservations_v1 q ON q.run_id=r.run_id"
                " WHERE r.run_id=?", (run_id,),
            ).fetchone()
        if row is None:
            return None
        if row[:5] != (registration_id, lease.grant.requester, lease.grant.sha256, root_id, root_identity):
            raise ResearchError("scope_denied")
        return ReportStage(*row[5:])

    def bind_report_work(self, run_id: str, identity: str) -> None:
        with self._write() as connection:
            if not connection.execute(
                "INSERT INTO report_workspaces_v1 SELECT run_id, ? FROM report_publications_v1"
                " WHERE run_id=? AND state='RESERVED'", (identity, run_id),
            ).rowcount:
                raise ResearchError("report_integrity")

    def bind_report_stage(self, run_id: str, identity: str) -> None:
        with self._write() as connection:
            if not connection.execute(
                "UPDATE report_publications_v1 SET state='STAGING', stage_identity=?"
                " WHERE run_id=? AND state='RESERVED'", (identity, run_id),
            ).rowcount:
                raise ResearchError("report_integrity")

    def prepare_report(self, run_id: str, size: int, projection: str, manifest_sha: str) -> None:
        with self._write() as connection:
            if not connection.execute(
                "UPDATE report_publications_v1 SET state='PREPARED', actual_bytes=?, projection=?, manifest_sha=?"
                " WHERE run_id=? AND state='STAGING' AND ?>0 AND ?<=reserved_bytes",
                (size, projection, manifest_sha, run_id, size, size),
            ).rowcount:
                raise ResearchError("report_integrity")

    def finish_report_cleanup(
        self, run_id: str, *, unbound_workspace: str | None = None, unbound_stage: str | None = None,
    ) -> None:
        with self._write() as connection:
            if not connection.execute(
                "UPDATE report_publications_v1 SET state='CLEANED' WHERE run_id=? AND state!='RELEASED'"
                " AND NOT EXISTS (SELECT 1 FROM released_runs WHERE id=?)", (run_id, run_id),
            ).rowcount:
                raise ResearchError("report_integrity")

            connection.executemany(
                "INSERT INTO report_unbound_empty_v1 VALUES (?, ?, ?)",
                ((run_id, kind, key) for kind, key in (("workspace", unbound_workspace), ("stage", unbound_stage))
                 if key is not None),
            )

    def reserve_acquisition(
        self, lease: ReadLease, root_id: str, destination: str, quota_bytes: int,
    ) -> tuple[str, int]:
        lease.require_payload()
        if lease.operation != "snapshot" or lease.grant.source.retained_root != root_id:
            raise ResearchError("scope_denied")
        acquisition = uuid4().hex
        with self._write() as connection:
            self._require_accounted_reports(connection)
            current = self._snapshot_usage(connection, root_id)
            if any(state == "STARTED" for state, _ in current):
                raise ResearchError("acquisition_in_progress")
            retained = sum(size for _, size in current)
            retained += self._audit_bytes(connection, root_id) + self._report_usage(connection, root_id)
            available = min(MAX_SNAPSHOT_BYTES + _COVERAGE_FAILURE_BYTES, quota_bytes - retained)
            if available <= _COVERAGE_FAILURE_BYTES:
                raise ResearchError("snapshot_quota")
            if (connection.execute("SELECT 1 FROM acquisitions WHERE root_id=? AND destination=? COLLATE NOCASE",
                                   (root_id, destination)).fetchone()
                    or connection.execute("SELECT 1 FROM released_runs WHERE path=? COLLATE NOCASE",
                                          (destination,)).fetchone()
                    or connection.execute(
                        "SELECT 1 FROM report_publications_v1 WHERE root_id=? AND destination=? COLLATE NOCASE"
                        " AND state!='CLEANED'", (root_id, destination),
                    ).fetchone()):
                raise ResearchError("destination_reserved")
            connection.execute("INSERT INTO acquisitions VALUES (?, ?, ?, ?, ?, ?, ?)", (
                acquisition, root_id, destination, lease.grant.sha256, lease.plan.sha256,
                lease.plan.canonical_bytes, available,
            ))
            connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'STARTED', NULL, NULL, NULL, ?)",
                               (acquisition, self._clock()))
            connection.execute("INSERT INTO acquisition_staging_v2 VALUES (?, 0)", (acquisition,))
        return acquisition, available - _COVERAGE_FAILURE_BYTES

    def begin_acquisition_payload(self, key: str) -> None:
        with self._write() as connection:
            if self._last_acquisition(connection, key)[0] != "STARTED" or not connection.execute(
                "UPDATE acquisition_staging_v2 SET payload_possible=1 WHERE id=? AND payload_possible=0", (key,),
            ).rowcount:
                raise ResearchError("acquisition_conflict")

    @staticmethod
    def _last_acquisition(connection: sqlite3.Connection, key: str) -> tuple[str, str | None, str | None, int | None]:
        row = connection.execute(
            "SELECT state, content_id, manifest_sha, actual_bytes FROM acquisition_events"
            " WHERE id=? ORDER BY sequence DESC LIMIT 1", (key,),
        ).fetchone()
        if row is None:
            raise ResearchError("unknown_acquisition")
        state, content, manifest, size = row
        return state, content, manifest, size

    def prepare_acquisition(
        self, lease: ReadLease, reference: SnapshotRef, size: int, *, audit_id: str, audit_sha: str,
        accounting: InputAccounting | None = None,
    ) -> None:
        lease.require_payload()
        with self._write() as connection:
            row = connection.execute("SELECT grant_sha, plan_sha, reserved_bytes FROM acquisitions WHERE id=?",
                                     (reference.acquisition_id,)).fetchone()
            if row is None or row[:2] != (lease.grant.sha256, lease.plan.sha256) or not 0 < size <= row[2]:
                raise ResearchError("snapshot_quota")
            if self._last_acquisition(connection, reference.acquisition_id)[0] != "STARTED":
                raise ResearchError("acquisition_conflict")
            connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'PREPARED', ?, ?, ?, ?)",
                               (reference.acquisition_id, reference.content_id, reference.manifest_sha256,
                                size, self._clock()))
            connection.execute("INSERT INTO coverage_audits VALUES (?, ?, ?, ?, NULL)",
                               (audit_id, reference.acquisition_id, reference.manifest_sha256, audit_sha))
            if accounting is not None:
                connection.execute("INSERT INTO acquisition_input_accounting_v1 VALUES (?, ?)",
                                   (reference.acquisition_id, accounting.canonical_bytes))

    @staticmethod
    def _recovery_scope(lease: ReadLease, stored_sha: str, body: bytes) -> bool:
        original = decode(ReadPlan, body)
        if original.sha256 != stored_sha:
            raise ResearchError("registry_integrity")
        # Renewal may change only the controlling grant identity. The requester,
        # source, authorized footprint and any parent pin stay exactly bound.
        renewed = original.model_copy(update={"grant_id": lease.plan.grant_id, "grant_sha256": lease.plan.grant_sha256})
        return renewed == lease.plan

    def publish_acquisition(self, lease: ReadLease, reference: SnapshotRef, *, recovered: bool = False) -> None:
        lease.require_payload()
        if lease.operation != "snapshot" or lease.grant.purpose == "qualified_prospective":
            raise ResearchError("scope_denied")
        with self._write() as connection:
            row = connection.execute("SELECT grant_sha, plan_sha, plan FROM acquisitions WHERE id=?",
                                     (reference.acquisition_id,)).fetchone()
            state, content, manifest, size = self._last_acquisition(connection, reference.acquisition_id)
            scope_allowed = row is not None and (
                self._recovery_scope(lease, row[1], row[2]) if recovered
                else row[:2] == (lease.grant.sha256, lease.plan.sha256)
            )
            if (not scope_allowed or state not in ("PREPARED", "PUBLISHED")
                    or (content, manifest) != (reference.content_id, reference.manifest_sha256)):
                raise ResearchError("acquisition_conflict")
            if state == "PREPARED":
                connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'PUBLISHED', ?, ?, ?, ?)",
                                   (reference.acquisition_id, content, manifest, size, self._clock()))
                if recovered:
                    connection.execute("INSERT INTO acquisition_recovery_pins_v1 VALUES (?, ?, ?, ?)", (
                        reference.acquisition_id, lease.grant.sha256, lease.plan.sha256, self._clock(),
                    ))

    def acquisition_recovery(
        self, lease: ReadLease, key: str, root_id: str,
    ) -> tuple[str, str, SnapshotRef | None, str | None]:
        lease.require_payload()
        if (lease.operation != "snapshot" or lease.grant.purpose == "qualified_prospective"
                or lease.grant.source.retained_root != root_id):
            raise ResearchError("scope_denied")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT destination, plan_sha, plan FROM acquisitions WHERE id=? AND root_id=?",
                (key, root_id),
            ).fetchone()
            if row is None or not self._recovery_scope(lease, row[1], row[2]):
                raise ResearchError("scope_denied")
            state, content, manifest, _ = self._last_acquisition(connection, key)
            outcome = connection.execute("SELECT reason FROM acquisition_outcomes_v1 WHERE id=?", (key,)).fetchone()
            reference = (SnapshotRef(acquisition_id=key, content_id=content, manifest_sha256=manifest)
                         if content is not None and manifest is not None else None)
            return state, str(row[0]), reference, None if outcome is None else str(outcome[0])

    def retire_started_acquisitions(self, root_id: str) -> None:
        """Under the acquisition lock, retire dead workers using journal metadata only."""
        with self._write() as connection:
            keys = connection.execute(
                "SELECT a.id FROM acquisitions a JOIN acquisition_events e ON e.sequence="
                " (SELECT MAX(sequence) FROM acquisition_events WHERE id=a.id)"
                " WHERE a.root_id=? AND e.state='STARTED'", (root_id,),
            ).fetchall()
            for key, in keys:
                row = connection.execute("SELECT body FROM acquisition_checkpoints_v1 WHERE id=?", (key,)).fetchone()
                prior = (decode(InputAccounting, row[0]) if row else
                         InputAccounting(families={}, completeness="unknown", contamination="unknown"))
                outcome = prior.model_copy(update={"reason": "acquisition_interrupted",
                                                  "contamination": prior.contamination if prior.completeness
                                                  == "complete" else "unknown"})
                connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'INTERRUPTED', NULL, NULL, NULL, ?)",
                                   (key, self._clock()))
                connection.execute("INSERT INTO acquisition_outcomes_v1 VALUES (?, 'acquisition_interrupted', 1)",
                                   (key,))
                connection.execute("INSERT INTO acquisition_input_accounting_v1 VALUES (?, ?)",
                                   (key, outcome.canonical_bytes))

    def checkpoint_acquisition(self, key: str, accounting: InputAccounting) -> None:
        with self._write() as connection:
            if self._last_acquisition(connection, key)[0] != "STARTED":
                raise ResearchError("acquisition_conflict")
            connection.execute("INSERT INTO acquisition_checkpoints_v1 VALUES (?, ?) "
                               "ON CONFLICT(id) DO UPDATE SET body=excluded.body", (key, accounting.canonical_bytes))

    def pending_acquisition_cleanup(self, lease: ReadLease, root_id: str) -> tuple[str, ...]:
        lease.require_payload()
        if (lease.operation != "snapshot" or lease.grant.purpose == "qualified_prospective"
                or lease.grant.source.retained_root != root_id):
            raise ResearchError("scope_denied")
        with self._connection() as connection:
            return tuple(key for key, sha, body in connection.execute(
                "SELECT a.id, a.plan_sha, a.plan FROM acquisitions a JOIN acquisition_outcomes_v1 o ON o.id=a.id"
                " WHERE a.root_id=? AND o.cleanup_pending=1 ORDER BY a.id", (root_id,),
            ) if self._recovery_scope(lease, sha, body))

    def finish_acquisition_cleanup(self, key: str) -> None:
        with self._write() as connection:
            connection.execute("UPDATE acquisition_outcomes_v1 SET cleanup_pending=0 WHERE id=?", (key,))

    def reject_prepared_acquisition(self, lease: ReadLease, reference: SnapshotRef, root_id: str) -> None:
        state, _, pinned, _ = self.acquisition_recovery(lease, reference.acquisition_id, root_id)
        if pinned != reference or state != "PREPARED":
            raise ResearchError("acquisition_conflict")
        with self._write() as connection:
            key = reference.acquisition_id
            state, content, manifest, size = self._last_acquisition(connection, key)
            if (state, content, manifest) != ("PREPARED", reference.content_id, reference.manifest_sha256):
                raise ResearchError("acquisition_conflict")
            connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'ERROR', ?, ?, ?, ?)",
                               (key, content, manifest, size, self._clock()))
            connection.execute("INSERT INTO acquisition_outcomes_v1 VALUES (?, 'snapshot_integrity', 0)", (key,))

    def fail_acquisition(
        self, acquisition_id: str, *, accounting: InputAccounting | None = None, coverage: bytes | None = None,
    ) -> None:
        with self._write() as connection:
            if self._last_acquisition(connection, acquisition_id)[0] == "STARTED":
                connection.execute("INSERT INTO acquisition_events VALUES (NULL, ?, 'ERROR', NULL, NULL, NULL, ?)",
                                   (acquisition_id, self._clock()))
                connection.execute("INSERT INTO acquisition_outcomes_v1 VALUES (?, ?, 1)", (
                    acquisition_id, (accounting.reason if accounting else None) or "snapshot_publication_error",
                ))
                if accounting is not None:
                    connection.execute("INSERT INTO acquisition_input_accounting_v1 VALUES (?, ?)",
                                       (acquisition_id, accounting.canonical_bytes))
                if coverage is not None:
                    if len(coverage) > _COVERAGE_FAILURE_BYTES:
                        raise ResearchError("coverage_diagnostic_limit")
                    connection.execute("INSERT INTO acquisition_coverage_failures_v1 VALUES (?, ?, ?)",
                                       (acquisition_id, digest(coverage), coverage))

    def _acquisition_coverage_failure(self, acquisition_id: str) -> bytes | None:
        with self._connection() as connection:
            row = connection.execute("SELECT sha, body FROM acquisition_coverage_failures_v1 WHERE id=?",
                                     (acquisition_id,)).fetchone()
        if row is None:
            return None
        if digest(row[1]) != row[0]:
            raise ResearchError("registry_integrity")
        return bytes(row[1])

    def acquisition_input_accounting(self, acquisition_id: str) -> InputAccounting:
        with self._connection() as connection:
            row = connection.execute("SELECT body FROM acquisition_input_accounting_v1 WHERE id=?",
                                     (acquisition_id,)).fetchone()
            if row is None:
                return InputAccounting(families={}, completeness="unknown", contamination="unknown")
            return decode(InputAccounting, row[0])

    def snapshot_location(self, lease: ReadLease, reference: SnapshotRef, root_id: str) -> str:
        lease.require_snapshot(reference)
        with self._connection() as connection:
            state, content, manifest, _ = self._last_acquisition(connection, reference.acquisition_id)
            row = connection.execute(
                "SELECT destination, plan, plan_sha FROM acquisitions WHERE id=? AND root_id=?",
                (reference.acquisition_id, root_id),
            ).fetchone()
            if row is None or (state, content, manifest) != (
                "PUBLISHED", reference.content_id, reference.manifest_sha256,
            ):
                raise ResearchError("snapshot_integrity")
            plan = decode(ReadPlan, row[1])
            if plan.sha256 != row[2]:
                raise ResearchError("snapshot_integrity")
            if (not set(plan.markets).issubset(lease.plan.markets) or plan.source != lease.plan.source
                    or plan.purpose != lease.plan.purpose
                    or not all(any(allowed.contains(saved) for allowed in lease.plan.windows)
                               for saved in plan.windows)):
                raise ResearchError("scope_denied")
            return str(row[0])

    @staticmethod
    def _audit_bytes(connection: sqlite3.Connection, root_id: str) -> int:
        used, = connection.execute(
            "SELECT COALESCE(SUM(length(c.body)), 0) FROM coverage_audits c"
            " JOIN acquisitions a ON a.id=c.acquisition_id WHERE a.root_id=?", (root_id,),
        ).fetchone()
        failures, = connection.execute(
            "SELECT COALESCE(SUM(length(f.body)), 0) FROM acquisition_coverage_failures_v1 f"
            " JOIN acquisitions a ON a.id=f.id WHERE a.root_id=?", (root_id,),
        ).fetchone()
        return int(used) + int(failures)

    def retain_audit(
        self, lease: ReadLease, reference: SnapshotRef, root_id: str, audit_id: str, body: bytes, quota_bytes: int,
    ) -> None:
        self.snapshot_location(lease, reference, root_id)
        with self._write() as connection:
            lease.require_snapshot(reference)
            self._require_accounted_reports(connection)
            used = sum(size for _, size in self._snapshot_usage(connection, root_id))
            used += self._audit_bytes(connection, root_id) + self._report_usage(connection, root_id)
            if used + len(body) > quota_bytes:
                raise ResearchError("snapshot_quota")
            connection.execute("INSERT INTO coverage_audits VALUES (?, ?, ?, ?, ?)",
                               (audit_id, reference.acquisition_id, reference.manifest_sha256, digest(body), body))

    def audit_entry(
        self, lease: ReadLease, reference: SnapshotRef, root_id: str, audit_id: str,
    ) -> tuple[str, bytes | None]:
        self.snapshot_location(lease, reference, root_id)
        with self._connection() as connection:
            row = connection.execute(
                "SELECT sha, body FROM coverage_audits WHERE id=? AND acquisition_id=? AND manifest_sha=?",
                (audit_id, reference.acquisition_id, reference.manifest_sha256),
            ).fetchone()
            if row is None:
                raise ResearchError("unknown_coverage_audit")
            sha, body = row
            if body is not None and digest(body) != sha:
                raise ResearchError("snapshot_integrity")
            return str(sha), body

    def activate_control_policy(self, transition: PolicyActivation) -> None:
        from research.controls import PolicyActivation

        record = decode(PolicyActivation, transition.canonical_bytes)
        with self._write() as connection:
            connection.execute("INSERT OR IGNORE INTO control_policy VALUES (?, ?)", (record.sha256, record.canonical_bytes))
            body, = connection.execute("SELECT body FROM control_policy WHERE sha=?", (record.sha256,)).fetchone()
            if body != record.canonical_bytes:
                raise ResearchError("registry_integrity")

    def approve_control_budget(self, budget: ProgrammeBudget) -> None:
        from research.controls import ProgrammeBudget

        record = decode(ProgrammeBudget, budget.canonical_bytes)
        with self._write() as connection:
            connection.execute("INSERT OR IGNORE INTO control_budgets VALUES (?, ?)",
                               (record.programme_sha256, record.canonical_bytes))
            body, = connection.execute("SELECT body FROM control_budgets WHERE programme_sha=?",
                                       (record.programme_sha256,)).fetchone()
            if body != record.canonical_bytes:
                raise ResearchError("control_budget_conflict")

    def register_controls(self, programme: ControlProgramme) -> None:
        from research.controls import ControlProgramme

        plan = decode(ControlProgramme, programme.canonical_bytes)
        if plan.programme_id.startswith("pilot-"):
            raise ResearchError("control_pilot_unapproved")
        with self._write() as connection:
            connection.execute("INSERT OR IGNORE INTO control_enrollments_v1 VALUES (?, ?, ?)",
                               (plan.programme_id, plan.sha256, plan.canonical_bytes))
            body = connection.execute("SELECT body FROM control_enrollments_v1 WHERE id=?",
                                      (plan.programme_id,)).fetchone()
            if body != (plan.canonical_bytes,):
                raise ResearchError("control_programme_conflict")

    def require_control_registration(self, programme: ControlProgramme) -> None:
        with self._connection() as connection:
            enrolled = connection.execute("SELECT programme_sha, body FROM control_enrollments_v1 WHERE id=?",
                                          (programme.programme_id,)).fetchone()
            if enrolled != (programme.sha256, programme.canonical_bytes):
                raise ResearchError("control_programme_unregistered")

    def enrolled_control_programme(self, programme_id: str, programme_sha256: str) -> ControlProgramme:
        from research.controls import ControlProgramme

        with self._connection() as connection:
            row = connection.execute(
                "SELECT programme_sha, body FROM control_enrollments_v1 WHERE id=?", (programme_id,),
            ).fetchone()
        if row is None or row[0] != programme_sha256 or digest(row[1]) != programme_sha256:
            raise ResearchError("control_programme_unregistered")
        programme = decode(ControlProgramme, row[1])
        if programme.programme_id != programme_id or programme.programme_id.startswith("pilot-"):
            raise ResearchError("control_programme_unregistered")
        return programme

    @staticmethod
    def _control_budget(connection: sqlite3.Connection, plan: ControlProgramme) -> ProgrammeBudget:
        from research.controls import (
            CONTROL_SCENARIOS,
            REPLICATIONS,
            PolicyActivation,
            ProgrammeBudget,
        )

        approval = connection.execute("SELECT body FROM control_policy WHERE sha=?",
                                      (plan.activated_policy_sha256,)).fetchone()
        if approval is None or decode(PolicyActivation, approval[0]).sha256 != plan.activated_policy_sha256:
            raise ResearchError("control_policy_unapproved")
        saved = connection.execute("SELECT body FROM control_budgets WHERE programme_sha=?", (plan.sha256,)).fetchone()
        if saved is None:
            raise ResearchError("control_budget_unapproved")
        budget = decode(ProgrammeBudget, saved[0])
        replications = CONTROL_SCENARIOS * REPLICATIONS
        if (budget.programme_sha256 != plan.sha256 or budget.engine_calls < plan.engine_calls
                or budget.inference_calls < replications or budget.elapsed_ms < plan.estimated_ms
                or budget.artifact_bytes < replications * plan.measured_bytes_per_replication):
            raise ResearchError("control_budget_exhausted")
        return budget

    def check_control_budget(self, programme: ControlProgramme) -> ProgrammeBudget:
        from research.controls import ControlProgramme

        with self._connection() as connection:
            return self._control_budget(connection, decode(ControlProgramme, programme.canonical_bytes))

    def register_control_host(self, envelope: OfficialHostEnvelope) -> None:
        """Record reviewed host evidence under the trusted coordinator principal."""
        from research.controls import OfficialHostEnvelope

        record = decode(OfficialHostEnvelope, envelope.canonical_bytes)
        with self._write() as connection:
            if connection.execute("SELECT programme_sha FROM control_enrollments_v1 WHERE id=?",
                                  (record.programme_id,)).fetchone() != (record.programme_sha256,):
                raise ResearchError("control_host_mismatch")
            connection.execute("INSERT OR IGNORE INTO control_host_envelopes_v1 VALUES (?, ?)",
                               (record.programme_id, record.canonical_bytes))
            if connection.execute("SELECT body FROM control_host_envelopes_v1 WHERE programme_id=?",
                                  (record.programme_id,)).fetchone() != (record.canonical_bytes,):
                raise ResearchError("control_host_mismatch")

    @staticmethod
    def _control_idle(connection: sqlite3.Connection, plan: ControlProgramme) -> None:
        if connection.execute("SELECT 1 FROM control_programmes WHERE id=? OR sha=?",
                              (plan.programme_id, plan.sha256)).fetchone():
            raise ResearchError("control_programme_consumed")
        if connection.execute(
            "SELECT 1 FROM control_programmes p LEFT JOIN control_interruptions_v1 i ON i.programme_id=p.id"
            " LEFT JOIN control_terminals_v1 t ON t.programme_id=p.id"
            " WHERE i.programme_id IS NULL AND t.programme_id IS NULL LIMIT 1"
        ).fetchone():
            raise ResearchError("control_programme_busy")

    def preflight_controls(self, programme: ControlProgramme) -> None:
        """Check official admission without reserving the schedule."""
        from research.controls import ControlProgramme

        plan = decode(ControlProgramme, programme.canonical_bytes)
        with self._connection() as connection, connection:
            connection.execute("BEGIN")
            self._official_admission(connection, plan)

    def begin_controls(self, programme: ControlProgramme) -> ProgrammeBudget:
        """Authoritative official admission. An engineering worker cannot reserve this schedule."""
        from research.controls import ControlProgramme

        plan = decode(ControlProgramme, programme.canonical_bytes)
        with self._write() as connection:
            budget, host = self._official_admission(connection, plan)
            connection.execute("INSERT INTO control_programmes VALUES (?, ?, ?, ?)",
                               (plan.programme_id, plan.sha256, plan.canonical_bytes, self._clock()))
            connection.execute("INSERT INTO control_official_admissions_v1 VALUES (?, ?, ?)",
                               (plan.programme_id, host.sha256, host.schedule_sha256))
        return budget

    def _official_admission(
        self, connection: sqlite3.Connection, plan: ControlProgramme,
    ) -> tuple[ProgrammeBudget, OfficialHostEnvelope]:
        from research.control_generator import runtime_identity
        from research.controls import (
            REPLICATIONS,
            OfficialHostEnvelope,
            _verify_generators,
            control_schedule_sha256,
        )
        from research.limits import (
            OFFICIAL_ELAPSED_MS,
            OFFICIAL_PRIVATE_COMMIT_BYTES,
            OFFICIAL_REGISTRY_BYTES,
            OFFICIAL_TRANSIENT_BYTES,
            OFFICIAL_WORKING_SET_BYTES,
        )

        if plan.programme_id.startswith("pilot-"):
            raise ResearchError("control_pilot_unapproved")
        self._control_idle(connection, plan)
        budget = self._control_budget(connection, plan)
        _verify_generators(plan)
        if budget.fit_calls < plan.folds * REPLICATIONS:
            raise ResearchError("control_budget_exhausted")
        enrolled = connection.execute("SELECT programme_sha, body FROM control_enrollments_v1 WHERE id=?",
                                      (plan.programme_id,)).fetchone()
        if enrolled != (plan.sha256, plan.canonical_bytes):
            raise ResearchError("control_programme_unregistered")
        saved = connection.execute("SELECT body FROM control_host_envelopes_v1 WHERE programme_id=?",
                                   (plan.programme_id,)).fetchone()
        if saved is None:
            raise ResearchError("control_host_unqualified")
        host = decode(OfficialHostEnvelope, saved[0])
        if (host.programme_id != plan.programme_id or host.programme_sha256 != plan.sha256
                or host.budget_sha256 != budget.sha256 or host.owner_approval_ref != budget.approval_ref
                or host.generator_proofs != tuple(item.proof_sha256 for item in plan.scenarios)
                or host.runtime_sha256 != runtime_identity()
                or host.schedule_sha256 != control_schedule_sha256(plan)
                or (budget.peak_rss_bytes, host.private_commit_bytes, host.registry_bytes, host.transient_bytes)
                != (OFFICIAL_WORKING_SET_BYTES, OFFICIAL_PRIVATE_COMMIT_BYTES,
                    OFFICIAL_REGISTRY_BYTES, OFFICIAL_TRANSIENT_BYTES)):
            raise ResearchError("control_host_mismatch")
        if (plan.folds != 3 or not 0 < budget.elapsed_ms <= OFFICIAL_ELAPSED_MS
                or host.projected_elapsed_ms > budget.elapsed_ms
                or host.projected_artifact_bytes > budget.artifact_bytes
                or budget.artifact_bytes > min(2 << 30, host.registry_bytes)):
            raise ResearchError("control_budget_exhausted")
        self._require_live_control_host(host, budget)
        return budget, host

    def _require_live_control_host(self, host: OfficialHostEnvelope, budget: ProgrammeBudget) -> None:
        from research.limits import OFFICIAL_ELAPSED_MS, require_official_host

        if not 0 < budget.elapsed_ms <= OFFICIAL_ELAPSED_MS:
            raise ResearchError("control_budget_exhausted")
        observed = require_official_host(self.path)
        if (self._max_bytes != host.registry_bytes
                or (observed.execution_identity, observed.supervisor_sha256, observed.working_set_bytes,
                    observed.private_commit_bytes, observed.registry_bytes, observed.transient_bytes,
                    observed.elapsed_ms) != (host.execution_identity, host.supervisor_sha256, budget.peak_rss_bytes,
                                             host.private_commit_bytes, host.registry_bytes, host.transient_bytes,
                                             budget.elapsed_ms)):
            raise ResearchError("control_host_mismatch")

    def begin_control_pilot(self, programme: ControlProgramme) -> ProgrammeBudget:
        from research.controls import (
            ControlProgramme,
            EngineeringEnvelope,
            ProgrammeBudget,
            _verify_generators,
        )

        plan = decode(ControlProgramme, programme.canonical_bytes)
        if not plan.programme_id.startswith("pilot-") or plan.folds != 3:
            raise ResearchError("control_pilot_unapproved")
        _verify_generators(plan)
        with self._write() as connection:
            self._control_idle(connection, plan)
            enrolled = connection.execute(
                "SELECT sha, body FROM control_engineering_envelope_v1 WHERE singleton=1",
            ).fetchone()
            if enrolled is None:
                raise ResearchError("control_pilot_unenrolled")
            envelope = decode(EngineeringEnvelope, enrolled[1])
            if (envelope.sha256 != enrolled[0] or (plan.programme_id, plan.sha256) not in envelope.programmes
                    or envelope.generator_proofs != tuple(item.proof_sha256 for item in plan.scenarios)):
                raise ResearchError("control_pilot_unenrolled")
            if self._max_bytes is None or self._max_bytes > envelope.registry_bytes:
                raise ResearchError("control_pilot_storage_unbounded")
            count, = connection.execute(
                "SELECT COUNT(*) FROM control_engineering_charges_v1 WHERE envelope_sha=?", (envelope.sha256,),
            ).fetchone()
            budget = ProgrammeBudget(programme_sha256=plan.sha256, approval_ref=envelope.approval_ref,
                                     engine_calls=162, inference_calls=9, fit_calls=3, elapsed_ms=180_000,
                                     artifact_bytes=32 << 20, peak_rss_bytes=envelope.peak_rss_bytes)
            if any((count + 1) * required > allowed for required, allowed in (
                (budget.engine_calls, envelope.engine_calls), (budget.inference_calls, envelope.inference_calls),
                (budget.fit_calls, envelope.fit_calls), (budget.elapsed_ms, envelope.elapsed_ms),
                (budget.artifact_bytes, envelope.artifact_bytes),
            )):
                raise ResearchError("control_pilot_budget_exhausted")
            connection.execute("INSERT INTO control_budgets VALUES (?, ?)", (plan.sha256, budget.canonical_bytes))
            connection.execute("INSERT INTO control_programmes VALUES (?, ?, ?, ?)",
                               (plan.programme_id, plan.sha256, plan.canonical_bytes, self._clock()))
            connection.execute("INSERT INTO control_pilot_caps_v1 VALUES (?)", (plan.programme_id,))
            connection.execute("INSERT INTO control_engineering_charges_v1 VALUES (?, ?)",
                               (plan.programme_id, envelope.sha256))
        return budget

    def enroll_control_engineering(self, envelope: EngineeringEnvelope) -> None:
        """Enroll an immutable bounded grant under the trusted coordinator account."""
        from research.controls import EngineeringEnvelope

        record = decode(EngineeringEnvelope, envelope.canonical_bytes)
        with self._write() as connection:
            connection.execute("INSERT OR IGNORE INTO control_engineering_envelope_v1 VALUES (1, ?, ?)",
                               (record.sha256, record.canonical_bytes))
            if connection.execute("SELECT sha, body FROM control_engineering_envelope_v1 WHERE singleton=1"
                                  ).fetchone() != (record.sha256, record.canonical_bytes):
                raise ResearchError("control_pilot_envelope_conflict")

    @staticmethod
    def _control_pilot(connection: sqlite3.Connection, key: str) -> bool:
        return connection.execute("SELECT 1 FROM control_pilot_caps_v1 WHERE programme_id=?", (key,)).fetchone() is not None

    def _control_schedule(
        self, connection: sqlite3.Connection, plan: ControlProgramme, *, live: bool = False,
    ) -> tuple[str, int]:
        from research.controls import (
            REPLICATIONS,
            OfficialHostEnvelope,
            control_schedule_sha256,
        )

        if self._control_pilot(connection, plan.programme_id):
            charged = connection.execute(
                "SELECT 1 FROM control_engineering_charges_v1 c JOIN control_engineering_envelope_v1 e"
                " ON e.sha=c.envelope_sha WHERE c.programme_id=?", (plan.programme_id,),
            ).fetchone()
            if charged is None:
                raise ResearchError("control_pilot_unenrolled")
            return "pilot", 1
        admitted = connection.execute(
            "SELECT a.host_sha, a.schedule_sha, h.body FROM control_official_admissions_v1 a"
            " JOIN control_host_envelopes_v1 h USING (programme_id) WHERE a.programme_id=?",
            (plan.programme_id,),
        ).fetchone()
        if admitted is None:
            raise ResearchError("control_supervisor_unqualified")
        host = decode(OfficialHostEnvelope, admitted[2])
        if (host.sha256 != admitted[0] or host.programme_sha256 != plan.sha256
                or admitted[1] != host.schedule_sha256 or admitted[1] != control_schedule_sha256(plan)):
            raise ResearchError("control_host_mismatch")
        if live:
            budget = self._control_budget(connection, plan)
            if budget.sha256 != host.budget_sha256:
                raise ResearchError("control_host_mismatch")
            self._require_live_control_host(host, budget)
        return "control", REPLICATIONS

    @staticmethod
    def _control_terminal(connection: sqlite3.Connection, key: str) -> bool:
        return connection.execute(
            "SELECT 1 FROM control_terminals_v1 WHERE programme_id=?"
            " UNION ALL SELECT 1 FROM control_interruptions_v1 WHERE programme_id=?", (key, key),
        ).fetchone() is not None

    @staticmethod
    def _control_artifacts(
        connection: sqlite3.Connection, programme_id: str, byte_limit: int,
    ) -> sqlite3.Cursor:
        return connection.execute(
            "SELECT a.sha, CASE WHEN length(a.body)<=? THEN a.body END,"
            " r.detected, r.scenario_id, r.replication, w.seed"
            " FROM control_results r LEFT JOIN control_result_artifacts_v1 a"
            " USING (programme_id, scenario_id, replication) LEFT JOIN control_attempts w"
            " USING (programme_id, scenario_id, replication)"
            " WHERE r.programme_id=? AND r.detected IS NOT NULL ORDER BY r.scenario_id, r.replication",
            (byte_limit, programme_id),
        )

    def finish_controls(
        self, programme_id: str, *, reason: str | None = None, resource_check: Callable[[], None] | None = None,
    ) -> None:
        from research.control_artifacts import ControlArtifact, verify_control_artifact
        from research.controls import CONTROL_SCENARIOS, ControlProgramme
        from research.robustness import seed_for

        failure = None
        with self._write() as connection:
            if self._control_terminal(connection, programme_id):
                raise ResearchError("control_programme_consumed")
            saved = connection.execute("SELECT body FROM control_programmes WHERE id=?", (programme_id,)).fetchone()
            if saved is None:
                raise ResearchError("control_programme_unregistered")
            if reason is None:
                programme = decode(ControlProgramme, saved[0])
                domain, repetitions = self._control_schedule(connection, programme, live=True)
                scenarios = {item.scenario_id: item for item in programme.scenarios}
                rows = self._control_artifacts(connection, programme_id, ControlArtifact.byte_limit)
                ledger = sha256(b"daevai.research.control-terminal.v1\n")
                count = 0
                try:
                    for sha, body, detected, scenario, index, seed in rows:
                        if resource_check is not None:
                            resource_check()
                        try:
                            if (detected not in (0, 1) or body is None or scenario not in scenarios or not 0 <= index < repetitions
                                    or seed != f"{seed_for(programme.seed, f'{domain}-{scenario}', index):064x}"):
                                raise ResearchError("control_artifact_integrity")
                            verify_control_artifact(body, sha, programme, scenarios[scenario], index, seed, bool(detected))
                        except ResearchError as error:
                            connection.execute("INSERT INTO control_artifact_rejections_v1 VALUES (?, ?, ?, ?)",
                                               (programme_id, scenario, index, error.reason))
                            raise
                        if domain == "control":
                            ledger.update(canonical_json((scenario, index, seed, detected, sha)) + b"\n")
                        count += 1
                    if resource_check is not None:
                        resource_check()
                    if count != CONTROL_SCENARIOS * repetitions:
                        raise ResearchError("control_incomplete")
                    if domain == "control":
                        self._control_schedule(connection, programme, live=True)
                        connection.execute("INSERT INTO control_terminal_proofs_v1 VALUES (?, ?)",
                                           (programme_id, ledger.hexdigest()))
                except ResearchError as error:
                    failure, reason = error, error.reason
            state = "COMPLETED" if reason is None else "FAILED"
            connection.execute("INSERT INTO control_terminals_v1 VALUES (?, ?, ?, ?)",
                               (programme_id, state, self._clock(), reason))
        if failure is not None:
            raise failure

    def control_progress(self, programme_id: str) -> dict[str, object]:
        from research.controls import CONTROL_SCENARIOS, REPLICATIONS

        with self._connection() as connection:
            if not connection.execute("SELECT 1 FROM control_programmes WHERE id=?", (programme_id,)).fetchone():
                enrolled = connection.execute("SELECT programme_sha FROM control_enrollments_v1 WHERE id=?",
                                              (programme_id,)).fetchone()
                if enrolled is None:
                    raise ResearchError("control_programme_unregistered")
                approved = connection.execute("SELECT 1 FROM control_budgets WHERE programme_sha=?",
                                              enrolled).fetchone()
                return {"state": "APPROVED" if approved else "REGISTERED", "consumed": False}
            started, = connection.execute("SELECT COUNT(*) FROM control_attempts WHERE programme_id=?",
                                          (programme_id,)).fetchone()
            completed, invalid = connection.execute(
                "WITH counts AS (SELECT COUNT(*) total, COUNT(CASE WHEN a.reason IS NULL THEN r.detected END) valid"
                " FROM control_results r LEFT JOIN control_artifact_rejections_v1 a"
                " USING (programme_id, scenario_id, replication) WHERE r.programme_id=?)"
                " SELECT valid, total-valid FROM counts", (programme_id,),
            ).fetchone()
            last = connection.execute(
                "SELECT state, reason FROM control_terminals_v1 WHERE programme_id=?"
                " UNION ALL SELECT 'INTERRUPTED', reason FROM control_interruptions_v1"
                " WHERE programme_id=?", (programme_id, programme_id),
            ).fetchone()
            state, reason = last if last else ("IN_PROGRESS" if started else "RESERVED", None)
            return {"state": state, "reason": reason, "started": started, "completed": completed, "invalid": invalid,
                    "scheduled": CONTROL_SCENARIOS * (1 if self._control_pilot(connection, programme_id) else REPLICATIONS),
                    "unfinished": started - completed - invalid, "consumed": last is not None}

    def verified_control_screens(
        self, programme_id: str, programme_sha256: str, runtime_sha256: str,
    ) -> tuple[tuple[str, Screen], ...] | None:
        """Read only a completed, semantically checked official ledger bound to a study pin."""
        from research.control_artifacts import ControlArtifact
        from research.controls import (
            ControlProgramme,
            OfficialHostEnvelope,
            Replication,
            _verify_generators,
            screen,
        )

        with self._connection() as connection, connection:
            connection.execute("BEGIN")
            enrolled = connection.execute(
                "SELECT p.body, h.body, z.ledger_sha FROM control_programmes p"
                " JOIN control_official_admissions_v1 a ON a.programme_id=p.id"
                " JOIN control_host_envelopes_v1 h ON h.programme_id=p.id"
                " JOIN control_terminals_v1 t ON t.programme_id=p.id"
                " JOIN control_terminal_proofs_v1 z ON z.programme_id=p.id"
                " WHERE p.id=? AND p.sha=? AND t.state='COMPLETED'",
                (programme_id, programme_sha256),
            ).fetchone()
            if enrolled is None:
                return None
            programme = decode(ControlProgramme, enrolled[0])
            if programme.sha256 != programme_sha256 or programme.programme_id != programme_id:
                raise ResearchError("registry_integrity")
            domain, repetitions = self._control_schedule(connection, programme)
            host = decode(OfficialHostEnvelope, enrolled[1])
            if domain != "control" or host.runtime_sha256 != runtime_sha256:
                return None
            if host.generator_proofs != tuple(item.proof_sha256 for item in programme.scenarios):
                raise ResearchError("control_host_mismatch")
            _verify_generators(programme)
            ledger = sha256(b"daevai.research.control-terminal.v1\n")
            records: dict[str, list[Replication]] = {item.scenario_id: [] for item in programme.scenarios}
            for sha, body, detected, name, index, seed in self._control_artifacts(
                connection, programme_id, ControlArtifact.byte_limit,
            ):
                if (name not in records or index != len(records[name]) or index >= repetitions
                        or seed is None or type(detected) is not int or detected not in (0, 1)
                        or not isinstance(body, bytes) or digest(body) != sha):
                    raise ResearchError("control_artifact_integrity")
                ledger.update(canonical_json((name, index, seed, detected, sha)) + b"\n")
                records[name].append(Replication(index, bool(detected)))
            if ledger.hexdigest() != enrolled[2] or any(len(rows) != repetitions for rows in records.values()):
                raise ResearchError("control_artifact_integrity")
            return tuple((item.scenario_id, screen(item, records[item.scenario_id], activated=True))
                         for item in programme.scenarios)

    def interrupt_controls(self, programme_id: str) -> None:
        """Cancel a consumed programme only after excluding a live official worker."""
        with self.control_worker():
            self._interrupt_controls_locked(programme_id)

    def _interrupt_controls_locked(self, programme_id: str) -> None:
        with self._write() as connection:
            if self._control_terminal(connection, programme_id):
                return
            cursor = connection.execute(
                "INSERT OR IGNORE INTO control_interruptions_v1"
                " SELECT id, ?, 'control_interrupted' FROM control_programmes WHERE id=?",
                (self._clock(), programme_id),
            )
            if not cursor.rowcount and not connection.execute(
                "SELECT 1 FROM control_interruptions_v1 WHERE programme_id=?", (programme_id,),
            ).fetchone():
                raise ResearchError("control_programme_unregistered")

    def log_control_attempt(self, programme_id: str, scenario: str, index: int, seed: int) -> None:
        if type(seed) is not int:
            raise ResearchError("control_attempt_mismatch")
        self._reserve_control_attempt(programme_id, scenario, index, supplied_seed=seed)

    def start_official_control_attempt(self, programme_id: str, scenario: str, index: int) -> int:
        """Return a seed only after checking the live host and committing its attempt."""
        return self._reserve_control_attempt(programme_id, scenario, index)

    def _reserve_control_attempt(
        self, programme_id: str, scenario: str, index: int, *, supplied_seed: int | None = None,
    ) -> int:
        from research.controls import ControlProgramme
        from research.robustness import seed_for

        with self._write() as connection:
            saved = connection.execute("SELECT body FROM control_programmes WHERE id=?", (programme_id,)).fetchone()
            if saved is None:
                raise ResearchError("control_programme_unregistered")
            plan = decode(ControlProgramme, saved[0])
            if self._control_terminal(connection, programme_id):
                raise ResearchError("control_programme_consumed")
            domain, repetitions = self._control_schedule(connection, plan, live=True)
            scenario_position = next((i for i, row in enumerate(plan.scenarios) if row.scenario_id == scenario), None)
            if (scenario_position is None or type(index) is not int or not 0 <= index < repetitions
                    or supplied_seed is None and domain != "control"):
                raise ResearchError("control_attempt_mismatch")
            position = scenario_position * repetitions + index
            attempted, = connection.execute("SELECT COUNT(*) FROM control_attempts WHERE programme_id=?",
                                            (programme_id,)).fetchone()
            completed, = connection.execute("SELECT COUNT(*) FROM control_results WHERE programme_id=?"
                                             " AND detected IS NOT NULL", (programme_id,)).fetchone()
            if position < attempted:
                raise ResearchError("control_attempt_consumed")
            if position != attempted or completed != attempted:
                raise ResearchError("control_incomplete")
            seed = seed_for(plan.seed, f"{domain}-{scenario}", index)
            if supplied_seed is not None and supplied_seed != seed:
                raise ResearchError("control_attempt_mismatch")
            outcome = connection.execute("INSERT OR IGNORE INTO control_attempts VALUES (?, ?, ?, ?, ?)",
                                         (programme_id, scenario, index, f"{seed:064x}", self._clock()))
            if not outcome.rowcount:
                raise ResearchError("control_attempt_consumed")
        return seed

    def complete_control_attempt(
        self, programme_id: str, scenario: str, index: int, detected: bool | None,
        *, usage: ControlUsage | None = None, reason: str | None = None, artifact: bytes | None = None,
    ) -> None:
        from research.controls import ControlProgramme, ProgrammeBudget

        over_budget = False
        with self._write() as connection:
            saved = connection.execute("SELECT body FROM control_programmes WHERE id=?", (programme_id,)).fetchone()
            if saved is None:
                raise ResearchError("control_programme_unregistered")
            current = connection.execute("SELECT 1 FROM control_attempts"
                                         " WHERE programme_id=? AND scenario_id=? AND replication=?",
                                         (programme_id, scenario, index)).fetchone()
            if current is None:
                raise ResearchError("control_attempt_mismatch")
            if self._control_terminal(connection, programme_id):
                raise ResearchError("control_programme_consumed")
            plan = decode(ControlProgramme, saved[0])
            self._control_schedule(connection, plan, live=True)
            raw, = connection.execute("SELECT body FROM control_budgets WHERE programme_sha=?",
                                      (plan.sha256,)).fetchone()
            budget = decode(ProgrammeBudget, raw)
            values = ((None,) * 6 if usage is None else (usage.engine_calls, usage.inference_calls, usage.fit_calls,
                      usage.elapsed_ms, usage.peak_rss_bytes, usage.artifact_bytes))
            if usage is None and detected is not None:
                raise ResearchError("control_accounting_missing")
            if artifact is not None and (usage is None or len(artifact) != usage.artifact_bytes):
                raise ResearchError("control_accounting_invalid")
            if usage is not None:
                used = connection.execute(
                    "SELECT COALESCE(SUM(engine_calls),0), COALESCE(SUM(inference_calls),0),"
                    " COALESCE(SUM(fit_calls),0), COALESCE(SUM(elapsed_ms),0),"
                    " COALESCE(MAX(peak_rss_bytes),0), COALESCE(SUM(artifact_bytes),0)"
                    " FROM control_result_usage_v1 WHERE programme_id=?", (programme_id,),
                ).fetchone()
                assert used is not None
                caps = (budget.engine_calls, budget.inference_calls, budget.fit_calls, budget.elapsed_ms,
                        budget.peak_rss_bytes, budget.artifact_bytes)
                if any(type(value) is not int or not 0 <= value < (1 << 63) for value in values):
                    raise ResearchError("control_accounting_invalid")
                aggregate = (used[0] + usage.engine_calls, used[1] + usage.inference_calls,
                             used[2] + usage.fit_calls, used[3] + usage.elapsed_ms,
                             max(used[4], usage.peak_rss_bytes), used[5] + usage.artifact_bytes)
                over_budget = any(value > limit for value, limit in zip(aggregate, caps, strict=True))
                if over_budget:
                    detected, reason = None, "control_budget_exhausted"
                elif detected is not None and (usage.engine_calls, usage.inference_calls, usage.fit_calls) != (
                    plan.folds * 3 * 2, 1, plan.folds if scenario == "permuted-label" and artifact is not None else 0,
                ):
                    detected, reason = None, "control_work_mismatch"
            if detected is None and reason is None:
                reason = "control_invalid"
            outcome = connection.execute("INSERT OR IGNORE INTO control_results VALUES (?, ?, ?, ?, ?)",
                                         (programme_id, scenario, index, detected, self._clock()))
            if not outcome.rowcount:
                raise ResearchError("control_attempt_consumed")
            connection.execute("INSERT INTO control_result_usage_v1 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               (programme_id, scenario, index, *values, reason))
            if artifact is not None and not over_budget:
                connection.execute("INSERT INTO control_result_artifacts_v1 VALUES (?, ?, ?, ?, ?)",
                                   (programme_id, scenario, index, digest(artifact), artifact))
        if over_budget:
            raise ResearchError("control_budget_exhausted")

    def enroll_design(self, registration_id: str, body: bytes) -> None:
        from research.contracts import REGISTRATION_BYTES

        if len(body) > REGISTRATION_BYTES:
            raise ResearchError("contract_size_limit")
        with self._write() as connection:
            registration = self._registration(connection, registration_id)
            if digest(body) != registration.replay_sha256:
                raise ResearchError("design_mismatch")
            connection.execute("INSERT OR IGNORE INTO study_designs VALUES (?, ?)", (registration_id, body))
            saved, = connection.execute("SELECT body FROM study_designs WHERE registration_id=?",
                                        (registration_id,)).fetchone()
            if saved != body:
                raise ResearchError("registry_integrity")

    def design(self, registration: Registration) -> bytes:
        with self._connection() as connection:
            row = connection.execute("SELECT body FROM study_designs WHERE registration_id=?",
                                     (registration.registration_id,)).fetchone()
            if row is None or digest(row[0]) != registration.replay_sha256:
                raise ResearchError("design_mismatch")
            return bytes(row[0])

    def enroll_trial(self, plan: TrialPlan) -> None:
        record = decode(TrialPlan, plan.canonical_bytes)
        with self._write() as connection:
            registration = self._registration(connection, record.registration_id)
            if record.configuration_sha256 != registration.replay_sha256:
                raise ResearchError("trial_configuration_mismatch")
            connection.execute("INSERT OR IGNORE INTO trial_plans VALUES (?, ?, ?, ?)",
                               (record.trial_id, record.registration_id, record.sha256, record.canonical_bytes))
            existing = connection.execute("SELECT registration_id, sha, body FROM trial_plans WHERE id=?",
                                          (record.trial_id,)).fetchone()
            if existing != (record.registration_id, record.sha256, record.canonical_bytes):
                raise ResearchError("trial_plan_conflict")

    def trial(self, registration_id: str, trial_id: str) -> TrialPlan:
        with self._connection() as connection:
            row = connection.execute("SELECT sha, body FROM trial_plans WHERE id=? AND registration_id=?",
                                     (trial_id, registration_id)).fetchone()
            if row is None or digest(row[1]) != row[0]:
                raise ResearchError("unknown_trial")
            return decode(TrialPlan, row[1])

    def freeze(self, freeze_id: str) -> Freeze:
        with self._connection() as connection:
            row = connection.execute("SELECT sha, body FROM freezes WHERE id=?", (freeze_id,)).fetchone()
            if row is None or digest(row[1]) != row[0]:
                raise ResearchError("freeze_mismatch")
            return decode(Freeze, row[1])

    def record_release(
        self, run_id: str, registration_id: str, requester: str, path: str, projection: str, manifest_sha: str,
        *, lease: ReadLease | None = None, report_root: Path | None = None,
        frozen_grant_sha: str | None = None,
        trial_completion: tuple[Literal["RECORDED", "INSUFFICIENT"], str | None] | None = None,
    ) -> None:
        with self._write() as connection:
            record = self._registration(connection, registration_id)
            if record.purpose == "qualified_prospective" and frozen_grant_sha != record.grant_sha256:
                raise ResearchError("access_accounting_incomplete")
            if frozen_grant_sha is not None:
                self._check_frozen_clean(connection, frozen_grant_sha)
                if connection.execute("SELECT 1 FROM frozen_report_interruptions_v1 WHERE freeze_id=?",
                                      (run_id,)).fetchone():
                    raise ResearchError("report_interrupted")
                row = connection.execute(
                    "SELECT c.access_id, a.body FROM consumed c"
                    " JOIN access_input_accounting_v1 a ON a.freeze_id=c.freeze_id"
                    " JOIN freezes f ON f.id=c.freeze_id"
                    " WHERE c.freeze_id=? AND c.grant_sha=? AND f.registration_id=?",
                    (run_id, frozen_grant_sha, registration_id),
                ).fetchone()
                if row is None:
                    raise ResearchError("access_accounting_incomplete")
                summary = decode(InputAccounting, row[1])
                events = (decode(AccessEvent, body) for body, in connection.execute(
                    "SELECT body FROM access_events WHERE freeze_id=? ORDER BY sequence DESC", (run_id,),
                ))
                final = next((event for event in events if event.access_id == row[0]), None)
                if (final is None or final.state != "RECORDED" or summary.completeness != "complete"
                        or summary.contamination != "none_observed"):
                    raise ResearchError("access_accounting_incomplete")
            journal = connection.execute(
                "SELECT state, registration_id, requester, destination, projection, manifest_sha, grant_sha,"
                " root_id, root_identity, stage_identity, actual_bytes"
                " FROM report_publications_v1 WHERE run_id=?", (run_id,),
            ).fetchone()
            if journal is None or journal[:7] != (
                "PREPARED", registration_id, requester, path, projection, manifest_sha, record.grant_sha256,
            ):
                raise ResearchError("report_integrity")
            from research.report_storage import identity, valid_destination
            from research.reports import verified_release_size, verify

            operation = "run-development" if frozen_grant_sha is None else "evaluate-frozen"
            if (lease is None or report_root is None or lease.operation != operation
                    or (lease.grant.requester, lease.grant.sha256, lease.grant.source.retained_root)
                    != (requester, record.grant_sha256, journal[7])):
                raise ResearchError("scope_denied")
            lease.recheck()
            if (not valid_destination(path) or identity(report_root) != journal[8]
                    or not isinstance(journal[9], str) or type(journal[10]) is not int or journal[10] <= 0):
                raise ResearchError("report_integrity")
            out = report_root / path
            if identity(out) != journal[9]:
                raise ResearchError("report_integrity")
            manifest = verify(out, max_bytes=journal[10], expected_projection=projection,
                              expected_manifest=manifest_sha)
            if (verified_release_size(manifest, run_id=run_id, registration_sha=record.sha256) != journal[10]
                    or identity(report_root) != journal[8] or identity(out) != journal[9]):
                raise ResearchError("report_integrity")
            lease.recheck()
            if frozen_grant_sha is None and trial_completion is None:
                raise ResearchError("invalid_trial_transition")
            connection.execute("UPDATE report_publications_v1 SET state='RELEASED' WHERE run_id=?", (run_id,))
            connection.execute("INSERT INTO released_runs VALUES (?, ?, ?, ?, ?)",
                               (run_id, registration_id, requester, path, projection))
            connection.execute("INSERT INTO release_manifest_pins_v1 VALUES (?, ?)", (run_id, manifest_sha))
            if trial_completion is not None:
                if (frozen_grant_sha is not None or not connection.execute(
                    "SELECT 1 FROM attempts WHERE id=? AND registration_id=?", (run_id, registration_id),
                ).fetchone()):
                    raise ResearchError("invalid_trial_transition")
                status, reason = trial_completion
                if status not in ("RECORDED", "INSUFFICIENT"):
                    raise ResearchError("invalid_trial_transition")
                self._append_trial_transition(connection, run_id, status, reason)
            lease.recheck()

    def account_legacy_report(
        self, run_id: str, registration_id: str, lease: ReadLease, root: Path, quota_bytes: int,
    ) -> int:
        """Charge an existing pinned historical release after verifying its original bytes."""
        from research.report_storage import identity, valid_destination
        from research.reports import verified_release_size, verify

        with self._write() as connection:
            record = self._registration(connection, registration_id)
            requester = lease.grant.requester
            operation = "evaluate-frozen" if record.purpose == "qualified_prospective" else "verify"
            if lease.operation != operation or lease.grant.sha256 != record.grant_sha256:
                raise ResearchError("scope_denied")
            lease.recheck()
            path, projection, manifest_sha = self._released_run(connection, run_id, registration_id, requester)
            if connection.execute("SELECT 1 FROM report_publications_v1 WHERE run_id=?", (run_id,)).fetchone():
                raise ResearchError("legacy_report_required")
            if not valid_destination(path):
                raise ResearchError("report_integrity")
            root_id, root_identity = lease.grant.source.retained_root, identity(root)
            out = root / path
            report_identity = identity(out)
            manifest = verify(out, max_bytes=quota_bytes, expected_projection=projection,
                              expected_manifest=manifest_sha)
            size = verified_release_size(manifest, run_id=run_id, registration_sha=record.sha256)
            if (root_identity, report_identity) != (identity(root), identity(out)):
                raise ResearchError("report_integrity")
            values = (root_id, root_identity, manifest_sha, size)
            prior = connection.execute(
                "SELECT root_id, root_identity, manifest_sha, bytes FROM legacy_report_accounting_v1 WHERE run_id=?",
                (run_id,),
            ).fetchone()
            if prior is None:
                connection.execute("INSERT INTO legacy_report_accounting_v1 VALUES (?, ?, ?, ?, ?)", (run_id, *values))
            elif prior != values:
                raise ResearchError("report_integrity")
            lease.recheck()
            return size

    def released_run(self, run_id: str, registration_id: str, requester: str) -> tuple[str, str, str]:
        with self._connection() as connection:
            return self._released_run(connection, run_id, registration_id, requester)

    @staticmethod
    def _released_run(
        connection: sqlite3.Connection, run_id: str, registration_id: str, requester: str,
    ) -> tuple[str, str, str]:
        row = connection.execute(
            "SELECT r.path, r.projection_sha, p.manifest_sha FROM released_runs r"
            " LEFT JOIN release_manifest_pins_v1 p ON p.run_id=r.id"
            " WHERE r.id=? AND r.registration_id=? AND r.requester=?",
            (run_id, registration_id, requester),
        ).fetchone()
        if row is None:
            raise ResearchError("scope_denied")
        if row[2] is None:
            raise ResearchError("release_manifest_unpinned")
        return str(row[0]), str(row[1]), str(row[2])
