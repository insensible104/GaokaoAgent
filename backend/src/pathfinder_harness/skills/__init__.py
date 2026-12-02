"""Manifest-first skill boundary for the Harness."""

from .loader import DuplicateSkillError, IncompatibleSkillError, SkillLoadError, SkillLoader
from .manifest import (
    FrozenDict,
    FrozenList,
    SkillDefinition,
    SkillHandler,
    SkillManifest,
    compute_entrypoint_hash,
    schema_compatible,
    validate_json_schema,
)

__all__ = [
    "DuplicateSkillError",
    "FrozenDict",
    "FrozenList",
    "IncompatibleSkillError",
    "SkillDefinition",
    "SkillHandler",
    "SkillLoadError",
    "SkillLoader",
    "SkillManifest",
    "compute_entrypoint_hash",
    "schema_compatible",
    "validate_json_schema",
]
