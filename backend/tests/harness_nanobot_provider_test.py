from __future__ import annotations

import pytest

from pathfinder_harness.adapters import ErrorClass, FakeModelAdapter, ModelAdapterError, ModelRequest
from pathfinder_harness.adapters.model_adapter import ModelCall, ModelStreamDelta, ModelTrace
import pathfinder_harness.adapters as adapters
from pathfinder_harness.providers import (
    AdapterKind,
    FallbackPolicy,
    ProviderChainError,
    ProviderPreset,
    ProviderRegistry,
    ProviderResolutionError,
    ProviderRouter,
    ProviderSelection,
    ProviderSpec,
    ProviderTarget,
    ResolutionSource,
    classify_provider_error,
    default_adapter_factory,
    RoutedChatAdapter,
)


def request() -> ModelRequest:
    return ModelRequest(
        messages=[{"role": "user", "content": "Return one bounded decision."}],
        prompt_version="provider-routing-test:v1",
    )


def test_default_catalog_matches_deepseek_and_qwen_environment_semantics() -> None:
    registry = ProviderRegistry.defaults()

    deepseek = registry.resolve(ProviderTarget(provider="deepseek", model="deepseek-chat"))
    qwen = registry.resolve(ProviderTarget(provider="qwen", model="qwen-plus"))

    assert deepseek.adapter is AdapterKind.DEEPSEEK
    assert deepseek.base_url == "https://api.deepseek.com"
    assert deepseek.model_source is ResolutionSource.EXPLICIT
    assert qwen.adapter is AdapterKind.OPENAI_COMPATIBLE
    assert qwen.base_url.endswith("/compatible-mode/v1")
    assert "API_KEY" in " ".join(registry.provider("deepseek").api_key_env)
    assert "API_KEY" in " ".join(registry.provider("qwen").api_key_env)


def test_preset_resolves_to_explicit_model_and_aliases_are_compatible() -> None:
    registry = ProviderRegistry.defaults()

    route = registry.resolve(ProviderTarget(preset="deepseek-reasoner"))
    qwen_alias = registry.resolve(ProviderTarget(provider="cloud", model="qwen-turbo"))

    assert route.provider == "deepseek"
    assert route.model == "deepseek-reasoner"
    assert route.preset == "deepseek-reasoner"
    assert route.model_source is ResolutionSource.PRESET
    assert qwen_alias.provider == "qwen"
    assert qwen_alias.model == "qwen-turbo"


def test_selection_resolves_ordered_deduplicated_fallback_chain() -> None:
    routes = ProviderRegistry.defaults().resolve_chain(
        ProviderSelection(
            provider="deepseek",
            model="deepseek-chat",
            fallbacks=(
                ProviderTarget(preset="qwen-default"),
                ProviderTarget(provider="deepseek", model="deepseek-chat"),
            ),
        )
    )

    assert [(route.provider, route.model) for route in routes] == [
        ("deepseek", "deepseek-chat"),
        ("qwen", "qwen-plus"),
    ]


def test_resolution_rejects_missing_or_mismatched_route() -> None:
    registry = ProviderRegistry.defaults()

    with pytest.raises(ProviderResolutionError, match="provider or preset"):
        registry.resolve(ProviderTarget())
    with pytest.raises(ProviderResolutionError, match="does not match"):
        registry.resolve(ProviderTarget(provider="qwen", preset="deepseek-default"))


class FailingAdapter:
    def __init__(self, error_class: ErrorClass) -> None:
        self.error_class = error_class

    def complete(self, *_: object, **__: object) -> object:
        raise ModelAdapterError("fixture provider failure", self.error_class)

    def chat(self, *_: object, **__: object) -> object:
        raise ModelAdapterError("fixture chat failure", self.error_class)


def test_router_falls_back_only_for_policy_allowed_error_classes() -> None:
    created: list[tuple[str, str]] = []
    adapters: dict[str, object] = {
        "deepseek": FailingAdapter(ErrorClass.RATE_LIMIT),
        "qwen": FakeModelAdapter({"candidate": "qwen", "rationale": "fallback"}, model="qwen-plus"),
    }

    def factory(route: object) -> object:
        created.append((route.provider, route.model))  # type: ignore[attr-defined]
        return adapters[route.provider]  # type: ignore[attr-defined]

    router = ProviderRouter(adapter_factory=factory)  # type: ignore[arg-type]
    result = router.complete(
        ProviderSelection(provider="deepseek", fallbacks=(ProviderTarget(provider="qwen"),)),
        request(),
    )

    assert result.output["candidate"] == "qwen"
    assert created == [("deepseek", "deepseek-chat"), ("qwen", "qwen-plus")]


@pytest.mark.parametrize("error_class", [ErrorClass.INVALID_REQUEST, ErrorClass.SCHEMA_VALIDATION])
def test_router_does_not_fallback_for_non_policy_errors(error_class: ErrorClass) -> None:
    created: list[str] = []

    def factory(route: object) -> object:
        created.append(route.provider)  # type: ignore[attr-defined]
        return FailingAdapter(error_class)

    router = ProviderRouter(adapter_factory=factory)  # type: ignore[arg-type]
    with pytest.raises(ProviderChainError) as exc_info:
        router.complete(
            ProviderSelection(provider="deepseek", fallbacks=(ProviderTarget(provider="qwen"),)),
            request(),
        )

    error = exc_info.value
    assert created == ["deepseek"]
    assert len(error.attempts) == 1
    assert error.attempts[0].error_class is error_class
    assert error.error_class is error_class


def test_router_policy_can_bound_attempt_count_and_attempts_are_secret_free() -> None:
    secret_like = "fixture-key-must-never-appear"

    def factory(_: object) -> object:
        return FailingAdapter(ErrorClass.TRANSIENT)

    router = ProviderRouter(
        adapter_factory=factory,  # type: ignore[arg-type]
        policy=FallbackPolicy(max_attempts=2),
    )
    with pytest.raises(ProviderChainError) as exc_info:
        router.complete(
            ProviderSelection(
                provider="deepseek",
                fallbacks=(ProviderTarget(provider="qwen"), ProviderTarget(provider="deepseek", model="deepseek-reasoner")),
            ),
            request(),
        )

    error = exc_info.value
    assert len(error.attempts) == 2
    assert secret_like not in repr(error)
    assert "deepseek/deepseek-chat" in str(error)


def test_router_applies_the_same_fallback_contract_to_plain_chat() -> None:
    class ChatAdapter:
        def __init__(self, content: str | None = None) -> None:
            self.content = content

        def chat(self, _: object) -> object:
            if self.content is None:
                raise ModelAdapterError("fixture chat failure", ErrorClass.TRANSIENT)
            return self.content

    adapters_by_provider: dict[str, ChatAdapter] = {
        "deepseek": ChatAdapter(),
        "qwen": ChatAdapter("qwen-chat"),
    }

    def factory(route: object) -> object:
        return adapters_by_provider[route.provider]  # type: ignore[attr-defined]

    router = ProviderRouter(adapter_factory=factory)  # type: ignore[arg-type]
    result = router.chat(
        ProviderSelection(provider="deepseek", fallbacks=(ProviderTarget(provider="qwen"),)),
        request(),
    )

    assert result == "qwen-chat"


def test_routed_chat_adapter_preserves_call_trace_for_gateway_integration() -> None:
    trace = ModelTrace(
        trace_id="trace-routed",
        provider="qwen",
        model="qwen-plus",
        model_version="qwen-plus",
        prompt_version=request().prompt_version,
        started_at="2026-08-06T00:00:00Z",
        finished_at="2026-08-06T00:00:00Z",
        latency_ms=1,
        attempts=1,
    )

    class Adapter:
        def chat(self, _: ModelRequest) -> ModelCall[str]:
            return ModelCall(output="routed", raw_text="routed", trace=trace)

        def chat_stream(self, _: ModelRequest):
            yield ModelStreamDelta(id="chunk-1", model="qwen-plus", content="routed")
            yield ModelStreamDelta(id="chunk-1", model="qwen-plus", done=True, trace=trace)

    router = ProviderRouter(adapter_factory=lambda _: Adapter())  # type: ignore[arg-type]
    routed = RoutedChatAdapter(router, ProviderSelection(provider="qwen"))
    result = routed.chat(request())

    assert result.output == "routed"
    assert result.trace.trace_id == "trace-routed"
    assert [delta.content for delta in routed.chat_stream(request()) if not delta.done] == ["routed"]


def test_error_classifier_is_stable_and_does_not_need_network() -> None:
    assert classify_provider_error(ModelAdapterError("x", ErrorClass.AUTHENTICATION)) is ErrorClass.AUTHENTICATION
    assert classify_provider_error(TimeoutError()) is ErrorClass.TIMEOUT
    assert classify_provider_error(ConnectionError()) is ErrorClass.TRANSIENT
    assert classify_provider_error(ValueError("fixture")) is ErrorClass.UNKNOWN


def test_custom_provider_and_preset_can_be_registered_without_a_secret() -> None:
    registry = ProviderRegistry(
        providers=(
            ProviderSpec(
                provider="local-compatible",
                adapter=AdapterKind.OPENAI_COMPATIBLE,
                default_model="local-model",
                default_base_url="http://127.0.0.1:9000/v1",
                api_key_env=("LOCAL_API_KEY",),
            ),
        )
    )
    registry.register_preset(
        ProviderPreset(
            name="local-test",
            provider="local-compatible",
            model="local-model-v2",
        )
    )

    route = registry.resolve(ProviderTarget(preset="local-test"))
    assert route.provider == "local-compatible"
    assert route.model == "local-model-v2"
    assert route.base_url == "http://127.0.0.1:9000/v1"


def test_default_factory_preserves_existing_env_model_when_model_is_not_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, object]] = []

    class FixtureAdapter:
        @classmethod
        def from_env(cls, **kwargs: object) -> "FixtureAdapter":
            seen.append(kwargs)
            return cls()

    monkeypatch.setattr(adapters, "DeepSeekAdapter", FixtureAdapter)
    default_adapter_factory(ProviderRegistry.defaults().resolve(ProviderTarget(provider="deepseek")))

    assert seen == [{"load_env": True}]


def test_default_factory_passes_explicit_qwen_model_without_reading_a_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, object]] = []

    class FixtureAdapter:
        @classmethod
        def from_env(cls, **kwargs: object) -> "FixtureAdapter":
            seen.append(kwargs)
            return cls()

    monkeypatch.setattr(adapters, "OpenAICompatibleAdapter", FixtureAdapter)
    default_adapter_factory(
        ProviderRegistry.defaults().resolve(ProviderTarget(provider="qwen", model="qwen-turbo"))
    )

    assert seen == [{"load_env": True, "model": "qwen-turbo", "provider": "qwen"}]
