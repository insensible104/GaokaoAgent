"""Bounded model/tool loop with typed pause and resume states."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from enum import StrEnum
from typing import Any, Protocol

from .async_runner import AsyncAgentRunner
from .budget import BudgetLedger
from .contracts import (
    ActionProposal,
    ActionType,
    AgentLoopCheckpoint,
    ContextProjection,
    ToolCall,
    ToolResult,
)
from .domain import HumanTask
from .runner import AgentRunner


class ModelPort(Protocol):
    """The only model boundary: bounded projection in, typed proposal out."""

    def propose(self, context: ContextProjection) -> ActionProposal:
        """Return one typed action for the bounded projection."""
        ...


class ToolExecutorPort(Protocol):
    """The narrow executor boundary used by call_tool."""

    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        ...


class AgentLoopStatus(StrEnum):
    """Observable running, terminal, and waiting loop states."""

    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    BLOCKED = "blocked"
    FAILED = "failed"
    WAITING_HUMAN = "waiting_human"
    WAITING_PERMISSION = "waiting_permission"
    WAITING_SUBAGENT = "waiting_subagent"
    WAITING_BUDGET = "waiting_budget"


class AgentLoopResult:
    """Inspectable loop state returned at every terminal or waiting boundary."""

    def __init__(
        self,
        *,
        status: AgentLoopStatus,
        reason: str | None,
        budget: BudgetLedger,
        human_tasks: list[HumanTask],
        last_completed_action: str | None = None,
        compacted_context: ContextProjection | None = None,
    ) -> None:
        """Create a result snapshot without retaining raw model messages."""
        self.status = status
        self.reason = reason
        self.budget = budget
        self.human_tasks = list(human_tasks)
        self.last_completed_action = last_completed_action
        self.compacted_context = compacted_context


class AgentLoop:
    """Run finite model proposals while enforcing runtime policy in code."""

    _KNOWN_ACTIONS = frozenset(action.value for action in ActionType)

    def __init__(
        self,
        model: ModelPort,
        tool_executor: ToolExecutorPort,
        context: ContextProjection,
        *,
        checkpoint_writer: Callable[[dict[str, Any]], Any] | None = None,
        model_token_cost: int | float = 1,
        max_wall_seconds: float | None = None,
        max_steps: int | None = None,
        max_repeated_calls: int | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Create a loop with hard budgets and no raw event-log state."""
        self.model = model
        self.tool_executor = tool_executor
        self.runner = AgentRunner(model, tool_executor)
        self.async_runner = AsyncAgentRunner(model, tool_executor)
        self.context = context
        self.checkpoint_writer = checkpoint_writer
        self.model_token_cost = model_token_cost
        self.clock = clock or time.monotonic
        budget = context.budget if isinstance(context.budget, dict) else {}
        self.ledger = BudgetLedger(
            max_steps=max_steps if max_steps is not None else _as_int(budget.get("max_steps"), 100),
            max_tokens=_as_number(budget.get("max_tokens")),
            max_wall_seconds=(
                max_wall_seconds
                if max_wall_seconds is not None
                else _as_number(budget.get("max_wall_seconds"))
            ),
            max_repeated_calls=(
                max_repeated_calls
                if max_repeated_calls is not None
                else _as_int(budget.get("max_repeated_calls"), None)
            ),
            clock=self.clock,
            started_at=0.0 if clock is not None else None,
        )
        self._status = AgentLoopStatus.RUNNING
        self._reason: str | None = None
        self._human_tasks: list[HumanTask] = []
        self._last_completed_action: str | None = None
        self._compacted_context: ContextProjection | None = None
        self._pending_proposal: ActionProposal | None = None
        self._seen_calls: set[str] = set()

    def snapshot(self) -> dict[str, Any]:
        """Return a validated, JSON-safe state envelope for process recovery."""
        checkpoint = AgentLoopCheckpoint(
            status=self._status.value,
            reason=self._reason,
            context=self.context,
            budget=self.ledger.snapshot(),
            human_tasks=self._human_tasks,
            pending_proposal=self._pending_proposal,
            last_completed_action=self._last_completed_action,
            compacted_context=self._compacted_context,
            seen_calls=sorted(self._seen_calls),
            model_token_cost=self.model_token_cost,
        )
        return checkpoint.model_dump(mode="json")

    @classmethod
    def from_snapshot(
        cls,
        snapshot: Mapping[str, Any],
        *,
        model: ModelPort,
        tool_executor: ToolExecutorPort,
        checkpoint_writer: Callable[[dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] | None = None,
    ) -> "AgentLoop":
        """Rehydrate an AgentLoop while keeping model and tools process-local."""
        checkpoint = AgentLoopCheckpoint.model_validate(snapshot)
        try:
            status = AgentLoopStatus(checkpoint.status)
        except ValueError as error:
            raise ValueError(f"unknown agent loop status: {checkpoint.status}") from error

        loop = cls(
            model,
            tool_executor,
            checkpoint.context,
            checkpoint_writer=checkpoint_writer,
            model_token_cost=checkpoint.model_token_cost,
            clock=clock,
        )
        loop.ledger = BudgetLedger.from_snapshot(checkpoint.budget, clock=loop.clock)
        loop._status = status
        loop._reason = checkpoint.reason
        loop._human_tasks = list(checkpoint.human_tasks)
        loop._pending_proposal = checkpoint.pending_proposal
        loop._last_completed_action = checkpoint.last_completed_action
        loop._compacted_context = checkpoint.compacted_context
        loop._seen_calls = set(checkpoint.seen_calls)
        return loop

    def run(self) -> AgentLoopResult:
        """Run until completion, failure, or an explicit waiting boundary."""
        if self._status in {
            AgentLoopStatus.COMPLETED,
            AgentLoopStatus.STOPPED,
            AgentLoopStatus.BLOCKED,
            AgentLoopStatus.FAILED,
        }:
            return self._result()
        while self._status == AgentLoopStatus.RUNNING:
            try:
                self.ledger.check_wall_clock()
                self.ledger.reserve_step()
                self.ledger.charge_tokens(self.model_token_cost)
            except RuntimeError as exc:
                self._pause_budget(str(exc))
                break
            try:
                proposal = self.runner.propose(self.context)
            except Exception as exc:
                self._status = AgentLoopStatus.FAILED
                self._reason = f"model_error: {exc}"
                break
            if not isinstance(proposal, ActionProposal):
                self._status = AgentLoopStatus.BLOCKED
                self._reason = "invalid_proposal"
                break
            self._process_proposal(proposal)
        return self._result()

    def resume(
        self,
        *,
        human_response: Mapping[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: Mapping[str, Any] | None = None,
        budget: Mapping[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Supply an external response or budget grant and continue the loop."""
        if self._status == AgentLoopStatus.WAITING_HUMAN:
            if human_response is None:
                return self._result()
            task = self._human_tasks[-1]
            self._human_tasks[-1] = task.model_copy(update={"response": dict(human_response), "status": "resolved"})
            self._status = AgentLoopStatus.RUNNING
        elif self._status == AgentLoopStatus.WAITING_PERMISSION:
            if not permission_granted:
                return self._result()
            self._status = AgentLoopStatus.RUNNING
            self._resume_pending_tool()
        elif self._status == AgentLoopStatus.WAITING_SUBAGENT:
            if subagent_result is None:
                return self._result()
            self._last_completed_action = "spawn_task"
            self._pending_proposal = None
            self._status = AgentLoopStatus.RUNNING
        elif self._status == AgentLoopStatus.WAITING_BUDGET:
            if budget is None:
                return self._result()
            self.ledger.extend(
                max_steps=_as_int(budget.get("max_steps"), None),
                max_tokens=_as_number(budget.get("max_tokens")),
            )
            self._status = AgentLoopStatus.RUNNING
        return self.run()

    async def arun(self) -> AgentLoopResult:
        """Run the same bounded state machine without blocking the event loop."""
        if self._status in {
            AgentLoopStatus.COMPLETED,
            AgentLoopStatus.STOPPED,
            AgentLoopStatus.BLOCKED,
            AgentLoopStatus.FAILED,
        }:
            return self._result()
        while self._status == AgentLoopStatus.RUNNING:
            try:
                self.ledger.check_wall_clock()
                self.ledger.reserve_step()
                self.ledger.charge_tokens(self.model_token_cost)
            except RuntimeError as exc:
                self._pause_budget(str(exc))
                break
            try:
                proposal = await self.async_runner.propose(self.context)
            except Exception as exc:
                self._status = AgentLoopStatus.FAILED
                self._reason = f"model_error: {exc}"
                break
            if not isinstance(proposal, ActionProposal):
                self._status = AgentLoopStatus.BLOCKED
                self._reason = "invalid_proposal"
                break
            await self._aprocess_proposal(proposal)
        return self._result()

    async def aresume(
        self,
        *,
        human_response: Mapping[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: Mapping[str, Any] | None = None,
        budget: Mapping[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Resume a waiting loop through async model/tool ports."""
        if self._status == AgentLoopStatus.WAITING_HUMAN:
            if human_response is None:
                return self._result()
            task = self._human_tasks[-1]
            self._human_tasks[-1] = task.model_copy(update={"response": dict(human_response), "status": "resolved"})
            self._status = AgentLoopStatus.RUNNING
        elif self._status == AgentLoopStatus.WAITING_PERMISSION:
            if not permission_granted:
                return self._result()
            self._status = AgentLoopStatus.RUNNING
            await self._aresume_pending_tool()
        elif self._status == AgentLoopStatus.WAITING_SUBAGENT:
            if subagent_result is None:
                return self._result()
            self._last_completed_action = "spawn_task"
            self._pending_proposal = None
            self._status = AgentLoopStatus.RUNNING
        elif self._status == AgentLoopStatus.WAITING_BUDGET:
            if budget is None:
                return self._result()
            self.ledger.extend(
                max_steps=_as_int(budget.get("max_steps"), None),
                max_tokens=_as_number(budget.get("max_tokens")),
            )
            self._status = AgentLoopStatus.RUNNING
        return await self.arun()

    async def _aprocess_proposal(self, proposal: ActionProposal) -> None:
        action = proposal.action.value
        if action not in self._KNOWN_ACTIONS or action not in self.context.allowed_actions:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "disallowed_action"
            return
        if action == ActionType.CALL_TOOL.value:
            await self._aexecute_tool(proposal)
        elif action == ActionType.ASK_HUMAN.value:
            self._human_tasks.append(proposal.human_task)  # type: ignore[arg-type]
            self._status = AgentLoopStatus.WAITING_HUMAN
            self._reason = "human_response_required"
        elif action == ActionType.SPAWN_TASK.value:
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_SUBAGENT
            self._reason = "subagent_result_required"
        elif action == ActionType.COMPACT_CONTEXT.value:
            self._compact()
        elif action == ActionType.FINISH.value:
            self._status = AgentLoopStatus.COMPLETED
            self._reason = "finished"
        elif action == ActionType.STOP.value:
            self._status = AgentLoopStatus.STOPPED
            self._reason = "stopped"

    async def _aexecute_tool(self, proposal: ActionProposal) -> None:
        call = proposal.tool_call
        if call is None:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "missing_tool_call"
            return
        fingerprint = _call_fingerprint(call)
        if fingerprint in self._seen_calls and self._pending_proposal is not proposal:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "duplicate_tool_call"
            return
        try:
            self.ledger.reserve_call(fingerprint)
        except RuntimeError:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "repeated_call_limit"
            return
        self._seen_calls.add(fingerprint)
        self._checkpoint_before_tool(proposal)
        result = await self.async_runner.execute_tool(call, self.context)
        if result.error_class == "permission_denied":
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_PERMISSION
            self._reason = result.error_class
            return
        if result.error_class == "budget_exceeded":
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_BUDGET
            self._reason = result.error_class
            return
        if str(result.status) in {"succeeded", "cached"}:
            self._last_completed_action = f"call_tool:{call.call_id}"
            self._pending_proposal = None
            return
        self._pending_proposal = None
        self._status = AgentLoopStatus.FAILED
        self._reason = result.error_class or str(result.status)

    async def _aresume_pending_tool(self) -> None:
        proposal = self._pending_proposal
        if proposal is None:
            return
        self._pending_proposal = None
        result = await self.async_runner.execute_tool(proposal.tool_call, self.context)  # type: ignore[arg-type]
        if result.error_class is None and str(result.status) in {"succeeded", "cached"}:
            self._last_completed_action = f"call_tool:{proposal.tool_call.call_id}"  # type: ignore[union-attr]
            return
        self._status = AgentLoopStatus.WAITING_PERMISSION if result.error_class == "permission_denied" else AgentLoopStatus.WAITING_BUDGET
        self._reason = result.error_class or str(result.status)
        self._pending_proposal = proposal

    def _process_proposal(self, proposal: ActionProposal) -> None:
        action = proposal.action.value
        if action not in self._KNOWN_ACTIONS or action not in self.context.allowed_actions:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "disallowed_action"
            return
        if action == ActionType.CALL_TOOL.value:
            self._execute_tool(proposal)
        elif action == ActionType.ASK_HUMAN.value:
            self._human_tasks.append(proposal.human_task)  # type: ignore[arg-type]
            self._status = AgentLoopStatus.WAITING_HUMAN
            self._reason = "human_response_required"
        elif action == ActionType.SPAWN_TASK.value:
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_SUBAGENT
            self._reason = "subagent_result_required"
        elif action == ActionType.COMPACT_CONTEXT.value:
            self._compact()
        elif action == ActionType.FINISH.value:
            self._status = AgentLoopStatus.COMPLETED
            self._reason = "finished"
        elif action == ActionType.STOP.value:
            self._status = AgentLoopStatus.STOPPED
            self._reason = "stopped"

    def _execute_tool(self, proposal: ActionProposal) -> None:
        call = proposal.tool_call
        if call is None:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "missing_tool_call"
            return
        fingerprint = _call_fingerprint(call)
        if fingerprint in self._seen_calls and self._pending_proposal is not proposal:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "duplicate_tool_call"
            return
        try:
            self.ledger.reserve_call(fingerprint)
        except RuntimeError:
            self._status = AgentLoopStatus.BLOCKED
            self._reason = "repeated_call_limit"
            return
        self._seen_calls.add(fingerprint)
        self._checkpoint_before_tool(proposal)
        result = self.runner.execute_tool(call, self.context)
        if result.error_class == "permission_denied":
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_PERMISSION
            self._reason = result.error_class
            return
        if result.error_class == "budget_exceeded":
            self._pending_proposal = proposal
            self._status = AgentLoopStatus.WAITING_BUDGET
            self._reason = result.error_class
            return
        if str(result.status) in {"succeeded", "cached"}:
            self._last_completed_action = f"call_tool:{call.call_id}"
            self._pending_proposal = None
            return
        self._pending_proposal = None
        self._status = AgentLoopStatus.FAILED
        self._reason = result.error_class or str(result.status)

    def _resume_pending_tool(self) -> None:
        proposal = self._pending_proposal
        if proposal is None:
            return
        self._pending_proposal = None
        result = self.runner.execute_tool(proposal.tool_call, self.context)  # type: ignore[arg-type]
        if result.error_class is None and str(result.status) in {"succeeded", "cached"}:
            self._last_completed_action = f"call_tool:{proposal.tool_call.call_id}"  # type: ignore[union-attr]
            return
        self._status = AgentLoopStatus.WAITING_PERMISSION if result.error_class == "permission_denied" else AgentLoopStatus.WAITING_BUDGET
        self._reason = result.error_class or str(result.status)
        self._pending_proposal = proposal

    def _checkpoint_before_tool(self, proposal: ActionProposal) -> None:
        """Persist a replayable intent before invoking a side-effecting tool."""
        self._pending_proposal = proposal
        if self.checkpoint_writer is not None:
            self.checkpoint_writer(self.snapshot())

    def _compact(self) -> None:
        facts = self.context.facts if isinstance(self.context.facts, dict) else {}
        checkpoint = {
            "run_id": self.context.run_id,
            "stage": self.context.stage,
            "objective": self.context.objective,
            "unresolved_gaps": list(_safe_list(facts.get("unresolved_gaps"))),
            "admitted_refs": list(self.context.evidence_refs),
            "decisions": list(_safe_list(facts.get("decisions"))),
            "failure_summaries": list(self.context.failures),
            "latest_checkpoint": self._last_completed_action,
        }
        self._compacted_context = self.context.model_copy(deep=True, update={"facts": {}})
        if self.checkpoint_writer is not None:
            self.checkpoint_writer(checkpoint)

    def _pause_budget(self, reason: str) -> None:
        self._status = AgentLoopStatus.WAITING_BUDGET
        self._reason = reason.replace(" exhausted", "")

    def _result(self) -> AgentLoopResult:
        return AgentLoopResult(
            status=self._status,
            reason=self._reason,
            budget=self.ledger,
            human_tasks=self._human_tasks,
            last_completed_action=self._last_completed_action,
            compacted_context=self._compacted_context,
        )


def _call_fingerprint(call: ToolCall) -> str:
    payload = {
        "tool_name": call.tool_name,
        "tool_version": call.tool_version,
        "arguments": call.arguments,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _as_number(value: Any) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _as_int(value: Any, default: int | None) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _safe_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else []


__all__ = ["AgentLoop", "AgentLoopResult", "AgentLoopStatus", "ModelPort"]
