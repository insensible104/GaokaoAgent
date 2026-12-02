"""SQLite persistence for durable automation state and audit history."""

from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .clock import Clock, SystemClock
from .contracts import (
    AuditRecord,
    AutomationJob,
    DeliveryAttempt,
    Goal,
    GoalStatus,
    TriggerEvent,
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _unjson(value: str | None, default: Any) -> Any:
    return default if value is None else json.loads(value)


class AutomationStore:
    """Own the automation database; it is separate from the PathFinder run store."""

    def __init__(self, path: str | Path = ":memory:", *, clock: Clock | None = None) -> None:
        self.clock = clock or SystemClock()
        self.connection = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    def close(self) -> None:
        self.connection.close()

    def _create_schema(self) -> None:
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS automation_jobs (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                task_name TEXT NOT NULL,
                interval_seconds INTEGER,
                next_due_at REAL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                max_attempts INTEGER NOT NULL,
                retry_backoff_seconds REAL NOT NULL,
                trigger_event_type TEXT,
                matcher_json TEXT NOT NULL,
                current_delivery_id TEXT,
                current_attempt_no INTEGER NOT NULL DEFAULT 0,
                current_trigger_event_id TEXT,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS automation_events (
                id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                occurred_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS automation_trigger_queue (
                job_id TEXT NOT NULL REFERENCES automation_jobs(id),
                event_id TEXT NOT NULL REFERENCES automation_events(id),
                status TEXT NOT NULL,
                PRIMARY KEY (job_id, event_id)
            );
            CREATE TABLE IF NOT EXISTS delivery_attempts (
                id TEXT PRIMARY KEY,
                job_id TEXT NOT NULL REFERENCES automation_jobs(id),
                attempt_no INTEGER NOT NULL,
                status TEXT NOT NULL,
                trigger_event_id TEXT,
                worker_id TEXT,
                leased_until REAL,
                started_at REAL,
                finished_at REAL,
                next_retry_at REAL,
                error TEXT,
                result_json TEXT
            );
            CREATE TABLE IF NOT EXISTS goals (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                checkpoint_json TEXT,
                version INTEGER NOT NULL,
                metadata_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS automation_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                action TEXT NOT NULL,
                at REAL NOT NULL,
                data_json TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_automation_due ON automation_jobs(status, next_due_at);
            CREATE INDEX IF NOT EXISTS idx_attempt_lease ON delivery_attempts(status, leased_until);
            """
        )

    def _audit(self, entity_type: str, entity_id: str, action: str, data: dict[str, Any] | None = None) -> None:
        self.connection.execute(
            "INSERT INTO automation_audit(entity_type, entity_id, action, at, data_json) VALUES (?, ?, ?, ?, ?)",
            (entity_type, entity_id, action, self.clock.now(), _json(data or {})),
        )

    def create_job(self, job: AutomationJob) -> AutomationJob:
        now = self.clock.now()
        next_due = job.next_due_at
        if next_due is None and job.interval_seconds is not None and job.trigger_event_type is None:
            next_due = now
        self.connection.execute(
            """INSERT INTO automation_jobs
            (id, name, task_name, interval_seconds, next_due_at, status, payload_json,
             max_attempts, retry_backoff_seconds, trigger_event_type, matcher_json,
             current_delivery_id, current_attempt_no, current_trigger_event_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job.id, job.name, job.task_name, job.interval_seconds, next_due, job.status,
                _json(job.payload), job.max_attempts, job.retry_backoff_seconds,
                job.trigger_event_type, _json(job.matcher), job.current_delivery_id,
                job.current_attempt_no, None, now,
            ),
        )
        self._audit("job", job.id, "job_created", {"task_name": job.task_name})
        return self.get_job(job.id)

    def get_job(self, job_id: str) -> AutomationJob:
        row = self.connection.execute("SELECT * FROM automation_jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown automation job: {job_id}")
        return self._job(row)

    def list_jobs(self) -> list[AutomationJob]:
        return [self._job(row) for row in self.connection.execute("SELECT * FROM automation_jobs ORDER BY id")]

    @staticmethod
    def _job(row: sqlite3.Row) -> AutomationJob:
        return AutomationJob(
            id=row["id"], name=row["name"], task_name=row["task_name"],
            interval_seconds=row["interval_seconds"], next_due_at=row["next_due_at"],
            status=row["status"], payload=_unjson(row["payload_json"], {}),
            max_attempts=row["max_attempts"], retry_backoff_seconds=row["retry_backoff_seconds"],
            trigger_event_type=row["trigger_event_type"], matcher=_unjson(row["matcher_json"], {}),
            current_delivery_id=row["current_delivery_id"], current_attempt_no=row["current_attempt_no"],
            current_trigger_event_id=row["current_trigger_event_id"],
        )

    def publish_trigger(self, event: TriggerEvent) -> list[AutomationJob]:
        self.connection.execute(
            "INSERT INTO automation_events(id, event_type, payload_json, occurred_at) VALUES (?, ?, ?, ?)",
            (event.id, event.event_type, _json(event.payload), event.occurred_at),
        )
        selected: list[AutomationJob] = []
        for job in self.list_jobs():
            if job.status == "active" and job.trigger_event_type == event.event_type and self._matches(job.matcher, event.payload):
                self.connection.execute(
                    "INSERT OR IGNORE INTO automation_trigger_queue(job_id, event_id, status) VALUES (?, ?, 'pending')",
                    (job.id, event.id),
                )
                selected.append(job)
                self._audit("job", job.id, "trigger_matched", {"event_id": event.id, "event_type": event.event_type})
        self._audit("trigger", event.id, "trigger_published", {"selected_job_ids": [job.id for job in selected]})
        return selected

    @classmethod
    def _matches(cls, matcher: dict[str, Any], payload: dict[str, Any]) -> bool:
        for path, expected in matcher.items():
            actual: Any = payload
            for part in path.split("."):
                if not isinstance(actual, dict) or part not in actual:
                    actual = None
                    break
                actual = actual[part]
            if isinstance(expected, dict):
                if "$in" in expected and actual not in expected["$in"]:
                    return False
                if "$contains" in expected and expected["$contains"] not in (actual or []):
                    return False
                if "$exists" in expected and bool(actual is not None) != bool(expected["$exists"]):
                    return False
                if "$eq" in expected and actual != expected["$eq"]:
                    return False
            elif actual != expected:
                return False
        return True

    def _reap_expired(self, now: float) -> None:
        rows = self.connection.execute(
            "SELECT * FROM delivery_attempts WHERE status = 'leased' AND leased_until <= ?", (now,)
        ).fetchall()
        for row in rows:
            self.connection.execute("UPDATE delivery_attempts SET status = 'expired', finished_at = ? WHERE id = ?", (now, row["id"]))
            self.connection.execute(
                "UPDATE automation_trigger_queue SET status = 'pending' WHERE job_id = ? AND event_id = ? AND status = 'leased'",
                (row["job_id"], row["trigger_event_id"]),
            )
            self.connection.execute(
                "UPDATE automation_jobs SET next_due_at = ?, updated_at = ? WHERE id = ? AND status = 'active'",
                (now, now, row["job_id"]),
            )
            self._audit("job", row["job_id"], "lease_expired", {"attempt_id": row["id"]})

    def claim_due(self, *, worker_id: str, lease_seconds: float = 30.0) -> DeliveryAttempt | None:
        now = self.clock.now()
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            self._reap_expired(now)
            row = self.connection.execute(
                """SELECT j.*, q.event_id AS queued_event_id
                FROM automation_jobs j
                LEFT JOIN automation_trigger_queue q ON q.job_id = j.id AND q.status = 'pending'
                WHERE j.status = 'active' AND (
                    (j.next_due_at IS NOT NULL AND j.next_due_at <= ?)
                    OR q.event_id IS NOT NULL
                )
                ORDER BY CASE WHEN q.event_id IS NOT NULL THEN 0 ELSE 1 END, COALESCE(j.next_due_at, ?), j.id
                LIMIT 1""",
                (now, now),
            ).fetchone()
            if row is None:
                self.connection.execute("COMMIT")
                return None
            job_id = row["id"]
            event_id = row["queued_event_id"]
            delivery_id = row["current_delivery_id"] or str(uuid.uuid4())
            attempt_no = int(row["current_attempt_no"] or 0) + 1
            attempt_id = str(uuid.uuid4())
            leased_until = now + lease_seconds
            if event_id:
                self.connection.execute(
                    "UPDATE automation_trigger_queue SET status = 'leased' WHERE job_id = ? AND event_id = ?",
                    (job_id, event_id),
                )
            self.connection.execute(
                """UPDATE automation_jobs SET current_delivery_id = ?, current_attempt_no = ?,
                current_trigger_event_id = ?, next_due_at = NULL, updated_at = ? WHERE id = ?""",
                (delivery_id, attempt_no, event_id, now, job_id),
            )
            self.connection.execute(
                """INSERT INTO delivery_attempts
                (id, job_id, attempt_no, status, trigger_event_id, worker_id, leased_until, started_at)
                VALUES (?, ?, ?, 'leased', ?, ?, ?, ?)""",
                (attempt_id, job_id, attempt_no, event_id, worker_id, leased_until, now),
            )
            self._audit("job", job_id, "delivery_claimed", {"attempt_id": attempt_id, "worker_id": worker_id, "attempt_no": attempt_no})
            self.connection.execute("COMMIT")
            return self.get_attempt(attempt_id)
        except Exception:
            self.connection.execute("ROLLBACK")
            raise

    def complete_attempt(self, attempt_id: str, *, result: dict[str, Any] | None = None) -> DeliveryAttempt:
        now = self.clock.now()
        attempt = self.get_attempt(attempt_id)
        if attempt.status != "leased":
            raise ValueError(f"attempt {attempt_id} is not leased")
        job = self.get_job(attempt.job_id)
        self.connection.execute(
            "UPDATE delivery_attempts SET status = 'succeeded', finished_at = ?, result_json = ? WHERE id = ?",
            (now, _json(result or {}), attempt_id),
        )
        if attempt.trigger_event_id:
            self.connection.execute(
                "UPDATE automation_trigger_queue SET status = 'delivered' WHERE job_id = ? AND event_id = ?",
                (job.id, attempt.trigger_event_id),
            )
        next_due = now + job.interval_seconds if job.interval_seconds is not None else None
        next_status = job.status if job.status == "cancelled" else (
            "active" if next_due is not None or job.trigger_event_type is not None else "completed"
        )
        self.connection.execute(
            """UPDATE automation_jobs SET status = ?, next_due_at = ?, current_delivery_id = NULL,
            current_attempt_no = 0, current_trigger_event_id = NULL, updated_at = ? WHERE id = ?""",
            (next_status, next_due, now, job.id),
        )
        self._audit("job", job.id, "delivery_succeeded", {"attempt_id": attempt_id, "execution_result_recorded": bool(result)})
        return self.get_attempt(attempt_id)

    def fail_attempt(self, attempt_id: str, error: str, *, retryable: bool = True) -> DeliveryAttempt:
        now = self.clock.now()
        attempt = self.get_attempt(attempt_id)
        if attempt.status != "leased":
            raise ValueError(f"attempt {attempt_id} is not leased")
        job = self.get_job(attempt.job_id)
        retry = retryable and attempt.attempt_no < job.max_attempts and job.status == "active"
        next_retry = now + job.retry_backoff_seconds * (2 ** (attempt.attempt_no - 1)) if retry else None
        self.connection.execute(
            "UPDATE delivery_attempts SET status = 'failed', finished_at = ?, next_retry_at = ?, error = ? WHERE id = ?",
            (now, next_retry, error, attempt_id),
        )
        if attempt.trigger_event_id:
            queue_status = "pending" if retry else ("cancelled" if job.status == "cancelled" else "dead")
            self.connection.execute(
                "UPDATE automation_trigger_queue SET status = ? WHERE job_id = ? AND event_id = ?",
                (queue_status, job.id, attempt.trigger_event_id),
            )
        status = "active" if retry else ("cancelled" if job.status == "cancelled" else "failed")
        self.connection.execute(
            """UPDATE automation_jobs SET status = ?, next_due_at = ?, current_delivery_id = ?,
            current_attempt_no = ?, current_trigger_event_id = ?, updated_at = ? WHERE id = ?""",
            (status, next_retry, job.current_delivery_id, job.current_attempt_no, job.current_trigger_event_id, now, job.id),
        )
        self._audit("job", job.id, "retry_scheduled" if retry else "delivery_failed", {"attempt_id": attempt_id, "error": error, "next_retry_at": next_retry})
        return self.get_attempt(attempt_id)

    def cancel_job(self, job_id: str, *, reason: str = "cancelled by operator") -> None:
        now = self.clock.now()
        self.connection.execute("UPDATE automation_jobs SET status = 'cancelled', next_due_at = NULL, updated_at = ? WHERE id = ?", (now, job_id))
        self.connection.execute("UPDATE automation_trigger_queue SET status = 'cancelled' WHERE job_id = ? AND status IN ('pending', 'leased')", (job_id,))
        self._audit("job", job_id, "job_cancelled", {"reason": reason})

    def get_attempt(self, attempt_id: str) -> DeliveryAttempt:
        row = self.connection.execute("SELECT * FROM delivery_attempts WHERE id = ?", (attempt_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown delivery attempt: {attempt_id}")
        return self._attempt(row)

    def list_attempts(self, job_id: str) -> list[DeliveryAttempt]:
        return [self._attempt(row) for row in self.connection.execute("SELECT * FROM delivery_attempts WHERE job_id = ? ORDER BY rowid", (job_id,))]

    @staticmethod
    def _attempt(row: sqlite3.Row) -> DeliveryAttempt:
        return DeliveryAttempt(
            id=row["id"], job_id=row["job_id"], attempt_no=row["attempt_no"], status=row["status"],
            trigger_event_id=row["trigger_event_id"], worker_id=row["worker_id"], leased_until=row["leased_until"],
            started_at=row["started_at"], finished_at=row["finished_at"], next_retry_at=row["next_retry_at"],
            error=row["error"], result=_unjson(row["result_json"], None),
        )

    def create_goal(self, goal: Goal) -> Goal:
        self.connection.execute(
            "INSERT INTO goals(id, title, status, checkpoint_json, version, metadata_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (goal.id, goal.title, goal.status, _json(goal.checkpoint) if goal.checkpoint is not None else None, goal.version, _json(goal.metadata), self.clock.now()),
        )
        self._audit("goal", goal.id, "goal_created", {"title": goal.title})
        return self.get_goal(goal.id)

    def get_goal(self, goal_id: str) -> Goal:
        row = self.connection.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if row is None:
            raise KeyError(f"unknown goal: {goal_id}")
        return Goal(id=row["id"], title=row["title"], status=row["status"], checkpoint=_unjson(row["checkpoint_json"], None), version=row["version"], metadata=_unjson(row["metadata_json"], {}))

    def _update_goal(self, goal_id: str, *, status: GoalStatus | None = None, checkpoint: dict[str, Any] | None = None, action: str, data: dict[str, Any] | None = None) -> Goal:
        goal = self.get_goal(goal_id)
        next_status = status or goal.status
        next_checkpoint = goal.checkpoint if checkpoint is None else checkpoint
        next_version = goal.version + (1 if checkpoint is not None else 0)
        self.connection.execute(
            "UPDATE goals SET status = ?, checkpoint_json = ?, version = ?, updated_at = ? WHERE id = ?",
            (next_status, _json(next_checkpoint) if next_checkpoint is not None else None, next_version, self.clock.now(), goal_id),
        )
        self._audit("goal", goal_id, action, {"status": next_status, "version": next_version, **(data or {})})
        return self.get_goal(goal_id)

    def resume_goal(self, goal_id: str) -> Goal:
        return self._update_goal(goal_id, status="running", action="goal_resumed")

    def checkpoint_goal(self, goal_id: str, checkpoint: dict[str, Any]) -> Goal:
        return self._update_goal(goal_id, status="running", checkpoint=checkpoint, action="goal_checkpointed")

    def set_goal_status(self, goal_id: str, status: GoalStatus) -> Goal:
        return self._update_goal(goal_id, status=status, action="goal_status_changed")

    def list_audit(self, *, entity_id: str | None = None) -> list[AuditRecord]:
        if entity_id is None:
            rows = self.connection.execute("SELECT * FROM automation_audit ORDER BY id").fetchall()
        else:
            rows = self.connection.execute("SELECT * FROM automation_audit WHERE entity_id = ? ORDER BY id", (entity_id,)).fetchall()
        return [AuditRecord(id=row["id"], entity_type=row["entity_type"], entity_id=row["entity_id"], action=row["action"], at=row["at"], data=_unjson(row["data_json"], {})) for row in rows]
