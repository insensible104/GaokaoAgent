from __future__ import annotations

from pathlib import Path

from pathfinder_harness.adapters.model_adapter import ChatMessage, ModelCall, ModelRequest, ModelTrace
from pathfinder_harness.bus import MessageBus
from pathfinder_harness.chat_gateway import ChatCompletionRequest, ChatGateway
from pathfinder_harness.session import JsonlSessionStore, WorkspaceScope


class _ChatAdapter:
    provider = "fixture"
    model = "fixture-chat"

    def __init__(self) -> None:
        self.calls = 0

    def chat(self, request: ModelRequest) -> ModelCall[str]:
        self.calls += 1
        return ModelCall(
            output="已记录本轮消息。",
            raw_text="已记录本轮消息。",
            trace=ModelTrace(
                trace_id="trace-fixture",
                provider="fixture",
                model="fixture-chat",
                model_version="fixture-chat",
                prompt_version=request.prompt_version,
                started_at="2026-08-06T00:00:00Z",
                finished_at="2026-08-06T00:00:00Z",
                latency_ms=1,
                attempts=1,
            ),
        )


def test_gateway_persists_session_turn_and_uses_message_bus(tmp_path: Path) -> None:
    scope = WorkspaceScope(
        session_key="api:case-1:session-1",
        workspace_id="case-1",
        agent_workspace=tmp_path / "agent",
        project_workspace=tmp_path / "project",
    )
    adapter = _ChatAdapter()
    gateway = ChatGateway(
        adapter,
        session_store=JsonlSessionStore(tmp_path / "sessions"),
        message_bus=MessageBus(),
        scope=scope,
    )

    response = gateway.complete(
        ChatCompletionRequest(
            session_key=scope.session_key,
            workspace_id=scope.workspace_id,
            messages=[ChatMessage(role="user", content="请记录这一轮")],
            idempotency_key="turn-1",
        )
    )

    assert response.choices[0].message.content == "已记录本轮消息。"
    assert response.metadata["provider"] == "fixture"
    repeated = gateway.complete(
        ChatCompletionRequest(
            session_key=scope.session_key,
            workspace_id=scope.workspace_id,
            messages=[ChatMessage(role="user", content="请记录这一轮")],
            idempotency_key="turn-1",
        )
    )
    assert repeated.choices[0].message.content == response.choices[0].message.content
    assert adapter.calls == 1
    records = gateway.session_store.replay(scope.session_key)
    assert [record.record_type for record in records] == [
        "inbound",
        "delivery_receipt",
        "outbound",
        "delivery_receipt",
    ]
    assert gateway.message_bus.pending() == 0
