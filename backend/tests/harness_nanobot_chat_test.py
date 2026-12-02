from __future__ import annotations

import httpx

from pathfinder_harness.adapters.model_adapter import ChatMessage, DeepSeekAdapter, ModelRequest


def test_openai_compatible_adapter_exposes_plain_chat_completion() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chat/completions"
        payload = request.read().decode("utf-8")
        assert '"stream":false' in payload
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-fixture",
                "choices": [{"message": {"role": "assistant", "content": "你好，我已收到。"}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 6, "total_tokens": 14},
            },
        )

    adapter = DeepSeekAdapter(
        api_key="fixture-secret",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )
    result = adapter.chat(
        ModelRequest(
            messages=[ChatMessage(role="user", content="请回复一句话")],
            prompt_version="nanobot-chat:v1",
        )
    )

    assert result.output == "你好，我已收到。"
    assert result.trace.provider == "deepseek"
    assert result.trace.request_id == "chatcmpl-fixture"
    assert result.trace.token_usage.total_tokens == 14
    assert "fixture-secret" not in result.raw_text
