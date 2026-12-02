"""P0 contracts for Nanobot-aligned sessions and message delivery."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from pydantic import ValidationError

from pathfinder_harness.bus import (
    DeliveryStatus,
    InboundMessage,
    MessageBus,
    OutboundMessage,
)
from pathfinder_harness.session import JsonlSessionStore, WorkspaceScope


def _scope(tmp_path: Path) -> WorkspaceScope:
    return WorkspaceScope(
        session_key="webui:case-1:session-1",
        workspace_id="case-1",
        agent_workspace=tmp_path / "agent",
        project_workspace=tmp_path / "project",
    )


def _inbound(scope: WorkspaceScope, *, message_id: str = "in-1", key: str = "in-1") -> InboundMessage:
    return InboundMessage(
        message_id=message_id,
        session_key=scope.session_key,
        workspace_id=scope.workspace_id,
        sender="user:1",
        content="请分析这个案例",
        metadata={"channel": "webui"},
        idempotency_key=key,
    )


def test_workspace_scope_is_typed_and_keeps_agent_project_boundary(tmp_path: Path) -> None:
    scope = _scope(tmp_path)

    assert scope.session_key == "webui:case-1:session-1"
    assert scope.agent_workspace == tmp_path / "agent"
    assert scope.project_workspace == tmp_path / "project"

    with pytest.raises(ValidationError):
        WorkspaceScope(
            session_key="",
            workspace_id="case-1",
            agent_workspace=tmp_path / "agent",
            project_workspace=tmp_path / "project",
        )


def test_jsonl_session_store_appends_replays_and_does_not_persist_secrets(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    store = JsonlSessionStore(tmp_path / "sessions")
    inbound = _inbound(scope)
    outbound = OutboundMessage(
        message_id="out-1",
        session_key=scope.session_key,
        workspace_id=scope.workspace_id,
        recipient="user:1",
        content="已收到，我会先核对证据。",
        metadata={"api_key": "sk-test-secret", "nested": {"token": "token-secret"}},
        correlation_id=inbound.message_id,
        idempotency_key="out-1",
    )

    store.append(inbound, scope=scope)
    store.append(outbound, scope=scope)

    records = store.replay(scope.session_key)
    history_path = store.path_for(scope.session_key)
    raw = history_path.read_text(encoding="utf-8")

    assert [record.message_id for record in records] == ["in-1", "out-1"]
    assert "sk-test-secret" not in raw
    assert "token-secret" not in raw
    assert "[REDACTED]" in raw
    assert all(record.session_key == scope.session_key for record in records)
    assert all("run_id" not in record.model_dump() for record in records)
    assert history_path.parent == tmp_path / "sessions" / "webui_case-1_session-1"


def test_jsonl_append_is_thread_safe_and_sequence_is_monotonic(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    store = JsonlSessionStore(tmp_path / "sessions")

    def append(index: int) -> None:
        store.append(
            _inbound(scope, message_id=f"in-{index}", key=f"in-{index}"),
            scope=scope,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(append, range(40)))

    records = store.replay(scope.session_key)
    assert len(records) == 40
    assert [record.sequence for record in records] == list(range(1, 41))
    assert len({record.message_id for record in records}) == 40


def test_session_store_idempotency_is_replay_safe(tmp_path: Path) -> None:
    scope = _scope(tmp_path)
    store = JsonlSessionStore(tmp_path / "sessions")
    message = _inbound(scope)

    first = store.append(message, scope=scope)
    second = store.append(message, scope=scope)

    assert first.sequence == second.sequence
    assert len(store.replay(scope.session_key)) == 1

    with pytest.raises(ValueError, match="idempotency"):
        store.append(
            _inbound(scope, message_id="different", key=message.idempotency_key),
            scope=scope,
        )


def test_message_bus_ack_retry_and_idempotent_publish() -> None:
    bus = MessageBus(max_attempts=2)
    inbound = InboundMessage(
        message_id="in-1",
        session_key="cli:case-1:session-1",
        workspace_id="case-1",
        sender="user:1",
        content="开始",
        idempotency_key="same-inbound",
    )

    first = bus.publish_inbound(inbound)
    duplicate = bus.publish_inbound(inbound)
    assert first.message_id == duplicate.message_id
    assert bus.receive_inbound() == inbound

    retry = bus.retry(inbound.message_id, error="temporary provider failure")
    assert retry.status is DeliveryStatus.RETRYING
    assert retry.attempt == 1
    assert bus.receive_inbound() == inbound

    exhausted = bus.retry(inbound.message_id, error="provider still unavailable")
    assert exhausted.status is DeliveryStatus.FAILED
    assert bus.receive_inbound() is None

    outbound = OutboundMessage(
        message_id="out-1",
        session_key=inbound.session_key,
        workspace_id=inbound.workspace_id,
        recipient=inbound.sender,
        content="完成",
        correlation_id=inbound.message_id,
        idempotency_key="same-outbound",
    )
    bus.publish_outbound(outbound)
    assert bus.receive_outbound() == outbound
    acked = bus.ack(outbound.message_id)
    assert acked.status is DeliveryStatus.ACKED
    assert bus.ack(outbound.message_id) == acked


def test_message_bus_rejects_idempotency_conflict_and_keeps_run_events_separate() -> None:
    bus = MessageBus()
    inbound = InboundMessage(
        message_id="in-1",
        session_key="cli:case-1:session-1",
        workspace_id="case-1",
        sender="user:1",
        content="one",
        idempotency_key="same",
    )
    bus.publish_inbound(inbound)

    with pytest.raises(ValueError, match="idempotency"):
        bus.publish_inbound(inbound.model_copy(update={"content": "two", "message_id": "in-2"}))

    assert "run_id" not in json.dumps(inbound.model_dump(mode="json"))
    assert bus.run_event_boundary == "chat messages are not PathFinder RunEvent facts"
