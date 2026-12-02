"""Durable state for idempotent Tool Runtime calls."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

from ..contracts import ToolResult, ToolResultStatus


_PROCESS_LOCKS: dict[str, threading.RLock] = {}
_PROCESS_LOCKS_GUARD = threading.Lock()


@dataclass(frozen=True)
class ToolStateRecord:
    """One immutable call outcome stored in SQLite."""

    run_id: str
    call_id: str
    fingerprint: str
    idempotency_key: str
    status: ToolResultStatus
    result: ToolResult


@dataclass(frozen=True)
class ToolStateLookup:
    """Result of checking a call id and idempotency key."""

    outcome: str
    record: ToolStateRecord | None = None


class SQLiteToolStateStore:
    """Atomically persist typed ToolResults and recover them after restart."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(self.path.resolve())
        with _PROCESS_LOCKS_GUARD:
            self.lock = _PROCESS_LOCKS.setdefault(lock_key, threading.RLock())
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        with self.lock, self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tool_results (
                    run_id TEXT NOT NULL,
                    call_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    PRIMARY KEY (run_id, call_id),
                    UNIQUE (run_id, idempotency_key)
                )
                """
            )

    def lookup(
        self,
        *,
        run_id: str,
        call_id: str,
        fingerprint: str,
        idempotency_key: str,
    ) -> ToolStateLookup:
        """Find a cached result or identify a call/idempotency collision."""
        with self.lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM tool_results WHERE run_id = ? AND call_id = ?",
                (run_id, call_id),
            ).fetchone()
            if row is not None:
                record = self._record(row)
                if record.fingerprint != fingerprint:
                    return ToolStateLookup("duplicate", record)
                return ToolStateLookup("cached", record)

            row = connection.execute(
                "SELECT * FROM tool_results WHERE run_id = ? AND idempotency_key = ?",
                (run_id, idempotency_key),
            ).fetchone()
            if row is not None:
                record = self._record(row)
                if record.fingerprint != fingerprint:
                    return ToolStateLookup("conflict", record)
                return ToolStateLookup("cached", record)
            return ToolStateLookup("miss")

    def save(
        self,
        *,
        run_id: str,
        call_id: str,
        fingerprint: str,
        idempotency_key: str,
        result: ToolResult,
    ) -> ToolStateRecord:
        """Persist one complete typed result in one SQLite transaction."""
        record = ToolStateRecord(
            run_id=run_id,
            call_id=call_id,
            fingerprint=fingerprint,
            idempotency_key=idempotency_key,
            status=result.status,
            result=result,
        )
        payload = json.dumps(result.model_dump(mode="json"), sort_keys=True)
        with self.lock, self._connect() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO tool_results
                        (run_id, call_id, fingerprint, idempotency_key, status, result_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        call_id,
                        fingerprint,
                        idempotency_key,
                        result.status.value,
                        payload,
                    ),
                )
            except sqlite3.IntegrityError:
                existing = self.lookup(
                    run_id=run_id,
                    call_id=call_id,
                    fingerprint=fingerprint,
                    idempotency_key=idempotency_key,
                )
                if existing.outcome == "cached" and existing.record is not None:
                    return existing.record
                raise
        return record

    def count(self) -> int:
        """Return the number of canonical persisted call outcomes."""
        with self.lock, self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM tool_results").fetchone()
            return int(row["count"])

    @staticmethod
    def _record(row: sqlite3.Row) -> ToolStateRecord:
        result = ToolResult.model_validate(json.loads(row["result_json"]))
        return ToolStateRecord(
            run_id=row["run_id"],
            call_id=row["call_id"],
            fingerprint=row["fingerprint"],
            idempotency_key=row["idempotency_key"],
            status=ToolResultStatus(row["status"]),
            result=result,
        )


__all__ = ["SQLiteToolStateStore", "ToolStateLookup", "ToolStateRecord"]
