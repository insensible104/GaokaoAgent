"""Typed provider selection contracts for the Harness runtime.

These contracts describe *which* model route should be used.  They never carry
API keys or provider client objects, which keeps routing decisions safe to log,
persist, and replay.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from ..adapters.model_adapter import ErrorClass


class AdapterKind(StrEnum):
    """Adapter implementations supported by the provider factory."""

    DEEPSEEK = "deepseek"
    OPENAI_COMPATIBLE = "openai-compatible"


class ResolutionSource(StrEnum):
    """Origin of a resolved value, used to preserve existing env semantics."""

    PROVIDER_DEFAULT = "provider-default"
    PRESET = "preset"
    EXPLICIT = "explicit"


class ProviderSpec(BaseModel):
    """Safe, provider-level metadata used to construct an adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = Field(min_length=1)
    adapter: AdapterKind
    default_model: str = Field(min_length=1)
    default_base_url: str = Field(min_length=1)
    api_key_env: tuple[str, ...] = Field(min_length=1)


class ProviderPreset(BaseModel):
    """Named model route, analogous to a Nanobot model/provider preset."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    base_url: str | None = None


class ModelSpec(BaseModel):
    """Fully resolved model route with no secret-bearing configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    preset: str = Field(min_length=1)
    adapter: AdapterKind
    base_url: str = Field(min_length=1)
    model_source: ResolutionSource
    base_url_source: ResolutionSource


class ProviderTarget(BaseModel):
    """One primary or fallback route before registry resolution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str | None = Field(default=None, min_length=1)
    model: str | None = Field(default=None, min_length=1)
    preset: str | None = Field(default=None, min_length=1)


class ProviderSelection(ProviderTarget):
    """Primary route plus an ordered, explicit fallback chain."""

    fallbacks: tuple[ProviderTarget, ...] = ()


class FallbackPolicy(BaseModel):
    """Class-based policy deciding whether the next route may be attempted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    fallback_on: frozenset[ErrorClass] = frozenset(
        {
            ErrorClass.TIMEOUT,
            ErrorClass.TRANSIENT,
            ErrorClass.RATE_LIMIT,
            ErrorClass.AUTHENTICATION,
            ErrorClass.CONFIGURATION,
            ErrorClass.PROVIDER,
        }
    )
    max_attempts: int | None = Field(default=None, gt=0)

    def allows(self, error_class: ErrorClass, attempt_number: int) -> bool:
        """Return whether another route may be tried after this attempt."""
        if error_class not in self.fallback_on:
            return False
        return self.max_attempts is None or attempt_number < self.max_attempts


class ProviderAttempt(BaseModel):
    """Secret-free record of one route selection attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    attempt: int = Field(ge=1)
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    preset: str = Field(min_length=1)
    error_class: ErrorClass | None = None
    retryable: bool = False


__all__ = [
    "AdapterKind",
    "FallbackPolicy",
    "ModelSpec",
    "ProviderAttempt",
    "ProviderPreset",
    "ProviderSelection",
    "ProviderSpec",
    "ProviderTarget",
    "ResolutionSource",
]
