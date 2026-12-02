from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from pathfinder_harness.agent_loop import AgentLoop, AgentLoopStatus
from pathfinder_harness.budget import BudgetLedger
from pathfinder_harness.context import ContextBuilder
from pathfinder_harness.contracts import ActionProposal, ActionType, ContextProjection, ToolCall, ToolResult
from pathfinder_harness.domain import (
    Claim,
    Evidence,
    EventType,
    HumanTask,
    RunEvent,
    RunProjection,
    RunStatus,
)


RUN_ID = "run-agent-loop"


def _context(*, actions: list[str] | None = None, budget: dict[str, float] | None = None) -> ContextProjection:
    return ContextProjection(
        run_id=RUN_ID,
        stage="quant",
        objective="完成候选排序",
        allowed_actions=actions or [item.value for item in ActionType],
        budget=budget or {"max_tokens": 20, "max_steps": 10},
    )


def _call(call_id: str) -> ToolCall:
    return ToolCall(
        call_id=call_id,
        tool_name="demo.echo",
        tool_version="1",
        arguments={"idempotency_key": call_id},
        requested_by="agent:quant",
        run_id=RUN_ID,
    )


def _proposal(action: ActionType, *, call_id: str | None = None, task: HumanTask | None = None) -> ActionProposal:
    return ActionProposal(
        action=action,
        tool_call=_call(call_id) if call_id else None,
        human_task=task,
        rationale=f"take {action.value}",
    )


class FakeModel:
    def __init__(self, proposals: list[ActionProposal]) -> None:
        self.proposals = list(proposals)
        self.contexts: list[ContextProjection] = []

    def propose(self, context: ContextProjection) -> ActionProposal:
        self.contexts.append(context)
        if not self.proposals:
            raise AssertionError("fake model ran out of proposals")
        return self.proposals.pop(0)


class FakeToolExecutor:
    def __init__(self, statuses: list[str] | None = None) -> None:
        self.calls: list[ToolCall] = []
        self.statuses = list(statuses or ["succeeded"])

    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        self.calls.append(call)
        status = self.statuses.pop(0) if self.statuses else "succeeded"
        error_class = {
            "waiting_permission": "permission_denied",
            "waiting_budget": "budget_exceeded",
        }.get(status)
        return ToolResult(
            call_id=call.call_id,
            status="failed" if error_class else status,
            error_class=error_class,
            output={"value": call.call_id} if not error_class else {},
            provenance="fake.tool",
        )


def test_tool_call_checkpoint_is_written_before_executor_side_effect() -> None:
    checkpoints: list[dict[str, Any]] = []
    observed_pending: list[str | None] = []

    class ObservingExecutor(FakeToolExecutor):
        def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
            pending = checkpoints[-1].get("pending_proposal") if checkpoints else None
            observed_pending.append(
                pending.get("tool_call", {}).get("call_id") if isinstance(pending, dict) else None
            )
            return super().execute(call, context)

    loop = AgentLoop(
        FakeModel(
            [
                _proposal(ActionType.CALL_TOOL, call_id="call-before-side-effect"),
                _proposal(ActionType.FINISH),
            ]
        ),
        ObservingExecutor(),
        _context(),
        checkpoint_writer=checkpoints.append,
    )

    result = loop.run()

    assert result.status == AgentLoopStatus.COMPLETED
    assert observed_pending == ["call-before-side-effect"]
    assert checkpoints[0]["pending_proposal"]["tool_call"]["call_id"] == "call-before-side-effect"


def _projection() -> RunProjection:
    return RunProjection(
        run_id=RUN_ID,
        case_id="case-1",
        scenario_id="scenario-1",
        status=RunStatus.RUNNING,
        current_stage="quant",
        evidence=[
            Evidence(
                evidence_id="ev-admitted",
                source_id="official-1",
                source_version="2026",
                content="official cutoff",
                status="admitted",
                provenance="official",
            ),
            Evidence(
                evidence_id="ev-draft",
                source_id="model-1",
                source_version="1",
                content="draft suggestion",
                status="draft",
                provenance="fixture",
            ),
        ],
        claims=[
            Claim(
                claim_id="claim-1",
                text="first claim",
                evidence_refs=["ev-admitted"],
                confidence_boundary="candidate_only",
            ),
            Claim(
                claim_id="claim-2",
                text="second claim",
                evidence_refs=["ev-admitted"],
                confidence_boundary="candidate_only",
            ),
        ],
    )


def _event(event_type: EventType, payload: dict[str, Any], sequence: int) -> RunEvent:
    return RunEvent(
        event_id=f"event-{sequence}",
        run_id=RUN_ID,
        sequence=sequence,
        event_type=event_type,
        payload=payload,
        actor="test",
        idempotency_key=f"event-{sequence}",
    )


def test_context_builder_exposes_bounded_projection_not_raw_events() -> None:
    events = [
        _event(
            EventType.STAGE_STARTED,
            {"objective": "从事件提取目标", "raw": "DO NOT SEND THIS SECRET TO MODEL"},
            1,
        ),
        _event(
            EventType.TOOL_FAILED,
            {"error_class": "timeout", "error_message": "provider timed out", "raw": "secret"},
            2,
        ),
    ]
    builder = ContextBuilder(
        projection_reader=lambda run_id: _projection(),
        event_reader=lambda run_id: events,
        max_claims=1,
        max_failures=2,
    )

    context = builder.build(
        RUN_ID,
        allowed_actions=[ActionType.CALL_TOOL.value],
        budget={"max_tokens": 4},
        memory_refs=["memory-1"],
    )

    assert context.stage == "quant"
    assert context.objective == "从事件提取目标"
    assert context.evidence_refs == ["ev-admitted"]
    assert context.claims == ["first claim"]
    assert context.failures == ["timeout: provider timed out"]
    assert context.allowed_actions == [ActionType.CALL_TOOL.value]
    assert context.memory_refs == ["memory-1"]
    assert "DO NOT SEND THIS SECRET" not in repr(context.model_dump())
    assert "raw" not in context.model_dump()


def test_context_builder_can_use_injected_projection_and_event_readers() -> None:
    builder = ContextBuilder(
        projection_reader=lambda run_id: _projection(),
        event_reader=lambda run_id: [],
    )
    context = builder.build(RUN_ID, projection=_projection(), events=[])
    assert context.run_id == RUN_ID
    assert context.objective == "完成候选排序"


def test_disallowed_action_is_blocked_without_tool_execution() -> None:
    model = FakeModel([_proposal(ActionType.FINISH)])
    executor = FakeToolExecutor()
    result = AgentLoop(model, executor, _context(actions=[ActionType.CALL_TOOL.value])).run()

    assert result.status == AgentLoopStatus.BLOCKED
    assert result.reason == "disallowed_action"
    assert executor.calls == []


def test_tool_human_tool_finish_resumes_after_last_completed_action() -> None:
    human = HumanTask(task_id="human-1", run_id=RUN_ID, kind="review", prompt="确认候选")
    model = FakeModel(
        [
            _proposal(ActionType.CALL_TOOL, call_id="call-1"),
            _proposal(ActionType.ASK_HUMAN, task=human),
            _proposal(ActionType.CALL_TOOL, call_id="call-2"),
            _proposal(ActionType.FINISH),
        ]
    )
    executor = FakeToolExecutor()
    loop = AgentLoop(model, executor, _context())

    waiting = loop.run()
    assert waiting.status == AgentLoopStatus.WAITING_HUMAN
    assert len(executor.calls) == 1
    assert waiting.human_tasks == [human]

    finished = loop.resume(human_response={"approved": True})
    assert finished.status == AgentLoopStatus.COMPLETED
    assert len(executor.calls) == 2
    assert finished.last_completed_action == "call_tool:call-2"
    assert [context.run_id for context in model.contexts] == [RUN_ID] * 4


def test_token_budget_pauses_before_next_model_action() -> None:
    model = FakeModel(
        [
            _proposal(ActionType.CALL_TOOL, call_id="call-1"),
            _proposal(ActionType.FINISH),
        ]
    )
    executor = FakeToolExecutor()
    result = AgentLoop(
        model,
        executor,
        _context(budget={"max_tokens": 1, "max_steps": 10}),
        model_token_cost=1,
    ).run()

    assert result.status == AgentLoopStatus.WAITING_BUDGET
    assert len(executor.calls) == 1
    assert result.budget.remaining_tokens == 0


def test_duplicate_tool_call_is_rejected_before_executor() -> None:
    model = FakeModel(
        [
            _proposal(ActionType.CALL_TOOL, call_id="call-1"),
            _proposal(ActionType.CALL_TOOL, call_id="call-1"),
        ]
    )
    executor = FakeToolExecutor()
    result = AgentLoop(model, executor, _context()).run()

    assert result.status == AgentLoopStatus.BLOCKED
    assert result.reason == "duplicate_tool_call"
    assert len(executor.calls) == 1


def test_compaction_persists_only_typed_checkpoint_and_drops_raw_messages() -> None:
    checkpoints: list[dict[str, Any]] = []
    model = FakeModel([_proposal(ActionType.COMPACT_CONTEXT), _proposal(ActionType.FINISH)])
    loop = AgentLoop(
        model,
        FakeToolExecutor(),
        _context(),
        checkpoint_writer=checkpoints.append,
    )

    result = loop.run()

    assert result.status == AgentLoopStatus.COMPLETED
    assert len(checkpoints) == 1
    checkpoint = checkpoints[0]
    assert set(checkpoint) == {
        "run_id",
        "stage",
        "objective",
        "unresolved_gaps",
        "admitted_refs",
        "decisions",
        "failure_summaries",
        "latest_checkpoint",
    }
    assert "raw_model_messages" not in repr(checkpoint)
    assert result.compacted_context is not None


def test_budget_ledger_enforces_steps_tokens_and_wall_clock() -> None:
    ledger = BudgetLedger(max_steps=2, max_tokens=3, max_wall_seconds=10)
    ledger.reserve_step(1)
    ledger.charge_tokens(2)
    assert ledger.remaining_steps == 1
    assert ledger.remaining_tokens == 1
    with pytest.raises(RuntimeError, match="token budget"):
        ledger.charge_tokens(2)


@dataclass
class _Clock:
    value: float = 0.0

    def __call__(self) -> float:
        return self.value


def test_wall_clock_budget_pauses_before_model_call() -> None:
    clock = _Clock(value=10.0)
    model = FakeModel([_proposal(ActionType.FINISH)])
    result = AgentLoop(
        model,
        FakeToolExecutor(),
        _context(),
        max_wall_seconds=1,
        clock=clock,
    ).run()

    assert result.status == AgentLoopStatus.WAITING_BUDGET
    assert model.contexts == []


def test_tool_permission_failure_enters_waiting_permission_without_retrying_tool() -> None:
    model = FakeModel([_proposal(ActionType.CALL_TOOL, call_id="call-1")])
    executor = FakeToolExecutor(statuses=["waiting_permission"])

    result = AgentLoop(model, executor, _context()).run()

    assert result.status == AgentLoopStatus.WAITING_PERMISSION
    assert result.reason == "permission_denied"
    assert len(executor.calls) == 1


def test_spawn_task_enters_waiting_subagent_and_resume_continues() -> None:
    model = FakeModel([_proposal(ActionType.SPAWN_TASK), _proposal(ActionType.FINISH)])
    loop = AgentLoop(model, FakeToolExecutor(), _context())

    waiting = loop.run()
    assert waiting.status == AgentLoopStatus.WAITING_SUBAGENT

    finished = loop.resume(subagent_result={"task_id": "child-1", "status": "completed"})
    assert finished.status == AgentLoopStatus.COMPLETED
