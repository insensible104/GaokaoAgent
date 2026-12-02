from __future__ import annotations

from pathlib import Path

from pathfinder_harness.contracts import AgentTaskStatus
from pathfinder_harness.domain import Case, EventType, Run
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.tasks import SQLiteTaskRepo, TaskManager


def test_sqlite_task_repo_recovers_child_task_lease_and_result(tmp_path: Path) -> None:
    database = tmp_path / "tasks.db"
    store = SQLiteStore(database)
    store.create_case(Case(case_id="case-task", scenario_id="scenario-task"))
    run = Run(run_id="run-task-durable", case_id="case-task", scenario_id="scenario-task")
    store.create_run(run)

    manager = TaskManager(SQLiteTaskRepo(store))
    task = manager.create_task(
        run.run_id,
        role="ResearchWorker",
        objective="Collect one bounded source.",
        task_id="task-durable-1",
    )
    claimed = manager.claim("worker-a")

    assert claimed is not None
    assert claimed.status is AgentTaskStatus.RUNNING

    recovered = TaskManager(SQLiteTaskRepo(SQLiteStore(database)))
    recovered_task = recovered.get_task(task.task_id)
    recovered_lease = recovered.repo.get_task_lease(task.task_id)

    assert recovered_task.status is AgentTaskStatus.RUNNING
    assert recovered_lease is not None
    assert recovered_lease.worker_id == "worker-a"
    assert recovered_lease.status == "active"

    completed = recovered.complete(
        task.task_id,
        {"source": "official", "evidence_ref": "evidence-1"},
        worker_id="worker-a",
    )
    reopened = TaskManager(SQLiteTaskRepo(SQLiteStore(database)))

    assert completed.status is AgentTaskStatus.COMPLETED
    assert reopened.get_task(task.task_id).status is AgentTaskStatus.COMPLETED
    assert reopened.repo.result(task.task_id) == {
        "source": "official",
        "evidence_ref": "evidence-1",
    }


def test_sqlite_task_repo_recovers_dependency_order(tmp_path: Path) -> None:
    database = tmp_path / "dependency.db"
    store = SQLiteStore(database)
    store.create_case(Case(case_id="case-task", scenario_id="scenario-task"))
    run = Run(run_id="run-task-dependency", case_id="case-task", scenario_id="scenario-task")
    store.create_run(run)
    manager = TaskManager(SQLiteTaskRepo(store))
    first = manager.create_task(run.run_id, role="ProfileWorker", objective="Profile")
    second = manager.create_task(
        run.run_id,
        role="QuantWorker",
        objective="Score",
        dependencies=[first.task_id],
    )

    assert manager.claim("worker-a").task_id == first.task_id  # type: ignore[union-attr]
    manager.complete(first.task_id, {"profile": "bounded"}, worker_id="worker-a")

    recovered = TaskManager(SQLiteTaskRepo(SQLiteStore(database)))
    assert recovered.claim("worker-b", task_id=second.task_id).task_id == second.task_id  # type: ignore[union-attr]


def test_runtime_task_bridge_persists_task_facts_without_raw_result_content(tmp_path: Path) -> None:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "runtime-tasks.db"))
    case = runtime.create_case(
        case_id="runtime-task-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    task = runtime.create_agent_task(
        run,
        role="ResearchWorker",
        objective="Collect a bounded source.",
        task_id="runtime-task-1",
    )
    claimed = runtime.claim_agent_task(run, "worker-runtime", task_id=task.task_id)
    completed = runtime.complete_agent_task(
        run,
        task.task_id,
        {"source": "official", "raw_text": "do not copy into the event log"},
        worker_id="worker-runtime",
    )
    events = runtime.list_events(run.run_id)

    assert claimed is not None
    assert completed.status is AgentTaskStatus.COMPLETED
    assert EventType.AGENT_SPAWNED in [event.event_type for event in events]
    assert EventType.AGENT_CLAIMED in [event.event_type for event in events]
    assert EventType.AGENT_MESSAGE_CREATED in [event.event_type for event in events]
    assert EventType.AGENT_COMPLETED in [event.event_type for event in events]
    assert all("do not copy" not in repr(event.payload) for event in events)
