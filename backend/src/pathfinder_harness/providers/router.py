"""Provider preset/fallback execution without changing existing adapters."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TypeVar

import httpx

from ..adapters.model_adapter import (
    ErrorClass,
    ModelAdapter,
    ModelAdapterError,
    ModelCallResult,
    ModelRequest,
    RETRYABLE_ERRORS,
)
from .contracts import AdapterKind, FallbackPolicy, ModelSpec, ProviderAttempt, ProviderSelection, ResolutionSource
from .registry import ProviderRegistry, ProviderResolutionError


T = TypeVar("T")
AdapterFactory = Callable[[ModelSpec], ModelAdapter]


def classify_provider_error(error: BaseException) -> ErrorClass:
    """Map adapter/runtime failures to the stable fallback decision classes."""
    if isinstance(error, ModelAdapterError):
        return error.error_class
    if isinstance(error, ProviderResolutionError):
        return ErrorClass.CONFIGURATION
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return ErrorClass.TIMEOUT
    if isinstance(error, (ConnectionError, httpx.NetworkError)):
        return ErrorClass.TRANSIENT
    return ErrorClass.UNKNOWN


class ProviderChainError(RuntimeError):
    """All selected routes failed; contains only secret-free attempt metadata."""

    def __init__(self, attempts: tuple[ProviderAttempt, ...], last_error: BaseException) -> None:
        self.attempts = attempts
        self.error_class = classify_provider_error(last_error)
        self.retryable = self.error_class in RETRYABLE_ERRORS
        route_summary = ", ".join(f"{item.provider}/{item.model}" for item in attempts)
        super().__init__(f"provider chain exhausted after {len(attempts)} attempt(s): {route_summary}")


class ProviderRouter:
    """Resolve a primary route and invoke ordered fallbacks when policy allows."""

    def __init__(
        self,
        *,
        registry: ProviderRegistry | None = None,
        adapter_factory: AdapterFactory | None = None,
        policy: FallbackPolicy | None = None,
    ) -> None:
        self.registry = registry or ProviderRegistry.defaults()
        self.adapter_factory = adapter_factory or default_adapter_factory
        self.policy = policy or FallbackPolicy()

    def resolve(self, selection: ProviderSelection) -> tuple[ModelSpec, ...]:
        """Expose route resolution for startup validation and audit output."""
        return self.registry.resolve_chain(selection)

    def complete(
        self,
        selection: ProviderSelection,
        request: ModelRequest,
        response_model: type[T] | None = None,
    ) -> ModelCallResult[T]:
        """Try the selected route and policy-permitted fallbacks in order."""
        routes = self.resolve(selection)
        attempts: list[ProviderAttempt] = []
        last_error: BaseException | None = None
        for number, route in enumerate(routes, start=1):
            try:
                adapter = self.adapter_factory(route)
                return adapter.complete(request, response_model)
            except Exception as error:  # adapter boundary must classify all failures
                last_error = error
                error_class = classify_provider_error(error)
                attempts.append(
                    ProviderAttempt(
                        attempt=number,
                        provider=route.provider,
                        model=route.model,
                        preset=route.preset,
                        error_class=error_class,
                        retryable=error_class in RETRYABLE_ERRORS,
                    )
                )
                if number >= len(routes) or not self.policy.allows(error_class, number):
                    break
        assert last_error is not None
        raise ProviderChainError(tuple(attempts), last_error) from None

    def chat(self, selection: ProviderSelection, request: ModelRequest) -> object:
        """Apply the same explicit fallback policy to plain chat turns."""
        routes = self.resolve(selection)
        attempts: list[ProviderAttempt] = []
        last_error: BaseException | None = None
        for number, route in enumerate(routes, start=1):
            try:
                adapter = self.adapter_factory(route)
                chat = getattr(adapter, "chat", None)
                if not callable(chat):
                    raise ProviderResolutionError(
                        f"provider adapter {route.provider!r} does not support plain chat"
                    )
                result = chat(request)
                return getattr(result, "output", result)
            except Exception as error:
                last_error = error
                error_class = classify_provider_error(error)
                attempts.append(
                    ProviderAttempt(
                        attempt=number,
                        provider=route.provider,
                        model=route.model,
                        preset=route.preset,
                        error_class=error_class,
                        retryable=error_class in RETRYABLE_ERRORS,
                    )
                )
                if number >= len(routes) or not self.policy.allows(error_class, number):
                    break
        assert last_error is not None
        raise ProviderChainError(tuple(attempts), last_error) from None

    def chat_result(self, selection: ProviderSelection, request: ModelRequest) -> ModelCallResult[object]:
        """Return the full provider call so chat gateways retain trace metadata."""
        routes = self.resolve(selection)
        attempts: list[ProviderAttempt] = []
        last_error: BaseException | None = None
        for number, route in enumerate(routes, start=1):
            try:
                adapter = self.adapter_factory(route)
                chat = getattr(adapter, "chat", None)
                if not callable(chat):
                    raise ProviderResolutionError(
                        f"provider adapter {route.provider!r} does not support plain chat"
                    )
                result = chat(request)
                if not hasattr(result, "output") or not hasattr(result, "trace"):
                    raise ProviderResolutionError(
                        f"provider adapter {route.provider!r} returned an invalid chat result"
                    )
                return result
            except Exception as error:
                last_error = error
                error_class = classify_provider_error(error)
                attempts.append(
                    ProviderAttempt(
                        attempt=number,
                        provider=route.provider,
                        model=route.model,
                        preset=route.preset,
                        error_class=error_class,
                        retryable=error_class in RETRYABLE_ERRORS,
                    )
                )
                if number >= len(routes) or not self.policy.allows(error_class, number):
                    break
        assert last_error is not None
        raise ProviderChainError(tuple(attempts), last_error) from None

    def stream(self, selection: ProviderSelection, request: ModelRequest) -> Iterator[object]:
        """Stream the selected route, falling back only before any delta is sent."""
        routes = self.resolve(selection)
        attempts: list[ProviderAttempt] = []
        for number, route in enumerate(routes, start=1):
            emitted = False
            try:
                adapter = self.adapter_factory(route)
                stream = getattr(adapter, "chat_stream", None)
                if not callable(stream):
                    raise ProviderResolutionError(
                        f"provider adapter {route.provider!r} does not support streaming"
                    )
                for delta in stream(request):
                    emitted = True
                    yield delta
                return
            except Exception as error:
                error_class = classify_provider_error(error)
                attempts.append(
                    ProviderAttempt(
                        attempt=number,
                        provider=route.provider,
                        model=route.model,
                        preset=route.preset,
                        error_class=error_class,
                        retryable=error_class in RETRYABLE_ERRORS,
                    )
                )
                if emitted or number >= len(routes) or not self.policy.allows(error_class, number):
                    raise ProviderChainError(tuple(attempts), error) from None


class RoutedChatAdapter:
    """Per-request adapter that exposes ProviderRouter through ChatGateway's port."""

    def __init__(self, router: ProviderRouter, selection: ProviderSelection) -> None:
        self.router = router
        self.selection = selection

    def chat(self, request: ModelRequest) -> ModelCallResult[object]:
        return self.router.chat_result(self.selection, request)

    def chat_stream(self, request: ModelRequest) -> Iterator[object]:
        return self.router.stream(self.selection, request)


def default_adapter_factory(spec: ModelSpec) -> ModelAdapter:
    """Construct the existing adapter using its established env semantics.

    This function is intentionally not called by tests in this module.  It is
    the production bridge: keys remain in the process environment and are never
    represented by ``ProviderSpec`` or ``ModelSpec``.
    """
    from ..adapters import DeepSeekAdapter, OpenAICompatibleAdapter

    kwargs: dict[str, object] = {"load_env": True}
    if spec.model_source is not ResolutionSource.PROVIDER_DEFAULT:
        kwargs["model"] = spec.model
    if spec.base_url_source is not ResolutionSource.PROVIDER_DEFAULT:
        kwargs["base_url"] = spec.base_url
    if spec.adapter is AdapterKind.DEEPSEEK:
        return DeepSeekAdapter.from_env(**kwargs)
    if spec.adapter is AdapterKind.OPENAI_COMPATIBLE:
        kwargs["provider"] = spec.provider
        return OpenAICompatibleAdapter.from_env(
            **kwargs,
        )
    raise ProviderResolutionError(f"unsupported adapter kind: {spec.adapter}")


__all__ = [
    "ProviderChainError",
    "ProviderRouter",
    "RoutedChatAdapter",
    "classify_provider_error",
    "default_adapter_factory",
]
