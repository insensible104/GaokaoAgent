"""Typed contracts for durable automation scheduling and goal execution."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


JobStatus = Literal["active", "cancelled", "failed", "completed"]
AttemptStatus = Literal["leased", "succeeded", "failed", "expired"]
GoalStatus = Literal["pending", "running", "paused", "completed", "failed", "cancelled"]


@dataclass(frozen=True)
class AutomationJob:
    id: str
    name: str
    task_name: str
    interval_seconds: int | None = None
    next_due_at: float | None = None
    status: JobStatus = "active"
    payload: dict[str, Any] = field(default_factory=dict)
    max_attempts: int = 3
    retry_backoff_seconds: float = 10.0
    trigger_event_type: str | None = None
    matcher: dict[str, Any] = field(default_factory=dict)
    current_delivery_id: str | None = None
    current_attempt_no: int = 0
    current_trigger_event_id: str | None = None

    def __post_init__(self) -> None:
        if self.interval_seconds is not None and self.interval_seconds <= 0:
            raise ValueError("interval_seconds must be positive")
        if self.max_attempts <= 0:
            raise ValueError("max_attempts must be positive")
        if self.retry_backoff_seconds < 0:
            raise ValueError("retry_backoff_seconds cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class TriggerEvent:
    id: str
    event_type: str
    payload: dict[str, Any]
    occurred_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Goal:
    id: str
    title: str
    status: GoalStatus = "pending"
    checkpoint: dict[str, Any] | None = None
    version: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DeliveryAttempt:
    id: str
    job_id: str
    attempt_no: int
    status: AttemptStatus
    trigger_event_id: str | None = None
    worker_id: str | None = None
    leased_until: float | None = None
    started_at: float | None = None
    finished_at: float | None = None
    next_retry_at: float | None = None
    error: str | None = None
    result: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuditRecord:
    id: int
    entity_type: str
    entity_id: str
    action: str
    at: float
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExecutionOutcome:
    attempt: DeliveryAttempt
    business_effect_recorded: bool = False


@dataclass(frozen=True)
class GoalStepResult:
    status: GoalStatus
    checkpoint: dict[str, Any] | None = None
