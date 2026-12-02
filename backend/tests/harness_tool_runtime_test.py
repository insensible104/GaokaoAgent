from __future__ import annotations

import concurrent.futures
import threading
import time
from typing import Any

import pytest

from pathfinder_harness.contracts import ContextProjection, ToolCall, ToolResult, ToolSpec
from pathfinder_harness.tools import (
    PermissionPolicy,
    ToolExecutor,
    ToolRegistry,
    ToolRuntimeError,
    build_default_tool_registry,
)
from pathfinder_harness.tools.executor import CancellationToken
from pathfinder_harness.tools.state import SQLiteToolStateStore


def _context(
    *,
    run_id: str = "run-1",
    actions: list[str] | None = None,
    budget: dict[str, float] | None = None,
) -> ContextProjection:
    return ContextProjection(
        run_id=run_id,
        stage="quant",
        objective="score candidates",
        allowed_actions=actions or ["quant.read"],
        budget=budget or {},
    )


def _call(
    *,
    call_id: str = "call-1",
    run_id: str = "run-1",
    arguments: dict[str, Any] | None = None,
    tool_name: str = "demo.echo",
    tool_version: str = "1",
) -> ToolCall:
    return ToolCall(
        call_id=call_id,
        tool_name=tool_name,
        tool_version=tool_version,
        arguments={"value": "ok"} if arguments is None else arguments,
        requested_by="agent:quant",
        run_id=run_id,
    )


def _spec(
    *,
    name: str = "demo.echo",
    version: str = "1",
    permission: str = "quant.read",
    timeout_seconds: float = 1,
    input_schema: dict[str, Any] | None = None,
    max_result_size_chars: int | None = None,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        version=version,
        description="Return a deterministic test value.",
        input_schema=input_schema
        or {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
            "additionalProperties": False,
        },
        output_schema={"type": "object"},
        provenance="test",
        permission=permission,
        timeout_seconds=timeout_seconds,
        cost_class="low",
        max_result_size_chars=max_result_size_chars,
    )


def _executor(
    registry: ToolRegistry,
    *,
    permissions: PermissionPolicy | None = None,
    **kwargs: Any,
) -> ToolExecutor:
    return ToolExecutor(
        registry,
        permission_policy=permissions
        or PermissionPolicy({"agent:quant": {"quant.read"}}),
        **kwargs,
    )


def test_registry_resolves_only_exact_name_and_version() -> None:
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})

    assert registry.resolve("demo.echo@1").name == "demo.echo"
    with pytest.raises(ToolRuntimeError, match="exact"):
        registry.resolve("demo.echo")
    with pytest.raises(ToolRuntimeError, match="not found"):
        registry.resolve("demo.echo@2")


def test_registry_rejects_duplicate_name_and_version() -> None:
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})

    with pytest.raises(ToolRuntimeError, match="already registered"):
        registry.register(_spec(), lambda args: {"value": args["value"]})


def test_executor_validates_required_type_and_additional_properties() -> None:
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})
    executor = _executor(registry)

    missing = executor.execute(_call(arguments={}), _context())
    wrong_type = executor.execute(_call(call_id="call-2", arguments={"value": 3}), _context())
    extra = executor.execute(
        _call(call_id="call-3", arguments={"value": "ok", "extra": True}),
        _context(),
    )

    assert all(isinstance(result, ToolResult) for result in (missing, wrong_type, extra))
    assert missing.error_class == "input_schema_error"
    assert wrong_type.error_class == "input_schema_error"
    assert extra.error_class == "input_schema_error"


def test_denied_permission_never_executes_handler() -> None:
    calls: list[dict[str, Any]] = []
    registry = ToolRegistry()
    registry.register(_spec(permission="quant.write"), lambda args: calls.append(args) or {"ok": True})
    executor = _executor(registry)

    result = executor.execute(_call(), _context(actions=["quant.read"]))

    assert result.status == "rejected"
    assert result.error_class == "permission_denied"
    assert calls == []


def test_pre_and_post_hooks_are_observable_and_hook_errors_are_typed() -> None:
    observed: list[str] = []
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})
    executor = _executor(
        registry,
        pre_hooks=[lambda call, context: observed.append("pre")],
        post_hooks=[lambda call, context, result: observed.append("post")],
        event_sink=lambda event: observed.append(event["event_type"]),
    )

    result = executor.execute(_call(), _context())

    assert result.status == "succeeded"
    assert "hook_started" in observed
    assert "pre" in observed
    assert "post" in observed
    assert "hook_finished" in observed

    failing = _executor(registry, pre_hooks=[lambda call, context: 1 / 0])
    failed = failing.execute(_call(call_id="call-2"), _context())
    assert failed.status == "failed"
    assert failed.error_class == "hook_error"

    post_failing = _executor(registry, post_hooks=[lambda call, context, result: 1 / 0])
    post_failed = post_failing.execute(_call(call_id="call-3"), _context())
    assert post_failed.status == "failed"
    assert post_failed.error_class == "hook_error"


def test_pre_hook_cannot_mutate_protected_call_or_context_scope() -> None:
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})

    def mutate_call(call, context):
        return call.model_copy(update={"tool_name": "unsafe.tool"})

    def mutate_context(call, context):
        context.allowed_actions.append("quant.write")
        return context

    call_result = _executor(registry, pre_hooks=[mutate_call]).execute(_call(), _context())
    context_result = _executor(registry, pre_hooks=[mutate_context]).execute(
        _call(), _context()
    )

    assert call_result.status == "failed"
    assert call_result.error_class == "hook_error"
    assert context_result.status == "failed"
    assert context_result.error_class == "hook_error"


def test_post_hook_can_return_redacted_typed_result_before_persistence() -> None:
    persisted: list[ToolResult] = []
    registry = ToolRegistry()
    registry.register(
        _spec(
            input_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
                "additionalProperties": False,
            }
        ),
        lambda args: {"value": args["value"], "api_key": "secret"},
    )

    def redact(call, context, result):
        return result.model_copy(update={"output": {"value": result.output["value"]}})

    executor = _executor(
        registry,
        post_hooks=[redact],
        result_sink=persisted.append,
    )
    result = executor.execute(_call(), _context())

    assert result.status == "succeeded"
    assert "api_key" not in result.output
    assert "secret" not in repr(persisted[-1].model_dump())
    assert persisted[-1] == result


def test_executor_validates_handler_output_schema() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            **_spec().model_dump(
                exclude={"output_schema"},
            ),
            output_schema={
                "type": "object",
                "properties": {"value": {"type": "string"}},
                "required": ["value"],
                "additionalProperties": False,
            },
        ),
        lambda args: {"value": 7},
    )
    executor = _executor(registry)

    result = executor.execute(_call(), _context())

    assert result.status == "failed"
    assert result.error_class == "output_schema_error"


def test_result_sink_receives_only_typed_results_and_bad_output_is_classified() -> None:
    persisted: list[ToolResult] = []
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: "not a mapping")
    executor = _executor(registry, result_sink=persisted.append)

    result = executor.execute(_call(), _context())

    assert isinstance(result, ToolResult)
    assert result.error_class == "invalid_tool_output"
    assert persisted == [result]


def test_executor_bounds_opted_in_large_tool_results() -> None:
    registry = ToolRegistry()
    registry.register(
        _spec(max_result_size_chars=32),
        lambda args: {"value": "x" * 200},
    )
    executor = _executor(registry)

    result = executor.execute(_call(), _context())

    assert result.status == "succeeded"
    assert result.output_truncated is True
    assert result.output["truncated"] is True
    assert result.output["original_size_chars"] > 32
    assert len(result.output["preview"]) == 32


def test_timeout_is_returned_as_typed_result() -> None:
    registry = ToolRegistry()
    registry.register(_spec(timeout_seconds=0.01), lambda args: (time.sleep(0.1), {"ok": True})[1])
    result = _executor(registry).execute(_call(), _context())

    assert result.status == "timeout"
    assert result.error_class == "timeout"


def test_budget_is_enforced_before_execution() -> None:
    calls: list[int] = []
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: calls.append(1) or {"ok": True})
    executor = _executor(registry)

    result = executor.execute(_call(), _context(budget={"max_tool_calls": 0}))

    assert result.status == "rejected"
    assert result.error_class == "budget_exceeded"
    assert calls == []


def test_duplicate_call_and_idempotency_conflict_are_governed() -> None:
    calls: list[int] = []
    registry = ToolRegistry()
    registry.register(
        _spec(
            input_schema={
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "idempotency_key": {"type": "string"},
                },
                "required": ["value"],
                "additionalProperties": False,
            }
        ),
        lambda args: calls.append(1) or {"value": args["value"]},
    )
    executor = _executor(registry)

    first = executor.execute(
        _call(arguments={"value": "ok", "idempotency_key": "same"}), _context()
    )
    cached = executor.execute(
        _call(call_id="call-2", arguments={"value": "ok", "idempotency_key": "same"}),
        _context(),
    )
    conflict = executor.execute(
        _call(call_id="call-3", arguments={"value": "different", "idempotency_key": "same"}),
        _context(),
    )
    duplicate = executor.execute(
        _call(call_id="call-1", arguments={"value": "changed"}), _context()
    )

    assert first.status == "succeeded"
    assert cached.status == "cached"
    assert cached.provenance == "pathfinder.tool_runtime.cache"
    assert cached.output == first.output
    assert conflict.error_class == "idempotency_conflict"
    assert duplicate.error_class == "duplicate_call"
    assert len(calls) == 1


def test_run_mismatch_and_unknown_tool_are_typed_rejections() -> None:
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: {"value": args["value"]})
    executor = _executor(registry)

    mismatch = executor.execute(_call(run_id="run-2"), _context(run_id="run-1"))
    unknown = executor.execute(
        _call(tool_name="missing.tool", tool_version="1"), _context()
    )

    assert mismatch.error_class == "run_mismatch"
    assert unknown.error_class == "tool_not_found"


def test_default_registry_exposes_deterministic_quant_tool() -> None:
    registry = build_default_tool_registry()
    assert registry.resolve("quant.score_candidates@1").permission == "quant.read"
    executor = _executor(registry)
    call = _call(
        tool_name="quant.score_candidates",
        tool_version="1",
        arguments={
            "candidates": [
                {
                    "candidate_id": "c-1",
                    "school_name": "清华大学",
                    "major_name": "材料科学",
                },
                {
                    "candidate_id": "c-2",
                    "school_name": "复旦大学",
                    "major_name": "计算机",
                },
            ],
            "preference": "balanced",
        },
    )

    first = executor.execute(call, _context())
    second = executor.execute(
        call.model_copy(update={"call_id": "call-2"}), _context()
    )

    assert first.status == "succeeded"
    assert first.output == second.output
    assert [item["candidate_id"] for item in first.output["candidates"]] == ["c-1", "c-2"]


def test_sqlite_state_survives_executor_restart_and_detects_collisions(tmp_path) -> None:
    state = SQLiteToolStateStore(tmp_path / "tool-state.sqlite3")
    calls: list[int] = []
    registry = ToolRegistry()
    registry.register(
        _spec(
            input_schema={
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "idempotency_key": {"type": "string"},
                },
                "required": ["value"],
                "additionalProperties": False,
            }
        ),
        lambda args: calls.append(1) or {"value": args["value"]},
    )

    first = _executor(registry, state_store=state).execute(
        _call(arguments={"value": "ok", "idempotency_key": "same"}), _context()
    )
    restarted = _executor(registry, state_store=state)
    cached = restarted.execute(
        _call(call_id="call-2", arguments={"value": "ok", "idempotency_key": "same"}),
        _context(),
    )
    duplicate = restarted.execute(
        _call(arguments={"value": "changed", "idempotency_key": "same"}), _context()
    )

    assert first.status == "succeeded"
    assert cached.status == "cached"
    assert cached.output == first.output
    assert duplicate.error_class == "duplicate_call"
    assert len(calls) == 1
    lookup = state.lookup(
        run_id="run-1",
        call_id="call-1",
        fingerprint=restarted._fingerprint(_call(arguments={"value": "ok", "idempotency_key": "same"})),
        idempotency_key="same",
    )
    assert lookup.outcome == "cached"
    assert isinstance(lookup.record.result, ToolResult)


def test_failed_and_rejected_results_are_persisted_and_replayed(tmp_path) -> None:
    state = SQLiteToolStateStore(tmp_path / "tool-state.sqlite3")
    registry = ToolRegistry()
    registry.register(_spec(), lambda args: "not a mapping")
    first = _executor(registry, state_store=state).execute(_call(), _context())
    second = _executor(registry, state_store=state).execute(_call(), _context())

    assert first.error_class == "invalid_tool_output"
    assert second.status == "cached"
    assert second.error_class == "invalid_tool_output"
    assert state.count() == 1

    denied_state = SQLiteToolStateStore(tmp_path / "denied.sqlite3")
    denied = _executor(registry, state_store=denied_state, permissions=PermissionPolicy({})).execute(
        _call(), _context()
    )
    replayed_denial = _executor(registry, state_store=denied_state).execute(_call(), _context())
    assert denied.error_class == "permission_denied"
    assert replayed_denial.status == "cached"
    assert replayed_denial.error_class == "permission_denied"


def test_in_process_lock_allows_only_one_duplicate_handler() -> None:
    calls: list[int] = []
    registry = ToolRegistry()

    def handler(args: dict[str, Any]) -> dict[str, Any]:
        calls.append(1)
        time.sleep(0.05)
        return {"value": args["value"]}

    registry.register(_spec(), handler)
    executor = _executor(registry)
    call = _call()
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: executor.execute(call, _context()), range(2)))

    assert sorted(result.status for result in results) == ["cached", "succeeded"]
    assert len(calls) == 1


def test_cancellation_is_cooperative_and_typed() -> None:
    started = threading.Event()
    token = CancellationToken()
    registry = ToolRegistry()

    def handler(args: dict[str, Any], cancellation_token: CancellationToken) -> dict[str, Any]:
        started.set()
        while not cancellation_token.cancelled:
            time.sleep(0.005)
        return {"value": "stopped cooperatively"}

    registry.register(_spec(timeout_seconds=1), handler)
    executor = _executor(registry)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(executor.execute, _call(), _context(), token)
        assert started.wait(timeout=1)
        token.cancel("user_cancelled")
        result = future.result(timeout=1)

    assert result.status == "cancelled"
    assert result.error_class == "cancelled"


def test_cancel_event_is_observed_before_handler_and_during_non_cooperative_handler() -> None:
    registry = ToolRegistry()
    calls: list[int] = []
    registry.register(_spec(timeout_seconds=1), lambda args: calls.append(1) or {"value": "ok"})
    cancel_event = threading.Event()
    cancel_event.set()
    result = _executor(registry).execute(_call(), _context(), cancel_event=cancel_event)
    assert result.status == "cancelled"
    assert result.error_class == "cancelled"
    assert calls == []

    registry = ToolRegistry()
    registry.register(_spec(timeout_seconds=1), lambda args: (time.sleep(0.2), {"value": "late"})[1])
    cancel_event = threading.Event()
    executor = _executor(registry)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(executor.execute, _call(), _context(), cancel_event=cancel_event)
        time.sleep(0.02)
        cancel_event.set()
        result = future.result(timeout=1)
    assert result.status == "cancelled"
    assert result.error_class == "cancelled"


def test_external_tool_output_is_untrusted_and_never_enters_permission_context() -> None:
    observed_contexts: list[ContextProjection] = []

    class RecordingPolicy(PermissionPolicy):
        def decide(self, call, spec, context):
            observed_contexts.append(context)
            return super().decide(call, spec, context)

    registry = ToolRegistry()
    registry.register(
        _spec().model_copy(update={"provenance": "external.deepseek"}),
        lambda args: {"value": args["value"], "secret": "provider-output"},
    )
    policy = RecordingPolicy({"agent:quant": {"quant.read"}})
    result = _executor(registry, permissions=policy).execute(_call(), _context())

    assert result.status == "succeeded"
    assert result.untrusted_content is True
    assert result.output["secret"] == "provider-output"
    assert observed_contexts
    assert all("provider-output" not in repr(context.model_dump()) for context in observed_contexts)
