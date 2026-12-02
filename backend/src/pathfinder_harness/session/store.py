"""Thread-safe JSONL session persistence with explicit idempotency."""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from pathlib import Path

from ..bus.contracts import DeliveryReceipt, InboundMessage, OutboundMessage
from ..security import SecretRedactor
from .contracts import SessionRecord, WorkspaceScope

_SAFE_SESSION_KEY = re.compile(r"[^A-Za-z0-9._-]+")


class JsonlSessionStore:
    """Persist chat messages without mixing them into PathFinder RunEvent."""

    def __init__(self, root: Path | str) -> None:
        """Create a store rooted at a caller-owned session directory."""
        self.root = Path(root)
        self._redactor = SecretRedactor()
        self._lock = threading.RLock()

    def path_for(self, session_key: str) -> Path:
        """Return a traversal-safe history path for a session key."""
        if not session_key or not session_key.strip():
            raise ValueError("session_key must not be blank")
        safe_key = _SAFE_SESSION_KEY.sub("_", session_key).strip("._")
        if not safe_key:
            raise ValueError("session_key must contain a usable identifier")
        return self.root / safe_key / "history.jsonl"

    def append(
        self,
        message: InboundMessage | OutboundMessage | DeliveryReceipt,
        *,
        scope: WorkspaceScope,
    ) -> SessionRecord:
        """Append one record atomically, returning an existing idempotent record."""
        self._validate_scope(message, scope)
        path = self.path_for(scope.session_key)
        lock = self._lock_for(path)
        with lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            existing = self._read_records(path)
            fingerprint = self._fingerprint(message)
            storage_key = self._storage_idempotency_key(message)
            for record in existing:
                if record.idempotency_key != storage_key:
                    continue
                if self._fingerprint_from_record(record) != fingerprint:
                    raise ValueError("idempotency key was reused for different session message")
                return record

            record = SessionRecord(
                record_type=self._record_type(message),
                sequence=len(existing) + 1,
                message_id=message.message_id,
                session_key=message.session_key,
                workspace_id=message.workspace_id,
                idempotency_key=storage_key,
                message_fingerprint=fingerprint,
                payload=self._redactor.redact(message.model_dump(mode="json")),
            )
            encoded = (record.model_dump_json() + "\n").encode("utf-8")
            flags = os.O_APPEND | os.O_CREAT | os.O_WRONLY
            descriptor = os.open(path, flags, 0o600)
            try:
                offset = 0
                while offset < len(encoded):
                    offset += os.write(descriptor, encoded[offset:])
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            return record

    def replay(self, session_key: str) -> list[SessionRecord]:
        """Replay the ordered history for a session."""
        path = self.path_for(session_key)
        with self._lock_for(path):
            return self._read_records(path)

    def _read_records(self, path: Path) -> list[SessionRecord]:
        if not path.exists():
            return []
        records: list[SessionRecord] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(SessionRecord.model_validate_json(line))
        return records

    def _lock_for(self, path: Path) -> threading.RLock:
        """Serialize this store's read/append transaction across sessions."""
        return self._lock

    @staticmethod
    def _record_type(message: object) -> str:
        name = type(message).__name__
        return {
            "InboundMessage": "inbound",
            "OutboundMessage": "outbound",
            "DeliveryReceipt": "delivery_receipt",
        }[name]

    @staticmethod
    def _storage_idempotency_key(message: object) -> str:
        if isinstance(message, DeliveryReceipt):
            return f"receipt:{message.idempotency_key}:{message.status.value}:{message.attempt}"
        return message.idempotency_key

    @staticmethod
    def _fingerprint(message: object) -> str:
        data = message.model_dump(mode="json")
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    @staticmethod
    def _fingerprint_from_record(record: SessionRecord) -> str:
        return record.message_fingerprint

    @staticmethod
    def _validate_scope(message: object, scope: WorkspaceScope) -> None:
        if message.session_key != scope.session_key or message.workspace_id != scope.workspace_id:
            raise ValueError("session message does not match its WorkspaceScope")


__all__ = ["JsonlSessionStore"]
