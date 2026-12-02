"""Signed, versioned skill manifests and their small compatibility kernel."""

from __future__ import annotations

import hashlib
import importlib
import inspect
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ConfigDict, Field, field_validator

from ..domain import ContractModel

_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,127}$")
_VERSION_RE = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_ENTRYPOINT_RE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class FrozenDict(dict[str, Any]):
    """A dict-compatible recursive snapshot that cannot be edited in place."""

    def _immutable(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("manifest snapshot is immutable")

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = _immutable

    def __deepcopy__(self, memo: dict[int, Any]) -> "FrozenDict":
        memo[id(self)] = self
        return self


class FrozenList(list[Any]):
    """A list-compatible recursive snapshot that cannot be edited in place."""

    def _immutable(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("manifest snapshot is immutable")

    __setitem__ = __delitem__ = append = clear = extend = insert = pop = remove = reverse = sort = _immutable

    def __deepcopy__(self, memo: dict[int, Any]) -> "FrozenList":
        memo[id(self)] = self
        return self


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return FrozenDict({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return FrozenList(_freeze(item) for item in value)
    if isinstance(value, tuple):
        return tuple(_freeze(item) for item in value)
    return value


def validate_json_schema(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate the object-schema subset accepted at a Harness boundary."""
    if not isinstance(value, Mapping):
        raise ValueError("schema must be an object")
    schema = dict(value)
    schema_type = schema.get("type")
    if schema_type is not None and schema_type != "object":
        raise ValueError("skill and MCP schemas must describe an object")
    properties = schema.get("properties", {})
    if not isinstance(properties, Mapping):
        raise ValueError("schema properties must be an object")
    required = schema.get("required", [])
    if not isinstance(required, (list, tuple)) or any(not isinstance(item, str) for item in required):
        raise ValueError("schema required must be a list of strings")
    if len(set(required)) != len(required):
        raise ValueError("schema required must contain unique fields")
    if any(item not in properties for item in required):
        raise ValueError("schema required fields must be declared in properties")
    additional = schema.get("additionalProperties", True)
    if not isinstance(additional, bool):
        raise ValueError("schema additionalProperties must be boolean")
    return schema


def _schema_type(schema: Mapping[str, Any], field: str) -> str | None:
    value = schema.get("properties", {}).get(field, {})
    return value.get("type") if isinstance(value, Mapping) else None


def schema_compatible(
    old_input: Mapping[str, Any],
    old_output: Mapping[str, Any],
    new_input: Mapping[str, Any],
    new_output: Mapping[str, Any],
) -> bool:
    """Return whether a new version preserves the old call/result contract."""
    old_input_required = set(old_input.get("required", []))
    new_input_required = set(new_input.get("required", []))
    if not new_input_required.issubset(old_input_required):
        return False
    for field in old_input.get("properties", {}):
        if field not in new_input.get("properties", {}):
            return False
        if _schema_type(old_input, field) != _schema_type(new_input, field):
            return False

    old_output_required = set(old_output.get("required", []))
    new_output_required = set(new_output.get("required", []))
    if not old_output_required.issubset(new_output_required):
        return False
    for field in old_output.get("properties", {}):
        if field not in new_output.get("properties", {}):
            return False
        if _schema_type(old_output, field) != _schema_type(new_output, field):
            return False
    return True


def _resolve_entrypoint(entrypoint: str) -> Callable[..., Any]:
    module_name, attribute = entrypoint.split(":", 1)
    target: Any = importlib.import_module(module_name)
    for part in attribute.split("."):
        target = getattr(target, part)
    if not callable(target):
        raise TypeError(f"skill entrypoint {entrypoint!r} is not callable")
    return target


def compute_entrypoint_hash(entrypoint: str | Callable[..., Any]) -> str:
    """Return the SHA-256 digest of the declared callable's source."""
    target = _resolve_entrypoint(entrypoint) if isinstance(entrypoint, str) else entrypoint
    try:
        payload = inspect.getsource(target).encode("utf-8")
    except (OSError, TypeError):
        module = inspect.getmodule(target)
        filename = getattr(module, "__file__", None)
        if not filename:
            raise ValueError("skill entrypoint source is not available") from None
        with open(filename, "rb") as handle:
            payload = handle.read()
    return hashlib.sha256(payload).hexdigest()


class SkillManifest(ContractModel):
    """The complete, immutable declaration required before code is loaded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=2, max_length=128)
    version: str = Field(pattern=_VERSION_RE.pattern)
    hash: str = Field(min_length=64, max_length=71)
    entrypoint: str = Field(min_length=3)
    permissions: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        if "@" in value or not _NAME_RE.fullmatch(value):
            raise ValueError("skill name must be a lowercase dotted identifier")
        return value

    @field_validator("hash")
    @classmethod
    def validate_hash(cls, value: str) -> str:
        normalized = value.removeprefix("sha256:").casefold()
        if not _HASH_RE.fullmatch(normalized):
            raise ValueError("hash must be a SHA-256 hex digest")
        return normalized

    @field_validator("entrypoint")
    @classmethod
    def validate_entrypoint(cls, value: str) -> str:
        if not _ENTRYPOINT_RE.fullmatch(value):
            raise ValueError("entrypoint must use module:callable form")
        return value

    @field_validator("permissions")
    @classmethod
    def validate_permissions(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("permissions must be unique")
        if any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError("permissions must contain non-empty strings")
        if any(item.casefold().startswith(("policy.", "gate.")) for item in value):
            raise ValueError("skills cannot declare policy or Gate permissions")
        return list(value)

    @field_validator("input_schema", "output_schema")
    @classmethod
    def validate_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_json_schema(value)

    def model_post_init(self, __context: Any) -> None:
        object.__setattr__(self, "permissions", FrozenList(self.permissions))
        object.__setattr__(self, "input_schema", _freeze(self.input_schema))
        object.__setattr__(self, "output_schema", _freeze(self.output_schema))


SkillHandler = Callable[[dict[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class SkillDefinition:
    """Typed executable view returned only after manifest verification."""

    manifest: SkillManifest
    handler: SkillHandler

    @property
    def name(self) -> str:
        return self.manifest.name

    @property
    def version(self) -> str:
        return self.manifest.version

    def run(self, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise TypeError("skill input must be an object")
        result = self.handler(arguments)
        if not isinstance(result, Mapping):
            raise TypeError("skill output must be an object")
        return dict(result)


__all__ = [
    "FrozenDict",
    "FrozenList",
    "SkillDefinition",
    "SkillHandler",
    "SkillManifest",
    "compute_entrypoint_hash",
    "schema_compatible",
    "validate_json_schema",
]
