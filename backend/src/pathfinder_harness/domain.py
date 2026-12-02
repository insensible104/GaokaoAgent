"""Framework-independent contracts for the PathFinder Harness."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
import re
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class ContractModel(BaseModel):
    """Reject undeclared fields at every contract boundary."""

    model_config = ConfigDict(extra="forbid")


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PAUSED = "paused"
    WAITING_HUMAN = "waiting_human"
    WAITING_PERMISSION = "waiting_permission"
    WAITING_SUBAGENT = "waiting_subagent"
    WAITING_BUDGET = "waiting_budget"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EventType(StrEnum):
    RUN_CREATED = "run_created"
    RUN_CLAIMED = "run_claimed"
    STAGE_STARTED = "stage_started"
    MODEL_DECISION = "model_decision"
    FACTOR_COMPUTED = "factor_computed"
    EVIDENCE_LINKED = "evidence_linked"
    TOOL_CALLED = "tool_called"
    TOOL_SUCCEEDED = "tool_succeeded"
    TOOL_FAILED = "tool_failed"
    ARTIFACT_CREATED = "artifact_created"
    EVIDENCE_ADMITTED = "evidence_admitted"
    CLAIM_CREATED = "claim_created"
    DECISION_CREATED = "decision_created"
    GATE_DECIDED = "gate_decided"
    HUMAN_REQUESTED = "human_requested"
    HUMAN_RESPONDED = "human_responded"
    RUN_PAUSED = "run_paused"
    RUN_RESUMED = "run_resumed"
    RUN_COMPLETED = "run_completed"
    RUN_FAILED = "run_failed"
    RUN_CANCELLED = "run_cancelled"
    TOOL_PERMISSION_REQUESTED = "tool_permission_requested"
    TOOL_PERMISSION_DECIDED = "tool_permission_decided"
    HOOK_STARTED = "hook_started"
    HOOK_FINISHED = "hook_finished"
    CONTEXT_BUILT = "context_built"
    CONTEXT_COMPACTED = "context_compacted"
    AGENT_SPAWNED = "agent_spawned"
    AGENT_CLAIMED = "agent_claimed"
    AGENT_MESSAGE_CREATED = "agent_message_created"
    AGENT_COMPLETED = "agent_completed"
    MEMORY_RECALLED = "memory_recalled"
    MEMORY_WRITTEN = "memory_written"
    POLICY_EVALUATED = "policy_evaluated"
    PROMOTION_CANDIDATE = "promotion_candidate"
    POLICY_PROMOTED = "policy_promoted"
    POLICY_ROLLED_BACK = "policy_rolled_back"


AGENT_RUNTIME_EVENT_TYPES: tuple[EventType, ...] = (
    EventType.TOOL_PERMISSION_REQUESTED,
    EventType.TOOL_PERMISSION_DECIDED,
    EventType.HOOK_STARTED,
    EventType.HOOK_FINISHED,
    EventType.CONTEXT_BUILT,
    EventType.CONTEXT_COMPACTED,
    EventType.AGENT_SPAWNED,
    EventType.AGENT_CLAIMED,
    EventType.AGENT_MESSAGE_CREATED,
    EventType.AGENT_COMPLETED,
    EventType.MEMORY_RECALLED,
    EventType.MEMORY_WRITTEN,
    EventType.POLICY_EVALUATED,
    EventType.POLICY_PROMOTED,
    EventType.POLICY_ROLLED_BACK,
)


class GateStatus(StrEnum):
    PASS = "pass"
    REVISE = "revise"
    BLOCKED = "blocked"
    HUMAN_REVIEW = "human_review"


class Case(ContractModel):
    """Immutable input snapshot for one or more execution attempts."""

    case_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    subject: dict[str, Any] = Field(default_factory=dict)
    inputs: dict[str, Any] = Field(default_factory=dict)
    constraints: list[Any] = Field(default_factory=list)
    privacy_class: str = "internal"
    claim_boundary: str = "candidate_opportunity_only"
    created_at: datetime = Field(default_factory=utc_now)


class CaseFact(ContractModel):
    """Append-only, versioned domain fact attached to a Case."""

    fact_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    fact_type: str = Field(min_length=1)
    version: int = Field(ge=1)
    payload: dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(min_length=1)
    supersedes_fact_id: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    idempotency_key: str = Field(min_length=1)


class Run(ContractModel):
    """One durable execution attempt for a Case."""

    run_id: str
    case_id: str
    scenario_id: str
    flow_id: str = "evidence_flow_v1"
    flow_version: str = "1.0.0"
    status: RunStatus = RunStatus.PENDING
    current_stage: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    @classmethod
    def new(cls, case_id: str, scenario_id: str) -> "Run":
        """Create a pending Run with a fresh identifier."""
        return cls(run_id=f"run_{uuid4().hex[:12]}", case_id=case_id, scenario_id=scenario_id)

    def transition(self, next_status: RunStatus) -> "Run":
        """Apply the frozen Run state machine."""
        allowed = {
            RunStatus.PENDING: {RunStatus.RUNNING, RunStatus.CANCELLED},
            RunStatus.RUNNING: {
                RunStatus.COMPLETED,
                RunStatus.WAITING_HUMAN,
                RunStatus.WAITING_PERMISSION,
                RunStatus.WAITING_SUBAGENT,
                RunStatus.WAITING_BUDGET,
                RunStatus.PAUSED,
                RunStatus.FAILED,
                RunStatus.BLOCKED,
            },
            RunStatus.PAUSED: {RunStatus.PENDING, RunStatus.CANCELLED},
            RunStatus.WAITING_HUMAN: {RunStatus.PENDING, RunStatus.CANCELLED},
            RunStatus.WAITING_PERMISSION: {RunStatus.PENDING, RunStatus.CANCELLED},
            RunStatus.WAITING_SUBAGENT: {RunStatus.PENDING, RunStatus.CANCELLED},
            RunStatus.WAITING_BUDGET: {RunStatus.PENDING, RunStatus.CANCELLED},
        }
        if next_status not in allowed.get(self.status, set()):
            raise ValueError(f"Invalid Run transition: {self.status.value} -> {next_status.value}")
        return self.model_copy(update={"status": next_status, "updated_at": utc_now()})


class Artifact(ContractModel):
    """Durable output with a stable reference in the event log."""

    artifact_id: str
    run_id: str
    kind: str
    content: dict[str, Any]
    created_at: datetime = Field(default_factory=utc_now)


class Evidence(ContractModel):
    """Provenance-bearing evidence; generated text remains a draft."""

    evidence_id: str
    source_id: str
    source_version: str
    content: str
    status: str = "draft"
    provenance: str = "fixture"
    captured_at: datetime = Field(default_factory=utc_now)

    @field_validator("status", "provenance", mode="before")
    @classmethod
    def canonicalize_labels(cls, value: str) -> str:
        """Canonicalize labels before applying evidence admission policy."""
        if not isinstance(value, str):
            raise TypeError("evidence labels must be strings")
        return value.strip().casefold()

    @model_validator(mode="after")
    def validate_admission(self) -> "Evidence":
        """Prevent model-generated content from being admitted as evidence."""
        if self.status == "admitted" and _is_generated_provenance(self.provenance):
            raise ValueError("draft evidence cannot be admitted")
        return self


_GENERATED_PROVENANCE_MARKERS = frozenset(
    {"generated", "model", "llm", "ai", "synthetic", "assistant"}
)


def _is_generated_provenance(provenance: str) -> bool:
    """Classify generated provenance after canonical tokenization."""
    normalized = re.sub(r"[^a-z0-9]+", "_", provenance.casefold()).strip("_")
    tokens = set(normalized.split("_"))
    return bool(tokens & _GENERATED_PROVENANCE_MARKERS)


class Claim(ContractModel):
    """Assertion that must point to evidence and retain its boundary."""

    claim_id: str
    text: str
    evidence_refs: list[str] = Field(default_factory=list)
    confidence_boundary: str
    status: str = "draft"


class Decision(ContractModel):
    """Structured decision draft bounded by claims and gates."""

    decision_id: str
    claim_refs: list[str] = Field(default_factory=list)
    gate_refs: list[str] = Field(default_factory=list)
    status: str = "draft"
    rationale: str | None = None


class Gate(ContractModel):
    """Explicit delivery or evidence decision."""

    gate_id: str
    status: GateStatus
    reason: str
    criteria_version: str = "evidence_gate_v1"


class HumanTask(ContractModel):
    """Durable human-in-the-loop request."""

    task_id: str
    run_id: str
    kind: str
    prompt: str
    required_fields: list[str] = Field(default_factory=list)
    status: str = "open"
    response: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None


class RunEvent(ContractModel):
    """Ordered fact used for projections, audit, and replay."""

    event_id: str
    run_id: str
    sequence: int = Field(ge=1)
    event_type: EventType
    payload: dict[str, Any] = Field(default_factory=dict)
    artifact_refs: list[str] = Field(default_factory=list)
    actor: str
    timestamp: datetime = Field(default_factory=utc_now)
    idempotency_key: str = Field(min_length=1)


class RunProjection(ContractModel):
    """Read model consumed by the API and frontend."""

    run_id: str
    case_id: str
    scenario_id: str
    status: RunStatus
    current_stage: str | None = None
    artifacts: list[Artifact] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    decision: Decision | None = None
    gate: Gate | None = None
    human_tasks: list[HumanTask] = Field(default_factory=list)


class ReplayResult(ContractModel):
    """Deterministic comparison between persisted and replayed projections."""

    run_id: str
    matches: bool
    persisted_fingerprint: str
    replayed_fingerprint: str
