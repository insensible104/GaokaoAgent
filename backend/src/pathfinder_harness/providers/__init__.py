"""Explicit provider presets and fallback routing for the PathFinder Harness."""

from .contracts import (
    AdapterKind,
    FallbackPolicy,
    ModelSpec,
    ProviderAttempt,
    ProviderPreset,
    ProviderSelection,
    ProviderSpec,
    ProviderTarget,
    ResolutionSource,
)
from .registry import ProviderRegistry, ProviderResolutionError
from .router import (
    ProviderChainError,
    ProviderRouter,
    RoutedChatAdapter,
    classify_provider_error,
    default_adapter_factory,
)

__all__ = [
    "AdapterKind",
    "FallbackPolicy",
    "ModelSpec",
    "ProviderAttempt",
    "ProviderChainError",
    "ProviderPreset",
    "ProviderRegistry",
    "ProviderResolutionError",
    "ProviderRouter",
    "RoutedChatAdapter",
    "ProviderSelection",
    "ProviderSpec",
    "ProviderTarget",
    "ResolutionSource",
    "classify_provider_error",
    "default_adapter_factory",
]
