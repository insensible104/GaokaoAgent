"""SQLite WAL event store with CAS optimistic locking, idempotent append, and VCR tape store."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Callable

from .reducer import compute_state_hash, reduce_event
from .schemas import EventType, RunEvent, RunState, RunStatus, utc_now_iso


class VersionConflictError(RuntimeError):
    """Raised when expected_version does not match current persisted run version."""


class RunNotFoundError(KeyError):
    """Raised when run_id is not found in EventStore."""


class EventStore:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self._persistent_conn: sqlite3.Connection | None = None
        if self.db_path == ":memory:":
            self._persistent_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        if self._persistent_conn is not None:
            return self._persistent_conn
        conn = sqlite3.connect(self.db_path, timeout=30.0, isolation_level=None)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _close_if_ephemeral(self, conn: sqlite3.Connection) -> None:
        if self._persistent_conn is None:
            conn.close()

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    state_hash TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    seq INTEGER NOT NULL,
                    version INTEGER NOT NULL,
                    run_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    intent_id TEXT,
                    wait_token TEXT,
                    payload_json TEXT NOT NULL,
                    prev_hash TEXT NOT NULL,
                    state_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, seq),
                    UNIQUE (run_id, idempotency_key)
                );
                CREATE TABLE IF NOT EXISTS vcr_tapes (
                    prompt_hash TEXT NOT NULL,
                    schema_name TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (prompt_hash, schema_name)
                );
                CREATE TABLE IF NOT EXISTS entity_facts (
                    entity_key TEXT NOT NULL,
                    target_year INTEGER NOT NULL,
                    dimension TEXT NOT NULL,
                    facts_json TEXT NOT NULL,
                    conflicts_json TEXT NOT NULL,
                    cards_json TEXT NOT NULL,
                    sources_json TEXT NOT NULL,
                    fetched_at_ts REAL NOT NULL,
                    expires_at_ts REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (entity_key, target_year, dimension)
                );
                """
            )
        finally:
            self._close_if_ephemeral(conn)

    def create_run_if_absent(self, run_id: str) -> None:
        conn = self._connect()
        now = utc_now_iso()
        initial = RunState(run_id=run_id, status=RunStatus.PENDING, version=0, state_hash="GENESIS", created_at=now, updated_at=now)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute("SELECT 1 FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO runs (run_id, status, version, state_hash, state_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (run_id, initial.status.value, 0, "GENESIS", initial.model_dump_json(), now, now),
                )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise
        finally:
            self._close_if_ephemeral(conn)

    def append_event(
        self,
        run_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        *,
        expected_version: int,
        idempotency_key: str,
        mode: str = "deterministic",
        actor: str = "harness",
        intent_id: str | None = None,
        wait_token: str | None = None,
        reducer_fn: Callable[[RunState, RunEvent], RunState] = reduce_event,
    ) -> tuple[RunEvent, RunState, bool]:
        """Atomically verify CAS + idempotency key, reduce state, compute hash, and persist."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            existing_ev = conn.execute(
                """
                SELECT seq, version, run_id, event_type, mode, actor, idempotency_key,
                       intent_id, wait_token, payload_json, prev_hash, state_hash, created_at
                FROM events WHERE run_id = ? AND idempotency_key = ?
                """,
                (run_id, idempotency_key),
            ).fetchone()
            if existing_ev is not None:
                run_row = conn.execute("SELECT state_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
                conn.execute("COMMIT;")
                ev = self._row_to_event(existing_ev)
                st = RunState.model_validate_json(run_row[0])
                return ev, st, False

            run_row = conn.execute(
                "SELECT status, version, state_hash, state_json FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if run_row is None:
                conn.execute("ROLLBACK;")
                raise RunNotFoundError(run_id)

            _, current_version, prev_hash, state_json = run_row
            if current_version != expected_version:
                conn.execute("ROLLBACK;")
                raise VersionConflictError(
                    f"CAS conflict on {run_id}: expected_version={expected_version}, current={current_version}"
                )

            max_seq_row = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events WHERE run_id = ?", (run_id,)).fetchone()
            next_seq = int(max_seq_row[0]) + 1
            next_version = current_version + 1
            now = utc_now_iso()
            current_state = RunState.model_validate_json(state_json)

            event_body = {
                "seq": next_seq,
                "version": next_version,
                "run_id": run_id,
                "event_type": event_type.value,
                "mode": mode,
                "actor": actor,
                "idempotency_key": idempotency_key,
                "intent_id": intent_id,
                "wait_token": wait_token,
                "payload": payload,
                "created_at": now,
            }
            draft_event = RunEvent(
                seq=next_seq,
                version=next_version,
                run_id=run_id,
                event_type=event_type,
                mode=mode,  # type: ignore[arg-type]
                actor=actor,
                idempotency_key=idempotency_key,
                intent_id=intent_id,
                wait_token=wait_token,
                payload=payload,
                prev_hash=prev_hash,
                state_hash="PENDING_HASH",
                created_at=now,
            )
            next_state = reducer_fn(current_state, draft_event)
            pre_hash_state = next_state.model_copy(deep=True)
            pre_hash_state.state_hash = prev_hash
            new_hash = compute_state_hash(prev_hash, event_body, pre_hash_state)
            draft_event.state_hash = new_hash
            next_state.state_hash = new_hash

            conn.execute(
                """
                INSERT INTO events (
                    seq, version, run_id, event_type, mode, actor, idempotency_key,
                    intent_id, wait_token, payload_json, prev_hash, state_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_seq,
                    next_version,
                    run_id,
                    event_type.value,
                    mode,
                    actor,
                    idempotency_key,
                    intent_id,
                    wait_token,
                    json.dumps(payload, ensure_ascii=False),
                    prev_hash,
                    new_hash,
                    now,
                ),
            )
            conn.execute(
                "UPDATE runs SET status = ?, version = ?, state_hash = ?, state_json = ?, updated_at = ? WHERE run_id = ?",
                (next_state.status.value, next_version, new_hash, next_state.model_dump_json(), now, run_id),
            )
            conn.execute("COMMIT;")
            return draft_event, next_state, True
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.Error:
                pass
            raise
        finally:
            self._close_if_ephemeral(conn)

    def _row_to_event(self, row: tuple[Any, ...]) -> RunEvent:
        return RunEvent(
            seq=row[0],
            version=row[1],
            run_id=row[2],
            event_type=EventType(row[3]),
            mode=row[4],
            actor=row[5],
            idempotency_key=row[6],
            intent_id=row[7],
            wait_token=row[8],
            payload=json.loads(row[9]),
            prev_hash=row[10],
            state_hash=row[11],
            created_at=row[12],
        )

    def load_events(self, run_id: str) -> list[RunEvent]:
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT seq, version, run_id, event_type, mode, actor, idempotency_key,
                       intent_id, wait_token, payload_json, prev_hash, state_hash, created_at
                FROM events WHERE run_id = ? ORDER BY seq ASC
                """,
                (run_id,),
            ).fetchall()
            return [self._row_to_event(r) for r in rows]
        finally:
            self._close_if_ephemeral(conn)

    def load_snapshot(self, run_id: str) -> tuple[RunState, RunStatus, str, int]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT status, version, state_hash, state_json FROM runs WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise RunNotFoundError(run_id)
            return (
                RunState.model_validate_json(row[3]),
                RunStatus(row[0]),
                str(row[2]),
                int(row[1]),
            )
        finally:
            self._close_if_ephemeral(conn)

    def get_state(self, run_id: str) -> RunState:
        state, _, _, _ = self.load_snapshot(run_id)
        return state

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT run_id, status, version, state_hash, state_json, created_at, updated_at FROM runs ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for run_id, status, version, state_hash, state_json, created_at, updated_at in rows:
                st = RunState.model_validate_json(state_json)
                out.append(
                    {
                        "run_id": run_id,
                        "status": status,
                        "version": version,
                        "state_hash": state_hash,
                        "province": st.profile.province if st.profile else "",
                        "subject_group": st.profile.subject_group if st.profile else "",
                        "rank": st.profile.rank if st.profile else None,
                        "score": st.profile.score if st.profile else None,
                        "target_year": st.profile.target_year if st.profile else None,
                        "admission_tier": st.quant_result.admission_tier if st.quant_result else None,
                        "choice_count": len(st.quant_result.choices) if st.quant_result else 0,
                        "created_at": created_at,
                        "updated_at": updated_at,
                    }
                )
            return out
        finally:
            self._close_if_ephemeral(conn)

    def put_vcr(self, prompt_hash: str, schema_name: str, model_name: str, response_json: str) -> None:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT OR REPLACE INTO vcr_tapes (prompt_hash, schema_name, model_name, response_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (prompt_hash, schema_name, model_name, response_json, utc_now_iso()),
            )
            conn.execute("COMMIT;")
        finally:
            self._close_if_ephemeral(conn)

    def get_vcr(self, prompt_hash: str, schema_name: str) -> tuple[str, str] | None:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT model_name, response_json FROM vcr_tapes WHERE prompt_hash = ? AND schema_name = ?",
                (prompt_hash, schema_name),
            ).fetchone()
            return (str(row[0]), str(row[1])) if row else None
        finally:
            self._close_if_ephemeral(conn)

    def put_entity_facts(
        self,
        entity_key: str,
        target_year: int,
        dimension: str,
        *,
        facts: list[dict[str, Any]],
        conflicts: list[dict[str, Any]],
        cards: list[dict[str, Any]],
        sources: list[dict[str, Any]],
        ttl_seconds: int,
        now_ts: float | None = None,
    ) -> None:
        ts = float(now_ts if now_ts is not None else time.time())
        exp = ts + float(max(60, ttl_seconds))
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT OR REPLACE INTO entity_facts (
                    entity_key, target_year, dimension,
                    facts_json, conflicts_json, cards_json, sources_json,
                    fetched_at_ts, expires_at_ts, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entity_key,
                    int(target_year),
                    dimension,
                    json.dumps(facts, ensure_ascii=False),
                    json.dumps(conflicts, ensure_ascii=False),
                    json.dumps(cards, ensure_ascii=False),
                    json.dumps(sources, ensure_ascii=False),
                    ts,
                    exp,
                    utc_now_iso(),
                ),
            )
            conn.execute("COMMIT;")
        finally:
            self._close_if_ephemeral(conn)

    def get_entity_facts(
        self,
        entity_key: str,
        target_year: int,
        dimension: str,
        *,
        now_ts: float | None = None,
    ) -> dict[str, Any] | None:
        ts = float(now_ts if now_ts is not None else time.time())
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT facts_json, conflicts_json, cards_json, sources_json, fetched_at_ts, expires_at_ts
                FROM entity_facts
                WHERE entity_key = ? AND target_year = ? AND dimension = ?
                """,
                (entity_key, int(target_year), dimension),
            ).fetchone()
            if row is None or float(row[5]) <= ts:
                return None
            return {
                "entity_key": entity_key,
                "target_year": int(target_year),
                "dimension": dimension,
                "facts": json.loads(row[0]),
                "conflicts": json.loads(row[1]),
                "cards": json.loads(row[2]),
                "sources": json.loads(row[3]),
                "fetched_at_ts": float(row[4]),
                "expires_at_ts": float(row[5]),
            }
        finally:
            self._close_if_ephemeral(conn)

    def list_entity_facts(self, entity_key: str, *, now_ts: float | None = None) -> list[dict[str, Any]]:
        ts = float(now_ts if now_ts is not None else time.time())
        conn = self._connect()
        try:
            rows = conn.execute(
                """
                SELECT target_year, dimension, facts_json, conflicts_json, cards_json, sources_json, fetched_at_ts, expires_at_ts, created_at
                FROM entity_facts WHERE entity_key = ? ORDER BY target_year DESC, dimension ASC
                """,
                (entity_key,),
            ).fetchall()
            return [
                {
                    "entity_key": entity_key,
                    "target_year": int(r[0]),
                    "dimension": str(r[1]),
                    "facts": json.loads(r[2]),
                    "conflicts": json.loads(r[3]),
                    "cards": json.loads(r[4]),
                    "sources": json.loads(r[5]),
                    "fetched_at_ts": float(r[6]),
                    "expires_at_ts": float(r[7]),
                    "expired": float(r[7]) <= ts,
                    "created_at": str(r[8]),
                }
                for r in rows
            ]
        finally:
            self._close_if_ephemeral(conn)
