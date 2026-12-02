"""Strict contracts for the generic PathFinder Agent Runtime."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from .domain import ContractModel, HumanTask, utc_now

MAX_TOOL_TIMEOUT_SECONDS = 300
Budget = float | dict[str, float]


class ActionType(StrEnum):
    """Closed set of actions a generic agent may propose."""

    CALL_TOOL = "call_tool"
    SPAWN_TASK = "spawn_task"
    ASK_HUMAN = "ask_human"
    COMPACT_CONTEXT = "compact_context"
    FINISH = "finish"
    STOP = "stop"


class PermissionDecisionType(StrEnum):
    """Closed set of policy outcomes for a ToolCall."""

    ALLOW = "allow"
    DENY = "deny"
    ASK_HUMAN = "ask_human"
    ESCALATE = "escalate"


class ToolResultStatus(StrEnum):
    """Closed set of Tool Runtime result states."""

    PENDING = "pending"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REJECTED = "rejected"
    CACHED = "cached"
    # Legacy persisted results remain readable after the rejection rename.
    DENIED = "denied"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


class AgentTaskStatus(StrEnum):
    """Closed set of child-agent task states."""

    PENDING = "pending"
    RUNNING = "running"
    WAITING_PERMISSION = "waiting_permission"
    WAITING_SUBAGENT = "waiting_subagent"
    WAITING_BUDGET = "waiting_budget"
    WAITING_HUMAN = "waiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


class AgentMessageKind(StrEnum):
    """Closed set of structured inter-agent message kinds."""

    PROPOSAL = "proposal"
    CRITIQUE = "critique"
    VOTE = "vote"
    SUMMARY = "summary"


class MemoryAcceptanceStatus(StrEnum):
    """Closed set of memory admission lifecycle states."""

    DRAFT = "draft"
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
    ROLLED_BACK = "rolled_back"


def _unique_refs(value: Sequence[str], field_name: str) -> list[str]:
    """Reject duplicate references while retaining the caller's order."""
    if len(set(value)) != len(value):
        raise ValueError(f"{field_name} must contain unique references")
    return list(value)


def _validate_budget(value: Budget) -> Budget:
    """Keep every budget dimension non-negative."""
    if isinstance(value, Mapping):
        if any(number < 0 for number in value.values()):
            raise ValueError("budget values must be non-negative")
        return dict(value)
    if value < 0:
        raise ValueError("budget must be non-negative")
    return value


class ToolSpec(ContractModel):
    """Versioned description of one executable tool."""

    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    provenance: str = Field(min_length=1)
    permission: str = Field(min_length=1)
    timeout_seconds: float = Field(gt=0, le=MAX_TOOL_TIMEOUT_SECONDS)
    cost_class: str = Field(min_length=1)
    side_effects: list[str] = Field(default_factory=list)
    # Scheduler and approval metadata are conservative by default: a tool must
    # opt into safe parallel execution instead of being parallelized by name.
    read_only: bool = False
    destructive: bool = False
    concurrency_safe: bool = False
    interrupt_behavior: Literal["cancel", "block"] = "cancel"
    max_result_size_chars: int | None = Field(default=None, gt=0)
    resource_keys: list[str] = Field(default_factory=list)

    @field_validator("side_effects")
    @classmethod
    def validate_side_effects(cls, value: list[str]) -> list[str]:
        return _unique_refs(value, "side_effects")

    @field_validator("resource_keys")
    @classmethod
    def validate_resource_keys(cls, value: list[str]) -> list[str]:
        return _unique_refs(value, "resource_keys")


class ToolCall(ContractModel):
    """A single request to invoke a versioned tool for one Run."""

    call_id: str = Field(min_length=1)
    tool_name: str = Field(min_length=1)
    tool_version: str = Field(min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)
    requested_by: str = Field(min_length=1)
    run_id: str = Field(min_length=1)

    def validate_for_run(self, current_run_id: str) -> ToolCall:
        """Validate the external Run binding at the Runtime/Executor boundary.

        Pydantic construction cannot perform this check because the current
        Run is external context. Every executor must call this method before
        dispatching the ToolCall; constructing a ToolCall alone is not a
        runtime authorization or ownership check.
        """
        if not isinstance(current_run_id, str) or not current_run_id.strip():
            raise ValueError("current_run_id must be a non-empty string")
        if self.run_id != current_run_id:
            raise ValueError(
                f"tool call run_id {self.run_id!r} does not match {current_run_id!r}"
            )
        return self

    def validate_run_id(self, current_run_id: str) -> ToolCall:
        """Backward-compatible alias for the explicit Runtime validation."""
        return self.validate_for_run(current_run_id)


class ToolResult(ContractModel):
    """Typed, provenance-labelled result returned by a Tool Runtime."""

    call_id: str = Field(min_length=1)
    status: ToolResultStatus
    output: dict[str, Any] = Field(default_factory=dict)
    error_class: str | None = None
    provenance: str = Field(min_length=1)
    started_at: datetime = Field(default_factory=utc_now)
    finished_at: datetime | None = None
    untrusted_content: bool = False
    output_truncated: bool = False

    @model_validator(mode="after")
    def validate_timestamps(self) -> ToolResult:
        """Prevent a result from claiming it finished before it started."""
        if self.finished_at is not None and self.finished_at < self.started_at:
            raise ValueError("finished_at cannot be before started_at")
        return self


class ActionProposal(ContractModel):
    """Finite action proposed by a model or scripted agent."""

    action: ActionType
    tool_call: ToolCall | None = None
    human_task: HumanTask | None = None
    rationale: str = Field(min_length=1)
    allowed_next_actions: list[str] = Field(default_factory=list)

    @field_validator("allowed_next_actions")
    @classmethod
    def validate_allowed_next_actions(cls, value: list[str]) -> list[str]:
        return _unique_refs(value, "allowed_next_actions")

    @model_validator(mode="after")
    def validate_action_payload(self) -> ActionProposal:
        """Require the typed payload corresponding to gated actions."""
        if self.action == "call_tool" and self.tool_call is None:
            raise ValueError("call_tool proposals require tool_call")
        if self.action == "ask_human" and self.human_task is None:
            raise ValueError("ask_human proposals require human_task")
        return self


class PermissionDecision(ContractModel):
    """Policy decision for one ToolCall."""

    call_id: str = Field(min_length=1)
    decision: PermissionDecisionType
    reason: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    actor: str = Field(min_length=1)


class ContextProjection(ContractModel):
    """Bounded context exposed to an agent instead of the raw event log."""

    run_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    facts: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    claims: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=dict)
    memory_refs: list[str] = Field(default_factory=list)

    _validate_evidence_refs = field_validator("evidence_refs")(
        lambda value: _unique_refs(value, "evidence_refs")
    )
    _validate_claims = field_validator("claims")(
        lambda value: _unique_refs(value, "claims")
    )
    _validate_failures = field_validator("failures")(
        lambda value: _unique_refs(value, "failures")
    )
    _validate_allowed_actions = field_validator("allowed_actions")(
        lambda value: _unique_refs(value, "allowed_actions")
    )
    _validate_memory_refs = field_validator("memory_refs")(
        lambda value: _unique_refs(value, "memory_refs")
    )
    _validate_budget_value = field_validator("budget")(_validate_budget)


class AgentLoopCheckpoint(ContractModel):
    """Versioned state envelope for a resumable generic AgentLoop."""

    checkpoint_version: str = Field(default="agent_loop_v1", min_length=1)
    status: str = Field(min_length=1)
    reason: str | None = None
    context: ContextProjection
    budget: dict[str, Any] = Field(default_factory=dict)
    human_tasks: list[HumanTask] = Field(default_factory=list)
    pending_proposal: ActionProposal | None = None
    last_completed_action: str | None = None
    compacted_context: ContextProjection | None = None
    seen_calls: list[str] = Field(default_factory=list)
    model_token_cost: int | float = Field(default=1, ge=0)

    _validate_seen_calls = field_validator("seen_calls")(
        lambda value: _unique_refs(value, "seen_calls")
    )


class AgentTask(ContractModel):
    """Bounded child-agent task owned by a parent Run."""

    task_id: str = Field(min_length=1)
    parent_run_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    input_refs: list[str] = Field(default_factory=list)
    output_schema: dict[str, Any]
    permission_scope: list[str] = Field(default_factory=list)
    budget: Budget = Field(default_factory=dict)
    status: AgentTaskStatus

    _validate_input_refs = field_validator("input_refs")(
        lambda value: _unique_refs(value, "input_refs")
    )
    _validate_permission_scope = field_validator("permission_scope")(
        lambda value: _unique_refs(value, "permission_scope")
    )
    _validate_budget_value = field_validator("budget")(_validate_budget)


class AgentMessage(ContractModel):
    """Structured message exchanged by bounded agent tasks."""

    message_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    role: str = Field(min_length=1)
    kind: AgentMessageKind
    payload: dict[str, Any] = Field(default_factory=dict)
    refs: list[str] = Field(default_factory=list)

    _validate_refs = field_validator("refs")(lambda value: _unique_refs(value, "refs"))


class MemoryRecord(ContractModel):
    """Versioned memory candidate with explicit provenance and acceptance."""

    memory_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    source_run_id: str = Field(min_length=1)
    content: dict[str, Any] = Field(default_factory=dict)
    provenance: str = Field(min_length=1)
    acceptance_status: MemoryAcceptanceStatus
    version: str = Field(min_length=1)


__all__ = [
    "ActionProposal",
    "ActionType",
    "AgentLoopCheckpoint",
    "AgentMessageKind",
    "AgentMessage",
    "AgentTaskStatus",
    "AgentTask",
    "ContextProjection",
    "MAX_TOOL_TIMEOUT_SECONDS",
    "MemoryAcceptanceStatus",
    "MemoryRecord",
    "PermissionDecision",
    "PermissionDecisionType",
    "ToolCall",
    "ToolResult",
    "ToolResultStatus",
    "ToolSpec",
]
