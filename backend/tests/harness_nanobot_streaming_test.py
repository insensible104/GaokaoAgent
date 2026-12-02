from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from pathfinder_harness.adapters.model_adapter import (
    ChatMessage,
    DeepSeekAdapter,
    ErrorClass,
    ModelAdapterError,
    ModelRequest,
)
from pathfinder_harness.api import create_app
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


SECRET = "stream-fixture-secret"


def _request() -> ModelRequest:
    return ModelRequest(
        messages=[ChatMessage(role="user", content="stream this response")],
        prompt_version="nanobot-stream:v1",
        max_tokens=32,
    )


def _sse_body(*, include_done: bool = True) -> str:
    frames = [
        {
            "id": "chatcmpl-stream",
            "model": "deepseek-chat",
            "choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}],
        },
        {
            "id": "chatcmpl-stream",
            "model": "deepseek-chat",
            "choices": [{"index": 0, "delta": {"content": "Hello "}, "finish_reason": None}],
        },
        {
            "id": "chatcmpl-stream",
            "model": "deepseek-chat",
            "choices": [{"index": 0, "delta": {"content": "stream"}, "finish_reason": None}],
        },
        {
            "id": "chatcmpl-stream",
            "model": "deepseek-chat",
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 2, "total_tokens": 11},
        },
    ]
    body = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames)
    if include_done:
        body += "data: [DONE]\n\n"
    return body


def _adapter(handler, **kwargs) -> DeepSeekAdapter:
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://mock.test")
    kwargs.setdefault("max_retries", 0)
    return DeepSeekAdapter(
        api_key=SECRET,
        base_url="https://mock.test",
        client=client,
        **kwargs,
    )


def test_deepseek_adapter_streams_typed_deltas_and_secret_free_trace() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["payload"] = json.loads(request.content)
        seen["authorization"] = request.headers["authorization"]
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream", "x-request-id": "stream-req-1"},
            content=_sse_body().encode(),
        )

    adapter = _adapter(handler)
    try:
        deltas = list(adapter.chat_stream(_request()))
    finally:
        adapter.close()

    assert [delta.content for delta in deltas] == ["", "Hello ", "stream", "", ""]
    assert deltas[0].role == "assistant"
    assert deltas[3].finish_reason == "stop"
    assert deltas[-1].done is True
    assert deltas[-1].trace is not None
    assert deltas[-1].trace.request_id == "stream-req-1"
    assert deltas[-1].trace.token_usage.total_tokens == 11
    assert SECRET not in deltas[-1].trace.model_dump_json()
    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["stream"] is True
    assert seen["authorization"] == f"Bearer {SECRET}"


@pytest.mark.parametrize(
    ("failure", "expected_class"),
    [
        (httpx.ReadTimeout("provider timed out"), ErrorClass.TIMEOUT),
        (httpx.RemoteProtocolError("provider disconnected"), ErrorClass.TRANSIENT),
    ],
)
def test_stream_disconnect_and_timeout_are_classified_and_retried(failure, expected_class) -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise failure

    adapter = _adapter(handler, max_retries=1, backoff_seconds=0, sleep_fn=lambda _: None)
    try:
        with pytest.raises(ModelAdapterError) as caught:
            list(adapter.chat_stream(_request()))
    finally:
        adapter.close()

    error = caught.value
    assert attempts == 2
    assert error.error_class is expected_class
    assert error.retryable is True
    assert error.trace is not None
    assert error.trace.attempts == 2
    assert SECRET not in str(error)
    assert SECRET not in error.trace.model_dump_json()


def test_stream_http_errors_are_classified_without_provider_payload_or_secret() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"x-request-id": "rate-req-1"},
            json={"error": {"message": f"slow down {SECRET}"}},
        )

    adapter = _adapter(handler)
    try:
        with pytest.raises(ModelAdapterError) as caught:
            list(adapter.chat_stream(_request()))
    finally:
        adapter.close()

    error = caught.value
    assert error.error_class is ErrorClass.RATE_LIMIT
    assert error.trace is not None
    assert error.trace.request_id == "rate-req-1"
    assert SECRET not in str(error)
    assert SECRET not in error.trace.model_dump_json()


def test_gateway_stream_persists_completed_assistant_turn(tmp_path: Path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"x-request-id": "gateway-stream-1"}, content=_sse_body().encode())

    adapter = _adapter(handler)
    try:
        from pathfinder_harness.bus import MessageBus
        from pathfinder_harness.chat_gateway import ChatCompletionRequest, ChatGateway
        from pathfinder_harness.session import JsonlSessionStore, WorkspaceScope

        scope = WorkspaceScope(
            session_key="webui:case-stream:session-1",
            workspace_id="case-stream",
            agent_workspace=tmp_path / "agent",
            project_workspace=tmp_path / "project",
        )
        gateway = ChatGateway(
            adapter,
            session_store=JsonlSessionStore(tmp_path / "sessions"),
            message_bus=MessageBus(),
            scope=scope,
        )
        chunks = list(
            gateway.stream(
                ChatCompletionRequest(
                    session_key=scope.session_key,
                    workspace_id=scope.workspace_id,
                    messages=[ChatMessage(role="user", content="stream")],
                    idempotency_key="stream-turn-1",
                )
            )
        )
        assert "".join(chunk.choices[0].delta.content for chunk in chunks) == "Hello stream"
        records = gateway.session_store.replay(scope.session_key)
        assert [record.record_type for record in records] == [
            "inbound",
            "delivery_receipt",
            "outbound",
            "delivery_receipt",
        ]
    finally:
        adapter.close()


def test_api_stream_true_returns_real_text_event_stream(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["stream"] is True
        return httpx.Response(200, headers={"x-request-id": "api-stream-1"}, content=_sse_body().encode())

    adapter = _adapter(handler)
    try:
        store = SQLiteStore(tmp_path / "stream-api.db")
        client = __import__("fastapi.testclient", fromlist=["TestClient"]).TestClient(
            create_app(store, HarnessRuntime(store, model_adapter=adapter))
        )
        response = client.post(
            "/v1/chat/completions",
            json={
                "session_key": "webui:case-api-stream:session-1",
                "workspace_id": "case-api-stream",
                "messages": [{"role": "user", "content": "stream"}],
                "idempotency_key": "api-stream-turn-1",
                "stream": True,
            },
        )
    finally:
        adapter.close()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"content": "Hello "' in response.text
    assert '"content": "stream"' in response.text
    assert "data: [DONE]" in response.text
    assert "stream-fixture-secret" not in response.text
