"""Manifest-first skill loading with exact versions and integrity checks."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .manifest import (
    SkillDefinition,
    SkillManifest,
    _resolve_entrypoint,
    compute_entrypoint_hash,
    schema_compatible,
)


class SkillLoadError(RuntimeError):
    """Raised when a skill cannot cross the loader boundary."""


class DuplicateSkillError(SkillLoadError):
    """Raised for a repeated name/version identity."""


class IncompatibleSkillError(SkillLoadError):
    """Raised when versions of one skill break the declared schema contract."""


class SkillLoader:
    """Keep an immutable manifest snapshot and load only exact declarations."""

    def __init__(self, manifests: Iterable[SkillManifest | Mapping[str, Any]]) -> None:
        snapshot = tuple(SkillManifest.model_validate(manifest.model_dump() if isinstance(manifest, SkillManifest) else manifest) for manifest in manifests)
        entries: dict[tuple[str, str], SkillManifest] = {}
        by_name: dict[str, list[SkillManifest]] = {}
        for manifest in snapshot:
            key = (manifest.name, manifest.version)
            if key in entries:
                raise DuplicateSkillError(f"duplicate skill version {manifest.name}@{manifest.version}")
            for prior in by_name.get(manifest.name, []):
                if not schema_compatible(
                    prior.input_schema,
                    prior.output_schema,
                    manifest.input_schema,
                    manifest.output_schema,
                ) or not schema_compatible(
                    manifest.input_schema,
                    manifest.output_schema,
                    prior.input_schema,
                    prior.output_schema,
                ):
                    raise IncompatibleSkillError(
                        f"skill {manifest.name} versions have incompatible schemas"
                    )
            entries[key] = manifest
            by_name.setdefault(manifest.name, []).append(manifest)
        self._snapshot = snapshot
        self._entries = entries

    @property
    def manifest_snapshot(self) -> tuple[SkillManifest, ...]:
        return self._snapshot

    def load(self, name: str, version: str | None = None) -> SkillDefinition:
        if version is None:
            if name.count("@") != 1:
                raise SkillLoadError("loading requires an exact declared name@version")
            name, version = name.split("@", 1)
        manifest = self._entries.get((name, version))
        if manifest is None:
            raise SkillLoadError(f"skill {name}@{version} is not a declared version")
        try:
            handler = _resolve_entrypoint(manifest.entrypoint)
            actual_hash = compute_entrypoint_hash(handler)
        except Exception as exc:
            raise SkillLoadError(f"unable to resolve skill {name}@{version}: {exc}") from exc
        if actual_hash != manifest.hash:
            raise SkillLoadError(
                f"skill {name}@{version} hash mismatch: manifest does not match entrypoint"
            )
        return SkillDefinition(manifest=manifest, handler=handler)


__all__ = [
    "DuplicateSkillError",
    "IncompatibleSkillError",
    "SkillLoadError",
    "SkillLoader",
]
