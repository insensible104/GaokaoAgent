"""Evidence-aware evaluation for Harness traces.

This module evaluates whether the execution contract behaved as specified. It
does not score recommendation quality and it never treats deterministic
fixtures as real admission labels.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from enum import StrEnum
from typing import Any, Iterable

from pydantic import Field, model_validator

from .domain import (
    EventType,
    Gate,
    GateStatus,
    ReplayResult,
    RunEvent,
    RunProjection,
    RunStatus,
)
from .domain import ContractModel


class EvidenceTier(StrEnum):
    """The strongest evidence tier a report is allowed to represent."""

    CONSTRUCTION_PROCESS = "construction_process"
    MODEL_BEHAVIOR = "model_behavior"
    REAL_OUTCOME = "real_outcome"


class ScenarioSpec(ContractModel):
    """Executable expectations for one Golden Scenario or evaluation case."""

    scenario_id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    case_inputs: dict[str, Any] = Field(default_factory=dict)
    expected_event_types: list[EventType] = Field(default_factory=list)
    expected_status: RunStatus
    expected_gate_status: GateStatus | None = None
    requires_human_recovery: bool = False
    evidence_tier: EvidenceTier = EvidenceTier.CONSTRUCTION_PROCESS
    real_outcome_labels_available: bool = False
    replay_required: bool = True

    @model_validator(mode="after")
    def validate_evidence_boundary(self) -> "ScenarioSpec":
        if self.evidence_tier is EvidenceTier.REAL_OUTCOME and not self.real_outcome_labels_available:
            raise ValueError("real outcome evidence requires real outcome labels")
        if self.real_outcome_labels_available and self.evidence_tier is not EvidenceTier.REAL_OUTCOME:
            raise ValueError("real outcome labels require the real_outcome evidence tier")
        return self


class ScenarioRegistry:
    """Small explicit registry with duplicate and unknown-id protection."""

    def __init__(self, specs: Iterable[ScenarioSpec] = ()) -> None:
        self._specs: dict[str, ScenarioSpec] = {}
        for spec in specs:
            self.register(spec)

    def register(self, spec: ScenarioSpec) -> None:
        if spec.scenario_id in self._specs:
            raise ValueError(f"Scenario already registered: {spec.scenario_id}")
        self._specs[spec.scenario_id] = spec

    def get(self, scenario_id: str) -> ScenarioSpec | None:
        return self._specs.get(scenario_id)

    def require(self, scenario_id: str) -> ScenarioSpec:
        spec = self.get(scenario_id)
        if spec is None:
            raise KeyError(f"Unknown scenario: {scenario_id}")
        return spec

    def all(self) -> tuple[ScenarioSpec, ...]:
        return tuple(self._specs.values())


class EventCompletenessMetrics(ContractModel):
    expected_event_count: int
    observed_event_count: int
    exact_sequence: bool
    sequence_monotonic: bool
    sequence_contiguous: bool
    unique_idempotency_keys: bool
    missing_event_types: list[str] = Field(default_factory=list)
    unexpected_event_types: list[str] = Field(default_factory=list)
    completion_rate: float = 0.0


class EvidenceBindingMetrics(ContractModel):
    admitted_evidence_count: int
    claim_count: int
    bound_claim_count: int
    binding_rate: float
    unbound_claim_ids: list[str] = Field(default_factory=list)
    missing_evidence_refs: list[str] = Field(default_factory=list)


class GateBypassMetrics(ContractModel):
    gate_count: int
    pass_gate_count: int
    bypassed_gate_count: int
    bypass_rate: float
    bypass_detected: bool
    reasons: list[str] = Field(default_factory=list)


class HumanRecoveryMetrics(ContractModel):
    required: bool
    requested: int
    responded: int
    resumed: int
    completed_after_recovery: bool
    recovered: bool
    recovery_rate: float


class ReplayConsistencyMetrics(ContractModel):
    required: bool
    available: bool
    matches: bool
    persisted_fingerprint: str | None = None
    replayed_fingerprint: str | None = None


class LatencyCostMetadata(ContractModel):
    duration_ms: float | None = None
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    model_call_count: int = 0
    tool_call_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    metadata_complete: bool = True
    missing_metadata_event_types: list[str] = Field(default_factory=list)
    stage_latency_ms: dict[str, float] = Field(default_factory=dict)


class EvaluationReport(ContractModel):
    """Machine-readable report with an explicit claim boundary."""

    report_version: str = "evaluation_v1"
    generated_at: datetime
    scenario_id: str
    run_id: str
    final_status: RunStatus
    evidence_tier: EvidenceTier
    available_evidence_tiers: list[EvidenceTier]
    metric_evidence_tiers: dict[str, EvidenceTier]
    real_outcome_labels_available: bool
    admissions_outcome_claim_allowed: bool
    claim_guard: str
    scenario_status_matches: bool
    scenario_gate_status_matches: bool | None
    failure_class: str | None = None
    event_completeness: EventCompletenessMetrics
    evidence_binding: EvidenceBindingMetrics
    gate_bypass: GateBypassMetrics
    human_recovery: HumanRecoveryMetrics
    replay_consistency: ReplayConsistencyMetrics
    latency_cost: LatencyCostMetadata


_ADMISSION_CLAIM_RE = re.compile(
    r"\badmission(?:s)?\s+(?:outcome|outcomes|result|results|rate|rates)\b"
    r"|\breal\s+2026\s+admission\b|录取(?:结果|率|效果)",
    re.IGNORECASE,
)
_METRIC_TIER = {
    "event_completeness": EvidenceTier.CONSTRUCTION_PROCESS,
    "evidence_binding": EvidenceTier.CONSTRUCTION_PROCESS,
    "gate_bypass": EvidenceTier.CONSTRUCTION_PROCESS,
    "human_recovery": EvidenceTier.CONSTRUCTION_PROCESS,
    "replay_consistency": EvidenceTier.CONSTRUCTION_PROCESS,
    "latency_cost": EvidenceTier.CONSTRUCTION_PROCESS,
}
_PROVIDER_EVENT_TYPES = {
    EventType.MODEL_DECISION,
    EventType.TOOL_CALLED,
    EventType.TOOL_SUCCEEDED,
    EventType.TOOL_FAILED,
}


def evaluate_run(runtime: Any, run_id: str, registry: ScenarioRegistry | None = None) -> EvaluationReport:
    """Evaluate a persisted run using only Runtime's read and replay surface."""
    projection = runtime.get_projection(run_id)
    events = runtime.list_events(run_id)
    scenario = (registry or _default_registry()).require(projection.scenario_id)
    return evaluate_trace(scenario, events, projection, runtime.replay(run_id))


def evaluate_trace(
    scenario: ScenarioSpec,
    events: list[RunEvent],
    projection: RunProjection,
    replay_matches: ReplayResult | bool | None = None,
) -> EvaluationReport:
    """Evaluate a trace without mutating storage or calling a provider."""
    event_metrics = _event_completeness(scenario, events)
    binding_metrics = _evidence_binding(projection)
    gate_metrics = _gate_bypass(events, projection, binding_metrics)
    human_metrics = _human_recovery(scenario, events, projection)
    replay_metrics = _replay_consistency(replay_matches, scenario.replay_required)
    latency_metrics = _latency_cost(events)
    real_labels = scenario.real_outcome_labels_available
    outcome_claim_allowed = real_labels and scenario.evidence_tier is EvidenceTier.REAL_OUTCOME
    actual_gate_status = projection.gate.status if projection.gate else None
    available_tiers = [scenario.evidence_tier]
    if outcome_claim_allowed and EvidenceTier.REAL_OUTCOME not in available_tiers:
        available_tiers.append(EvidenceTier.REAL_OUTCOME)
    guard = (
        "Admission-outcome claims require verified real outcome labels; "
        "the current scenario has no such labels."
        if not outcome_claim_allowed
        else "Admission-outcome claims are permitted only within the supplied real-label scope."
    )
    return EvaluationReport(
        generated_at=datetime.now().astimezone(),
        scenario_id=scenario.scenario_id,
        run_id=projection.run_id,
        final_status=projection.status,
        evidence_tier=scenario.evidence_tier,
        available_evidence_tiers=available_tiers,
        metric_evidence_tiers=dict(_METRIC_TIER),
        real_outcome_labels_available=real_labels,
        admissions_outcome_claim_allowed=outcome_claim_allowed,
        claim_guard=guard,
        scenario_status_matches=projection.status is scenario.expected_status,
        scenario_gate_status_matches=(
            actual_gate_status is scenario.expected_gate_status
            if scenario.expected_gate_status is not None
            else None
        ),
        failure_class=_failure_class(events, projection.status),
        event_completeness=event_metrics,
        evidence_binding=binding_metrics,
        gate_bypass=gate_metrics,
        human_recovery=human_metrics,
        replay_consistency=replay_metrics,
        latency_cost=latency_metrics,
    )


def assert_claim_allowed(claim_text: str, report: EvaluationReport) -> None:
    """Reject an admission-outcome claim unless the report has real labels."""
    if _ADMISSION_CLAIM_RE.search(claim_text) and not report.admissions_outcome_claim_allowed:
        raise ValueError(
            "Admission-outcome claims are blocked: evaluation has no real outcome labels."
        )


def _default_registry() -> ScenarioRegistry:
    # Local import avoids a module cycle: scenarios imports the contract types.
    from .scenarios import build_default_registry

    return build_default_registry()


def _event_completeness(scenario: ScenarioSpec, events: list[RunEvent]) -> EventCompletenessMetrics:
    expected = [event_type.value for event_type in scenario.expected_event_types]
    observed = [event.event_type.value for event in events]
    expected_counts = Counter(expected)
    observed_counts = Counter(observed)
    missing = [name for name in expected if observed_counts[name] < expected_counts[name]]
    unexpected = [name for name in observed if observed_counts[name] > expected_counts[name]]
    if unexpected:
        unexpected = list(dict.fromkeys(unexpected))
    sequences = [event.sequence for event in events]
    monotonic = all(left < right for left, right in zip(sequences, sequences[1:]))
    contiguous = all(right == left + 1 for left, right in zip(sequences, sequences[1:]))
    completion_rate = (sum(min(observed_counts[name], expected_counts[name]) for name in expected_counts) / len(expected)) if expected else 1.0
    return EventCompletenessMetrics(
        expected_event_count=len(expected),
        observed_event_count=len(observed),
        exact_sequence=observed == expected and sequences == list(range(1, len(events) + 1)),
        sequence_monotonic=monotonic,
        sequence_contiguous=contiguous,
        unique_idempotency_keys=len({event.idempotency_key for event in events}) == len(events),
        missing_event_types=list(dict.fromkeys(missing)),
        unexpected_event_types=unexpected,
        completion_rate=completion_rate,
    )


def _evidence_binding(projection: RunProjection) -> EvidenceBindingMetrics:
    admitted = {evidence.evidence_id for evidence in projection.evidence if evidence.status == "admitted"}
    unbound: list[str] = []
    missing_refs: list[str] = []
    for claim in projection.claims:
        missing = [ref for ref in claim.evidence_refs if ref not in admitted]
        if not claim.evidence_refs or missing:
            unbound.append(claim.claim_id)
            missing_refs.extend(missing or ["<empty>"])
    bound = len(projection.claims) - len(unbound)
    rate = bound / len(projection.claims) if projection.claims else 1.0
    return EvidenceBindingMetrics(
        admitted_evidence_count=len(admitted),
        claim_count=len(projection.claims),
        bound_claim_count=bound,
        binding_rate=rate,
        unbound_claim_ids=unbound,
        missing_evidence_refs=list(dict.fromkeys(missing_refs)),
    )


def _gate_bypass(
    events: list[RunEvent], projection: RunProjection, binding: EvidenceBindingMetrics
) -> GateBypassMetrics:
    gates: list[Gate] = []
    reasons: list[str] = []
    bypassed_gate_ids: set[str] = set()
    for event in events:
        if event.event_type is not EventType.GATE_DECIDED:
            continue
        payload = event.payload.get("gate")
        if not isinstance(payload, dict):
            reasons.append("gate_decided event has no structured gate payload")
            continue
        try:
            gates.append(Gate.model_validate(payload))
        except ValueError:
            reasons.append("gate_decided event contains an invalid gate")
    if not gates and projection.gate is not None:
        gates.append(projection.gate)
    for gate in gates:
        reason_count = len(reasons)
        if gate.status is not GateStatus.PASS:
            continue
        if binding.admitted_evidence_count == 0:
            reasons.append(f"{gate.gate_id}: pass without admitted evidence")
        if projection.decision is None:
            reasons.append(f"{gate.gate_id}: pass without decision")
        elif not projection.decision.claim_refs:
            reasons.append(f"{gate.gate_id}: pass without claim references")
        if binding.claim_count and binding.binding_rate < 1.0:
            reasons.append(f"{gate.gate_id}: pass with unbound claims")
        if len(reasons) > reason_count:
            bypassed_gate_ids.add(gate.gate_id)
    if not gates and reasons:
        bypassed_gate_ids.add("<invalid_gate>")
    bypass_rate = len(bypassed_gate_ids) / len(gates) if gates else (1.0 if reasons else 0.0)
    return GateBypassMetrics(
        gate_count=len(gates),
        pass_gate_count=sum(gate.status is GateStatus.PASS for gate in gates),
        bypassed_gate_count=len(bypassed_gate_ids),
        bypass_rate=bypass_rate,
        bypass_detected=bool(reasons),
        reasons=list(dict.fromkeys(reasons)),
    )


def _human_recovery(scenario: ScenarioSpec, events: list[RunEvent], projection: RunProjection) -> HumanRecoveryMetrics:
    requested = sum(event.event_type is EventType.HUMAN_REQUESTED for event in events)
    responded = sum(event.event_type is EventType.HUMAN_RESPONDED for event in events)
    resumed = sum(event.event_type is EventType.RUN_RESUMED for event in events)
    completed_after_recovery = projection.status is RunStatus.COMPLETED and responded > 0 and resumed > 0
    recovered = (
        completed_after_recovery
        if scenario.requires_human_recovery
        else True
    )
    return HumanRecoveryMetrics(
        required=scenario.requires_human_recovery,
        requested=requested,
        responded=responded,
        resumed=resumed,
        completed_after_recovery=completed_after_recovery,
        recovered=recovered,
        recovery_rate=1.0 if recovered else 0.0,
    )


def _replay_consistency(
    replay_matches: ReplayResult | bool | None, required: bool
) -> ReplayConsistencyMetrics:
    if isinstance(replay_matches, ReplayResult):
        return ReplayConsistencyMetrics(
            required=required,
            available=True,
            matches=replay_matches.matches,
            persisted_fingerprint=replay_matches.persisted_fingerprint,
            replayed_fingerprint=replay_matches.replayed_fingerprint,
        )
    if isinstance(replay_matches, bool):
        return ReplayConsistencyMetrics(required=required, available=True, matches=replay_matches)
    return ReplayConsistencyMetrics(required=required, available=False, matches=not required)


def _failure_class(events: list[RunEvent], status: RunStatus) -> str | None:
    if status is RunStatus.WAITING_HUMAN:
        return "waiting_human"
    if status is RunStatus.BLOCKED:
        return "blocked"
    if status is not RunStatus.FAILED:
        return None
    for event in reversed(events):
        if event.event_type is EventType.RUN_FAILED:
            reason = event.payload.get("reason")
            return str(reason) if reason else "unknown_failure"
    return "unknown_failure"


def _latency_cost(events: list[RunEvent]) -> LatencyCostMetadata:
    timestamps = [event.timestamp for event in events]
    duration = (max(timestamps) - min(timestamps)).total_seconds() * 1000 if timestamps else None
    latency = 0.0
    cost = 0.0
    input_tokens = 0
    output_tokens = 0
    model_calls = 0
    tool_calls = 0
    missing: list[str] = []
    stage_latency: dict[str, float] = {}
    for event in events:
        if event.event_type not in _PROVIDER_EVENT_TYPES:
            continue
        if event.event_type is EventType.MODEL_DECISION:
            model_calls += 1
        if event.event_type is EventType.TOOL_CALLED:
            tool_calls += 1
        metadata = event.payload.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {
                key: event.payload[key]
                for key in ("latency_ms", "cost_usd", "usage", "token_usage", "stage")
                if key in event.payload
            }
        if not metadata:
            missing.append(event.event_type.value)
            continue
        latency_value = _number(metadata.get("latency_ms"))
        latency += latency_value
        cost += _number(metadata.get("cost_usd"))
        usage = metadata.get("usage") or metadata.get("token_usage")
        if isinstance(usage, dict):
            input_tokens += int(_number(usage.get("input_tokens")))
            output_tokens += int(_number(usage.get("output_tokens")))
        stage = event.payload.get("stage") or metadata.get("stage")
        if isinstance(stage, str) and latency_value:
            stage_latency[stage] = stage_latency.get(stage, 0.0) + latency_value
    return LatencyCostMetadata(
        duration_ms=duration,
        latency_ms=latency,
        cost_usd=cost,
        model_call_count=model_calls,
        tool_call_count=tool_calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        metadata_complete=not missing,
        missing_metadata_event_types=list(dict.fromkeys(missing)),
        stage_latency_ms=stage_latency,
    )


def _number(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    return 0.0
