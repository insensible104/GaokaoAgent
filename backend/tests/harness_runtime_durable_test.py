from datetime import timedelta
import threading
import time
from pathlib import Path

from pathfinder_harness.contracts import ContextProjection, ToolCall, ToolSpec
from pathfinder_harness.domain import EventType, RunStatus, utc_now
from pathfinder_harness.runtime import HarnessRuntime, RetryableStageError
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor, ToolRegistry
from pathfinder_harness.worker import run_forever


def _runtime(tmp_path: Path) -> HarnessRuntime:
    return HarnessRuntime(SQLiteStore(tmp_path / "harness.db"), lease_seconds=5)


def _create_case(runtime: HarnessRuntime, case_id: str = "durable_case"):
    case = runtime.create_case(
        case_id=case_id,
        scenario_id="real_case_v0",
        inputs={"source_text": "durable fixture"},
    )
    return runtime.create_run(case.case_id)


def test_stale_running_run_is_recovered_and_attempt_history_is_durable(tmp_path: Path) -> None:
    database = tmp_path / "recovery.db"
    store = SQLiteStore(database)
    runtime = HarnessRuntime(store, lease_seconds=5)
    run = _create_case(runtime)

    claimed = store.claim_pending_run(worker_id="crashed-worker", lease_seconds=5)
    assert claimed is not None
    assert store.get_latest_attempt(run.run_id).status == "running"

    recovered = store.recover_stale_runs(now=utc_now() + timedelta(minutes=1))
    assert [item.run_id for item in recovered] == [run.run_id]
    assert store.get_run(run.run_id).status is RunStatus.PENDING
    assert store.get_latest_attempt(run.run_id).status == "stale"

    completed = runtime.run_pending_once(worker_id="replacement-worker")
    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    assert [attempt.status for attempt in store.list_attempts(run.run_id)] == ["stale", "completed"]


def test_completed_checkpoint_prevents_stage_execution_after_recovery(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    run = _create_case(runtime, "checkpoint_case")
    runtime.run_pending_once()
    checkpoint = runtime.store.get_checkpoint(run.run_id, "evidence_review")
    assert checkpoint is not None
    assert checkpoint.status == "completed"

    persisted = runtime.store.get_run(run.run_id)
    assert persisted is not None
    runtime.store.update_run(persisted.model_copy(update={"status": RunStatus.PENDING}))

    def should_not_execute(*args, **kwargs):
        raise AssertionError("completed stage executed twice")

    runtime._execute_stage = should_not_execute
    recovered = runtime.run_pending_once()

    assert recovered is not None
    assert recovered.status is RunStatus.COMPLETED
    assert len([event for event in runtime.list_events(run.run_id) if event.event_type is EventType.ARTIFACT_CREATED]) == 1
    assert len([event for event in runtime.list_events(run.run_id) if event.event_type is EventType.RUN_COMPLETED]) == 1


def test_retryable_stage_error_requeues_then_completes(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    run = _create_case(runtime, "retry_case")
    original = runtime._execute_stage
    calls = 0

    def fail_once(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RetryableStageError("temporary provider failure")
        return original(*args, **kwargs)

    runtime._execute_stage = fail_once
    retrying = runtime.run_pending_once()
    assert retrying is not None
    assert retrying.status is RunStatus.PENDING
    assert runtime.store.get_latest_attempt(run.run_id).error_class == "RetryableStageError"

    completed = runtime.run_pending_once()
    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    assert calls == 2


def test_cancel_prevents_claim_and_records_terminal_event(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    run = _create_case(runtime, "cancel_case")

    cancelled = runtime.cancel_run(run.run_id, reason="user_requested")
    assert cancelled.status is RunStatus.CANCELLED
    assert runtime.run_pending_once() is None
    assert runtime.list_events(run.run_id)[-1].event_type is EventType.RUN_CANCELLED


def test_cancel_run_interrupts_inflight_cooperative_tool_and_persists_once(tmp_path: Path) -> None:
    registry = ToolRegistry()
    started = threading.Event()
    fallback_release = threading.Event()

    def blocking_handler(_arguments: dict[str, object], *, cancellation_token) -> dict[str, object]:
        started.set()
        while not cancellation_token.cancelled and not fallback_release.wait(0.01):
            pass
        return {"value": "cancelled"}

    registry.register(
        ToolSpec(
            name="demo.blocking",
            version="1",
            description="blocking cooperative cancellation fixture",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            provenance="fixture.cancel",
            permission="test.read",
            timeout_seconds=5,
            cost_class="low",
            read_only=True,
            concurrency_safe=True,
        ),
        blocking_handler,
    )
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:test": {"test.read"}}),
    )
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "inflight-cancel.db"), tool_executor=executor)
    run = _create_case(runtime, "inflight_cancel_case")
    context = ContextProjection(
        run_id=run.run_id,
        stage="evidence_review",
        objective="cancel an in-flight cooperative tool",
        allowed_actions=["test.read"],
    )
    call = ToolCall(
        call_id="call-blocking",
        tool_name="demo.blocking",
        tool_version="1",
        requested_by="agent:test",
        run_id=run.run_id,
    )

    def execute_stage(stage_run, _attempt_no, _worker_id, **_kwargs):
        results = runtime.execute_tool_batch(stage_run, [call], context)
        assert results[0].status == "cancelled"
        assert results[0].error_class == "cancelled"
        return runtime.store.get_run(stage_run.run_id) or stage_run

    runtime._execute_stage = execute_stage
    result: dict[str, object] = {}
    worker = threading.Thread(
        target=lambda: result.setdefault("run", runtime.run_pending_once()),
        daemon=True,
    )
    worker.start()
    try:
        assert started.wait(1)
        cancelled = runtime.cancel_run(run.run_id, reason="user_requested")
        started_at = time.monotonic()
        worker.join(timeout=0.5)
        elapsed = time.monotonic() - started_at

        assert not worker.is_alive(), f"cooperative cancellation waited {elapsed:.3f}s"
        assert cancelled.status is RunStatus.CANCELLED
        assert result["run"].status is RunStatus.CANCELLED  # type: ignore[union-attr]
        events = runtime.list_events(run.run_id)
        assert len([event for event in events if event.event_type is EventType.RUN_CANCELLED]) == 1
        assert len([event for event in events if event.event_type is EventType.TOOL_FAILED]) == 1, [
            event.event_type for event in events
        ]
    finally:
        fallback_release.set()
        worker.join(timeout=2)


def test_polling_worker_processes_runs_and_preserves_once_mode(tmp_path: Path) -> None:
    database = tmp_path / "polling.db"
    runtime = HarnessRuntime(SQLiteStore(database))
    run = _create_case(runtime, "polling_case")

    assert run_forever(str(database), poll_interval=0, max_runs=1) == 1
    assert runtime.store.get_run(run.run_id).status is RunStatus.COMPLETED


def test_non_retryable_error_fails_without_requeue(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    run = _create_case(runtime, "non_retry_case")

    def fail(*args, **kwargs):
        raise ValueError("bad stage input")

    runtime._execute_stage = fail
    failed = runtime.run_pending_once()

    assert failed is not None
    assert failed.status is RunStatus.FAILED
    assert runtime.store.get_latest_attempt(run.run_id).error_class == "ValueError"
