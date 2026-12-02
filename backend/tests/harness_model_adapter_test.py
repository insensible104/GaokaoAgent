from __future__ import annotations

import json

import httpx
import pytest
from pydantic import BaseModel

import pathfinder_harness.adapters.model_adapter as model_adapter
from pathfinder_harness.adapters import (
    DeepSeekAdapter,
    DeepSeekConfig,
    ErrorClass,
    FakeModelAdapter,
    ModelAdapterError,
    ModelRequest,
    OpenAICompatibleAdapter,
    OpenAICompatibleConfig,
    deepseek_live_smoke,
)


class Decision(BaseModel):
    action: str
    rationale: str


def request() -> ModelRequest:
    return ModelRequest(
        messages=[{"role": "user", "content": "Choose the next bounded action."}],
        prompt_version="evidence-stage:v1",
        temperature=0,
    )


def test_fake_adapter_validates_structured_output_and_emits_trace() -> None:
    adapter = FakeModelAdapter(
        response={"action": "request_human_input", "rationale": "Source is missing."},
        model="fake-fixture-v1",
    )

    result = adapter.complete(request(), Decision)

    assert result.output == Decision(action="request_human_input", rationale="Source is missing.")
    assert result.trace.provider == "fake"
    assert result.trace.model == "fake-fixture-v1"
    assert result.trace.prompt_version == "evidence-stage:v1"
    assert result.trace.attempts == 1
    assert result.trace.error_class is None
    assert adapter.calls == [request()]


def test_deepseek_adapter_parses_json_and_records_usage_cost_without_secret() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            headers={"x-request-id": "req-test-1"},
            json={
                "id": "chatcmpl-test",
                "choices": [{"message": {"content": '```json\n{"action":"inspect_source","rationale":"Check it."}\n```'}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://mock.test")
    adapter = DeepSeekAdapter(
        api_key="secret-test-key",
        base_url="https://mock.test",
        model="deepseek-chat",
        input_cost_per_million_usd=0.14,
        output_cost_per_million_usd=0.28,
        client=client,
        max_retries=0,
    )

    result = adapter.complete(request(), Decision)

    assert result.output.action == "inspect_source"
    assert result.trace.request_id == "req-test-1"
    assert result.trace.token_usage.prompt_tokens == 11
    assert result.trace.token_usage.completion_tokens == 7
    assert result.trace.estimated_cost_usd == pytest.approx((11 * 0.14 + 7 * 0.28) / 1_000_000)
    assert result.trace.error_class is None
    assert "secret-test-key" not in result.raw_text
    assert "secret-test-key" not in result.trace.model_dump_json()
    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "deepseek-chat"
    assert payload["response_format"] == {"type": "json_object"}
    assert "secret-test-key" not in json.dumps(payload)
    assert seen["authorization"] == "Bearer secret-test-key"


def test_openai_compatible_config_reads_qwen_cloud_environment_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("QWEN_API_KEY", "qwen-fixture-key")
    monkeypatch.setenv("OPENAI_API_BASE", "https://qwen.mock/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen-turbo-fixture")

    config = OpenAICompatibleConfig.from_env(load_env=False)

    # The legacy factory's local selector must not override the Harness
    # compatible-provider boundary.
    assert config.api_key == "qwen-fixture-key"
    assert config.base_url == "https://qwen.mock/v1"
    assert config.model == "qwen-turbo-fixture"
    assert config.provider == "qwen"


def test_openai_compatible_adapter_uses_explicit_provider_and_shared_contract() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            headers={"x-request-id": "qwen-req-1"},
            json={
                "choices": [{"message": {"content": '{"action":"inspect_source","rationale":"qwen"}'}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://mock.test")
    adapter = OpenAICompatibleAdapter(
        provider="qwen",
        api_key="qwen-secret",
        base_url="https://mock.test/v1",
        model="qwen-plus",
        input_cost_per_million_usd=1.0,
        output_cost_per_million_usd=2.0,
        client=client,
        max_retries=0,
    )

    result = adapter.complete(request(), Decision)

    assert result.output.action == "inspect_source"
    assert result.trace.provider == "qwen"
    assert result.trace.request_id == "qwen-req-1"
    assert result.trace.estimated_cost_usd == pytest.approx((5 + 3 * 2) / 1_000_000)
    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "qwen-plus"
    assert payload["response_format"] == {"type": "json_object"}
    assert seen["authorization"] == "Bearer qwen-secret"
    assert "qwen-secret" not in result.trace.model_dump_json()


def test_timeout_is_retried_and_classified_without_leaking_key() -> None:
    attempts = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ReadTimeout("provider timed out")

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://mock.test")
    adapter = DeepSeekAdapter(
        api_key="never-print-this",
        base_url="https://mock.test",
        client=client,
        max_retries=2,
        backoff_seconds=0,
        sleep_fn=lambda _: None,
    )

    with pytest.raises(ModelAdapterError) as exc_info:
        adapter.complete(request(), Decision)

    error = exc_info.value
    assert attempts == 3
    assert error.error_class is ErrorClass.TIMEOUT
    assert error.retryable is True
    assert error.trace is not None
    assert error.trace.attempts == 3
    assert "never-print-this" not in str(error)
    assert "never-print-this" not in error.trace.model_dump_json()


def test_rate_limit_retries_but_schema_failure_does_not() -> None:
    responses = iter(
        [
            httpx.Response(429, json={"error": {"message": "slow down"}}),
            httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"action":"inspect_source","rationale":"ok"}'}}],
                    "usage": {},
                },
            ),
        ]
    )
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return next(responses)

    client = httpx.Client(transport=httpx.MockTransport(handler), base_url="https://mock.test")
    adapter = DeepSeekAdapter(
        api_key="test-key",
        base_url="https://mock.test",
        client=client,
        max_retries=1,
        backoff_seconds=0,
        sleep_fn=lambda _: None,
    )

    assert adapter.complete(request(), Decision).output.action == "inspect_source"
    assert calls == 2

    invalid_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"action": 3}'}}]},
            )
        ),
        base_url="https://mock.test",
    )
    invalid_adapter = DeepSeekAdapter(api_key="test-key", base_url="https://mock.test", client=invalid_client)
    with pytest.raises(ModelAdapterError) as exc_info:
        invalid_adapter.complete(request(), Decision)
    assert exc_info.value.error_class is ErrorClass.SCHEMA_VALIDATION
    assert exc_info.value.retryable is False


def test_config_matches_existing_factory_environment_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_API_KEY", "fallback-key")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("AI_BASE_URL", "https://fallback.test")
    monkeypatch.setenv("AI_MODEL", "fallback-model")

    config = DeepSeekConfig.from_env(load_env=False)

    assert config.api_key == "fallback-key"
    assert config.base_url == "https://fallback.test"
    assert config.model == "fallback-model"


def test_live_smoke_skips_cleanly_without_provider_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_adapter, "load_dotenv", lambda: False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)

    result = deepseek_live_smoke(load_env=True)

    assert result.skipped is True
    assert result.reason == "DEEPSEEK_API_KEY is not configured"
    assert result.trace is None


def test_missing_key_is_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_adapter, "load_dotenv", lambda: False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)

    with pytest.raises(ModelAdapterError) as exc_info:
        DeepSeekAdapter.from_env(load_env=True)

    assert exc_info.value.error_class is ErrorClass.CONFIGURATION
    assert exc_info.value.retryable is False


def test_from_env_allows_live_smoke_retry_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model_adapter, "load_dotenv", lambda: False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://mock.test")
    for proxy_name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(proxy_name, raising=False)

    adapter = DeepSeekAdapter.from_env(load_env=True, max_retries=0)
    try:
        assert adapter.max_retries == 0
    finally:
        adapter.close()
