"""Strict, versioned registry for executable Harness tools."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from ..contracts import ToolSpec
from .errors import ToolNotFoundError, ToolRegistrationError

ToolHandler = Callable[[dict[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True)
class _RegisteredTool:
    """Private executable record; handlers never cross the public resolve API."""

    spec: ToolSpec
    handler: ToolHandler


class ToolRegistry:
    """Resolve only exact ``name@version`` references."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], _RegisteredTool] = {}

    def register(self, spec: ToolSpec, handler: ToolHandler) -> None:
        """Register one typed tool and reject duplicate versioned identities."""
        if "@" in spec.name:
            raise ToolRegistrationError("tool name cannot contain @")
        if not callable(handler):
            raise ToolRegistrationError("tool handler must be callable")
        key = (spec.name, spec.version)
        if key in self._entries:
            raise ToolRegistrationError(f"tool {spec.name}@{spec.version} is already registered")
        self._entries[key] = _RegisteredTool(spec=spec, handler=handler)

    def resolve(self, reference: str) -> ToolSpec:
        """Return a public spec for one exact ``name@version`` reference."""
        if reference.count("@") != 1:
            raise ToolNotFoundError(
                "tool resolution requires an exact name@version reference"
            )
        name, version = reference.split("@")
        if not name or not version:
            raise ToolNotFoundError(
                "tool resolution requires an exact name@version reference"
            )
        entry = self._entries.get((name, version))
        if entry is None:
            raise ToolNotFoundError(f"tool {reference} not found")
        return entry.spec.model_copy(deep=True)

    def _entry(self, name: str, version: str) -> _RegisteredTool:
        """Return an executable entry to the sibling executor only."""
        entry = self._entries.get((name, version))
        if entry is None:
            raise ToolNotFoundError(f"tool {name}@{version} not found")
        return entry


def _score_candidates(arguments: dict[str, Any]) -> dict[str, Any]:
    """Adapt the existing deterministic school-major scorer without changing it."""
    from utils.school_major_scoring import PreferenceStrategy, calculate_comprehensive_score

    preference = PreferenceStrategy(arguments.get("preference", "balanced"))
    scored: list[dict[str, Any]] = []
    for candidate in arguments["candidates"]:
        score = calculate_comprehensive_score(
            candidate["school_name"],
            candidate["major_name"],
            preference,
        )
        scored.append({"candidate_id": candidate["candidate_id"], **score})
    return {"candidates": scored, "count": len(scored), "preference": preference.value}


def build_default_tool_registry() -> ToolRegistry:
    """Build the first deterministic tool registry used by the Harness."""
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="quant.score_candidates",
            version="1",
            description="Score school-major candidates with the existing deterministic calculation.",
            input_schema={
                "type": "object",
                "properties": {
                    "candidates": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "candidate_id": {"type": "string"},
                                "school_name": {"type": "string"},
                                "major_name": {"type": "string"},
                            },
                            "required": ["candidate_id", "school_name", "major_name"],
                            "additionalProperties": False,
                        },
                    },
                    "preference": {
                        "type": "string",
                        "enum": [
                            "prioritize_school",
                            "balanced",
                            "prioritize_major",
                        ],
                    },
                    "idempotency_key": {"type": "string"},
                },
                "required": ["candidates"],
                "additionalProperties": False,
            },
            output_schema={
                "type": "object",
                "properties": {
                    "candidates": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "candidate_id": {"type": "string"},
                                "comprehensive_score": {"type": "number"},
                                "school_tier_score": {"type": "number"},
                                "major_quality_score": {"type": "number"},
                                "school_tier": {"type": "string"},
                                "major_quality": {"type": "string"},
                                "platform_bonus": {"type": "number"},
                            },
                            "required": [
                                "candidate_id",
                                "comprehensive_score",
                                "school_tier_score",
                                "major_quality_score",
                                "school_tier",
                                "major_quality",
                                "platform_bonus",
                            ],
                            "additionalProperties": False,
                        },
                    },
                    "count": {"type": "integer"},
                    "preference": {"type": "string"},
                },
                "required": ["candidates", "count", "preference"],
                "additionalProperties": False,
            },
            provenance="pathfinder.deterministic.recommendation",
            permission="quant.read",
            timeout_seconds=30,
            cost_class="low",
            read_only=True,
            concurrency_safe=True,
        ),
        _score_candidates,
    )
    return registry


__all__ = ["ToolRegistry", "build_default_tool_registry"]
