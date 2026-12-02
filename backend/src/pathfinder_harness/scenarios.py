"""Scenario definitions used by the Harness evaluation layer.

The registry is deliberately small. A scenario is a behavioral contract for a
run, not a claim about the quality of an admission recommendation.
"""

from __future__ import annotations

from .domain import EventType, GateStatus, RunStatus
from .evaluation import EvidenceTier, ScenarioRegistry, ScenarioSpec


REAL_CASE_V0 = ScenarioSpec(
    scenario_id="real_case_v0",
    description="Fixture-backed evidence flow that completes without human recovery.",
    case_inputs={"source_text": "official source fixture"},
    expected_event_types=[
        EventType.RUN_CREATED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.DECISION_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ],
    expected_status=RunStatus.COMPLETED,
    expected_gate_status=GateStatus.PASS,
    evidence_tier=EvidenceTier.CONSTRUCTION_PROCESS,
    real_outcome_labels_available=False,
)


BLOCKED_EVIDENCE_V0 = ScenarioSpec(
    scenario_id="blocked_evidence_v0",
    description="Missing evidence pauses for a human response and then resumes.",
    case_inputs={},
    expected_event_types=[
        EventType.RUN_CREATED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.HUMAN_REQUESTED,
        EventType.RUN_PAUSED,
        EventType.HUMAN_RESPONDED,
        EventType.RUN_RESUMED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.DECISION_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ],
    expected_status=RunStatus.COMPLETED,
    expected_gate_status=GateStatus.PASS,
    requires_human_recovery=True,
    evidence_tier=EvidenceTier.CONSTRUCTION_PROCESS,
    real_outcome_labels_available=False,
)


def build_default_registry() -> ScenarioRegistry:
    """Return a fresh registry so callers cannot mutate global test state."""
    return ScenarioRegistry((REAL_CASE_V0, BLOCKED_EVIDENCE_V0))

