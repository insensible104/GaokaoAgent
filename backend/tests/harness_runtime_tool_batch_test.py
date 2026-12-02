import threading
import time
from pathlib import Path

from pathfinder_harness.contracts import ContextProjection, ToolCall, ToolSpec
from pathfinder_harness.domain import EventType
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor, ToolRegistry


def test_runtime_executes_safe_tool_batch_and_persists_ordered_results(tmp_path: Path) -> None:
    registry = ToolRegistry()
    active = 0
    max_active = 0
    lock = threading.Lock()

    def handler(arguments: dict[str, object]) -> dict[str, object]:
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return {"value": arguments.get("value", "ok")}

    for name in ("evidence.read.one", "evidence.read.two"):
        registry.register(
            ToolSpec(
                name=name,
                version="1",
                description="parallel evidence read",
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                provenance="fixture.evidence",
                permission="evidence.read",
                timeout_seconds=1,
                cost_class="low",
                read_only=True,
                concurrency_safe=True,
            ),
            handler,
        )
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:research": {"evidence.read"}}),
    )
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "harness.db"), tool_executor=executor)
    case = runtime.create_case("case-batch", "batch_test_v0")
    run = runtime.create_run(case.case_id)
    context = ContextProjection(
        run_id=run.run_id,
        stage="evidence",
        objective="read evidence",
        allowed_actions=["evidence.read"],
    )
    calls = [
        ToolCall(
            call_id="call-one",
            tool_name="evidence.read.one",
            tool_version="1",
            requested_by="agent:research",
            run_id=run.run_id,
        ),
        ToolCall(
            call_id="call-two",
            tool_name="evidence.read.two",
            tool_version="1",
            requested_by="agent:research",
            run_id=run.run_id,
        ),
    ]

    results = runtime.execute_tool_batch(run, calls, context)

    assert [result.call_id for result in results] == ["call-one", "call-two"]
    assert all(result.status == "succeeded" for result in results)
    assert max_active == 2
    persisted = runtime.list_events(run.run_id)
    assert [event.event_type for event in persisted].count(EventType.TOOL_SUCCEEDED) == 2
