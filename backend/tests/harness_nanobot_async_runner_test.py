from __future__ import annotations

import asyncio

from pathfinder_harness.contracts import ActionProposal, ActionType, ContextProjection, ToolCall, ToolResult
from pathfinder_harness.async_runner import AsyncAgentRunner


class _AsyncModel:
    async def propose(self, _: ContextProjection) -> ActionProposal:
        await asyncio.sleep(0)
        return ActionProposal(action=ActionType.FINISH, rationale="async done")


class _SyncModel:
    def propose(self, _: ContextProjection) -> ActionProposal:
        return ActionProposal(action=ActionType.FINISH, rationale="sync done")


class _AsyncTools:
    async def execute(self, call: ToolCall, _: ContextProjection) -> ToolResult:
        await asyncio.sleep(0)
        return ToolResult(call_id=call.call_id, status="succeeded", provenance="fixture")


def _context() -> ContextProjection:
    return ContextProjection(
        run_id="run-async",
        stage="quant",
        objective="async runner",
        allowed_actions=[item.value for item in ActionType],
    )


def test_async_runner_accepts_async_provider_and_keeps_runner_boundary() -> None:
    async def check() -> None:
        runner = AsyncAgentRunner(_AsyncModel(), _AsyncTools())
        proposal = await runner.propose(_context())
        assert proposal.action is ActionType.FINISH

    asyncio.run(check())


def test_async_runner_accepts_existing_sync_provider_contract() -> None:
    async def check() -> None:
        runner = AsyncAgentRunner(_SyncModel(), _AsyncTools())
        proposal = await runner.propose(_context())
        assert proposal.rationale == "sync done"

    asyncio.run(check())
