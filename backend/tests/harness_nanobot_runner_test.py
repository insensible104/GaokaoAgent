from __future__ import annotations

from pathfinder_harness.contracts import ActionProposal, ActionType, ContextProjection, ToolCall, ToolResult
from pathfinder_harness.runner import AgentRunner, RunnerEventType


class _Model:
    def propose(self, context: ContextProjection) -> ActionProposal:
        return ActionProposal(action=ActionType.FINISH, rationale="done")


class _Tools:
    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        return ToolResult(call_id=call.call_id, status="succeeded", provenance="fixture")


def _context() -> ContextProjection:
    return ContextProjection(
        run_id="run-runner",
        stage="quant",
        objective="runner smoke",
        allowed_actions=[item.value for item in ActionType],
    )


def test_runner_owns_model_and_tool_rounds_but_not_session_or_delivery() -> None:
    events: list[object] = []
    runner = AgentRunner(_Model(), _Tools(), event_sink=events.append)

    proposal = runner.propose(_context())
    assert proposal.action == ActionType.FINISH
    assert [event.event_type for event in events] == [RunnerEventType.PROPOSAL]
    assert events[0].run_id == "run-runner"


def test_runner_emits_typed_tool_result_without_mutating_domain_run_state() -> None:
    events: list[object] = []
    runner = AgentRunner(_Model(), _Tools(), event_sink=events.append)
    call = ToolCall(
        call_id="call-runner",
        tool_name="fixture.echo",
        tool_version="1",
        requested_by="agent:test",
        run_id="run-runner",
    )

    result = runner.execute_tool(call, _context())
    assert result.status == "succeeded"
    assert [event.event_type for event in events] == [RunnerEventType.TOOL_RESULT]
    assert events[0].call_id == "call-runner"
