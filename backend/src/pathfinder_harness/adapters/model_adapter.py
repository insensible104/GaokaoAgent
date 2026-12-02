"""Provider-neutral model calls for the PathFinder Harness.

This module deliberately uses only the Python standard library, Pydantic, and
httpx.  LangChain remains behind the legacy adapter and is not part of the
Harness domain/runtime dependency direction.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from time import perf_counter
from typing import Any, Callable, Generic, Iterator, Mapping, Protocol, TypeVar, cast, runtime_checkable
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError


T = TypeVar("T")
class ErrorClass(StrEnum):
    """Stable provider-boundary error categories for retry and audit policy."""

    TIMEOUT = "timeout"
    TRANSIENT = "transient"
    RATE_LIMIT = "rate_limit"
    AUTHENTICATION = "authentication"
    INVALID_REQUEST = "invalid_request"
    PROVIDER = "provider"
    INVALID_JSON = "invalid_json"
    SCHEMA_VALIDATION = "schema_validation"
    CONFIGURATION = "configuration"
    UNKNOWN = "unknown"


RETRYABLE_ERRORS = frozenset({ErrorClass.TIMEOUT, ErrorClass.TRANSIENT, ErrorClass.RATE_LIMIT})


class AdapterContractModel(BaseModel):
    """Strict serialized types owned by the provider boundary."""

    model_config = ConfigDict(extra="forbid")


class ChatMessage(AdapterContractModel):
    """A provider-neutral chat message."""

    role: str = Field(min_length=1)
    content: str


class ModelRequest(AdapterContractModel):
    """Input to a structured model call.

    ``metadata`` is local audit context and is never sent to the provider.
    """

    messages: list[ChatMessage] = Field(min_length=1)
    prompt_version: str = Field(default="unversioned", min_length=1)
    model_version: str | None = None
    temperature: float | None = Field(default=0.0, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, gt=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class ModelProposal(AdapterContractModel):
    """Minimal typed candidate returned by the Harness model stage."""

    candidate: str = Field(min_length=1)
    rationale: str = Field(min_length=1)


class TokenUsage(AdapterContractModel):
    """Token counters reported by a compatible provider, when available."""

    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class ModelTrace(AdapterContractModel):
    """Auditable, secret-free metadata for one provider call."""

    trace_id: str
    request_id: str | None = None
    provider: str
    model: str
    model_version: str
    prompt_version: str
    started_at: datetime
    finished_at: datetime
    latency_ms: float = Field(ge=0)
    attempts: int = Field(ge=1)
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    input_cost_per_million_usd: float | None = Field(default=None, ge=0)
    output_cost_per_million_usd: float | None = Field(default=None, ge=0)
    estimated_cost_usd: float | None = Field(default=None, ge=0)
    error_class: ErrorClass | None = None
    error_message: str | None = None
    retryable: bool = False


@dataclass(frozen=True)
class ModelCall(Generic[T]):
    """In-memory call result; callers may persist only its typed output and trace."""

    output: T
    trace: ModelTrace
    raw_text: str


ModelCallResult = ModelCall


class ModelStreamDelta(AdapterContractModel):
    """One provider-backed streaming delta with an optional terminal trace."""

    id: str
    model: str
    index: int = 0
    role: str | None = None
    content: str = ""
    finish_reason: str | None = None
    done: bool = False
    token_usage: TokenUsage = Field(default_factory=TokenUsage)
    trace: ModelTrace | None = None


class ModelAdapterError(RuntimeError):
    """Safe, classified adapter failure with an optional secret-free trace."""

    def __init__(
        self,
        message: str,
        error_class: ErrorClass,
        *,
        trace: ModelTrace | None = None,
    ) -> None:
        self.error_class = error_class
        self.retryable = error_class in RETRYABLE_ERRORS
        self.trace = trace
        super().__init__(message)

    def with_trace(self, trace: ModelTrace) -> "ModelAdapterError":
        """Attach the final call trace without changing the safe public message."""
        return ModelAdapterError(str(self), self.error_class, trace=trace)


@runtime_checkable
class ModelAdapter(Protocol):
    """Provider-agnostic structured completion boundary."""

    def complete(
        self,
        request: ModelRequest,
        response_model: type[T] | None = None,
    ) -> ModelCallResult[T]:
        """Return a validated typed result or a classified adapter error."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _first_nonempty(*values: str | None) -> str | None:
    for value in values:
        if value and value.strip():
            return value.strip()
    return None


def _env_float(name: str) -> float | None:
    value = os.getenv(name)
    if not value or not value.strip():
        return None
    try:
        parsed = float(value)
    except ValueError:
        raise ModelAdapterError(
            f"Invalid numeric environment variable: {name}",
            ErrorClass.CONFIGURATION,
        ) from None
    if parsed < 0:
        raise ModelAdapterError(
            f"Environment variable must be non-negative: {name}",
            ErrorClass.CONFIGURATION,
        )
    return parsed


def _env_number(name: str, default: float) -> float:
    value = os.getenv(name)
    if not value or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        raise ModelAdapterError(f"Invalid numeric environment variable: {name}", ErrorClass.CONFIGURATION) from None


@dataclass(frozen=True)
class DeepSeekConfig:
    """DeepSeek configuration using the existing PathFinder env contract."""

    api_key: str | None = field(default=None, repr=False)
    base_url: str = "https://api.deepseek.com"
    model: str = "deepseek-chat"
    timeout_seconds: float = 120.0
    max_retries: int = 2
    backoff_seconds: float = 0.25
    input_cost_per_million_usd: float | None = None
    output_cost_per_million_usd: float | None = None

    @classmethod
    def from_env(cls, *, load_env: bool = True) -> "DeepSeekConfig":
        """Read the same DeepSeek/AI fallback variables as ``llm_factory``."""
        if load_env:
            load_dotenv()
        return cls(
            api_key=_first_nonempty(os.getenv("DEEPSEEK_API_KEY"), os.getenv("AI_API_KEY")),
            base_url=_first_nonempty(
                os.getenv("DEEPSEEK_BASE_URL"), os.getenv("AI_BASE_URL"), "https://api.deepseek.com"
            )
            or "https://api.deepseek.com",
            model=_first_nonempty(os.getenv("DEEPSEEK_MODEL"), os.getenv("AI_MODEL"), "deepseek-chat")
            or "deepseek-chat",
            timeout_seconds=_env_number("DEEPSEEK_TIMEOUT_SECONDS", 120.0),
            max_retries=int(_env_number("DEEPSEEK_MAX_RETRIES", 2)),
            backoff_seconds=_env_number("DEEPSEEK_BACKOFF_SECONDS", 0.25),
            input_cost_per_million_usd=_env_float("DEEPSEEK_INPUT_COST_PER_MILLION_USD"),
            output_cost_per_million_usd=_env_float("DEEPSEEK_OUTPUT_COST_PER_MILLION_USD"),
        )


@dataclass(frozen=True)
class OpenAICompatibleConfig:
    """Configuration for providers exposing the OpenAI chat-completions API."""

    provider: str = "qwen"
    api_key: str | None = field(default=None, repr=False)
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: str = "qwen-plus"
    timeout_seconds: float = 120.0
    max_retries: int = 2
    backoff_seconds: float = 0.25
    input_cost_per_million_usd: float | None = None
    output_cost_per_million_usd: float | None = None

    @classmethod
    def from_env(cls, *, load_env: bool = True) -> "OpenAICompatibleConfig":
        """Read the existing cloud/qwen environment contract."""
        if load_env:
            load_dotenv()
        return cls(
            # ``LLM_PROVIDER=local`` belongs to the legacy LangChain factory;
            # it must not silently turn a configured compatible cloud key into
            # a fake/local Harness provider.
            provider=_first_nonempty(
                os.getenv("PATHFINDER_HARNESS_MODEL_PROVIDER"),
                os.getenv("OPENAI_PROVIDER"),
                "qwen",
            ) or "qwen",
            api_key=_first_nonempty(os.getenv("QWEN_API_KEY"), os.getenv("OPENAI_API_KEY")),
            base_url=_first_nonempty(
                os.getenv("OPENAI_API_BASE"),
                os.getenv("OPENAI_BASE_URL"),
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
            )
            or "https://dashscope.aliyuncs.com/compatible-mode/v1",
            model=_first_nonempty(os.getenv("QWEN_MODEL"), os.getenv("OPENAI_MODEL"), "qwen-plus") or "qwen-plus",
            timeout_seconds=_env_number("OPENAI_TIMEOUT_SECONDS", 120.0),
            max_retries=int(_env_number("OPENAI_MAX_RETRIES", 2)),
            backoff_seconds=_env_number("OPENAI_BACKOFF_SECONDS", 0.25),
            input_cost_per_million_usd=_env_float("OPENAI_INPUT_COST_PER_MILLION_USD"),
            output_cost_per_million_usd=_env_float("OPENAI_OUTPUT_COST_PER_MILLION_USD"),
        )


class FakeModelAdapter:
    """Deterministic adapter for contract tests and fixture evaluation."""

    provider = "fake"

    def __init__(
        self,
        response: Any | Callable[[ModelRequest, type[T] | None], Any],
        *,
        model: str = "fake-model",
    ) -> None:
        self.response = response
        self.model = model
        self.calls: list[ModelRequest] = []

    def complete(
        self,
        request: ModelRequest,
        response_model: type[T] | None = None,
    ) -> ModelCallResult[T]:
        started = _utc_now()
        timer = perf_counter()
        self.calls.append(request)
        value = self.response(request, response_model) if callable(self.response) else self.response
        output = _validate_output(value, response_model, provider=self.provider)
        finished = _utc_now()
        trace = ModelTrace(
            trace_id=f"trace_{uuid4().hex[:16]}",
            provider=self.provider,
            model=self.model,
            model_version=request.model_version or self.model,
            prompt_version=request.prompt_version,
            started_at=started,
            finished_at=finished,
            latency_ms=(perf_counter() - timer) * 1000,
            attempts=1,
        )
        raw_text = value.model_dump_json() if isinstance(value, BaseModel) else json.dumps(value, default=str)
        return ModelCall(output=cast(T, output), trace=trace, raw_text=raw_text)


class OpenAICompatibleAdapter:
    """OpenAI-compatible structured adapter with bounded, auditable retries."""

    provider = "openai-compatible"

    def __init__(
        self,
        *,
        api_key: str,
        provider: str = "qwen",
        base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1",
        model: str = "qwen-plus",
        timeout_seconds: float = 120.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.25,
        input_cost_per_million_usd: float | None = None,
        output_cost_per_million_usd: float | None = None,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ModelAdapterError("OpenAI-compatible API key is not configured", ErrorClass.CONFIGURATION)
        normalized_provider = _first_nonempty(provider)
        if normalized_provider is None:
            raise ModelAdapterError("OpenAI-compatible provider is not configured", ErrorClass.CONFIGURATION)
        if timeout_seconds <= 0 or max_retries < 0 or backoff_seconds < 0:
            raise ModelAdapterError("Invalid OpenAI-compatible retry/timeout configuration", ErrorClass.CONFIGURATION)
        self._api_key = api_key.strip()
        self.provider = normalized_provider.lower()
        self._display_name = "DeepSeek" if self.provider == "deepseek" else self.provider
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.backoff_seconds = backoff_seconds
        self.input_cost_per_million_usd = input_cost_per_million_usd
        self.output_cost_per_million_usd = output_cost_per_million_usd
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._owns_client = client is None
        self._sleep = sleep_fn

    @classmethod
    def from_env(cls, *, load_env: bool = True, **kwargs: Any) -> "OpenAICompatibleAdapter":
        """Construct an adapter from the cloud/qwen environment contract."""
        config = OpenAICompatibleConfig.from_env(load_env=load_env)
        return cls.from_config(config, **kwargs)

    @classmethod
    def from_config(cls, config: OpenAICompatibleConfig, **kwargs: Any) -> "OpenAICompatibleAdapter":
        """Construct an adapter from an explicit provider configuration."""
        if not config.api_key:
            raise ModelAdapterError(
                f"{config.provider} API key is not configured",
                ErrorClass.CONFIGURATION,
            )
        parameters: dict[str, Any] = {
            "api_key": config.api_key,
            "provider": config.provider,
            "base_url": config.base_url,
            "model": config.model,
            "timeout_seconds": config.timeout_seconds,
            "max_retries": config.max_retries,
            "backoff_seconds": config.backoff_seconds,
            "input_cost_per_million_usd": config.input_cost_per_million_usd,
            "output_cost_per_million_usd": config.output_cost_per_million_usd,
        }
        parameters.update(kwargs)
        return cls(**parameters)

    def close(self) -> None:
        """Close the internally owned HTTP client."""
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "OpenAICompatibleAdapter":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def complete(
        self,
        request: ModelRequest,
        response_model: type[T] | None = None,
    ) -> ModelCallResult[T]:
        """Call the provider and validate its JSON content against ``response_model``."""
        trace_id = f"trace_{uuid4().hex[:16]}"
        started = _utc_now()
        timer = perf_counter()
        attempts = 0
        last_request_id: str | None = None
        while True:
            attempts += 1
            try:
                response = self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=self._payload(request, response_model),
                    timeout=self.timeout_seconds,
                )
                last_request_id = response.headers.get("x-request-id")
                if response.status_code >= 400:
                    raise self._http_error(response)
                body = self._decode_body(response)
                provider_request_id = last_request_id or _as_string(body.get("id"))
                content = _completion_content(body, provider=self._display_name)
                usage = _token_usage(body.get("usage"))
                structured_value = _extract_json(content, provider=self._display_name)
                output = _validate_output(structured_value, response_model, provider=self.provider)
                finished = _utc_now()
                trace = self._trace(
                    trace_id=trace_id,
                    request=request,
                    started=started,
                    finished=finished,
                    elapsed_ms=(perf_counter() - timer) * 1000,
                    attempts=attempts,
                    request_id=provider_request_id,
                    usage=usage,
                )
                return ModelCall(
                    output=cast(T, output),
                    trace=trace,
                    raw_text=_redact(content, self._api_key),
                )
            except ModelAdapterError as caught:
                error = caught
            except httpx.TimeoutException:
                error = ModelAdapterError(f"{self._display_name} request timed out", ErrorClass.TIMEOUT)
            except httpx.NetworkError:
                error = ModelAdapterError(f"{self._display_name} network request failed", ErrorClass.TRANSIENT)
            except Exception:
                error = ModelAdapterError(f"Unexpected {self._display_name} adapter failure", ErrorClass.UNKNOWN)

            can_retry = error.retryable and attempts <= self.max_retries
            trace = self._trace(
                trace_id=trace_id,
                request=request,
                started=started,
                finished=_utc_now(),
                elapsed_ms=(perf_counter() - timer) * 1000,
                attempts=attempts,
                request_id=last_request_id,
                error=error,
            )
            if can_retry:
                self._sleep(self.backoff_seconds * (2 ** (attempts - 1)))
                del error
                continue
            raise error.with_trace(trace) from None

    def chat(self, request: ModelRequest) -> ModelCallResult[str]:
        """Return plain assistant text for the Nanobot-compatible chat surface."""
        trace_id = f"trace_{uuid4().hex[:16]}"
        started = _utc_now()
        timer = perf_counter()
        attempts = 0
        last_request_id: str | None = None
        while True:
            attempts += 1
            try:
                response = self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=self._payload(request, None),
                    timeout=self.timeout_seconds,
                )
                last_request_id = response.headers.get("x-request-id")
                if response.status_code >= 400:
                    raise self._http_error(response)
                body = self._decode_body(response)
                provider_request_id = last_request_id or _as_string(body.get("id"))
                content = _completion_content(body, provider=self._display_name)
                trace = self._trace(
                    trace_id=trace_id,
                    request=request,
                    started=started,
                    finished=_utc_now(),
                    elapsed_ms=(perf_counter() - timer) * 1000,
                    attempts=attempts,
                    request_id=provider_request_id,
                    usage=_token_usage(body.get("usage")),
                )
                return ModelCall(
                    output=content,
                    trace=trace,
                    raw_text=_redact(content, self._api_key),
                )
            except ModelAdapterError as caught:
                error = caught
            except httpx.TimeoutException:
                error = ModelAdapterError(f"{self._display_name} request timed out", ErrorClass.TIMEOUT)
            except httpx.NetworkError:
                error = ModelAdapterError(f"{self._display_name} network request failed", ErrorClass.TRANSIENT)
            except Exception:
                error = ModelAdapterError(f"Unexpected {self._display_name} adapter failure", ErrorClass.UNKNOWN)

            can_retry = error.retryable and attempts <= self.max_retries
            trace = self._trace(
                trace_id=trace_id,
                request=request,
                started=started,
                finished=_utc_now(),
                elapsed_ms=(perf_counter() - timer) * 1000,
                attempts=attempts,
                request_id=last_request_id,
                error=error,
            )
            if can_retry:
                self._sleep(self.backoff_seconds * (2 ** (attempts - 1)))
                del error
                continue
            raise error.with_trace(trace) from None

    def chat_stream(self, request: ModelRequest) -> Iterator[ModelStreamDelta]:
        """Yield typed OpenAI-compatible SSE deltas with a secret-free final trace."""
        trace_id = f"trace_{uuid4().hex[:16]}"
        started = _utc_now()
        timer = perf_counter()
        attempts = 0
        last_request_id: str | None = None
        stream_id = f"chatcmpl_{uuid4().hex[:16]}"
        stream_model = self.model
        usage = TokenUsage()
        emitted_delta = False

        while True:
            attempts += 1
            completed = False
            try:
                with self._client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                        "Accept": "text/event-stream",
                    },
                    json=self._stream_payload(request),
                    timeout=self.timeout_seconds,
                ) as response:
                    last_request_id = response.headers.get("x-request-id")
                    if response.status_code >= 400:
                        raise self._http_error(response)
                    for data in _iter_sse_data(response.iter_lines()):
                        if data == "[DONE]":
                            completed = True
                            break
                        body = _decode_stream_event(data, provider=self._display_name)
                        provider_request_id = _as_string(body.get("id"))
                        if provider_request_id:
                            stream_id = provider_request_id
                        body_model = _as_string(body.get("model"))
                        if body_model:
                            stream_model = body_model
                        usage = _token_usage(body.get("usage"))
                        choices = body.get("choices")
                        if not choices:
                            if body.get("usage") is not None:
                                continue
                            raise ModelAdapterError(
                                f"{self._display_name} stream response did not contain choices",
                                ErrorClass.PROVIDER,
                            )
                        if not isinstance(choices, list) or not isinstance(choices[0], Mapping):
                            raise ModelAdapterError(
                                f"{self._display_name} stream response contained invalid choices",
                                ErrorClass.PROVIDER,
                            )
                        choice = choices[0]
                        index = choice.get("index", 0)
                        index = index if isinstance(index, int) and index >= 0 else 0
                        delta = choice.get("delta")
                        if not isinstance(delta, Mapping):
                            raise ModelAdapterError(
                                f"{self._display_name} stream response did not contain a delta",
                                ErrorClass.PROVIDER,
                            )
                        role = delta.get("role") if isinstance(delta.get("role"), str) else None
                        content = _stream_content(delta.get("content"), provider=self._display_name)
                        finish_reason = choice.get("finish_reason")
                        finish_reason = finish_reason if isinstance(finish_reason, str) else None
                        emitted_delta = True
                        yield ModelStreamDelta(
                            id=stream_id,
                            model=stream_model,
                            index=index,
                            role=role,
                            content=content,
                            finish_reason=finish_reason,
                            token_usage=usage,
                        )
                    if not completed:
                        raise ModelAdapterError(
                            f"{self._display_name} stream ended before [DONE]",
                            ErrorClass.TRANSIENT,
                        )

                trace = self._trace(
                    trace_id=trace_id,
                    request=request,
                    started=started,
                    finished=_utc_now(),
                    elapsed_ms=(perf_counter() - timer) * 1000,
                    attempts=attempts,
                    request_id=last_request_id,
                    usage=usage,
                )
                yield ModelStreamDelta(
                    id=stream_id,
                    model=stream_model,
                    done=True,
                    token_usage=usage,
                    trace=trace,
                )
                return
            except ModelAdapterError as caught:
                error = caught
            except httpx.TimeoutException:
                error = ModelAdapterError(f"{self._display_name} stream timed out", ErrorClass.TIMEOUT)
            except (httpx.NetworkError, httpx.ProtocolError, httpx.StreamError):
                error = ModelAdapterError(f"{self._display_name} stream disconnected", ErrorClass.TRANSIENT)
            except Exception:
                error = ModelAdapterError(f"Unexpected {self._display_name} stream failure", ErrorClass.UNKNOWN)

            trace = self._trace(
                trace_id=trace_id,
                request=request,
                started=started,
                finished=_utc_now(),
                elapsed_ms=(perf_counter() - timer) * 1000,
                attempts=attempts,
                request_id=last_request_id,
                usage=usage,
                error=error,
            )
            can_retry = error.retryable and attempts <= self.max_retries and not emitted_delta
            if can_retry:
                self._sleep(self.backoff_seconds * (2 ** (attempts - 1)))
                continue
            raise error.with_trace(trace) from None

    def _payload(self, request: ModelRequest, response_model: type[T] | None) -> dict[str, Any]:
        messages = [message.model_dump(mode="json") for message in request.messages]
        if response_model is not None:
            schema = json.dumps(response_model.model_json_schema(), ensure_ascii=False, sort_keys=True)
            messages.append(
                {
                    "role": "system",
                    "content": (
                        "Return only one valid JSON value matching this JSON Schema. "
                        "Do not use markdown fences or add commentary.\n" + schema
                    ),
                }
            )
        payload: dict[str, Any] = {"model": self.model, "messages": messages, "stream": False}
        if response_model is not None:
            # DeepSeek's JSON Output mode is the provider-side contract that
            # prevents free-form text from crossing the typed adapter boundary.
            payload["response_format"] = {"type": "json_object"}
        if request.temperature is not None:
            payload["temperature"] = request.temperature
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        return payload

    def _stream_payload(self, request: ModelRequest) -> dict[str, Any]:
        payload = self._payload(request, None)
        payload["stream"] = True
        return payload

    def _http_error(self, response: httpx.Response) -> ModelAdapterError:
        status = response.status_code
        detail = _provider_error_detail(response, self._api_key)
        message = f"{self._display_name} HTTP {status}"
        if detail:
            message += f": {detail}"
        if status in {408, 504}:
            error_class = ErrorClass.TIMEOUT
        elif status == 429:
            error_class = ErrorClass.RATE_LIMIT
        elif status in {401, 403}:
            error_class = ErrorClass.AUTHENTICATION
        elif status in {400, 422}:
            error_class = ErrorClass.INVALID_REQUEST
        elif status >= 500:
            error_class = ErrorClass.TRANSIENT
        else:
            error_class = ErrorClass.PROVIDER
        return ModelAdapterError(message, error_class)

    def _decode_body(self, response: httpx.Response) -> dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            raise ModelAdapterError(f"{self._display_name} returned invalid JSON", ErrorClass.INVALID_JSON) from None
        if not isinstance(body, dict):
            raise ModelAdapterError(f"{self._display_name} returned a non-object response", ErrorClass.PROVIDER)
        return body

    def _trace(
        self,
        *,
        trace_id: str,
        request: ModelRequest,
        started: datetime,
        finished: datetime,
        elapsed_ms: float,
        attempts: int,
        request_id: str | None = None,
        usage: TokenUsage | None = None,
        error: ModelAdapterError | None = None,
    ) -> ModelTrace:
        estimated_cost = _estimate_cost(
            usage or TokenUsage(), self.input_cost_per_million_usd, self.output_cost_per_million_usd
        )
        return ModelTrace(
            trace_id=trace_id,
            request_id=request_id,
            provider=self.provider,
            model=self.model,
            model_version=request.model_version or self.model,
            prompt_version=request.prompt_version,
            started_at=started,
            finished_at=finished,
            latency_ms=max(0.0, elapsed_ms),
            attempts=attempts,
            token_usage=usage or TokenUsage(),
            input_cost_per_million_usd=self.input_cost_per_million_usd,
            output_cost_per_million_usd=self.output_cost_per_million_usd,
            estimated_cost_usd=estimated_cost,
            error_class=error.error_class if error else None,
            error_message=_safe_error_message(str(error)) if error else None,
            retryable=error.retryable if error else False,
        )


class DeepSeekAdapter(OpenAICompatibleAdapter):
    """OpenAI-compatible DeepSeek adapter preserving the existing API."""

    provider = "deepseek"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        timeout_seconds: float = 120.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.25,
        input_cost_per_million_usd: float | None = None,
        output_cost_per_million_usd: float | None = None,
        client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        super().__init__(
            api_key=api_key,
            provider="deepseek",
            base_url=base_url,
            model=model,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            backoff_seconds=backoff_seconds,
            input_cost_per_million_usd=input_cost_per_million_usd,
            output_cost_per_million_usd=output_cost_per_million_usd,
            client=client,
            sleep_fn=sleep_fn,
        )

    @classmethod
    def from_env(cls, *, load_env: bool = True, **kwargs: Any) -> "DeepSeekAdapter":
        """Construct an adapter from the existing local environment contract."""
        config = DeepSeekConfig.from_env(load_env=load_env)
        if not config.api_key:
            raise ModelAdapterError("DEEPSEEK_API_KEY is not configured", ErrorClass.CONFIGURATION)
        parameters: dict[str, Any] = {
            "api_key": config.api_key,
            "base_url": config.base_url,
            "model": config.model,
            "timeout_seconds": config.timeout_seconds,
            "max_retries": config.max_retries,
            "backoff_seconds": config.backoff_seconds,
            "input_cost_per_million_usd": config.input_cost_per_million_usd,
            "output_cost_per_million_usd": config.output_cost_per_million_usd,
        }
        parameters.update(kwargs)
        return cls(**parameters)


class LiveSmokeResult(AdapterContractModel):
    """Result envelope for an opt-in real-provider smoke call."""

    skipped: bool
    reason: str | None = None
    output: Any | None = None
    trace: ModelTrace | None = None


class _SmokeResponse(BaseModel):
    ok: bool
    note: str


def deepseek_live_smoke(*, load_env: bool = True) -> LiveSmokeResult:
    """Make one tiny real call, or skip without error when no local key exists.

    This helper is intentionally not used by unit tests.  A configured key is
    the explicit boundary at which real provider cost and network evidence
    begin; no admission or outcome claim is made by this smoke call.
    """
    if load_env:
        load_dotenv()
    if not _first_nonempty(os.getenv("DEEPSEEK_API_KEY"), os.getenv("AI_API_KEY")):
        return LiveSmokeResult(skipped=True, reason="DEEPSEEK_API_KEY is not configured")
    request = ModelRequest(
        messages=[{"role": "user", "content": "Reply with JSON {\"ok\":true,\"note\":\"smoke\"}."}],
        prompt_version="harness-model-adapter-smoke:v1",
        temperature=0,
        max_tokens=32,
    )
    with DeepSeekAdapter.from_env(load_env=False, max_retries=0) as adapter:
        result = adapter.complete(request, _SmokeResponse)
    return LiveSmokeResult(
        skipped=False,
        output=result.output.model_dump(mode="json"),
        trace=result.trace,
    )


def _validate_output(value: Any, response_model: type[T] | None, *, provider: str) -> T | Any:
    if response_model is None:
        return value
    try:
        return response_model.model_validate(value)
    except ValidationError as exc:
        detail = "; ".join(error.get("loc", ()) and str(error["loc"]) or "value" for error in exc.errors())
        raise ModelAdapterError(
            f"{provider} structured output failed schema validation at {detail}",
            ErrorClass.SCHEMA_VALIDATION,
        ) from None


def _completion_content(body: Mapping[str, Any], *, provider: str = "DeepSeek") -> str:
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], Mapping):
        raise ModelAdapterError(f"{provider} response did not contain choices", ErrorClass.PROVIDER)
    message = choices[0].get("message")
    if not isinstance(message, Mapping):
        raise ModelAdapterError(f"{provider} response did not contain a message", ErrorClass.PROVIDER)
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text = "".join(part.get("text", "") for part in content if isinstance(part, Mapping))
        if text:
            return text
    raise ModelAdapterError(f"{provider} response did not contain message content", ErrorClass.PROVIDER)


def _iter_sse_data(lines: Iterator[str]) -> Iterator[str]:
    """Collect SSE data lines into one payload per event boundary."""
    data_lines: list[str] = []
    for line in lines:
        if line == "":
            if data_lines:
                yield "\n".join(data_lines)
                data_lines = []
            continue
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        yield "\n".join(data_lines)


def _decode_stream_event(value: str, *, provider: str) -> Mapping[str, Any]:
    try:
        body = json.loads(value)
    except json.JSONDecodeError:
        raise ModelAdapterError(f"{provider} stream returned invalid JSON", ErrorClass.INVALID_JSON) from None
    if not isinstance(body, Mapping):
        raise ModelAdapterError(f"{provider} stream returned a non-object event", ErrorClass.PROVIDER)
    return body


def _stream_content(value: Any, *, provider: str) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [part.get("text", "") for part in value if isinstance(part, Mapping)]
        return "".join(part for part in parts if isinstance(part, str))
    raise ModelAdapterError(f"{provider} stream returned invalid content", ErrorClass.PROVIDER)


def _extract_json(value: str, *, provider: str = "DeepSeek") -> Any:
    text = value.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.IGNORECASE | re.DOTALL)
    candidate = fenced.group(1).strip() if fenced else text
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        for marker in ("{", "["):
            start = candidate.find(marker)
            if start >= 0:
                try:
                    parsed, _ = decoder.raw_decode(candidate[start:])
                    return parsed
                except json.JSONDecodeError:
                    continue
    raise ModelAdapterError(f"{provider} structured output was not valid JSON", ErrorClass.INVALID_JSON)


def _token_usage(value: Any) -> TokenUsage:
    if not isinstance(value, Mapping):
        return TokenUsage()
    prompt = _nonnegative_int(value.get("prompt_tokens"))
    completion = _nonnegative_int(value.get("completion_tokens"))
    total = _nonnegative_int(value.get("total_tokens"))
    return TokenUsage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


def _nonnegative_int(value: Any) -> int | None:
    return value if isinstance(value, int) and value >= 0 else None


def _estimate_cost(usage: TokenUsage, input_rate: float | None, output_rate: float | None) -> float | None:
    if usage.prompt_tokens is None or usage.completion_tokens is None:
        return None
    if input_rate is None or output_rate is None:
        return None
    return (usage.prompt_tokens * input_rate + usage.completion_tokens * output_rate) / 1_000_000


def _provider_error_detail(response: httpx.Response, secret: str) -> str | None:
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if isinstance(body, Mapping):
        error = body.get("error")
        if isinstance(error, Mapping):
            detail = error.get("message") or error.get("type")
        else:
            detail = body.get("message")
    else:
        detail = body
    if not isinstance(detail, str):
        return None
    return _redact(detail[:300], secret)


def _redact(value: str, secret: str) -> str:
    return value.replace(secret, "[REDACTED]") if secret else value


def _safe_error_message(value: str) -> str:
    return value.replace("Bearer ", "Bearer [REDACTED]")


def _as_string(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
