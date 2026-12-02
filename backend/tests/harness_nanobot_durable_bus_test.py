"""P1 contract tests for the SQLite-backed Nanobot-aligned message bus."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pytest

from pathfinder_harness.bus import (
    DeliveryStatus,
    DurableMessageBus,
    InboundMessage,
    OutboundMessage,
)


def _inbound(*, message_id: str = "in-1", key: str = "in-1", content: str = "hello") -> InboundMessage:
    return InboundMessage(
        message_id=message_id,
        session_key="webui:case-1:session-1",
        workspace_id="case-1",
        sender="user:1",
        content=content,
        metadata={"channel": "webui"},
        idempotency_key=key,
    )


def _outbound(*, message_id: str = "out-1", key: str = "out-1") -> OutboundMessage:
    return OutboundMessage(
        message_id=message_id,
        session_key="webui:case-1:session-1",
        workspace_id="case-1",
        recipient="user:1",
        content="done",
        correlation_id="in-1",
        idempotency_key=key,
    )


def test_two_bus_instances_share_wal_queue_and_redact_payload(tmp_path: Path) -> None:
    db_path = tmp_path / "durable-bus.sqlite3"
    first = DurableMessageBus(db_path)
    second = DurableMessageBus(db_path)
    message = _inbound(content="Bearer sk-0123456789-secret")
    message = message.model_copy(update={"metadata": {"api_key": "sk-0123456789-secret"}})

    queued = first.enqueue_inbound(message)
    duplicate = second.enqueue_inbound(message)
    assert queued == duplicate

    claimed = second.claim_inbound("worker-2", visibility_timeout=30)
    assert claimed is not None
    assert claimed.message.message_id == message.message_id
    assert claimed.receipt.status is DeliveryStatus.DELIVERED
    assert claimed.receipt.attempt == 1
    assert first.receipt(message.message_id) == claimed.receipt

    with pytest.raises(ValueError, match="lease id is required"):
        first.ack(message.message_id)

    acknowledged = first.ack(message.message_id, lease_id=claimed.lease_id)
    assert acknowledged.status is DeliveryStatus.ACKED
    assert second.claim_inbound("worker-2") is None

    raw = sqlite3.connect(db_path).execute("SELECT payload_json FROM durable_messages").fetchone()[0]
    assert "sk-0123456789-secret" not in raw
    assert "[REDACTED]" in raw


def test_duplicate_idempotency_is_safe_and_conflicts_are_rejected(tmp_path: Path) -> None:
    bus = DurableMessageBus(tmp_path / "durable-bus.sqlite3")
    first = bus.enqueue_inbound(_inbound(message_id="in-1", key="same"))
    second = bus.enqueue_inbound(_inbound(message_id="in-1", key="same"))

    assert first == second
    with pytest.raises(ValueError, match="idempotency"):
        bus.enqueue_inbound(_inbound(message_id="in-2", key="same", content="different"))


def test_expired_lease_is_recovered_by_another_instance(tmp_path: Path) -> None:
    db_path = tmp_path / "durable-bus.sqlite3"
    first = DurableMessageBus(db_path)
    second = DurableMessageBus(db_path)
    first.enqueue_inbound(_inbound())

    abandoned = first.claim_inbound("worker-1", visibility_timeout=0.01)
    assert abandoned is not None
    time.sleep(0.04)

    recovered = second.claim_inbound("worker-2", visibility_timeout=30)
    assert recovered is not None
    assert recovered.message == abandoned.message
    assert recovered.lease_id != abandoned.lease_id
    with pytest.raises(ValueError, match="lease"):
        first.ack(abandoned.message.message_id, lease_id=abandoned.lease_id)
    assert second.ack(recovered.message.message_id, lease_id=recovered.lease_id).status is DeliveryStatus.ACKED


def test_retry_exhaustion_creates_redacted_dead_letter(tmp_path: Path) -> None:
    db_path = tmp_path / "durable-bus.sqlite3"
    bus = DurableMessageBus(db_path)
    bus.enqueue_inbound(_inbound(content="inspect sk-0123456789-secret"), max_attempts=2)

    first = bus.claim_inbound("worker", visibility_timeout=30)
    assert first is not None
    retrying = bus.retry(
        first.message.message_id,
        lease_id=first.lease_id,
        error="temporary token=sk-0123456789-secret",
    )
    assert retrying.status is DeliveryStatus.RETRYING

    second = bus.claim_inbound("worker", visibility_timeout=30)
    assert second is not None
    failed = bus.retry(
        second.message.message_id,
        lease_id=second.lease_id,
        error="still unavailable sk-0123456789-secret",
    )
    assert failed.status is DeliveryStatus.FAILED
    assert bus.claim_inbound("worker") is None

    dead_letters = bus.dead_letters()
    assert len(dead_letters) == 1
    assert dead_letters[0].message_id == first.message.message_id
    assert dead_letters[0].error == "still unavailable [REDACTED]"
    raw = sqlite3.connect(db_path).execute("SELECT * FROM durable_messages").fetchone()
    assert "sk-0123456789-secret" not in repr(raw)


def test_outbound_queue_has_typed_claim_and_ack(tmp_path: Path) -> None:
    bus = DurableMessageBus(tmp_path / "durable-bus.sqlite3")
    bus.enqueue_outbound(_outbound())

    claimed = bus.claim_outbound("channel-worker")
    assert claimed is not None
    assert isinstance(claimed.message, OutboundMessage)
    assert bus.ack(claimed.message.message_id, lease_id=claimed.lease_id).status is DeliveryStatus.ACKED
