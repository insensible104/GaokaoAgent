"""SQLite persistence for scoped, immutable Harness memory records."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from ..contracts import MemoryRecord
from .policy import MemoryWritePolicy


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


class MemoryStore:
    """Persist only policy-admitted records, with explicit case/session scopes."""

    def __init__(self, path: str | Path, policy: MemoryWritePolicy | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.policy = policy or MemoryWritePolicy()
        lock_key = str(self.path.resolve())
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(lock_key, threading.RLock())
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        with self._lock, self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS memory_records (
                    memory_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    source_run_id TEXT NOT NULL,
                    case_id TEXT,
                    session_id TEXT,
                    scope_run_id TEXT,
                    content_json TEXT NOT NULL,
                    provenance TEXT NOT NULL,
                    acceptance_status TEXT NOT NULL,
                    version TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS memory_by_case
                    ON memory_records(case_id, kind, created_at);
                CREATE INDEX IF NOT EXISTS memory_by_session
                    ON memory_records(session_id, scope_run_id, kind, created_at);
                CREATE INDEX IF NOT EXISTS memory_by_run
                    ON memory_records(scope_run_id, source_run_id, kind, created_at);
                """
            )

    def write(
        self,
        record: MemoryRecord,
        *,
        case_id: str | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
        idempotency_key: str | None = None,
        source: Any | None = None,
    ) -> MemoryRecord:
        """Validate and atomically insert one immutable record.

        A repeated identical write returns the existing record. A changed
        payload using an existing identity is a conflict, never an update.
        """
        self.policy.validate(record, source=source)
        self._validate_scope(record, case_id=case_id, session_id=session_id)
        key = idempotency_key or record.memory_id
        with self._lock, self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT * FROM memory_records WHERE memory_id = ? OR idempotency_key = ?",
                (record.memory_id, key),
            ).fetchone()
            if existing is not None:
                if self._same_write(existing, record, case_id, session_id, run_id, key):
                    return self._record_from_row(existing)
                if record.kind == "case":
                    raise ValueError("memory immutable conflict: identity already exists")
                raise ValueError("memory conflict: identity or idempotency key already exists")
            connection.execute(
                """
                INSERT INTO memory_records(
                    memory_id, kind, source_run_id, case_id, session_id, scope_run_id,
                    content_json, provenance, acceptance_status, version,
                    idempotency_key, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
                """,
                (
                    record.memory_id,
                    record.kind,
                    record.source_run_id,
                    case_id,
                    session_id,
                    run_id,
                    _json(record.content),
                    record.provenance,
                    record.acceptance_status.value,
                    record.version,
                    key,
                ),
            )
        return record

    save = write
    put = write

    def promote_procedural(
        self,
        record: MemoryRecord,
        *,
        promotion_id: str,
        reviewer: str,
        version: str | None = None,
        idempotency_key: str | None = None,
    ) -> MemoryRecord:
        """Promote a procedural candidate as a new versioned record."""
        promoted = self.policy.promote(
            record,
            promotion_id=promotion_id,
            reviewer=reviewer,
            version=version,
        )
        return self.write(promoted, idempotency_key=idempotency_key)

    def get(self, memory_id: str) -> MemoryRecord | None:
        with self._lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM memory_records WHERE memory_id = ?", (memory_id,)
            ).fetchone()
        return self._record_from_row(row) if row else None

    def list(
        self,
        *,
        run_id: str | None = None,
        case_id: str | None = None,
        session_id: str | None = None,
        kind: str | None = None,
        include_failures: bool = True,
        limit: int = 50,
    ) -> list[MemoryRecord]:
        """Query memory by explicit scope without exposing RunEvents."""
        bounded_limit = max(1, min(int(limit), 200))
        clauses: list[str] = []
        parameters: list[Any] = []
        if case_id is not None and session_id is not None:
            clauses.append("(case_id = ? OR session_id = ?)")
            parameters.extend((case_id, session_id))
        elif case_id is not None:
            clauses.append("case_id = ?")
            parameters.append(case_id)
        elif session_id is not None:
            clauses.append("session_id = ?")
            parameters.append(session_id)
        if run_id is not None and case_id is None and session_id is None:
            clauses.append("(scope_run_id = ? OR source_run_id = ?)")
            parameters.extend((run_id, run_id))
        if kind is not None:
            clauses.append("kind = ?")
            parameters.append(kind)
        if not include_failures:
            clauses.append("kind <> 'failure'")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock, self._connect() as connection:
            rows = connection.execute(
                f"SELECT * FROM memory_records {where} ORDER BY rowid DESC LIMIT ?",
                (*parameters, bounded_limit),
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    query = list

    def count(self) -> int:
        with self._lock, self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM memory_records").fetchone()
        return int(row["count"])

    @staticmethod
    def _validate_scope(
        record: MemoryRecord,
        *,
        case_id: str | None,
        session_id: str | None,
    ) -> None:
        if record.kind == "case" and not case_id:
            raise ValueError("case memory requires case_id")
        if record.kind == "session" and not session_id:
            raise ValueError("session memory requires session_id")
        if case_id is not None and not case_id.strip():
            raise ValueError("case_id must be non-empty")
        if session_id is not None and not session_id.strip():
            raise ValueError("session_id must be non-empty")

    @staticmethod
    def _same_write(
        row: sqlite3.Row,
        record: MemoryRecord,
        case_id: str | None,
        session_id: str | None,
        run_id: str | None,
        idempotency_key: str,
    ) -> bool:
        return (
            row["memory_id"] == record.memory_id
            and row["idempotency_key"] == idempotency_key
            and row["case_id"] == case_id
            and row["session_id"] == session_id
            and row["scope_run_id"] == run_id
            and MemoryRecord.model_validate(
                {
                    "memory_id": row["memory_id"],
                    "kind": row["kind"],
                    "source_run_id": row["source_run_id"],
                    "content": json.loads(row["content_json"]),
                    "provenance": row["provenance"],
                    "acceptance_status": row["acceptance_status"],
                    "version": row["version"],
                }
            )
            == record
        )

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            memory_id=row["memory_id"],
            kind=row["kind"],
            source_run_id=row["source_run_id"],
            content=json.loads(row["content_json"]),
            provenance=row["provenance"],
            acceptance_status=row["acceptance_status"],
            version=row["version"],
        )


__all__ = ["MemoryStore"]
