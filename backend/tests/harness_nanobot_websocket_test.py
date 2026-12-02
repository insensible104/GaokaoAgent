from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from pathfinder_harness.adapters.model_adapter import ModelCall, ModelTrace
from pathfinder_harness.api import create_app
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


class _ChatModel:
    model = "fixture-chat"
    provider = "fixture"

    def chat(self, request):
        return ModelCall(
            output="websocket reply",
            raw_text="websocket reply",
            trace=ModelTrace(
                trace_id="trace-websocket",
                provider="fixture",
                model="fixture-chat",
                model_version="fixture-chat",
                prompt_version=request.prompt_version,
                started_at="2026-08-07T00:00:00Z",
                finished_at="2026-08-07T00:00:00Z",
                latency_ms=1,
                attempts=1,
            ),
        )


def test_websocket_channel_is_allowlisted_and_routes_a_chat_turn(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "websocket.db")
    app = create_app(store, HarnessRuntime(store, model_adapter=_ChatModel()))
    client = TestClient(app)

    with client.websocket_connect("/v1/channels/websocket?user_id=local-ui") as socket:
        socket.send_json(
            {
                "session_key": "websocket:session",
                "workspace_id": "case-1",
                "messages": [{"role": "user", "content": "hello"}],
                "idempotency_key": "websocket-turn-1",
            }
        )
        response = socket.receive_json()

    assert response["choices"][0]["message"]["content"] == "websocket reply"


def test_websocket_channel_rejects_unknown_identity(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "websocket-denied.db")
    app = create_app(store, HarnessRuntime(store, model_adapter=_ChatModel()))
    client = TestClient(app)

    with client.websocket_connect("/v1/channels/websocket?user_id=unknown") as socket:
        with pytest.raises(WebSocketDisconnect) as error:
            socket.receive_json()
    assert error.value.code == 4403
