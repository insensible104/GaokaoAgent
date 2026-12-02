"""Provider and preset registry for explicit, deterministic model routing."""

from __future__ import annotations

from collections.abc import Iterable

from .contracts import (
    AdapterKind,
    ModelSpec,
    ProviderPreset,
    ProviderSelection,
    ProviderSpec,
    ProviderTarget,
    ResolutionSource,
)


class ProviderResolutionError(ValueError):
    """Configuration error raised before any provider client is constructed."""

    error_class = "configuration"
    retryable = False


class ProviderRegistry:
    """Resolve explicit provider/model requests into secret-free model specs."""

    def __init__(
        self,
        *,
        providers: Iterable[ProviderSpec] = (),
        presets: Iterable[ProviderPreset] = (),
        aliases: dict[str, str] | None = None,
    ) -> None:
        self._providers: dict[str, ProviderSpec] = {}
        self._presets: dict[str, ProviderPreset] = {}
        self._aliases = {key.lower(): value.lower() for key, value in (aliases or {}).items()}
        for spec in providers:
            self.register_provider(spec)
        for preset in presets:
            self.register_preset(preset)

    @classmethod
    def defaults(cls) -> "ProviderRegistry":
        """Return the built-in DeepSeek/Qwen routes matching existing env names."""
        return cls(
            providers=(
                ProviderSpec(
                    provider="deepseek",
                    adapter=AdapterKind.DEEPSEEK,
                    default_model="deepseek-chat",
                    default_base_url="https://api.deepseek.com",
                    api_key_env=("DEEPSEEK_API_KEY", "AI_API_KEY"),
                ),
                ProviderSpec(
                    provider="qwen",
                    adapter=AdapterKind.OPENAI_COMPATIBLE,
                    default_model="qwen-plus",
                    default_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                    api_key_env=("QWEN_API_KEY", "OPENAI_API_KEY"),
                ),
            ),
            presets=(
                ProviderPreset(name="deepseek-default", provider="deepseek", model="deepseek-chat"),
                ProviderPreset(name="deepseek-reasoner", provider="deepseek", model="deepseek-reasoner"),
                ProviderPreset(name="qwen-default", provider="qwen", model="qwen-plus"),
                ProviderPreset(name="qwen-turbo", provider="qwen", model="qwen-turbo"),
            ),
            aliases={
                "cloud": "qwen",
                "openai": "qwen",
                "openai-compatible": "qwen",
            },
        )

    def register_provider(self, spec: ProviderSpec) -> None:
        """Register or replace a provider specification."""
        key = self._canonical_provider(spec.provider)
        self._providers[key] = spec.model_copy(update={"provider": key})

    def register_preset(self, preset: ProviderPreset) -> None:
        """Register or replace a named preset."""
        name = preset.name.strip().lower()
        if not name:
            raise ProviderResolutionError("preset name must not be empty")
        provider = self._canonical_provider(preset.provider)
        if provider not in self._providers:
            raise ProviderResolutionError(f"unknown provider for preset: {provider}")
        self._presets[name] = preset.model_copy(update={"name": name, "provider": provider})

    def provider(self, provider: str) -> ProviderSpec:
        """Return a registered provider by canonical name or alias."""
        key = self._canonical_provider(provider)
        try:
            return self._providers[key]
        except KeyError:
            raise ProviderResolutionError(f"unknown provider: {provider.strip().lower()!r}") from None

    def preset(self, name: str) -> ProviderPreset:
        """Return a named preset."""
        key = name.strip().lower()
        try:
            return self._presets[key]
        except KeyError:
            raise ProviderResolutionError(f"unknown provider preset: {key!r}") from None

    def resolve(self, target: ProviderTarget) -> ModelSpec:
        """Resolve one target, rejecting ambiguous provider/preset combinations."""
        if target.preset is None and target.provider is None:
            raise ProviderResolutionError("provider or preset is required")

        preset = self.preset(target.preset) if target.preset else None
        provider_name = self._canonical_provider(target.provider) if target.provider else None
        if preset is not None and provider_name is not None and provider_name != preset.provider:
            raise ProviderResolutionError(
                f"provider {provider_name!r} does not match preset {preset.name!r}"
            )
        provider_name = provider_name or preset.provider  # type: ignore[union-attr]
        provider = self.provider(provider_name)
        model = target.model or (preset.model if preset is not None else provider.default_model)
        base_url = (preset.base_url if preset is not None else None) or provider.default_base_url
        return ModelSpec(
            provider=provider.provider,
            model=model,
            preset=preset.name if preset is not None else f"{provider.provider}-explicit",
            adapter=provider.adapter,
            base_url=base_url,
            model_source=(
                ResolutionSource.EXPLICIT
                if target.model
                else ResolutionSource.PRESET
                if preset is not None
                else ResolutionSource.PROVIDER_DEFAULT
            ),
            base_url_source=(
                ResolutionSource.PRESET
                if preset is not None and preset.base_url
                else ResolutionSource.PROVIDER_DEFAULT
            ),
        )

    def resolve_chain(self, selection: ProviderSelection) -> tuple[ModelSpec, ...]:
        """Resolve and de-duplicate the ordered primary/fallback route list."""
        targets = (
            ProviderTarget(provider=selection.provider, model=selection.model, preset=selection.preset),
            *selection.fallbacks,
        )
        resolved: list[ModelSpec] = []
        seen: set[tuple[str, str]] = set()
        for target in targets:
            spec = self.resolve(target)
            identity = (spec.provider, spec.model)
            if identity not in seen:
                resolved.append(spec)
                seen.add(identity)
        return tuple(resolved)

    def _canonical_provider(self, provider: str) -> str:
        key = provider.strip().lower()
        return self._aliases.get(key, key)


__all__ = ["ProviderRegistry", "ProviderResolutionError"]
