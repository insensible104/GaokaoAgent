from fastapi.testclient import TestClient

from pathfinder_harness.bootstrap import build_runtime
from pathfinder_harness.contracts import ContextProjection, ToolCall
from pathfinder_harness.domain import EventType
from pathfinder_harness.adapters.model_adapter import FakeModelAdapter, ModelProposal
from pathfinder_harness.api import create_app
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor, ToolRegistry
from pathfinder_harness.tools.state import SQLiteToolStateStore
from pathfinder_harness.contracts import ToolSpec


class _ConfiguredFakeModelAdapter(FakeModelAdapter):
    provider = "test-provider"


def test_runtime_tool_boundary_persists_typed_result_and_reuses_sqlite_state(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "harness.sqlite3")
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="demo.echo",
            version="1",
            description="Echo a bounded value.",
            input_schema={
                "type": "object",
                "properties": {
                    "value": {"type": "string"},
                    "idempotency_key": {"type": "string"},
                },
                "required": ["value"],
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            provenance="deterministic",
            permission="quant.read",
            timeout_seconds=1,
            cost_class="low",
        ),
        lambda arguments: {"value": arguments["value"]},
    )
    tool_store = SQLiteToolStateStore(tmp_path / "tools.sqlite3")
    executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:quant": {"quant.read"}}),
        state_store=tool_store,
    )
    runtime = HarnessRuntime(store, tool_executor=executor)
    runtime.create_case("case-1", "scenario-1")
    run = runtime.create_run("case-1")
    context = ContextProjection(
        run_id=run.run_id,
        stage="quant",
        objective="echo",
        allowed_actions=["quant.read"],
    )
    call = ToolCall(
        call_id="call-1",
        tool_name="demo.echo",
        tool_version="1",
        arguments={"value": "ok", "idempotency_key": "echo-once"},
        requested_by="agent:quant",
        run_id=run.run_id,
    )

    result = runtime.execute_tool(run, call, context)
    assert result.status == "succeeded"
    events = store.list_events(run.run_id)
    assert any(event.event_type is EventType.TOOL_SUCCEEDED for event in events)
    assert events[-1].payload["tool_result"]["call_id"] == "call-1"

    restarted = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:quant": {"quant.read"}}),
        state_store=SQLiteToolStateStore(tmp_path / "tools.sqlite3"),
    )
    cached = restarted.execute(call.model_copy(update={"call_id": "call-2"}), context)
    assert cached.status == "cached"
    assert cached.output == result.output


def test_bootstrap_injects_one_model_adapter_into_pipeline_without_making_fixture_a_provider(
    tmp_path,
) -> None:
    configured_adapter = _ConfiguredFakeModelAdapter(
        ModelProposal(candidate="configured candidate", rationale="configured rationale")
    )
    configured = build_runtime(
        SQLiteStore(tmp_path / "configured.db"),
        model_adapter=configured_adapter,
    )

    assert configured.model_adapter is configured_adapter
    assert configured.gaokao_pipeline.model_adapter is configured_adapter
    assert configured.gaokao_pipeline.provider_status.active_provider == "test-provider"
    assert configured.gaokao_pipeline.provider_status.configured is True

    default_store = SQLiteStore(tmp_path / "default.db")
    default = build_runtime(default_store)
    client = TestClient(create_app(default_store, runtime=default))

    assert default.model_adapter is None
    assert default.gaokao_pipeline.provider_status.active_provider == "fixture"
    assert default.gaokao_pipeline.provider_status.configured is False
    assert client.get("/readyz").json()["checks"]["model_adapter"] == {"configured": False}
