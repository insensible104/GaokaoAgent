"""Bounded context construction for the generic agent loop."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

from .contracts import Budget, ContextProjection
from .domain import EventType, RunEvent, RunProjection


def _unique(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


class ContextBuilder:
    """Project durable run facts into the small contract exposed to a model."""

    def __init__(
        self,
        *,
        projection_reader: Callable[[str], RunProjection] | None = None,
        event_reader: Callable[[str], Sequence[RunEvent]] | None = None,
        max_claims: int = 20,
        max_failures: int = 20,
    ) -> None:
        """Configure bounded readers and projection limits."""
        self.projection_reader = projection_reader
        self.event_reader = event_reader
        self.max_claims = max_claims
        self.max_failures = max_failures

    def build(
        self,
        run_id: str,
        *,
        projection: RunProjection | None = None,
        events: Sequence[RunEvent] | None = None,
        allowed_actions: Sequence[str] | None = None,
        budget: Budget | None = None,
        memory_refs: Sequence[str] | None = None,
    ) -> ContextProjection:
        """Build a model-safe projection without copying event payloads."""
        if projection is None:
            if self.projection_reader is None:
                raise ValueError("projection or projection_reader is required")
            projection = self.projection_reader(run_id)
        if events is None:
            events = self.event_reader(run_id) if self.event_reader is not None else []

        stage = projection.current_stage or "unknown"
        objective = "完成候选排序" if stage == "quant" else f"Continue {stage}"
        for event in events:
            if event.event_type == EventType.STAGE_STARTED:
                event_stage = event.payload.get("stage")
                if isinstance(event_stage, str) and event_stage:
                    stage = event_stage
                event_objective = event.payload.get("objective")
                if isinstance(event_objective, str) and event_objective:
                    objective = event_objective

        admitted_refs = [
            evidence.evidence_id
            for evidence in projection.evidence
            if evidence.status == "admitted"
        ]
        claims = [claim.text for claim in projection.claims[: self.max_claims]]
        failures: list[str] = []
        for event in events:
            if event.event_type != EventType.TOOL_FAILED:
                continue
            error_class = event.payload.get("error_class")
            error_message = event.payload.get("error_message")
            if error_class and error_message:
                failures.append(f"{error_class}: {error_message}")
            elif error_class:
                failures.append(str(error_class))
        return ContextProjection(
            run_id=run_id,
            stage=stage,
            objective=objective,
            evidence_refs=_unique(admitted_refs),
            claims=_unique(claims),
            failures=_unique(failures[-self.max_failures :]),
            allowed_actions=_unique(allowed_actions or []),
            budget=dict(budget) if isinstance(budget, dict) else (budget or {}),
            memory_refs=_unique(memory_refs or []),
        )


__all__ = ["ContextBuilder"]
