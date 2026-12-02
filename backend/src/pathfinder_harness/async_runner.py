"""Async provider/tool runner for gateway and long-running agent turns."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from .contracts import ActionProposal, ContextProjection, ToolCall, ToolResult
from .runner import RunnerEvent, RunnerEventType


class AsyncModelPort(Protocol):
    """Sync or async provider contract accepted by the async runner."""

    def propose(self, context: ContextProjection) -> ActionProposal | Awaitable[ActionProposal]:
        ...


class AsyncToolExecutorPort(Protocol):
    """Sync or async tool contract accepted by the async runner."""

    def execute(
        self,
        call: ToolCall,
        context: ContextProjection,
    ) -> ToolResult | Awaitable[ToolResult]:
        ...


class AsyncAgentRunner:
    """Own async provider/tool rounds without owning sessions or delivery."""

    def __init__(
        self,
        model: AsyncModelPort,
        tool_executor: AsyncToolExecutorPort,
        *,
        event_sink: Callable[[RunnerEvent], Any] | None = None,
    ) -> None:
        """Configure the async provider/tool boundary."""
        self.model = model
        self.tool_executor = tool_executor
        self.event_sink = event_sink

    async def propose(self, context: ContextProjection) -> ActionProposal:
        """Await one typed provider proposal, whether provider code is sync or async."""
        result = self.model.propose(context)
        proposal = await result if inspect.isawaitable(result) else result
        if not isinstance(proposal, ActionProposal):
            raise TypeError("async model returned an invalid ActionProposal")
        self._emit(RunnerEvent(RunnerEventType.PROPOSAL, run_id=context.run_id))
        return proposal

    async def execute_tool(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        """Await one typed tool result and emit only safe result metadata."""
        result = self.tool_executor.execute(call, context)
        tool_result = await result if inspect.isawaitable(result) else result
        if not isinstance(tool_result, ToolResult):
            raise TypeError("async tool returned an invalid ToolResult")
        self._emit(
            RunnerEvent(
                RunnerEventType.TOOL_RESULT,
                run_id=context.run_id,
                call_id=call.call_id,
                status=str(tool_result.status),
            )
        )
        return tool_result

    def _emit(self, event: RunnerEvent) -> None:
        if self.event_sink is not None:
            self.event_sink(event)


__all__ = ["AsyncAgentRunner", "AsyncModelPort", "AsyncToolExecutorPort"]
