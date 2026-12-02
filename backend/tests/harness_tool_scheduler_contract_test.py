import threading
import time

from pathfinder_harness.contracts import ContextProjection, ToolCall, ToolSpec
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor
from pathfinder_harness.tools.registry import ToolRegistry
from pathfinder_harness.tools.scheduler import execute_tool_batches, partition_tool_calls


def _spec(
    name: str,
    *,
    read_only: bool,
    concurrency_safe: bool,
    resource_keys: list[str] | None = None,
    destructive: bool = False,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        version="1",
        description="scheduler contract test tool",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        provenance="test",
        permission="test.read",
        timeout_seconds=1,
        cost_class="low",
        read_only=read_only,
        concurrency_safe=concurrency_safe,
        resource_keys=resource_keys or [],
        destructive=destructive,
    )


def _call(name: str, call_id: str) -> ToolCall:
    return ToolCall(
        call_id=call_id,
        tool_name=name,
        tool_version="1",
        arguments={},
        requested_by="agent:test",
        run_id="run-test",
    )


def test_scheduler_groups_only_contiguous_safe_read_calls() -> None:
    registry = ToolRegistry()
    registry.register(_spec("read.one", read_only=True, concurrency_safe=True), lambda _: {})
    registry.register(_spec("read.two", read_only=True, concurrency_safe=True), lambda _: {})
    registry.register(_spec("write.one", read_only=False, concurrency_safe=False), lambda _: {})

    batches = partition_tool_calls(
        [
            _call("read.one", "call-1"),
            _call("read.two", "call-2"),
            _call("write.one", "call-3"),
            _call("read.one", "call-4"),
        ],
        registry,
    )

    assert [[call.call_id for call in batch] for batch in batches] == [
        ["call-1", "call-2"],
        ["call-3"],
        ["call-4"],
    ]


def test_scheduler_does_not_parallelize_unsafe_reads_but_allows_safe_reads() -> None:
    registry = ToolRegistry()
    registry.register(
        _spec("read.unsafe", read_only=True, concurrency_safe=False),
        lambda _: {},
    )
    registry.register(
        _spec("read.shared", read_only=True, concurrency_safe=True, resource_keys=["case"]),
        lambda _: {},
    )

    batches = partition_tool_calls(
        [
            _call("read.unsafe", "call-1"),
            _call("read.shared", "call-2"),
            _call("read.shared", "call-3"),
        ],
        registry,
    )

    assert [[call.call_id for call in batch] for batch in batches] == [
        ["call-1"],
        ["call-2", "call-3"],
    ]


def test_scheduler_applies_resource_key_conflict_matrix() -> None:
    registry = ToolRegistry()
    registry.register(
        _spec("read.a", read_only=True, concurrency_safe=True, resource_keys=["a"]),
        lambda _: {},
    )
    registry.register(
        _spec("read.b", read_only=True, concurrency_safe=True, resource_keys=["b"]),
        lambda _: {},
    )
    registry.register(
        _spec("write.a", read_only=False, concurrency_safe=False, resource_keys=["a"]),
        lambda _: {},
    )
    registry.register(
        _spec("write.b", read_only=False, concurrency_safe=False, resource_keys=["b"]),
        lambda _: {},
    )
    registry.register(
        _spec(
            "destroy.a",
            read_only=False,
            concurrency_safe=False,
            resource_keys=["a"],
            destructive=True,
        ),
        lambda _: {},
    )

    def batches(*calls: ToolCall) -> list[list[str]]:
        return [[call.call_id for call in batch] for batch in partition_tool_calls(calls, registry)]

    assert batches(_call("read.a", "read-a-1"), _call("read.a", "read-a-2")) == [
        ["read-a-1", "read-a-2"]
    ]
    assert batches(_call("read.a", "read-a"), _call("write.a", "write-a")) == [
        ["read-a"],
        ["write-a"],
    ]
    assert batches(_call("write.a", "write-a-1"), _call("write.a", "write-a-2")) == [
        ["write-a-1"],
        ["write-a-2"],
    ]
    assert batches(_call("write.a", "write-a"), _call("write.b", "write-b")) == [
        ["write-a"],
        ["write-b"],
    ]
    assert batches(_call("read.a", "read-a"), _call("read.b", "read-b")) == [
        ["read-a", "read-b"]
    ]
    assert batches(_call("destroy.a", "destroy-a"), _call("read.a", "read-a")) == [
        ["destroy-a"],
        ["read-a"],
    ]


def test_scheduler_executes_safe_batch_in_parallel_and_preserves_result_order() -> None:
    registry = ToolRegistry()
    registry.register(_spec("read.one", read_only=True, concurrency_safe=True), lambda _: {})
    registry.register(_spec("read.two", read_only=True, concurrency_safe=True), lambda _: {})
    active = 0
    max_active = 0
    lock = threading.Lock()

    def execute(call: ToolCall, _context: object, _parallel_safe: bool) -> str:
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return call.call_id

    results = execute_tool_batches(
        [_call("read.one", "call-1"), _call("read.two", "call-2")],
        registry,
        execute,
        object(),
    )

    assert results == ["call-1", "call-2"]
    assert max_active == 2


def test_tool_executor_can_opt_into_parallel_safe_execution() -> None:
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

    for name in ("read.one", "read.two"):
        registry.register(
            _spec(name, read_only=True, concurrency_safe=True),
            handler,
        )
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:test": {"test.read"}}),
    )
    context = ContextProjection(
        run_id="run-test",
        stage="test",
        objective="parallel safe tools",
        allowed_actions=["test.read"],
    )

    results = execute_tool_batches(
        [_call("read.one", "call-1"), _call("read.two", "call-2")],
        registry,
        lambda call, ctx, parallel_safe: executor.execute(call, ctx, parallel_safe=parallel_safe),
        context,
    )

    assert [result.status for result in results] == ["succeeded", "succeeded"]
    assert max_active == 2


def test_tool_executor_rejects_parallel_opt_in_for_writes() -> None:
    calls: list[dict[str, object]] = []
    registry = ToolRegistry()
    registry.register(
        _spec("write.one", read_only=False, concurrency_safe=False),
        lambda arguments: calls.append(arguments) or {},
    )
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:test": {"test.read"}}),
    )
    context = ContextProjection(
        run_id="run-test",
        stage="test",
        objective="reject unsafe parallel opt in",
        allowed_actions=["test.read"],
    )

    result = executor.execute(
        _call("write.one", "call-write"),
        context,
        parallel_safe=True,
    )

    assert result.status == "rejected"
    assert result.error_class == "unsafe_parallel_execution"
    assert calls == []


def test_scheduler_propagates_cancellation_to_inflight_safe_reads() -> None:
    registry = ToolRegistry()
    started = threading.Event()

    def handler(_arguments: dict[str, object], *, cancellation_token) -> dict[str, object]:
        started.set()
        cancellation_token.wait(1)
        return {"value": "late"}

    for name in ("read.one", "read.two"):
        registry.register(
            _spec(name, read_only=True, concurrency_safe=True),
            handler,
        )
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:test": {"test.read"}}),
    )
    context = ContextProjection(
        run_id="run-test",
        stage="test",
        objective="cancel safe batch",
        allowed_actions=["test.read"],
    )
    cancel_event = threading.Event()

    def cancel_after_start() -> None:
        started.wait(1)
        cancel_event.set()

    canceller = threading.Thread(target=cancel_after_start)
    canceller.start()
    results = execute_tool_batches(
        [_call("read.one", "call-1"), _call("read.two", "call-2")],
        registry,
        lambda call, ctx, parallel_safe: executor.execute(
            call,
            ctx,
            cancel_event=cancel_event,
            parallel_safe=parallel_safe,
        ),
        context,
        cancel_event=cancel_event,
    )
    canceller.join(timeout=1)

    assert [result.status for result in results] == ["cancelled", "cancelled"]
    assert all(result.error_class == "cancelled" for result in results)
