"""SQLite-backed, at-least-once MessageBus for independent Harness workers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Generic, Iterator, TypeVar
from uuid import uuid4

from ..domain import ContractModel
from ..security import SecretRedactor
from .contracts import DeliveryReceipt, DeliveryStatus, InboundMessage, OutboundMessage


Message = TypeVar("Message", InboundMessage, OutboundMessage)


@dataclass(frozen=True)
class ClaimedMessage(Generic[Message]):
    """A leased message and the receipt needed to settle that lease."""

    message: Message
    receipt: DeliveryReceipt
    lease_id: str
    consumer_id: str
    visibility_deadline: datetime


class DeadLetterRecord(ContractModel):
    """A terminal delivery failure retained for operator inspection."""

    message_id: str
    session_key: str
    workspace_id: str
    kind: str
    attempt: int
    max_attempts: int
    error: str | None = None
    dead_lettered_at: datetime


class DurableMessageBus:
    """Coordinate messages across processes using SQLite transactions and WAL."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        default_max_attempts: int = 3,
        busy_timeout_seconds: float = 5.0,
        redactor: SecretRedactor | None = None,
    ) -> None:
        if default_max_attempts < 1:
            raise ValueError("default_max_attempts must be at least 1")
        if busy_timeout_seconds <= 0:
            raise ValueError("busy_timeout_seconds must be positive")
        self.db_path = Path(db_path)
        self.default_max_attempts = default_max_attempts
        self._busy_timeout_ms = int(busy_timeout_seconds * 1000)
        self._redactor = redactor or SecretRedactor()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def enqueue_inbound(
        self,
        message: InboundMessage,
        *,
        max_attempts: int | None = None,
    ) -> DeliveryReceipt:
        """Persist one inbound message, returning the idempotent receipt."""
        return self._enqueue(message, kind="inbound", max_attempts=max_attempts)

    def enqueue_outbound(
        self,
        message: OutboundMessage,
        *,
        max_attempts: int | None = None,
    ) -> DeliveryReceipt:
        """Persist one outbound message, returning the idempotent receipt."""
        return self._enqueue(message, kind="outbound", max_attempts=max_attempts)

    publish_inbound = enqueue_inbound
    publish_outbound = enqueue_outbound

    def claim_inbound(
        self,
        consumer_id: str,
        *,
        visibility_timeout: float = 30.0,
    ) -> ClaimedMessage[InboundMessage] | None:
        """Atomically lease the oldest available inbound message."""
        return self._claim("inbound", consumer_id, visibility_timeout)

    def claim_outbound(
        self,
        consumer_id: str,
        *,
        visibility_timeout: float = 30.0,
    ) -> ClaimedMessage[OutboundMessage] | None:
        """Atomically lease the oldest available outbound message."""
        return self._claim("outbound", consumer_id, visibility_timeout)

    def ack(
        self,
        message_id: str,
        *,
        lease_id: str | None = None,
    ) -> DeliveryReceipt:
        """Acknowledge a lease; repeated acknowledgement is idempotent."""
        with self._transaction() as connection:
            row = self._get_row(connection, message_id)
            if row is None:
                raise KeyError(f"unknown message: {message_id}")
            if row["status"] == DeliveryStatus.ACKED.value:
                return self._receipt(row)
            self._validate_lease(row, lease_id)
            if row["status"] != DeliveryStatus.DELIVERED.value:
                raise ValueError(f"message is not leased: {message_id}")
            now = time.time()
            connection.execute(
                """
                UPDATE durable_messages
                SET status = 'acked', lease_id = NULL, lease_owner = NULL,
                    lease_expires_at = NULL, updated_at = ?
                WHERE message_id = ?
                """,
                (now, message_id),
            )
            return self._receipt(self._get_row(connection, message_id))

    def retry(
        self,
        message_id: str,
        *,
        error: str | None = None,
        lease_id: str | None = None,
        delay_seconds: float = 0.0,
    ) -> DeliveryReceipt:
        """Release a lease for retry or move it to the durable dead-letter state."""
        if delay_seconds < 0:
            raise ValueError("delay_seconds must be non-negative")
        with self._transaction() as connection:
            row = self._get_row(connection, message_id)
            if row is None:
                raise KeyError(f"unknown message: {message_id}")
            if row["status"] == DeliveryStatus.FAILED.value:
                return self._receipt(row)
            self._validate_lease(row, lease_id)
            if row["status"] != DeliveryStatus.DELIVERED.value:
                raise ValueError(f"message is not leased: {message_id}")
            now = time.time()
            safe_error = self._redactor.redact_text(error) if error else None
            if row["attempt"] >= row["max_attempts"]:
                connection.execute(
                    """
                    UPDATE durable_messages
                    SET status = 'failed', last_error = ?, dead_lettered_at = ?,
                        lease_id = NULL, lease_owner = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE message_id = ?
                    """,
                    (safe_error, now, now, message_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE durable_messages
                    SET status = 'retrying', last_error = ?, available_at = ?,
                        lease_id = NULL, lease_owner = NULL, lease_expires_at = NULL,
                        updated_at = ?
                    WHERE message_id = ?
                    """,
                    (safe_error, now + delay_seconds, now, message_id),
                )
            return self._receipt(self._get_row(connection, message_id))

    def recover_expired_leases(self) -> int:
        """Return expired deliveries to the queue without losing their attempt count."""
        with self._transaction() as connection:
            now = time.time()
            result = connection.execute(
                """
                UPDATE durable_messages
                SET status = 'queued', lease_id = NULL, lease_owner = NULL,
                    lease_expires_at = NULL, available_at = ?, updated_at = ?
                WHERE status = 'delivered' AND lease_expires_at <= ?
                """,
                (now, now, now),
            )
            return result.rowcount

    def receipt(self, message_id: str) -> DeliveryReceipt:
        """Read the current durable receipt for a message."""
        with self._connection() as connection:
            row = self._get_row(connection, message_id)
            if row is None:
                raise KeyError(f"unknown message: {message_id}")
            return self._receipt(row)

    def dead_letters(self, *, kind: str | None = None) -> list[DeadLetterRecord]:
        """List terminal failures without exposing raw payloads or secrets."""
        with self._connection() as connection:
            if kind is None:
                rows = connection.execute(
                    "SELECT * FROM durable_messages WHERE status = 'failed' "
                    "AND dead_lettered_at IS NOT NULL ORDER BY dead_lettered_at, message_id"
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM durable_messages WHERE status = 'failed' "
                    "AND dead_lettered_at IS NOT NULL AND kind = ? "
                    "ORDER BY dead_lettered_at, message_id",
                    (kind,),
                ).fetchall()
            return [
                DeadLetterRecord(
                    message_id=row["message_id"],
                    session_key=row["session_key"],
                    workspace_id=row["workspace_id"],
                    kind=row["kind"],
                    attempt=row["attempt"],
                    max_attempts=row["max_attempts"],
                    error=row["last_error"],
                    dead_lettered_at=self._datetime(row["dead_lettered_at"]),
                )
                for row in rows
            ]

    def _enqueue(
        self,
        message: InboundMessage | OutboundMessage,
        *,
        kind: str,
        max_attempts: int | None,
    ) -> DeliveryReceipt:
        attempts = self.default_max_attempts if max_attempts is None else max_attempts
        if attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        payload = self._safe_payload(message)
        payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        fingerprint = self._fingerprint(payload)
        with self._transaction() as connection:
            existing = connection.execute(
                "SELECT * FROM durable_messages WHERE kind = ? AND idempotency_key = ?",
                (kind, message.idempotency_key),
            ).fetchone()
            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    raise ValueError("idempotency key conflict")
                return self._receipt(existing)
            by_id = self._get_row(connection, message.message_id)
            if by_id is not None:
                raise ValueError("message_id conflict")
            now = time.time()
            connection.execute(
                """
                INSERT INTO durable_messages(
                    message_id, kind, session_key, workspace_id, idempotency_key,
                    payload_json, fingerprint, status, attempt, max_attempts,
                    available_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', 0, ?, ?, ?, ?)
                """,
                (
                    message.message_id,
                    kind,
                    message.session_key,
                    message.workspace_id,
                    message.idempotency_key,
                    payload_json,
                    fingerprint,
                    attempts,
                    now,
                    now,
                    now,
                ),
            )
            return self._receipt(self._get_row(connection, message.message_id))

    def _claim(
        self,
        kind: str,
        consumer_id: str,
        visibility_timeout: float,
    ) -> ClaimedMessage[Message] | None:
        if not consumer_id.strip():
            raise ValueError("consumer_id must not be empty")
        if visibility_timeout <= 0:
            raise ValueError("visibility_timeout must be positive")
        with self._transaction() as connection:
            now = time.time()
            self._recover_expired_locked(connection, now)
            row = connection.execute(
                """
                SELECT * FROM durable_messages
                WHERE kind = ? AND status IN ('queued', 'retrying') AND available_at <= ?
                ORDER BY created_at, message_id LIMIT 1
                """,
                (kind, now),
            ).fetchone()
            if row is None:
                return None
            lease_id = f"lease-{uuid4().hex}"
            deadline = now + visibility_timeout
            connection.execute(
                """
                UPDATE durable_messages
                SET status = 'delivered', attempt = attempt + 1,
                    lease_id = ?, lease_owner = ?, lease_expires_at = ?, updated_at = ?
                WHERE message_id = ? AND status IN ('queued', 'retrying')
                """,
                (lease_id, consumer_id, deadline, now, row["message_id"]),
            )
            claimed_row = self._get_row(connection, row["message_id"])
            message = self._message(claimed_row)
            receipt = self._receipt(claimed_row)
            return ClaimedMessage(
                message=message,
                receipt=receipt,
                lease_id=lease_id,
                consumer_id=consumer_id,
                visibility_deadline=self._datetime(deadline),
            )

    @staticmethod
    def _recover_expired_locked(connection: sqlite3.Connection, now: float) -> None:
        connection.execute(
            """
            UPDATE durable_messages
            SET status = 'queued', lease_id = NULL, lease_owner = NULL,
                lease_expires_at = NULL, available_at = ?, updated_at = ?
            WHERE status = 'delivered' AND lease_expires_at <= ?
            """,
            (now, now, now),
        )

    @staticmethod
    def _get_row(connection: sqlite3.Connection, message_id: str) -> sqlite3.Row | None:
        return connection.execute(
            "SELECT * FROM durable_messages WHERE message_id = ?", (message_id,)
        ).fetchone()

    def _validate_lease(self, row: sqlite3.Row, lease_id: str | None) -> None:
        if row["status"] != DeliveryStatus.DELIVERED.value:
            return
        if row["lease_expires_at"] is not None and row["lease_expires_at"] <= time.time():
            raise ValueError("lease has expired")
        if lease_id is None:
            raise ValueError("lease id is required for a delivered message")
        if row["lease_id"] != lease_id:
            raise ValueError("lease does not belong to this delivery")

    def _message(self, row: sqlite3.Row) -> InboundMessage | OutboundMessage:
        data = json.loads(row["payload_json"])
        if row["kind"] == "inbound":
            return InboundMessage.model_validate(data)
        return OutboundMessage.model_validate(data)

    def _receipt(self, row: sqlite3.Row | None) -> DeliveryReceipt:
        if row is None:
            raise RuntimeError("durable bus row disappeared during transaction")
        return DeliveryReceipt(
            message_id=row["message_id"],
            session_key=row["session_key"],
            workspace_id=row["workspace_id"],
            status=DeliveryStatus(row["status"]),
            attempt=row["attempt"],
            max_attempts=row["max_attempts"],
            idempotency_key=row["idempotency_key"],
            error=row["last_error"],
            updated_at=self._datetime(row["updated_at"]),
        )

    def _safe_payload(self, message: InboundMessage | OutboundMessage) -> dict[str, object]:
        return self._redactor.redact(message.model_dump(mode="json"))

    @staticmethod
    def _fingerprint(payload: dict[str, object]) -> str:
        stable = dict(payload)
        stable.pop("received_at", None)
        stable.pop("created_at", None)
        encoded = json.dumps(stable, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    @staticmethod
    def _datetime(value: float) -> datetime:
        return datetime.fromtimestamp(value, tz=timezone.utc)

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS durable_messages(
                    message_id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL CHECK(kind IN ('inbound', 'outbound')),
                    session_key TEXT NOT NULL,
                    workspace_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('queued', 'delivered', 'retrying', 'acked', 'failed')),
                    attempt INTEGER NOT NULL CHECK(attempt >= 0),
                    max_attempts INTEGER NOT NULL CHECK(max_attempts >= 1),
                    available_at REAL NOT NULL,
                    lease_id TEXT,
                    lease_owner TEXT,
                    lease_expires_at REAL,
                    last_error TEXT,
                    dead_lettered_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(kind, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_durable_messages_claim
                    ON durable_messages(kind, status, available_at, created_at, message_id);
                CREATE INDEX IF NOT EXISTS idx_durable_messages_lease
                    ON durable_messages(status, lease_expires_at);
                """
            )

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(str(self.db_path), timeout=self._busy_timeout_ms / 1000)
        connection.row_factory = sqlite3.Row
        connection.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except Exception:
                connection.rollback()
                raise
            else:
                connection.commit()


__all__ = ["ClaimedMessage", "DeadLetterRecord", "DurableMessageBus"]
