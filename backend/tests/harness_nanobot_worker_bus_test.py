from __future__ import annotations

from pathlib import Path

from pathfinder_harness.bus import DurableMessageBus, InboundMessage
from pathfinder_harness.worker import run_message_once


def _message() -> InboundMessage:
    return InboundMessage(
        message_id="worker-message-1",
        session_key="worker:session",
        workspace_id="case-1",
        sender="channel:api",
        content="run one turn",
        idempotency_key="worker-message-1",
    )


def test_independent_worker_claims_and_acks_durable_message(tmp_path: Path) -> None:
    database = tmp_path / "harness.db"
    bus = DurableMessageBus(database.with_suffix(".messages.sqlite3"))
    bus.enqueue_inbound(_message())

    handled: list[str] = []
    result = run_message_once(
        database=str(database),
        worker_id="worker-1",
        handler=lambda message: handled.append(message.message_id),
    )

    assert result == "worker-message-1"
    assert handled == ["worker-message-1"]
    assert bus.receipt("worker-message-1").status.value == "acked"


def test_worker_requeues_failed_message_without_claiming_success(tmp_path: Path) -> None:
    database = tmp_path / "harness.db"
    bus = DurableMessageBus(database.with_suffix(".messages.sqlite3"), default_max_attempts=2)
    bus.enqueue_inbound(_message())

    result = run_message_once(
        database=str(database),
        worker_id="worker-1",
        handler=lambda _: (_ for _ in ()).throw(RuntimeError("provider unavailable")),
    )

    assert result == "worker-message-1"
    assert bus.receipt("worker-message-1").status.value == "retrying"
    assert bus.receipt("worker-message-1").error == "provider unavailable"
