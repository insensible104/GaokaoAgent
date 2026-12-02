"""Small SQLite repository for durable local Harness state."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .domain import Artifact, Case, CaseFact, HumanTask, Run, RunEvent, RunStatus, utc_now


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, default=str)


@dataclass(frozen=True)
class RunAttempt:
    """Durable execution attempt metadata kept outside the domain contract."""

    attempt_id: str
    run_id: str
    attempt_no: int
    stage: str
    worker_id: str
    status: str
    started_at: str
    heartbeat_at: str
    finished_at: str | None = None
    error_class: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class RunLease:
    """Current or historical ownership record for a Run."""

    run_id: str
    worker_id: str
    claimed_at: str
    heartbeat_at: str
    lease_expires_at: str
    status: str
    attempt_no: int


@dataclass(frozen=True)
class CheckpointRecord:
    """Durable, idempotent output for a logical stage."""

    checkpoint_id: str
    run_id: str
    stage: str
    status: str
    attempt_no: int
    output: dict[str, Any]
    created_at: str
    completed_at: str | None = None


class SQLiteStore:
    """SQLite-backed store with short-lived connections for worker/API safety."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS cases (
                    case_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS case_facts (
                    fact_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    fact_type TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    supersedes_fact_id TEXT,
                    created_at TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    UNIQUE(case_id, fact_type, version),
                    FOREIGN KEY(case_id) REFERENCES cases(case_id)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    case_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    FOREIGN KEY(case_id) REFERENCES cases(case_id)
                );
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    artifact_refs TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    UNIQUE(run_id, sequence),
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS human_tasks (
                    task_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS run_leases (
                    run_id TEXT PRIMARY KEY,
                    worker_id TEXT NOT NULL,
                    claimed_at TEXT NOT NULL,
                    heartbeat_at TEXT NOT NULL,
                    lease_expires_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS run_attempts (
                    attempt_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    stage TEXT NOT NULL,
                    worker_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    heartbeat_at TEXT NOT NULL,
                    finished_at TEXT,
                    error_class TEXT,
                    error_message TEXT,
                    UNIQUE(run_id, attempt_no),
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE TABLE IF NOT EXISTS checkpoints (
                    checkpoint_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    output TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(run_id, stage),
                    FOREIGN KEY(run_id) REFERENCES runs(run_id)
                );
                CREATE INDEX IF NOT EXISTS events_by_run ON events(run_id, sequence);
                CREATE INDEX IF NOT EXISTS case_facts_by_case ON case_facts(case_id, fact_type, version);
                CREATE INDEX IF NOT EXISTS runs_by_status ON runs(status);
                CREATE INDEX IF NOT EXISTS attempts_by_run ON run_attempts(run_id, attempt_no);
                CREATE INDEX IF NOT EXISTS leases_by_expiry ON run_leases(status, lease_expires_at);
                """
            )

    def create_case(self, case: Case) -> Case:
        """Persist a Case once."""
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO cases(case_id, payload) VALUES (?, ?)",
                (case.case_id, _json(case.model_dump(mode="json"))),
            )
        return case

    def get_case(self, case_id: str) -> Case | None:
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM cases WHERE case_id = ?", (case_id,)).fetchone()
        return Case.model_validate(json.loads(row["payload"])) if row else None

    def append_case_fact(self, fact: CaseFact) -> CaseFact:
        """Append one immutable Case fact, returning the idempotent existing fact."""
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM case_facts WHERE idempotency_key = ?",
                (fact.idempotency_key,),
            ).fetchone()
            if existing:
                return self._case_fact_from_row(existing)
            connection.execute(
                """INSERT INTO case_facts(
                    fact_id, case_id, fact_type, version, payload, actor,
                    supersedes_fact_id, created_at, idempotency_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fact.fact_id,
                    fact.case_id,
                    fact.fact_type,
                    fact.version,
                    _json(fact.payload),
                    fact.actor,
                    fact.supersedes_fact_id,
                    fact.created_at.isoformat(),
                    fact.idempotency_key,
                ),
            )
        return fact

    def list_case_facts(self, case_id: str, *, fact_type: str | None = None) -> list[CaseFact]:
        """Return immutable Case facts in version order."""
        with self._connect() as connection:
            if fact_type is None:
                rows = connection.execute(
                    "SELECT * FROM case_facts WHERE case_id = "
                    "? ORDER BY version, created_at, rowid",
                    (case_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM case_facts WHERE case_id = ? AND fact_type = "
                    "? ORDER BY version, created_at, rowid",
                    (case_id, fact_type),
                ).fetchall()
        return [self._case_fact_from_row(row) for row in rows]

    @staticmethod
    def _case_fact_from_row(row: sqlite3.Row) -> CaseFact:
        return CaseFact(
            fact_id=row["fact_id"],
            case_id=row["case_id"],
            fact_type=row["fact_type"],
            version=row["version"],
            payload=json.loads(row["payload"]),
            actor=row["actor"],
            supersedes_fact_id=row["supersedes_fact_id"],
            created_at=row["created_at"],
            idempotency_key=row["idempotency_key"],
        )

    def create_run(self, run: Run) -> Run:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO runs(run_id, case_id, status, payload) VALUES (?, ?, ?, ?)",
                (run.run_id, run.case_id, run.status.value, _json(run.model_dump(mode="json"))),
            )
        return run

    def get_run(self, run_id: str) -> Run | None:
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return Run.model_validate(json.loads(row["payload"])) if row else None

    def list_runs(self, *, limit: int = 50, status: RunStatus | None = None) -> list[Run]:
        """Return recent durable Runs for operator queries."""
        bounded_limit = max(1, min(limit, 200))
        with self._connect() as connection:
            if status is None:
                rows = connection.execute(
                    "SELECT payload FROM runs ORDER BY rowid DESC LIMIT ?",
                    (bounded_limit,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT payload FROM runs WHERE status = ? ORDER BY rowid DESC LIMIT ?",
                    (status.value, bounded_limit),
                ).fetchall()
        return [Run.model_validate(json.loads(row["payload"])) for row in rows]

    def update_run(self, run: Run) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE runs SET status = ?, payload = ? WHERE run_id = ?",
                (run.status.value, _json(run.model_dump(mode="json")), run.run_id),
            )

    def claim_pending_run(
        self,
        worker_id: str = "pathfinder-worker",
        lease_seconds: float = 30,
    ) -> Run | None:
        """Atomically claim one pending Run and persist its lease and attempt."""
        now = utc_now()
        now_iso = now.isoformat()
        expires_iso = (now + timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT payload FROM runs WHERE status = 'pending' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if not row:
                connection.commit()
                return None
            run = Run.model_validate(json.loads(row["payload"]))
            running = run.transition(RunStatus.RUNNING)
            connection.execute(
                "UPDATE runs SET status = ?, payload = ? WHERE run_id = ?",
                (running.status.value, _json(running.model_dump(mode="json")), running.run_id),
            )
            latest = connection.execute(
                "SELECT COALESCE(MAX(attempt_no), 0) AS attempt_no FROM run_attempts WHERE run_id = ?",
                (running.run_id,),
            ).fetchone()
            attempt_no = int(latest["attempt_no"]) + 1
            connection.execute(
                """INSERT OR REPLACE INTO run_leases(
                    run_id, worker_id, claimed_at, heartbeat_at, lease_expires_at, status, attempt_no
                ) VALUES (?, ?, ?, ?, ?, 'active', ?)""",
                (running.run_id, worker_id, now_iso, now_iso, expires_iso, attempt_no),
            )
            connection.execute(
                """INSERT INTO run_attempts(
                    attempt_id, run_id, attempt_no, stage, worker_id, status,
                    started_at, heartbeat_at
                ) VALUES (?, ?, ?, ?, ?, 'running', ?, ?)""",
                (
                    f"attempt_{running.run_id}_{attempt_no}",
                    running.run_id,
                    attempt_no,
                    running.current_stage or "unassigned",
                    worker_id,
                    now_iso,
                    now_iso,
                ),
            )
            connection.commit()
            return running

    def recover_stale_runs(
        self,
        now: datetime | None = None,
        stale_after_seconds: float = 30,
    ) -> list[Run]:
        """Move expired or lease-less running Runs back to pending atomically."""
        current = now or utc_now()
        current_iso = current.isoformat()
        fallback_cutoff = (current - timedelta(seconds=stale_after_seconds)).isoformat()
        recovered: list[Run] = []
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT r.payload, l.run_id AS lease_run_id, l.status AS lease_status,
                          l.lease_expires_at
                   FROM runs r
                   LEFT JOIN run_leases l ON l.run_id = r.run_id
                   WHERE r.status = 'running'"""
            ).fetchall()
            for row in rows:
                lease_expired = (
                    row["lease_run_id"] is not None
                    and row["lease_status"] == "active"
                    and row["lease_expires_at"] <= current_iso
                )
                lease_missing_and_old = row["lease_run_id"] is None and json.loads(row["payload"])["updated_at"] <= fallback_cutoff
                if not (lease_expired or lease_missing_and_old):
                    continue
                run = Run.model_validate(json.loads(row["payload"]))
                pending = run.model_copy(update={"status": RunStatus.PENDING, "updated_at": current})
                connection.execute(
                    "UPDATE runs SET status = ?, payload = ? WHERE run_id = ?",
                    (pending.status.value, _json(pending.model_dump(mode="json")), pending.run_id),
                )
                connection.execute(
                    "UPDATE run_leases SET status = 'expired', heartbeat_at = ? WHERE run_id = ? AND status = 'active'",
                    (current_iso, pending.run_id),
                )
                connection.execute(
                    """UPDATE run_attempts
                       SET status = 'stale', finished_at = ?, heartbeat_at = ?
                       WHERE run_id = ? AND status = 'running'""",
                    (current_iso, current_iso, pending.run_id),
                )
                recovered.append(pending)
            connection.commit()
        return recovered

    def heartbeat_run(self, run_id: str, worker_id: str, lease_seconds: float = 30) -> bool:
        """Extend a worker lease only when the caller still owns it."""
        now = utc_now()
        with self._connect() as connection:
            result = connection.execute(
                """UPDATE run_leases
                   SET heartbeat_at = ?, lease_expires_at = ?
                   WHERE run_id = ? AND worker_id = ? AND status = 'active'""",
                (
                    now.isoformat(),
                    (now + timedelta(seconds=lease_seconds)).isoformat(),
                    run_id,
                    worker_id,
                ),
            )
            connection.execute(
                "UPDATE run_attempts SET heartbeat_at = ? WHERE run_id = ? AND status = 'running'",
                (now.isoformat(), run_id),
            )
        return result.rowcount == 1

    def get_run_lease(self, run_id: str) -> RunLease | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM run_leases WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return RunLease(
            run_id=row["run_id"],
            worker_id=row["worker_id"],
            claimed_at=row["claimed_at"],
            heartbeat_at=row["heartbeat_at"],
            lease_expires_at=row["lease_expires_at"],
            status=row["status"],
            attempt_no=row["attempt_no"],
        )

    def set_attempt_stage(self, run_id: str, attempt_no: int, stage: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE run_attempts SET stage = ? WHERE run_id = ? AND attempt_no = ?",
                (stage, run_id, attempt_no),
            )

    def release_run_lease(self, run_id: str, worker_id: str | None = None, status: str = "released") -> None:
        """Close a lease without deleting its audit record."""
        with self._connect() as connection:
            if worker_id is None:
                connection.execute(
                    "UPDATE run_leases SET status = ? WHERE run_id = ? AND status = 'active'",
                    (status, run_id),
                )
            else:
                connection.execute(
                    """UPDATE run_leases SET status = ?
                       WHERE run_id = ? AND worker_id = ? AND status = 'active'""",
                    (status, run_id, worker_id),
                )

    def requeue_run(self, run: Run) -> Run:
        """Persist a retryable Run back in the pending queue."""
        pending = run.model_copy(update={"status": RunStatus.PENDING, "updated_at": utc_now()})
        self.update_run(pending)
        return pending

    def cancel_run(self, run_id: str) -> Run | None:
        """Force a cooperative cancellation across pending and active Runs."""
        now = utc_now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT payload FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                connection.commit()
                return None
            run = Run.model_validate(json.loads(row["payload"]))
            if run.status not in {
                RunStatus.PENDING,
                RunStatus.RUNNING,
                RunStatus.PAUSED,
                RunStatus.WAITING_HUMAN,
            }:
                connection.commit()
                return run
            cancelled = run.model_copy(update={"status": RunStatus.CANCELLED, "updated_at": now})
            connection.execute(
                "UPDATE runs SET status = ?, payload = ? WHERE run_id = ?",
                (cancelled.status.value, _json(cancelled.model_dump(mode="json")), run_id),
            )
            connection.execute(
                "UPDATE run_leases SET status = 'cancelled' WHERE run_id = ? AND status = 'active'",
                (run_id,),
            )
            connection.execute(
                """UPDATE run_attempts SET status = 'cancelled', finished_at = ?
                   WHERE run_id = ? AND status = 'running'""",
                (now.isoformat(), run_id),
            )
            connection.commit()
            return cancelled

    def list_attempts(self, run_id: str) -> list[RunAttempt]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM run_attempts WHERE run_id = ? ORDER BY attempt_no", (run_id,)
            ).fetchall()
        return [self._attempt_from_row(row) for row in rows]

    def get_latest_attempt(self, run_id: str) -> RunAttempt | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM run_attempts WHERE run_id = ? ORDER BY attempt_no DESC LIMIT 1", (run_id,)
            ).fetchone()
        return self._attempt_from_row(row) if row else None

    def finish_attempt(
        self,
        run_id: str,
        attempt_no: int,
        status: str,
        error_class: str | None = None,
        error_message: str | None = None,
    ) -> None:
        now = utc_now().isoformat()
        with self._connect() as connection:
            connection.execute(
                """UPDATE run_attempts SET status = ?, finished_at = ?, heartbeat_at = ?,
                   error_class = ?, error_message = ? WHERE run_id = ? AND attempt_no = ?""",
                (status, now, now, error_class, error_message, run_id, attempt_no),
            )

    def put_checkpoint(
        self,
        run_id: str,
        stage: str,
        attempt_no: int,
        output: dict[str, Any],
        status: str = "completed",
        checkpoint_id: str | None = None,
    ) -> CheckpointRecord:
        now = utc_now().isoformat()
        identifier = checkpoint_id or f"checkpoint_{run_id}_{stage}"
        completed_at = now if status == "completed" else None
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO checkpoints(
                    checkpoint_id, run_id, stage, status, attempt_no, output, created_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id, stage) DO UPDATE SET
                    status = excluded.status,
                    attempt_no = excluded.attempt_no,
                    output = excluded.output,
                    completed_at = excluded.completed_at
                WHERE checkpoints.status <> 'completed'""",
                (identifier, run_id, stage, status, attempt_no, _json(output), now, completed_at),
            )
        checkpoint = self.get_checkpoint(run_id, stage)
        if checkpoint is None:
            raise RuntimeError(f"Checkpoint was not persisted: {run_id}/{stage}")
        return checkpoint

    def get_checkpoint(self, run_id: str, stage: str) -> CheckpointRecord | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM checkpoints WHERE run_id = ? AND stage = ?", (run_id, stage)
            ).fetchone()
        if not row:
            return None
        return CheckpointRecord(
            checkpoint_id=row["checkpoint_id"],
            run_id=row["run_id"],
            stage=row["stage"],
            status=row["status"],
            attempt_no=row["attempt_no"],
            output=json.loads(row["output"]),
            created_at=row["created_at"],
            completed_at=row["completed_at"],
        )

    @staticmethod
    def _attempt_from_row(row: sqlite3.Row) -> RunAttempt:
        return RunAttempt(
            attempt_id=row["attempt_id"],
            run_id=row["run_id"],
            attempt_no=row["attempt_no"],
            stage=row["stage"],
            worker_id=row["worker_id"],
            status=row["status"],
            started_at=row["started_at"],
            heartbeat_at=row["heartbeat_at"],
            finished_at=row["finished_at"],
            error_class=row["error_class"],
            error_message=row["error_message"],
        )

    def append_event(self, event: RunEvent) -> RunEvent:
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT * FROM events WHERE idempotency_key = ?", (event.idempotency_key,)
            ).fetchone()
            if existing:
                return self._event_from_row(existing)
            connection.execute(
                """INSERT INTO events(
                    event_id, run_id, sequence, event_type, payload, artifact_refs,
                    actor, timestamp, idempotency_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event.event_id,
                    event.run_id,
                    event.sequence,
                    event.event_type.value,
                    _json(event.payload),
                    _json(event.artifact_refs),
                    event.actor,
                    event.timestamp.isoformat(),
                    event.idempotency_key,
                ),
            )
        return event

    def list_events(self, run_id: str) -> list[RunEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM events WHERE run_id = ? ORDER BY sequence", (run_id,)
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> RunEvent:
        return RunEvent(
            event_id=row["event_id"],
            run_id=row["run_id"],
            sequence=row["sequence"],
            event_type=row["event_type"],
            payload=json.loads(row["payload"]),
            artifact_refs=json.loads(row["artifact_refs"]),
            actor=row["actor"],
            timestamp=row["timestamp"],
            idempotency_key=row["idempotency_key"],
        )

    def put_artifact(self, artifact: Artifact) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO artifacts(artifact_id, run_id, payload) VALUES (?, ?, ?)",
                (artifact.artifact_id, artifact.run_id, _json(artifact.model_dump(mode="json"))),
            )

    def get_artifacts(self, run_id: str) -> list[Artifact]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM artifacts WHERE run_id = ? ORDER BY rowid", (run_id,)
            ).fetchall()
        return [Artifact.model_validate(json.loads(row["payload"])) for row in rows]

    def put_human_task(self, task: HumanTask) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO human_tasks(task_id, run_id, status, payload) VALUES (?, ?, ?, ?)",
                (task.task_id, task.run_id, task.status, _json(task.model_dump(mode="json"))),
            )

    def get_human_task(self, task_id: str) -> HumanTask | None:
        with self._connect() as connection:
            row = connection.execute("SELECT payload FROM human_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return HumanTask.model_validate(json.loads(row["payload"])) if row else None

    def get_human_tasks(self, run_id: str) -> list[HumanTask]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM human_tasks WHERE run_id = ? ORDER BY rowid", (run_id,)
            ).fetchall()
        return [HumanTask.model_validate(json.loads(row["payload"])) for row in rows]
