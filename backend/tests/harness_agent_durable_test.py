from __future__ import annotations

import asyncio
import json
from pathlib import Path

from pathfinder_harness.agent_loop import AgentLoop, AgentLoopStatus
from pathfinder_harness.agent_session import DurableAgentSession
from pathfinder_harness.budget import BudgetLedger
from pathfinder_harness.contracts import (
    ActionProposal,
    ActionType,
    ContextProjection,
    MemoryRecord,
    ToolCall,
    ToolSpec,
    ToolResult,
)
from pathfinder_harness.domain import Case, EventType, HumanTask, Run
from pathfinder_harness.memory import MemoryStore
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.tools import PermissionPolicy, ToolExecutor, ToolRegistry

RUN_ID = "run-durable-agent"


def _context(*, run_id: str = RUN_ID) -> ContextProjection:
    return ContextProjection(
        run_id=run_id,
        stage="research",
        objective="Produce a bounded research decision.",
        facts={"sensitive_note": "keep inside the bounded projection"},
        allowed_actions=[item.value for item in ActionType],
        budget={"max_steps": 5, "max_tokens": 10},
    )


def _human_task(run_id: str = RUN_ID) -> HumanTask:
    return HumanTask(
        task_id="human-durable-1",
        run_id=run_id,
        kind="review",
        prompt="Confirm the evidence boundary.",
        required_fields=["answer"],
    )


def _proposal(action: ActionType, *, task: HumanTask | None = None) -> ActionProposal:
    return ActionProposal(
        action=action,
        human_task=task,
        rationale=f"take {action.value}",
    )


def _tool_proposal(run_id: str = RUN_ID, call_id: str = "call-durable-1") -> ActionProposal:
    return ActionProposal(
        action=ActionType.CALL_TOOL,
        tool_call=ToolCall(
            call_id=call_id,
            tool_name="demo.search",
            tool_version="1.0.0",
            arguments={"query": "bounded"},
            requested_by="agent:research",
            run_id=run_id,
        ),
        rationale="collect one bounded input",
    )


class FakeModel:
    def __init__(self, proposals: list[ActionProposal]) -> None:
        self.proposals = list(proposals)

    def propose(self, context: ContextProjection) -> ActionProposal:
        del context
        if not self.proposals:
            raise AssertionError("fake model ran out of proposals")
        return self.proposals.pop(0)


class FakeToolExecutor:
    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        del context
        return ToolResult(
            call_id=call.call_id,
            status="succeeded",
            output={"call_id": call.call_id},
            provenance="fake.tool",
        )


class PermissionOnceExecutor:
    def __init__(self) -> None:
        self.calls: list[ToolCall] = []
        self.denied = True

    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        del context
        self.calls.append(call)
        if self.denied:
            self.denied = False
            return ToolResult(
                call_id=call.call_id,
                status="failed",
                error_class="permission_denied",
                provenance="fake.permission",
            )
        return ToolResult(
            call_id=call.call_id,
            status="succeeded",
            output={"call_id": call.call_id},
            provenance="fake.permission",
        )


def test_budget_ledger_snapshot_restores_usage_and_elapsed_time() -> None:
    now = [100.0]
    ledger = BudgetLedger(
        max_steps=4,
        max_tokens=12,
        max_wall_seconds=30,
        max_repeated_calls=2,
        clock=lambda: now[0],
    )
    ledger.reserve_step()
    ledger.charge_tokens(3)
    ledger.reserve_call("search")
    now[0] = 112.5

    snapshot = ledger.snapshot()
    restored = BudgetLedger.from_snapshot(snapshot, clock=lambda: now[0])

    assert json.loads(json.dumps(snapshot)) == snapshot
    assert restored.steps == 1
    assert restored.tokens == 3
    assert restored.calls == {"search": 1}
    assert restored.elapsed_seconds == 12.5
    assert restored.remaining_steps == 3
    assert restored.remaining_tokens == 9


def test_agent_loop_snapshot_restores_waiting_human_state() -> None:
    first = AgentLoop(
        FakeModel([_proposal(ActionType.ASK_HUMAN, task=_human_task())]),
        FakeToolExecutor(),
        _context(),
    )
    waiting = first.run()
    snapshot = first.snapshot()

    assert waiting.status is AgentLoopStatus.WAITING_HUMAN
    assert json.loads(json.dumps(snapshot)) == snapshot
    assert snapshot["status"] == AgentLoopStatus.WAITING_HUMAN.value
    assert snapshot["human_tasks"][0]["status"] == "open"

    restored = AgentLoop.from_snapshot(
        snapshot,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=FakeToolExecutor(),
    )
    finished = restored.resume(human_response={"answer": "approved"})

    assert finished.status is AgentLoopStatus.COMPLETED
    assert finished.human_tasks[0].status == "resolved"
    assert finished.human_tasks[0].response == {"answer": "approved"}
    assert restored.snapshot()["budget"]["steps"] == 2


def test_durable_agent_session_persists_pause_and_resumes_from_sqlite(tmp_path: Path) -> None:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "durable-agent.db"))
    case = runtime.create_case(
        case_id="durable-agent-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    context = _context(run_id=run.run_id)

    waiting = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.ASK_HUMAN, task=_human_task(run.run_id))]),
        tool_executor=FakeToolExecutor(),
        context=context,
    )
    checkpoint = runtime.store.get_checkpoint(run.run_id, "research")

    assert waiting.status is AgentLoopStatus.WAITING_HUMAN
    assert checkpoint is not None
    assert checkpoint.status == AgentLoopStatus.WAITING_HUMAN.value
    assert runtime.store.get_human_task("human-durable-1") is not None

    finished = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=FakeToolExecutor(),
        context=context,
        human_response={"answer": "approved"},
    )
    events = runtime.list_events(run.run_id)
    event_types = [event.event_type for event in events]
    checkpoint = runtime.store.get_checkpoint(run.run_id, "research")

    assert finished.status is AgentLoopStatus.COMPLETED
    assert checkpoint is not None
    assert checkpoint.status == AgentLoopStatus.COMPLETED.value
    assert runtime.store.get_human_task("human-durable-1").status == "resolved"  # type: ignore[union-attr]
    assert EventType.CONTEXT_BUILT in event_types
    assert EventType.HUMAN_REQUESTED in event_types
    assert EventType.RUN_PAUSED in event_types
    assert EventType.RUN_RESUMED in event_types
    assert EventType.HUMAN_RESPONDED in event_types
    assert EventType.AGENT_COMPLETED in event_types


def test_durable_agent_session_persists_compaction_before_waiting(tmp_path: Path) -> None:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "compaction.db"))
    case = runtime.create_case(
        case_id="compaction-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    context = _context(run_id=run.run_id)

    result = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel(
            [
                _proposal(ActionType.COMPACT_CONTEXT),
                _proposal(ActionType.ASK_HUMAN, task=_human_task(run.run_id)),
            ]
        ),
        tool_executor=FakeToolExecutor(),
        context=context,
    )
    checkpoint = runtime.store.get_checkpoint(run.run_id, "research")
    events = runtime.list_events(run.run_id)

    assert result.status is AgentLoopStatus.WAITING_HUMAN
    assert checkpoint is not None
    assert checkpoint.output["snapshot"]["compacted_context"]["facts"] == {}
    assert EventType.CONTEXT_COMPACTED in [event.event_type for event in events]


def test_durable_agent_session_bridges_permission_and_deduplicates_terminal_events(
    tmp_path: Path,
) -> None:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "permission.db"))
    case = runtime.create_case(
        case_id="permission-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    context = _context(run_id=run.run_id)

    waiting = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_tool_proposal(run.run_id), _proposal(ActionType.FINISH)]),
        tool_executor=PermissionOnceExecutor(),
        context=context,
    )
    assert waiting.status is AgentLoopStatus.WAITING_PERMISSION

    finished = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=FakeToolExecutor(),
        context=context,
        permission_granted=True,
    )
    events_before_repeat = runtime.list_events(run.run_id)
    finished_again = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=FakeToolExecutor(),
        context=context,
    )
    events_after_repeat = runtime.list_events(run.run_id)

    assert finished.status is AgentLoopStatus.COMPLETED
    assert finished_again.status is AgentLoopStatus.COMPLETED
    assert len(events_after_repeat) == len(events_before_repeat)
    assert any(
        event.event_type is EventType.TOOL_PERMISSION_REQUESTED
        and event.payload["call_id"] == "call-durable-1"
        for event in events_before_repeat
    )
    assert any(
        event.event_type is EventType.TOOL_PERMISSION_DECIDED
        and event.payload["call_id"] == "call-durable-1"
        for event in events_before_repeat
    )


def test_permission_resume_replays_decision_before_one_tool_side_effect(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "permission-process-boundary.db")
    runtime = HarnessRuntime(store)
    case = runtime.create_case(
        case_id="permission-process-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    context = _context(run_id=run.run_id).model_copy(
        update={"allowed_actions": [*list(_context().allowed_actions), "test.read"]}
    )
    registry = ToolRegistry()
    side_effects: list[str] = []

    def handler(_arguments: dict[str, object]) -> dict[str, object]:
        side_effects.append("executed")
        return {"value": "ok"}

    registry.register(
        ToolSpec(
            name="demo.approval",
            version="1",
            description="process-boundary approval fixture",
            input_schema={"type": "object"},
            output_schema={"type": "object"},
            provenance="fixture.approval",
            permission="test.read",
            timeout_seconds=1,
            cost_class="low",
            read_only=True,
            concurrency_safe=True,
        ),
        handler,
    )
    tool_sink = runtime.tool_event_sink(run)

    def result_only_sink(fact: dict[str, object]) -> None:
        if fact.get("event_type") == "tool_permission_decided":
            return
        tool_sink(fact)

    proposal = ActionProposal(
        action=ActionType.CALL_TOOL,
        tool_call=ToolCall(
            call_id="call-process-boundary",
            tool_name="demo.approval",
            tool_version="1",
            requested_by="agent:research",
            run_id=run.run_id,
        ),
        rationale="execute one approved fixture action",
    )
    first_executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:research": set()}),
        event_sink=result_only_sink,
    )
    waiting = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([proposal]),
        tool_executor=first_executor,
        context=context,
    )
    waiting_checkpoint = store.get_checkpoint(run.run_id, "research")

    assert waiting.status is AgentLoopStatus.WAITING_PERMISSION
    assert waiting_checkpoint is not None
    assert waiting_checkpoint.attempt_no == 1
    assert waiting_checkpoint.output["snapshot"]["pending_proposal"] is not None
    assert waiting_checkpoint.output["snapshot"]["seen_calls"]

    second_executor = ToolExecutor(
        registry,
        permission_policy=PermissionPolicy({"agent:research": {"test.read"}}),
        event_sink=result_only_sink,
    )
    finished = runtime.run_agent_session(
        run,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=second_executor,
        context=context,
        permission_granted=True,
    )
    events = runtime.list_events(run.run_id)
    event_types = [event.event_type for event in events]
    decision_index = event_types.index(EventType.TOOL_PERMISSION_DECIDED)
    tool_result_index = event_types.index(EventType.TOOL_SUCCEEDED)
    resumed_index = event_types.index(EventType.RUN_RESUMED)
    paused_index = event_types.index(EventType.RUN_PAUSED)
    completed_index = event_types.index(EventType.AGENT_COMPLETED)
    checkpoint = store.get_checkpoint(run.run_id, "research")

    assert finished.status is AgentLoopStatus.COMPLETED
    assert side_effects == ["executed"]
    assert resumed_index > paused_index
    assert paused_index < resumed_index < decision_index < tool_result_index < completed_index, ", ".join(
        event.event_type.value for event in events
    )
    assert checkpoint is not None
    assert checkpoint.output["snapshot"]["pending_proposal"] is None
    assert runtime.replay(run.run_id).matches


def test_runtime_builds_context_from_projection_events_and_safe_memory_refs(tmp_path: Path) -> None:
    runtime = HarnessRuntime(
        SQLiteStore(tmp_path / "context.db"),
        memory_store=MemoryStore(tmp_path / "memory.db"),
    )
    case = runtime.create_case(
        case_id="context-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    record = MemoryRecord(
        memory_id="memory-context-1",
        kind="case",
        source_run_id=run.run_id,
        content={"source_type": "evidence", "fact": "official and bounded"},
        provenance="reviewed_evidence",
        acceptance_status="accepted",
        version="1.0.0",
    )

    runtime.write_memory(run, record, case_id=case.case_id)
    context = runtime.build_agent_context(
        run.run_id,
        allowed_actions=[ActionType.FINISH.value],
        budget={"max_steps": 2},
        case_id=case.case_id,
    )
    events = runtime.list_events(run.run_id)

    assert context.memory_refs == ["memory-context-1"]
    assert context.allowed_actions == [ActionType.FINISH.value]
    assert EventType.MEMORY_WRITTEN in [event.event_type for event in events]
    assert EventType.MEMORY_RECALLED in [event.event_type for event in events]
    assert all("official and bounded" not in repr(event.payload) for event in events)


def test_durable_agent_session_supports_async_turns(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "async-agent.db")
    store.create_case(Case(case_id="async-case", scenario_id="real_case_v0"))
    run = Run(run_id="async-run", case_id="async-case", scenario_id="real_case_v0")
    store.create_run(run)
    session = DurableAgentSession(
        store,
        run_id=run.run_id,
        stage="research",
        attempt_no=1,
        model=FakeModel([_proposal(ActionType.FINISH)]),
        tool_executor=FakeToolExecutor(),
        context=_context(run_id=run.run_id),
    )

    result = asyncio.run(session.arun())

    assert result.status is AgentLoopStatus.COMPLETED
    assert session.last_checkpoint is not None
    assert session.last_checkpoint.status == AgentLoopStatus.COMPLETED.value


def test_runtime_tool_event_sink_persists_only_safe_observability_metadata(tmp_path: Path) -> None:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "tool-events.db"))
    case = runtime.create_case(
        case_id="tool-events-case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture"},
    )
    run = runtime.create_run(case.case_id)
    sink = runtime.tool_event_sink(run)

    sink(
        {
            "event_type": "tool_succeeded",
            "call_id": "call-observed",
            "tool": "demo.search",
            "output": {"raw": "must not persist"},
        }
    )
    sink(
        {
            "event_type": "hook_finished",
            "call_id": "call-observed",
            "phase": "post",
            "hook_index": 0,
            "status": "succeeded",
        }
    )
    events = runtime.list_events(run.run_id)

    assert [event.event_type for event in events] == [
        EventType.RUN_CREATED,
        EventType.TOOL_SUCCEEDED,
        EventType.HOOK_FINISHED,
    ]
    assert events[1].payload == {"call_id": "call-observed", "tool": "demo.search"}
