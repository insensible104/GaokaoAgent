"""Flow selection contracts for the framework-agnostic Harness runtime."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from ..domain import Case, Run

FlowMatch = Callable[[Case], bool]
FlowPrepare = Callable[[Any, Run, Case, int], None]
FlowExecute = Callable[[Any, Run, Case, int, str], Run]
FlowResumeCheckpoint = Callable[[Any, Run, dict[str, Any], int, str], Run]


@dataclass(frozen=True, slots=True)
class FlowSpec:
    """Describe one executable flow without importing its domain implementation."""

    route_id: str
    flow_id: str
    flow_version: str
    stage: str
    matches: FlowMatch
    execute: FlowExecute
    resume_checkpoint: FlowResumeCheckpoint
    prepare: FlowPrepare | None = None


class FlowRegistry:
    """Resolve a Case to the first registered flow that accepts it."""

    def __init__(self, specs: Iterable[FlowSpec] = ()) -> None:
        """Create a registry and register the initial routes in order."""
        self._specs: list[FlowSpec] = []
        for spec in specs:
            self.register(spec)

    @property
    def route_ids(self) -> tuple[str, ...]:
        """Return registered routes in their deterministic resolution order."""
        return tuple(spec.route_id for spec in self._specs)

    def register(self, spec: FlowSpec) -> None:
        """Register one route and reject ambiguous route identifiers."""
        if any(existing.route_id == spec.route_id for existing in self._specs):
            raise ValueError(f"duplicate route_id: {spec.route_id}")
        self._specs.append(spec)

    def resolve_for_case(self, case: Case) -> FlowSpec:
        """Resolve a Case or fail explicitly instead of silently using a fallback."""
        for spec in self._specs:
            if spec.matches(case):
                return spec
        raise ValueError(f"No flow matched Case {case.case_id} (scenario {case.scenario_id})")
