"""Process-boundary tests for the independent Harness Worker."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from pathfinder_harness.domain import EventType, RunStatus
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _worker_environment(database: Path) -> dict[str, str]:
    """Build a child environment that imports only the local Harness package."""
    environment = os.environ.copy()
    source_root = str(BACKEND_ROOT / "src")
    existing_pythonpath = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        source_root
        if not existing_pythonpath
        else source_root + os.pathsep + existing_pythonpath
    )
    environment["HARNESS_DB"] = str(database)
    environment.pop("PATHFINDER_HARNESS_MODEL_PROVIDER", None)
    environment.pop("PATHFINDER_HARNESS_EVIDENCE_FLOW", None)
    environment.pop("PATHFINDER_HARNESS_ENV_FILE", None)
    return environment


def _run_worker(database: Path, worker_id: str) -> subprocess.CompletedProcess[str]:
    """Run one actual Worker process in bounded --once mode."""
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pathfinder_harness.worker",
            "--db",
            str(database),
            "--once",
            "--worker-id",
            worker_id,
        ],
        cwd=BACKEND_ROOT,
        env=_worker_environment(database),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def _simulate_crashed_worker(database: Path, worker_id: str) -> subprocess.CompletedProcess[str]:
    """Claim an expired lease in a separate process and exit before execution."""
    script = (
        "import os; "
        "from pathfinder_harness.store import SQLiteStore; "
        "run = SQLiteStore(os.environ['HARNESS_DB']).claim_pending_run(" 
        f"worker_id={worker_id!r}, lease_seconds=-1); "
        "print(run.run_id if run else 'idle')"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND_ROOT,
        env=_worker_environment(database),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def _create_pending_run(database: Path, case_id: str) -> tuple[SQLiteStore, str]:
    """Create the durable input before crossing the process boundary."""
    store = SQLiteStore(database)
    runtime = HarnessRuntime(store)
    case = runtime.create_case(
        case_id=case_id,
        scenario_id="real_case_v0",
        inputs={"source_text": "official process-boundary fixture"},
    )
    run = runtime.create_run(case.case_id)
    return store, run.run_id


def test_independent_worker_once_processes_pending_run(tmp_path: Path) -> None:
    """A child Worker process completes a Run and persists its full audit trail."""
    database = tmp_path / "worker-process.db"
    store, run_id = _create_pending_run(database, "process_boundary_case")

    result = _run_worker(database, "child-worker")

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"worker_run={run_id}"
    persisted = SQLiteStore(database).get_run(run_id)
    assert persisted is not None
    assert persisted.status is RunStatus.COMPLETED

    events = store.list_events(run_id)
    assert [event.event_type for event in events] == [
        EventType.RUN_CREATED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.DECISION_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ]
    attempts = store.list_attempts(run_id)
    assert [(attempt.worker_id, attempt.status, attempt.attempt_no) for attempt in attempts] == [
        ("child-worker", "completed", 1),
    ]
    assert len(store.get_artifacts(run_id)) == 1


def test_second_worker_recovers_expired_process_lease_without_duplicate_action(
    tmp_path: Path,
) -> None:
    """A replacement process recovers a crashed lease and executes the stage once."""
    database = tmp_path / "worker-recovery-process.db"
    store, run_id = _create_pending_run(database, "process_recovery_case")

    crashed = _simulate_crashed_worker(database, "crashed-worker")
    assert crashed.returncode == 0, crashed.stderr
    assert crashed.stdout.strip() == run_id
    assert store.get_run(run_id).status is RunStatus.RUNNING
    assert store.get_latest_attempt(run_id).status == "running"

    replacement = _run_worker(database, "replacement-worker")

    assert replacement.returncode == 0, replacement.stderr
    assert replacement.stdout.strip() == f"worker_run={run_id}"
    final_store = SQLiteStore(database)
    persisted = final_store.get_run(run_id)
    assert persisted is not None
    assert persisted.status is RunStatus.COMPLETED

    attempts = final_store.list_attempts(run_id)
    assert [
        (attempt.worker_id, attempt.status, attempt.attempt_no) for attempt in attempts
    ] == [
        ("crashed-worker", "stale", 1),
        ("replacement-worker", "completed", 2),
    ]
    events = final_store.list_events(run_id)
    assert sum(event.event_type is EventType.RUN_CLAIMED for event in events) == 1
    assert sum(event.event_type is EventType.STAGE_STARTED for event in events) == 1
    assert sum(event.event_type is EventType.ARTIFACT_CREATED for event in events) == 1
    assert sum(event.event_type is EventType.EVIDENCE_ADMITTED for event in events) == 1
    assert sum(event.event_type is EventType.CLAIM_CREATED for event in events) == 1
    assert sum(event.event_type is EventType.DECISION_CREATED for event in events) == 1
    assert sum(event.event_type is EventType.GATE_DECIDED for event in events) == 1
    assert sum(event.event_type is EventType.RUN_COMPLETED for event in events) == 1
    assert len(final_store.get_artifacts(run_id)) == 1

