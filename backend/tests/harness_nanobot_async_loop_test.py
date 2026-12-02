from __future__ import annotations

import asyncio

from pathfinder_harness.agent_loop import AgentLoop, AgentLoopStatus
from pathfinder_harness.contracts import ActionProposal, ActionType, ContextProjection, ToolCall, ToolResult


class AsyncModel:
    def __init__(self) -> None:
        self.proposals = [
            ActionProposal(
                action=ActionType.CALL_TOOL,
                rationale="run the bounded tool",
                tool_call=ToolCall(
                    call_id="async-call-1",
                    tool_name="demo.echo",
                    tool_version="1",
                    arguments={"idempotency_key": "async-call-1"},
                    requested_by="agent:quant",
                    run_id="async-run",
                ),
            ),
            ActionProposal(action=ActionType.FINISH, rationale="done"),
        ]

    async def propose(self, _: ContextProjection) -> ActionProposal:
        await asyncio.sleep(0)
        return self.proposals.pop(0)


class AsyncTool:
    async def execute(self, call: ToolCall, _: ContextProjection) -> ToolResult:
        await asyncio.sleep(0)
        return ToolResult(
            call_id=call.call_id,
            status="succeeded",
            output={"ok": True},
            provenance="fixture",
        )


def test_async_agent_loop_runs_the_same_bounded_model_tool_state_machine() -> None:
    async def check() -> None:
        loop = AgentLoop(
            AsyncModel(),
            AsyncTool(),
            ContextProjection(
                run_id="async-run",
                stage="quant",
                objective="async loop",
                allowed_actions=[item.value for item in ActionType],
                budget={"max_steps": 4, "max_tokens": 4},
            ),
        )

        result = await loop.arun()

        assert result.status is AgentLoopStatus.COMPLETED
        assert result.last_completed_action == "call_tool:async-call-1"

    asyncio.run(check())
