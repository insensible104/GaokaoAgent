"""Provider/tool runner separated from session, delivery, and domain state."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from .contracts import ActionProposal, ContextProjection, ToolCall, ToolResult


class ModelPort(Protocol):
    """Provider boundary consumed by the runner."""

    def propose(self, context: ContextProjection) -> ActionProposal:
        ...


class ToolExecutorPort(Protocol):
    """Tool boundary consumed by the runner."""

    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        ...


class RunnerEventType(StrEnum):
    """Observable provider/tool events owned by the runner boundary."""

    PROPOSAL = "proposal"
    TOOL_RESULT = "tool_result"


@dataclass(frozen=True)
class RunnerEvent:
    """Secret-free event emitted for one provider or tool round."""

    event_type: RunnerEventType
    run_id: str
    call_id: str | None = None
    status: str | None = None


class AgentRunner:
    """Run provider and tool calls without owning sessions or delivery."""

    def __init__(
        self,
        model: ModelPort,
        tool_executor: ToolExecutorPort,
        *,
        event_sink: Callable[[RunnerEvent], Any] | None = None,
    ) -> None:
        """Configure the provider/tool boundary with an optional event sink."""
        self.model = model
        self.tool_executor = tool_executor
        self.event_sink = event_sink

    def propose(self, context: ContextProjection) -> ActionProposal:
        """Request one typed action from the configured model."""
        proposal = self.model.propose(context)
        if isinstance(proposal, ActionProposal):
            self._emit(RunnerEvent(RunnerEventType.PROPOSAL, run_id=context.run_id))
        return proposal

    def execute_tool(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        """Execute one typed tool call and emit only safe result metadata."""
        result = self.tool_executor.execute(call, context)
        self._emit(
            RunnerEvent(
                RunnerEventType.TOOL_RESULT,
                run_id=context.run_id,
                call_id=call.call_id,
                status=str(result.status),
            )
        )
        return result

    def _emit(self, event: RunnerEvent) -> None:
        if self.event_sink is not None:
            self.event_sink(event)


__all__ = ["AgentRunner", "RunnerEvent", "RunnerEventType"]
