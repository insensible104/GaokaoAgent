"""Durable orchestration for the generic bounded AgentLoop."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .agent_loop import (
    AgentLoop,
    AgentLoopResult,
    AgentLoopStatus,
    ModelPort,
    ToolExecutorPort,
)
from .contracts import ContextProjection
from .domain import EventType
from .store import CheckpointRecord, SQLiteStore

EventWriter = Callable[[EventType, dict[str, Any], str], Any]


class DurableAgentSession:
    """Persist AgentLoop state and lifecycle facts at every pause boundary."""

    _WAITING_STATES = frozenset(
        {
            AgentLoopStatus.WAITING_HUMAN,
            AgentLoopStatus.WAITING_PERMISSION,
            AgentLoopStatus.WAITING_SUBAGENT,
            AgentLoopStatus.WAITING_BUDGET,
        }
    )

    def __init__(
        self,
        store: SQLiteStore,
        *,
        run_id: str,
        stage: str,
        attempt_no: int,
        model: ModelPort,
        tool_executor: ToolExecutorPort,
        context: ContextProjection,
        actor: str = "agent_runtime",
        event_writer: EventWriter | None = None,
        model_token_cost: int | float = 1,
        max_wall_seconds: float | None = None,
        max_steps: int | None = None,
        max_repeated_calls: int | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        """Create one process-independent session for a Run and stage."""
        if context.run_id != run_id:
            raise ValueError("context.run_id must match the durable session run_id")
        if context.stage != stage:
            raise ValueError("context.stage must match the durable session stage")
        if attempt_no < 1:
            raise ValueError("attempt_no must be positive")
        self.store = store
        self.run_id = run_id
        self.stage = stage
        self.attempt_no = attempt_no
        self.model = model
        self.tool_executor = tool_executor
        self.context = context
        self.actor = actor
        self.event_writer = event_writer
        self.model_token_cost = model_token_cost
        self.max_wall_seconds = max_wall_seconds
        self.max_steps = max_steps
        self.max_repeated_calls = max_repeated_calls
        self.clock = clock
        self.last_checkpoint: CheckpointRecord | None = None

    def resume(
        self,
        *,
        human_response: Mapping[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: Mapping[str, Any] | None = None,
        budget: Mapping[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Resume the latest durable pause with one external response."""
        return self.run(
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
            budget=budget,
        )

    def run(
        self,
        *,
        human_response: Mapping[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: Mapping[str, Any] | None = None,
        budget: Mapping[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Run once, persist the resulting state, and emit lifecycle facts."""
        loop, should_resume, before, before_status, before_steps = self._prepare(
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
            budget=budget,
        )
        result = (
            loop.resume(
                human_response=human_response,
                permission_granted=permission_granted,
                subagent_result=subagent_result,
                budget=budget,
            )
            if should_resume
            else loop.run()
        )
        return self._finish(
            loop,
            result,
            before_status=before_status,
            before_steps=before_steps,
            before_snapshot=before,
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
        )

    async def arun(
        self,
        *,
        human_response: Mapping[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: Mapping[str, Any] | None = None,
        budget: Mapping[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Run the durable session through the non-blocking AgentLoop path."""
        loop, should_resume, before, before_status, before_steps = self._prepare(
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
            budget=budget,
        )
        result = (
            await loop.aresume(
                human_response=human_response,
                permission_granted=permission_granted,
                subagent_result=subagent_result,
                budget=budget,
            )
            if should_resume
            else await loop.arun()
        )
        return self._finish(
            loop,
            result,
            before_status=before_status,
            before_steps=before_steps,
            before_snapshot=before,
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
        )

    def _prepare(
        self,
        *,
        human_response: Mapping[str, Any] | None,
        permission_granted: bool,
        subagent_result: Mapping[str, Any] | None,
        budget: Mapping[str, int | float] | None,
    ) -> tuple[AgentLoop, bool, dict[str, Any], AgentLoopStatus, int]:
        loop, loaded = self._load_or_create()
        before = loop.snapshot()
        before_status = AgentLoopStatus(before["status"])
        before_steps = int(before["budget"]["steps"])
        resume_signal = self._resume_signal(
            before_status,
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
            budget=budget,
        )
        should_resume = loaded and resume_signal

        if not loaded or should_resume:
            self._emit(
                EventType.CONTEXT_BUILT,
                self._context_summary(loop.context),
                f"context-built:{before_steps}",
            )
        if should_resume:
            self._emit(
                EventType.RUN_RESUMED,
                {
                    "stage": self.stage,
                    "attempt": self.attempt_no,
                    "previous_status": before_status.value,
                    "reason": "agent_session_resume",
                },
                f"resumed:{before_steps}:{before_status.value}",
            )
            if permission_granted and before_status is AgentLoopStatus.WAITING_PERMISSION:
                call_id = _pending_call_id(before)
                self._emit(
                    EventType.TOOL_PERMISSION_DECIDED,
                    {"call_id": call_id, "decision": "allow", "stage": self.stage},
                    f"permission-decided:{call_id}:{before_steps}",
                )
        return loop, should_resume, before, before_status, before_steps

    def _finish(
        self,
        loop: AgentLoop,
        result: AgentLoopResult,
        *,
        before_status: AgentLoopStatus,
        before_steps: int,
        before_snapshot: Mapping[str, Any],
        human_response: Mapping[str, Any] | None,
        permission_granted: bool,
        subagent_result: Mapping[str, Any] | None,
    ) -> AgentLoopResult:
        self.last_checkpoint = self._persist(loop, result)
        self._emit_resume_facts(
            result,
            before_status=before_status,
            before_steps=before_steps,
            before_snapshot=before_snapshot,
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
        )
        return result

    def _load_or_create(self) -> tuple[AgentLoop, bool]:
        checkpoint = self.store.get_checkpoint(self.run_id, self.stage)
        if checkpoint is not None:
            output = checkpoint.output
            if output.get("kind") != "agent_loop" or not isinstance(output.get("snapshot"), Mapping):
                raise ValueError(f"checkpoint is not an agent_loop checkpoint: {self.run_id}/{self.stage}")
            loop = AgentLoop.from_snapshot(
                output["snapshot"],
                model=self.model,
                tool_executor=self.tool_executor,
                clock=self.clock,
            )
            loop.checkpoint_writer = lambda _checkpoint: self._persist_compaction(loop)
            return loop, True
        loop = AgentLoop(
            self.model,
            self.tool_executor,
            self.context,
            model_token_cost=self.model_token_cost,
            max_wall_seconds=self.max_wall_seconds,
            max_steps=self.max_steps,
            max_repeated_calls=self.max_repeated_calls,
            clock=self.clock,
        )
        loop.checkpoint_writer = lambda _checkpoint: self._persist_compaction(loop)
        return loop, False

    def _persist_compaction(self, loop: AgentLoop) -> None:
        """Persist a compacted projection before the loop takes another step."""
        snapshot = loop.snapshot()
        self.last_checkpoint = self.store.put_checkpoint(
            self.run_id,
            self.stage,
            self.attempt_no,
            {
                "kind": "agent_loop",
                "schema_version": "1.0.0",
                "snapshot": snapshot,
            },
            status=snapshot["status"],
        )

    def _persist(self, loop: AgentLoop, result: AgentLoopResult) -> CheckpointRecord:
        for task in result.human_tasks:
            self.store.put_human_task(task)
        return self.store.put_checkpoint(
            self.run_id,
            self.stage,
            self.attempt_no,
            {
                "kind": "agent_loop",
                "schema_version": "1.0.0",
                "snapshot": loop.snapshot(),
            },
            status=result.status.value,
        )

    def _emit_resume_facts(
        self,
        result: AgentLoopResult,
        *,
        before_status: AgentLoopStatus,
        before_steps: int,
        before_snapshot: Mapping[str, Any],
        human_response: Mapping[str, Any] | None,
        permission_granted: bool,
        subagent_result: Mapping[str, Any] | None,
    ) -> None:
        current_steps = result.budget.steps
        if human_response is not None and before_status is AgentLoopStatus.WAITING_HUMAN:
            task = next(
                (
                    item
                    for item in reversed(result.human_tasks)
                    if item.status == "resolved" and item.response == dict(human_response)
                ),
                None,
            )
            if task is not None:
                self._emit(
                    EventType.HUMAN_RESPONDED,
                    {"task": task.model_dump(mode="json")},
                    f"human-responded:{task.task_id}:{before_steps}",
                )
        if subagent_result is not None and before_status is AgentLoopStatus.WAITING_SUBAGENT:
            self._emit(
                EventType.AGENT_MESSAGE_CREATED,
                {"stage": self.stage, "result_keys": sorted(subagent_result)},
                f"subagent-result:{before_steps}",
            )

        if result.compacted_context is not None:
            self._emit(
                EventType.CONTEXT_COMPACTED,
                {
                    "stage": self.stage,
                    "attempt": self.attempt_no,
                    "steps": current_steps,
                    "admitted_ref_count": len(result.compacted_context.evidence_refs),
                    "failure_count": len(result.compacted_context.failures),
                },
                f"context-compacted:{current_steps}",
            )

        if result.status is AgentLoopStatus.WAITING_HUMAN:
            for task in result.human_tasks:
                if task.status == "open":
                    self._emit(
                        EventType.HUMAN_REQUESTED,
                        {"task": task.model_dump(mode="json")},
                        f"human-requested:{task.task_id}",
                    )
        elif result.status is AgentLoopStatus.WAITING_PERMISSION:
            call_id = _pending_call_id(self._checkpoint_snapshot())
            self._emit(
                EventType.TOOL_PERMISSION_REQUESTED,
                {"call_id": call_id, "stage": self.stage, "reason": result.reason},
                f"permission-requested:{call_id}:{current_steps}",
            )
        elif result.status is AgentLoopStatus.WAITING_SUBAGENT:
            self._emit(
                EventType.AGENT_SPAWNED,
                {"stage": self.stage, "attempt": self.attempt_no, "reason": result.reason},
                f"agent-spawned:{current_steps}",
            )

        if result.status in self._WAITING_STATES:
            self._emit(
                EventType.RUN_PAUSED,
                {
                    "stage": self.stage,
                    "attempt": self.attempt_no,
                    "status": result.status.value,
                    "reason": result.reason,
                    "steps": current_steps,
                },
                f"paused:{current_steps}:{result.status.value}",
            )
        elif result.status in {
            AgentLoopStatus.COMPLETED,
            AgentLoopStatus.STOPPED,
            AgentLoopStatus.BLOCKED,
            AgentLoopStatus.FAILED,
        }:
            self._emit(
                EventType.AGENT_COMPLETED,
                {
                    "stage": self.stage,
                    "attempt": self.attempt_no,
                    "status": result.status.value,
                    "reason": result.reason,
                    "steps": current_steps,
                },
                f"agent-completed:{current_steps}:{result.status.value}",
            )

    def _checkpoint_snapshot(self) -> dict[str, Any]:
        if self.last_checkpoint is None:
            return {}
        snapshot = self.last_checkpoint.output.get("snapshot")
        return dict(snapshot) if isinstance(snapshot, Mapping) else {}

    def _context_summary(self, context: ContextProjection) -> dict[str, Any]:
        budget = context.budget if isinstance(context.budget, dict) else {}
        return {
            "stage": self.stage,
            "attempt": self.attempt_no,
            "objective": context.objective,
            "evidence_ref_count": len(context.evidence_refs),
            "claim_count": len(context.claims),
            "failure_count": len(context.failures),
            "memory_ref_count": len(context.memory_refs),
            "allowed_actions": list(context.allowed_actions),
            "budget": {
                key: budget[key]
                for key in ("max_steps", "max_tokens", "max_wall_seconds")
                if key in budget
            },
        }

    def _emit(self, event_type: EventType, payload: dict[str, Any], key: str) -> None:
        if self.event_writer is not None:
            self.event_writer(event_type, payload, f"agent-session:{self.stage}:{self.attempt_no}:{key}")

    @staticmethod
    def _resume_signal(
        status: AgentLoopStatus,
        *,
        human_response: Mapping[str, Any] | None,
        permission_granted: bool,
        subagent_result: Mapping[str, Any] | None,
        budget: Mapping[str, int | float] | None,
    ) -> bool:
        return (
            status is AgentLoopStatus.WAITING_HUMAN and human_response is not None
        ) or (
            status is AgentLoopStatus.WAITING_PERMISSION and permission_granted
        ) or (
            status is AgentLoopStatus.WAITING_SUBAGENT and subagent_result is not None
        ) or (
            status is AgentLoopStatus.WAITING_BUDGET and budget is not None
        )


def _pending_call_id(snapshot: Mapping[str, Any]) -> str | None:
    proposal = snapshot.get("pending_proposal")
    if not isinstance(proposal, Mapping):
        return None
    call = proposal.get("tool_call")
    if not isinstance(call, Mapping):
        return None
    value = call.get("call_id")
    return str(value) if value is not None else None


__all__ = ["DurableAgentSession", "EventWriter"]
