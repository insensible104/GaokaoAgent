"""Production-facing Run scenario contracts for the PathFinder Harness.

This registry is intentionally independent from the execution runtime. It
describes what a Run must prove, while :mod:`pathfinder_harness.acceptance`
checks an already persisted projection and event stream.
"""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import Field, model_validator

from .domain import ContractModel, EventType, RunStatus


class ExpectedEvent(ContractModel):
    """One event type and the minimum number of times it must occur."""

    event_type: EventType
    min_count: int = Field(default=1, ge=1)


class ScenarioSpec(ContractModel):
    """Auditable contract for one supported Run behavior."""

    scenario_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    required_inputs: list[str] = Field(min_length=1)
    expected_events: list[ExpectedEvent] = Field(min_length=1)
    terminal_status: RunStatus
    claim_boundary: str = Field(min_length=1)
    replay_required: bool = False
    optional_events: list[EventType] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_contract(self) -> ScenarioSpec:
        """Reject incomplete or ambiguously ordered scenario contracts."""
        input_names = [name.strip() for name in self.required_inputs]
        if any(not name for name in input_names):
            raise ValueError("required_inputs cannot contain blank names")
        if len(set(input_names)) != len(input_names):
            raise ValueError("required_inputs must be unique")
        if self.expected_events[0].event_type is not EventType.RUN_CREATED:
            raise ValueError("expected_events must start with run_created")
        return self


class ScenarioRegistry:
    """Explicit registry with duplicate and unknown-scenario protection."""

    def __init__(self, specs: Iterable[ScenarioSpec] = ()) -> None:
        """Create a registry and register the supplied specifications."""
        self._specs: dict[str, ScenarioSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ScenarioSpec) -> None:
        """Register one specification, rejecting duplicate identifiers."""
        if spec.scenario_id in self._specs:
            raise ValueError(f"Scenario already registered: {spec.scenario_id}")
        self._specs[spec.scenario_id] = spec

    def get(self, scenario_id: str) -> ScenarioSpec | None:
        """Return a specification or ``None`` when it is not registered."""
        return self._specs.get(scenario_id)

    def require(self, scenario_id: str) -> ScenarioSpec:
        """Return a specification or raise for an unknown identifier."""
        spec = self.get(scenario_id)
        if spec is None:
            raise KeyError(f"Unknown scenario: {scenario_id}")
        return spec

    def all(self) -> tuple[ScenarioSpec, ...]:
        """Return registered specifications in registration order."""
        return tuple(self._specs.values())


NORMAL_RECOMMENDATION = ScenarioSpec(
    scenario_id="normal_recommendation_v1",
    description="Profile-backed recommendation reaches a bounded candidate decision.",
    required_inputs=["profile", "preferences", "target_year"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.MODEL_DECISION),
        ExpectedEvent(event_type=EventType.TOOL_CALLED),
        ExpectedEvent(event_type=EventType.TOOL_SUCCEEDED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.EVIDENCE_ADMITTED),
        ExpectedEvent(event_type=EventType.CLAIM_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
)


MISSING_PROFILE_BLOCKED = ScenarioSpec(
    scenario_id="missing_profile_blocked_v1",
    description="A missing profile blocks recommendation rather than producing a guess.",
    required_inputs=["profile", "preferences", "target_year"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.RUN_FAILED),
    ],
    terminal_status=RunStatus.BLOCKED,
    claim_boundary="candidate_opportunity_only",
)


PROVIDER_FAILURE = ScenarioSpec(
    scenario_id="provider_failure_v1",
    description="A provider failure is durable, bounded, and never becomes a recommendation.",
    required_inputs=["profile", "preferences", "target_year"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.TOOL_CALLED),
        ExpectedEvent(event_type=EventType.TOOL_FAILED),
        ExpectedEvent(event_type=EventType.RUN_FAILED),
    ],
    terminal_status=RunStatus.FAILED,
    claim_boundary="candidate_opportunity_only",
)


HUMAN_RESUME = ScenarioSpec(
    scenario_id="human_resume_v1",
    description="A human task pauses the Run and a resolved task permits deterministic resume.",
    required_inputs=["profile", "preferences", "target_year"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.HUMAN_REQUESTED),
        ExpectedEvent(event_type=EventType.RUN_PAUSED),
        ExpectedEvent(event_type=EventType.HUMAN_RESPONDED),
        ExpectedEvent(event_type=EventType.RUN_RESUMED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.EVIDENCE_ADMITTED),
        ExpectedEvent(event_type=EventType.CLAIM_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
)


REPLAY = ScenarioSpec(
    scenario_id="replay_v1",
    description="A completed Run can be rebuilt from its immutable event stream.",
    required_inputs=["profile", "preferences", "target_year"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.EVIDENCE_ADMITTED),
        ExpectedEvent(event_type=EventType.CLAIM_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
    replay_required=True,
)


# Public product-flow contract. The five deterministic fixture contracts above
# remain stable for CI; this contract covers the recommendation Case id used by
# the family-facing control-plane bridge.
RECOMMENDATION_RUN = ScenarioSpec(
    scenario_id="recommendation_v1",
    description="A recommendation request is executed through the Harness control plane.",
    required_inputs=["message", "score", "rank", "subject_group"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.TOOL_CALLED),
        ExpectedEvent(event_type=EventType.TOOL_SUCCEEDED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.CLAIM_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
    replay_required=True,
    optional_events=[
        EventType.MODEL_DECISION,
        EventType.EVIDENCE_ADMITTED,
        EventType.FACTOR_COMPUTED,
        EventType.EVIDENCE_LINKED,
        EventType.POLICY_EVALUATED,
    ],
)


GAOKAO_PIPELINE_RUN = ScenarioSpec(
    scenario_id="gaokao_pipeline_v1",
    description="Explicit five-role GaokaoAgent pipeline behind the Harness Worker.",
    required_inputs=["pipeline_input"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.TOOL_CALLED),
        ExpectedEvent(event_type=EventType.TOOL_SUCCEEDED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
    replay_required=True,
    optional_events=[
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.FACTOR_COMPUTED,
        EventType.EVIDENCE_LINKED,
        EventType.POLICY_EVALUATED,
        EventType.CONTEXT_BUILT,
        EventType.AGENT_COMPLETED,
    ],
)


QUANT_DECISION_RUN = ScenarioSpec(
    scenario_id="quant_decision_v0",
    description="Frozen quant decision replay through the native Gaokao pipeline.",
    required_inputs=["pipeline_input"],
    expected_events=[
        ExpectedEvent(event_type=EventType.RUN_CREATED),
        ExpectedEvent(event_type=EventType.RUN_CLAIMED),
        ExpectedEvent(event_type=EventType.STAGE_STARTED),
        ExpectedEvent(event_type=EventType.TOOL_CALLED),
        ExpectedEvent(event_type=EventType.TOOL_SUCCEEDED),
        ExpectedEvent(event_type=EventType.ARTIFACT_CREATED),
        ExpectedEvent(event_type=EventType.DECISION_CREATED),
        ExpectedEvent(event_type=EventType.GATE_DECIDED),
        ExpectedEvent(event_type=EventType.RUN_COMPLETED),
    ],
    terminal_status=RunStatus.COMPLETED,
    claim_boundary="candidate_opportunity_only",
    replay_required=True,
    optional_events=[
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.FACTOR_COMPUTED,
        EventType.EVIDENCE_LINKED,
        EventType.POLICY_EVALUATED,
        EventType.CONTEXT_BUILT,
        EventType.AGENT_COMPLETED,
    ],
)


EXPECTED_SCENARIO_IDS = (
    NORMAL_RECOMMENDATION.scenario_id,
    MISSING_PROFILE_BLOCKED.scenario_id,
    PROVIDER_FAILURE.scenario_id,
    HUMAN_RESUME.scenario_id,
    REPLAY.scenario_id,
)


def build_production_registry() -> ScenarioRegistry:
    """Return a fresh registry containing the five production audit scenarios."""
    return ScenarioRegistry(
        (
            NORMAL_RECOMMENDATION,
            MISSING_PROFILE_BLOCKED,
            PROVIDER_FAILURE,
            HUMAN_RESUME,
            REPLAY,
        )
    )


__all__ = [
    "EXPECTED_SCENARIO_IDS",
    "ExpectedEvent",
    "HUMAN_RESUME",
    "MISSING_PROFILE_BLOCKED",
    "NORMAL_RECOMMENDATION",
    "PROVIDER_FAILURE",
    "RECOMMENDATION_RUN",
    "GAOKAO_PIPELINE_RUN",
    "QUANT_DECISION_RUN",
    "REPLAY",
    "ScenarioRegistry",
    "ScenarioSpec",
    "build_production_registry",
]
