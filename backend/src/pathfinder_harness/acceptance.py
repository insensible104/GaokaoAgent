"""Read-only acceptance checks for registered Harness Runs."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import Field

from .domain import (
    ContractModel,
    EventType,
    ReplayResult,
    RunEvent,
    RunProjection,
    RunStatus,
)
from .scenario_registry import ScenarioSpec


class AcceptanceReport(ContractModel):
    """Machine-readable result of accepting one projection/event trace."""

    report_version: str = "run_acceptance_v1"
    accepted: bool
    scenario_id: str
    run_id: str
    expected_terminal_status: RunStatus
    observed_terminal_status: RunStatus
    terminal_status_matches: bool
    missing_inputs: list[str] = Field(default_factory=list)
    missing_events: list[EventType] = Field(default_factory=list)
    unexpected_events: list[EventType] = Field(default_factory=list)
    event_order_matches: bool
    observed_events: list[EventType] = Field(default_factory=list)
    claim_boundary: str
    claim_boundary_violations: list[str] = Field(default_factory=list)
    replay_required: bool
    replay_checked: bool
    replay_mismatch: bool
    run_id_violations: list[str] = Field(default_factory=list)


_FORBIDDEN_OUTCOME_CLAIM = re.compile(
    r"\b(?:real\s+)?2026\s+admission\b"
    r"|\badmission\s+(?:outcome|outcomes|result|results|rate|rates)\b"
    r"|录取(?:结果|率|效果)",
    re.IGNORECASE,
)
_NEGATED_OUTCOME_CLAIM = re.compile(
    r"\b(?:not|never|does\s+not\s+claim|cannot\s+claim)\s+"
    r"(?:a\s+)?(?:real\s+)?2026\s+admission\s+(?:outcome|result)\b"
    r"|\bnot\s+an\s+admission\s+(?:outcome|result)\b",
    re.IGNORECASE,
)


def accept_run(
    scenario: ScenarioSpec,
    projection: RunProjection,
    events: Sequence[RunEvent],
    *,
    inputs: Mapping[str, Any] | None = None,
    replay: ReplayResult | bool | None = None,
) -> AcceptanceReport:
    """Accept a Run without mutating storage or calling a provider.

    ``inputs`` is optional because the existing RunProjection contract does not
    carry the Case input snapshot. When omitted, the checker looks for an
    ``inputs`` or ``case_inputs`` mapping in the ``run_created`` event and
    leaves the input check explicitly unperformed when neither is available.
    """
    observed = list(events)
    observed_types = [event.event_type for event in observed]
    expected_types = _expand_expected_events(scenario)
    counts = Counter(observed_types)
    expected_counts = Counter(expected_types)
    missing = [event_type for event_type in expected_types if counts[event_type] < expected_counts[event_type]]
    missing = list(dict.fromkeys(missing))
    optional_events = set(scenario.optional_events)
    unexpected = list(
        dict.fromkeys(
            event_type
            for event_type in observed_types
            if event_type not in expected_counts and event_type not in optional_events
        )
    )
    order_matches = _matches_order(observed_types, expected_types, optional_events)
    input_snapshot = _find_inputs(observed) if inputs is None else inputs
    missing_inputs = [] if input_snapshot is None else [name for name in scenario.required_inputs if name not in input_snapshot]
    boundary_violations = _claim_boundary_violations(scenario, projection)
    replay_checked, replay_mismatch = _replay_state(scenario, replay)
    run_id_violations = _run_id_violations(projection, observed)
    terminal_matches = projection.status is scenario.terminal_status
    scenario_matches = projection.scenario_id == scenario.scenario_id
    accepted = not any(
        (
            missing,
            unexpected,
            not order_matches,
            missing_inputs,
            boundary_violations,
            replay_mismatch,
            run_id_violations,
            not terminal_matches,
            not scenario_matches,
        )
    )
    return AcceptanceReport(
        accepted=accepted,
        scenario_id=scenario.scenario_id,
        run_id=projection.run_id,
        expected_terminal_status=scenario.terminal_status,
        observed_terminal_status=projection.status,
        terminal_status_matches=terminal_matches,
        missing_inputs=missing_inputs,
        missing_events=missing,
        unexpected_events=unexpected,
        event_order_matches=order_matches,
        observed_events=observed_types,
        claim_boundary=scenario.claim_boundary,
        claim_boundary_violations=boundary_violations,
        replay_required=scenario.replay_required,
        replay_checked=replay_checked,
        replay_mismatch=replay_mismatch,
        run_id_violations=run_id_violations,
    )


def _expand_expected_events(scenario: ScenarioSpec) -> list[EventType]:
    expanded: list[EventType] = []
    for expected in scenario.expected_events:
        expanded.extend([expected.event_type] * expected.min_count)
    return expanded


def _matches_order(
    observed: Sequence[EventType],
    expected: Sequence[EventType],
    optional: set[EventType],
) -> bool:
    """Allow declared provider/model facts without weakening core ordering."""
    expected_index = 0
    for event_type in observed:
        if event_type in optional:
            continue
        if expected_index >= len(expected) or event_type is not expected[expected_index]:
            return False
        expected_index += 1
    return expected_index == len(expected)


def _find_inputs(events: Sequence[RunEvent]) -> Mapping[str, Any] | None:
    for event in events:
        if event.event_type is not EventType.RUN_CREATED:
            continue
        for key in ("inputs", "case_inputs"):
            value = event.payload.get(key)
            if isinstance(value, Mapping):
                return value
    return None


def _claim_boundary_violations(scenario: ScenarioSpec, projection: RunProjection) -> list[str]:
    violations: list[str] = []
    admitted_ids = {item.evidence_id for item in projection.evidence if item.status == "admitted"}
    for evidence in projection.evidence:
        if evidence.status == "admitted" and evidence.provenance.lower() in {"generated", "model", "llm"}:
            violations.append(f"admitted evidence {evidence.evidence_id} has generated provenance")
    for claim in projection.claims:
        if not _compatible_boundary(claim.confidence_boundary, scenario.claim_boundary):
            violations.append(
                f"claim {claim.claim_id} boundary {claim.confidence_boundary!r} exceeds {scenario.claim_boundary!r}"
            )
        if _contains_forbidden_outcome_claim(claim.text):
            violations.append(f"claim {claim.claim_id} contains an outcome claim outside the declared boundary")
        for evidence_ref in claim.evidence_refs:
            if evidence_ref not in admitted_ids:
                violations.append(f"claim {claim.claim_id} references non-admitted evidence {evidence_ref}")
    if projection.decision and _contains_forbidden_outcome_claim(projection.decision.rationale or ""):
        violations.append("decision rationale contains an outcome claim outside the declared boundary")
    return violations


def _contains_forbidden_outcome_claim(text: str) -> bool:
    """Ignore explicit boundary disclaimers while retaining positive outcome claims."""
    without_disclaimer = _NEGATED_OUTCOME_CLAIM.sub("", text)
    return bool(_FORBIDDEN_OUTCOME_CLAIM.search(without_disclaimer))


def _compatible_boundary(actual: str, expected: str) -> bool:
    normalized_actual = actual.lower()
    normalized_expected = expected.lower()
    if normalized_expected in normalized_actual:
        return True
    return normalized_expected == "candidate_opportunity_only" and (
        "not an admission outcome" in normalized_actual or "candidate" in normalized_actual
    )


def _replay_state(scenario: ScenarioSpec, replay: ReplayResult | bool | None) -> tuple[bool, bool]:
    if isinstance(replay, ReplayResult):
        return True, not replay.matches
    if isinstance(replay, bool):
        return True, not replay
    return False, scenario.replay_required


def _run_id_violations(projection: RunProjection, events: Sequence[RunEvent]) -> list[str]:
    return [
        f"event {event.event_id} belongs to {event.run_id}, expected {projection.run_id}"
        for event in events
        if event.run_id != projection.run_id
    ]


__all__ = ["AcceptanceReport", "accept_run"]
