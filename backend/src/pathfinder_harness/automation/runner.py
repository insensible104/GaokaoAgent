"""Deterministic runners over the durable automation store."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .clock import Clock, SystemClock
from .contracts import AutomationJob, DeliveryAttempt, ExecutionOutcome, Goal, GoalStepResult
from .store import AutomationStore


class AutomationRunner:
    def __init__(self, store: AutomationStore, *, worker_id: str = "automation-worker", clock: Clock | None = None) -> None:
        self.store = store
        self.worker_id = worker_id
        self.clock = clock or store.clock or SystemClock()

    def run_once(self, handler: Callable[[AutomationJob, DeliveryAttempt], Any]) -> ExecutionOutcome:
        attempt = self.store.claim_due(worker_id=self.worker_id)
        if attempt is None:
            raise LookupError("no due automation job")
        job = self.store.get_job(attempt.job_id)
        try:
            result = handler(job, attempt)
        except Exception as exc:  # noqa: BLE001 - failures must become durable attempts.
            failed = self.store.fail_attempt(attempt.id, str(exc), retryable=True)
            return ExecutionOutcome(attempt=failed, business_effect_recorded=False)
        succeeded = self.store.complete_attempt(attempt.id, result=result if isinstance(result, dict) else {"value": result})
        return ExecutionOutcome(attempt=succeeded, business_effect_recorded=False)


class GoalRunner:
    def __init__(self, store: AutomationStore) -> None:
        self.store = store

    def run_step(self, goal_id: str, step: Callable[[Goal], GoalStepResult | dict[str, Any]]) -> Goal:
        goal = self.store.resume_goal(goal_id)
        try:
            result = step(goal)
        except Exception as exc:  # noqa: BLE001 - durable failure is the contract.
            self.store.set_goal_status(goal_id, "failed")
            self.store._audit("goal", goal_id, "goal_step_failed", {"error": str(exc)})
            raise
        if isinstance(result, dict):
            result = GoalStepResult(status=result["status"], checkpoint=result.get("checkpoint"))
        if result.checkpoint is not None:
            self.store.checkpoint_goal(goal_id, result.checkpoint)
        return self.store.set_goal_status(goal_id, result.status)

