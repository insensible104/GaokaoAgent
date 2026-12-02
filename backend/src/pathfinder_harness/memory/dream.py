"""Deterministic Dream-style session consolidation before human promotion."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from ..contracts import MemoryAcceptanceStatus, MemoryRecord
from ..security import SecretRedactor
from ..session import SessionRecord


class DreamConsolidator:
    """Summarize session metadata into a pending memory candidate."""

    def __init__(self, *, redactor: SecretRedactor | None = None) -> None:
        """Configure the consolidation boundary without calling a model."""
        self.redactor = redactor or SecretRedactor()

    def consolidate(
        self,
        *,
        session_id: str,
        source_run_id: str,
        records: Sequence[SessionRecord],
    ) -> MemoryRecord:
        """Create a pending summary whose admission still requires review."""
        if not session_id.strip() or not source_run_id.strip():
            raise ValueError("session_id and source_run_id must be non-empty")
        safe_records = [
            {"record_type": record.record_type, **self.redactor.redact(record.payload)}
            for record in records
        ]
        summary = self._summary(safe_records)
        digest = hashlib.sha256(
            json.dumps(summary, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()[:16]
        return MemoryRecord(
            memory_id=f"dream_{session_id.replace(':', '_')}_{digest}",
            kind="session",
            source_run_id=source_run_id,
            content={
                "source_type": "session_summary",
                "session_id": session_id,
                "record_count": len(records),
                "summary": summary,
                "requires_review": True,
            },
            provenance="dream_consolidation_v1",
            acceptance_status=MemoryAcceptanceStatus.PENDING,
            version="dream-v1",
        )

    @staticmethod
    def _summary(records: list[object]) -> dict[str, object]:
        kinds: dict[str, int] = {}
        content_markers: list[str] = []
        for payload in records:
            if not isinstance(payload, dict):
                continue
            record_type = str(payload.get("record_type", "unknown"))
            kinds[record_type] = kinds.get(record_type, 0) + 1
            content = payload.get("content")
            if isinstance(content, str) and content:
                content_markers.append(content[:120])
        return {"record_types": kinds, "content_markers": content_markers[-20:]}


__all__ = ["DreamConsolidator"]
