from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from pathfinder_harness.automation import (
    AutomationJob,
    AutomationRunner,
    AutomationStore,
    DeliveryAttempt,
    Goal,
    GoalRunner,
    TriggerEvent,
)


@dataclass
class FrozenClock:
    value: float = 1_000.0

    def now(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def store(clock: FrozenClock, tmp_path):
    result = AutomationStore(tmp_path / "automation.sqlite3", clock=clock)
    try:
        yield result
    finally:
        result.close()


def make_job(**overrides) -> AutomationJob:
    values = {
        "id": "job-1",
        "name": "daily evidence refresh",
        "task_name": "refresh_evidence",
        "interval_seconds": 60,
        "next_due_at": 1_000.0,
        "payload": {"case_id": "case-1"},
        "max_attempts": 3,
        "retry_backoff_seconds": 10,
    }
    values.update(overrides)
    return AutomationJob(**values)


def test_typed_contracts_round_trip_without_effect_claims() -> None:
    job = make_job()
    event = TriggerEvent(
        id="event-1",
        event_type="case.updated",
        payload={"case_id": "case-1"},
        occurred_at=1_000.0,
    )
    goal = Goal(id="goal-1", title="review case", checkpoint={"step": 2})
    attempt = DeliveryAttempt(
        id="attempt-1",
        job_id=job.id,
        attempt_no=1,
        status="leased",
        worker_id="worker-1",
        leased_until=1_030.0,
    )

    assert json.loads(json.dumps(job.to_dict()))["task_name"] == "refresh_evidence"
    assert event.to_dict()["event_type"] == "case.updated"
    assert goal.to_dict()["checkpoint"] == {"step": 2}
    assert attempt.to_dict()["status"] == "leased"


def test_interval_job_claim_success_schedules_next_due_and_audits(store, clock) -> None:
    store.create_job(make_job())

    attempt = store.claim_due(worker_id="worker-1", lease_seconds=30)
    assert isinstance(attempt, DeliveryAttempt)
    assert attempt.attempt_no == 1
    assert attempt.status == "leased"

    store.complete_attempt(attempt.id, result={"execution": "recorded"})
    job = store.get_job("job-1")
    assert job.status == "active"
    assert job.next_due_at == 1_060.0
    assert store.get_attempt(attempt.id).status == "succeeded"
    assert [item.action for item in store.list_audit(entity_id="job-1")] == [
        "job_created",
        "delivery_claimed",
        "delivery_succeeded",
    ]


def test_lease_expiry_is_reclaimed_at_least_once(store, clock) -> None:
    store.create_job(make_job(interval_seconds=None, next_due_at=1_000.0))
    first = store.claim_due(worker_id="dead-worker", lease_seconds=10)
    assert first is not None

    clock.advance(11)
    second = store.claim_due(worker_id="live-worker", lease_seconds=10)
    assert second is not None
    assert second.id != first.id
    assert second.attempt_no == 2
    assert store.get_attempt(first.id).status == "expired"


def test_failure_uses_exponential_backoff_then_succeeds(store, clock) -> None:
    store.create_job(make_job(interval_seconds=None, next_due_at=1_000.0))
    first = store.claim_due(worker_id="worker-1", lease_seconds=30)
    store.fail_attempt(first.id, "temporary", retryable=True)
    assert store.get_job("job-1").next_due_at == 1_010.0

    assert store.claim_due(worker_id="worker-1", lease_seconds=30) is None
    clock.advance(10)
    second = store.claim_due(worker_id="worker-1", lease_seconds=30)
    store.fail_attempt(second.id, "temporary-2", retryable=True)
    assert store.get_job("job-1").next_due_at == 1_030.0

    clock.advance(20)
    third = store.claim_due(worker_id="worker-1", lease_seconds=30)
    store.complete_attempt(third.id, result={"ok": True})
    assert store.get_job("job-1").status == "completed"
    assert len(store.list_attempts("job-1")) == 3


def test_cancel_prevents_future_delivery_and_is_auditable(store) -> None:
    store.create_job(make_job())
    store.cancel_job("job-1", reason="operator requested")
    assert store.claim_due(worker_id="worker-1") is None
    assert store.get_job("job-1").status == "cancelled"
    assert store.list_audit(entity_id="job-1")[-1].action == "job_cancelled"


def test_cancelled_lease_cannot_reactivate_job_on_late_ack(store) -> None:
    store.create_job(make_job(interval_seconds=None, next_due_at=1_000.0))
    attempt = store.claim_due(worker_id="worker-1")
    store.cancel_job("job-1", reason="operator stopped it")
    store.complete_attempt(attempt.id, result={"execution": "finished after cancel"})
    assert store.get_job("job-1").status == "cancelled"


def test_sqlite_state_survives_store_reopen(clock, tmp_path) -> None:
    path = tmp_path / "durable.sqlite3"
    first = AutomationStore(path, clock=clock)
    first.create_job(make_job())
    first.close()
    second = AutomationStore(path, clock=clock)
    try:
        assert second.get_job("job-1").payload["case_id"] == "case-1"
        assert second.list_audit(entity_id="job-1")[0].action == "job_created"
    finally:
        second.close()


def test_trigger_event_matches_and_queues_selected_jobs(store) -> None:
    store.create_job(
        make_job(
            id="job-match",
            interval_seconds=None,
            next_due_at=None,
            trigger_event_type="case.updated",
            matcher={"case_id": "case-1", "risk": {"$in": ["high", "critical"]}},
        )
    )
    store.create_job(
        make_job(
            id="job-no-match",
            interval_seconds=None,
            next_due_at=None,
            trigger_event_type="case.updated",
            matcher={"case_id": "case-2"},
        )
    )
    selected = store.publish_trigger(
        TriggerEvent(
            id="event-1",
            event_type="case.updated",
            payload={"case_id": "case-1", "risk": "critical"},
            occurred_at=1_005.0,
        )
    )
    assert [job.id for job in selected] == ["job-match"]
    attempt = store.claim_due(worker_id="worker-1")
    assert attempt.trigger_event_id == "event-1"
    store.complete_attempt(attempt.id, result={"execution": "recorded"})
    assert store.get_job("job-no-match").status == "active"


def test_trigger_delivery_is_at_least_once_when_ack_is_lost(store, clock) -> None:
    store.create_job(
        make_job(
            interval_seconds=None,
            next_due_at=None,
            trigger_event_type="case.updated",
            matcher={"case_id": "case-1"},
        )
    )
    store.publish_trigger(
        TriggerEvent("event-1", "case.updated", {"case_id": "case-1"}, 1_000.0)
    )
    first = store.claim_due(worker_id="worker-1", lease_seconds=5)
    clock.advance(6)
    second = store.claim_due(worker_id="worker-2", lease_seconds=5)
    assert first.trigger_event_id == second.trigger_event_id == "event-1"
    assert second.attempt_no == 2


def test_goal_checkpoint_resume_is_versioned_and_auditable(store) -> None:
    store.create_goal(Goal(id="goal-1", title="review case"))
    running = store.resume_goal("goal-1")
    assert running.status == "running"
    checkpointed = store.checkpoint_goal("goal-1", {"stage": "evidence", "cursor": 3})
    assert checkpointed.version == 1
    assert checkpointed.checkpoint["cursor"] == 3
    resumed = store.resume_goal("goal-1")
    assert resumed.checkpoint == checkpointed.checkpoint
    assert store.list_audit(entity_id="goal-1")[-1].action == "goal_resumed"


def test_goal_runner_persists_checkpoint_and_can_resume(store) -> None:
    store.create_goal(Goal(id="goal-1", title="two step goal"))
    runner = GoalRunner(store)
    calls = []

    def step(goal: Goal):
        calls.append(goal.checkpoint)
        if goal.checkpoint is None:
            return {"status": "running", "checkpoint": {"step": 1}}
        return {"status": "completed", "checkpoint": {"step": 2}}

    assert runner.run_step("goal-1", step).status == "running"
    assert runner.run_step("goal-1", step).status == "completed"
    assert calls == [None, {"step": 1}]


def test_automation_runner_records_execution_failure_without_claiming_business_result(
    store,
):
    store.create_job(make_job(interval_seconds=None, next_due_at=1_000.0))
    runner = AutomationRunner(store, worker_id="worker-1")

    def handler(_job, _attempt):
        raise RuntimeError("provider unavailable")

    outcome = runner.run_once(handler)
    assert outcome.attempt.status == "failed"
    assert outcome.business_effect_recorded is False
    assert "provider unavailable" in outcome.attempt.error
