from __future__ import annotations

from pathfinder_harness.contracts import MemoryAcceptanceStatus
from pathfinder_harness.memory import DreamConsolidator
from pathfinder_harness.session import SessionRecord


def test_dream_consolidation_creates_pending_summary_without_prompt_truth() -> None:
    records = [
        SessionRecord(
            record_type="inbound",
            sequence=1,
            message_id="in-1",
            session_key="web:session",
            workspace_id="case-1",
            idempotency_key="in-1",
            message_fingerprint="a" * 64,
            payload={"content": "请复核 evidence", "metadata": {"api_key": "sk-dream-secret"}},
        ),
        SessionRecord(
            record_type="outbound",
            sequence=2,
            message_id="out-1",
            session_key="web:session",
            workspace_id="case-1",
            idempotency_key="out-1",
            message_fingerprint="b" * 64,
            payload={"content": "等待人工确认"},
        ),
    ]

    record = DreamConsolidator().consolidate(
        session_id="web:session",
        source_run_id="run-dream",
        records=records,
    )

    assert record.acceptance_status is MemoryAcceptanceStatus.PENDING
    assert record.content["source_type"] == "session_summary"
    assert record.content["record_count"] == 2
    assert "sk-dream-secret" not in str(record.model_dump())

