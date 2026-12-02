"""Deterministic Harness runtime independent of API and legacy LangGraph."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Sequence
from typing import Any
from uuid import uuid4

from .adapters.model_adapter import ChatMessage, ModelProposal, ModelRequest
from .agent_loop import AgentLoopResult, AgentLoopStatus, ModelPort, ToolExecutorPort
from .context import ContextBuilder
from .contracts import (
    ActionProposal,
    ActionType,
    AgentTask,
    ContextProjection,
    MemoryRecord,
    ToolCall,
    ToolResult,
)
from .domain import (
    Artifact,
    Case,
    Claim,
    Decision,
    EventType,
    Evidence,
    Gate,
    GateStatus,
    HumanTask,
    ReplayResult,
    Run,
    RunEvent,
    RunProjection,
    RunStatus,
    utc_now,
)
from .flows.evidence import (
    EvidenceFlowInput,
    EvidenceFlowResult,
    ReviewedEvidenceCardInput,
)
from .flows.recommendation_runtime import (
    RecommendationFlowInput,
    RecommendationFlowResult,
)
from .flows.registry import FlowRegistry, FlowSpec
from .memory import MemoryRecall, MemoryStore, Retriever
from .store import SQLiteStore
from .tasks import SQLiteTaskRepo, TaskManager


class HarnessError(Exception):
    """Base class for errors that become durable Run facts."""


class RetryableStageError(HarnessError):
    """A transient stage/provider failure that may be retried."""


class NonRetryableStageError(HarnessError):
    """A deterministic input or contract failure that must fail the Run."""


class CancellationRequested(HarnessError):
    """Cooperative cancellation signal for a stage implementation."""


class _GaokaoResearchModel:
    """Adapt one typed model proposal to the finite AgentLoop model port."""

    def __init__(self, adapter: Any, request: ModelRequest) -> None:
        self.adapter = adapter
        self.request = request
        self.proposal: ModelProposal | None = None

    def propose(self, context: ContextProjection) -> ActionProposal:
        del context
        if self.proposal is None:
            result = self.adapter.complete(self.request, ModelProposal)
            self.proposal = result.output
        return ActionProposal(
            action=ActionType.FINISH,
            rationale="typed ResearchWorker proposal captured by the bounded AgentLoop",
        )


class _GaokaoResearchToolExecutor:
    """Reject unexpected tool calls in the proposal-only Research stage."""

    def execute(self, call: ToolCall, context: ContextProjection) -> ToolResult:
        del call, context
        return ToolResult(
            call_id="unexpected-research-tool",
            status="failed",
            error_class="research_stage_tools_disabled",
            provenance="pathfinder.gaokao.research",
        )


class HarnessRuntime:
    """Own Run state transitions, event append, projection, and replay."""

    def __init__(
        self,
        store: SQLiteStore,
        worker_id: str = "pathfinder-worker",
        lease_seconds: float = 30,
        max_attempts: int = 3,
        model_adapter: Any | None = None,
        gaokao_pipeline: Any | None = None,
        evidence_flow: Any | None = None,
        recommendation_flow: Any | None = None,
        tool_executor: Any | None = None,
        flow_registry: FlowRegistry | None = None,
        memory_store: MemoryStore | None = None,
        task_manager: TaskManager | None = None,
    ) -> None:
        """Initialize the runtime and choose default or injected flow routes."""
        self.store = store
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.model_adapter = model_adapter
        self.gaokao_pipeline = gaokao_pipeline
        self.evidence_flow = evidence_flow
        self.recommendation_flow = recommendation_flow
        self.tool_executor = tool_executor
        self.flow_registry = flow_registry if flow_registry is not None else self._build_default_flow_registry()
        self.memory_store = memory_store
        self.task_manager = task_manager or TaskManager(SQLiteTaskRepo(store))
        self._active_cancel_events: dict[str, threading.Event] = {}
        self._active_cancel_events_lock = threading.RLock()

    def _build_default_flow_registry(self) -> FlowRegistry:
        """Keep the legacy route order while making dispatch replaceable."""

        def model_prepare(runtime, run, case, attempt_no):
            runtime._run_model_candidate_if_requested(run, case, attempt_no)

        return FlowRegistry(
            [
                FlowSpec(
                    route_id="gaokao_pipeline",
                    flow_id="gaokao_pipeline_v1",
                    flow_version="1.0.0",
                    stage="gaokao_pipeline",
                    matches=self._uses_gaokao_pipeline,
                    execute=lambda runtime, run, case, attempt_no, worker_id: runtime._execute_gaokao_pipeline(
                        run, case, attempt_no, worker_id
                    ),
                    resume_checkpoint=lambda runtime, run, output, attempt_no, worker_id: runtime._finalize_recommendation_checkpoint(
                        run, output, attempt_no, worker_id
                    ),
                ),
                FlowSpec(
                    route_id="recommendation",
                    flow_id="recommendation_flow_v1",
                    flow_version="1.0.0",
                    stage="recommendation",
                    matches=self._uses_recommendation_flow,
                    prepare=model_prepare,
                    execute=lambda runtime, run, case, attempt_no, worker_id: runtime._execute_recommendation_flow(
                        run, case, attempt_no, worker_id
                    ),
                    resume_checkpoint=lambda runtime, run, output, attempt_no, worker_id: runtime._finalize_recommendation_checkpoint(
                        run, output, attempt_no, worker_id
                    ),
                ),
                FlowSpec(
                    route_id="evidence",
                    flow_id="evidence_flow_v1",
                    flow_version="1.0.0",
                    stage="evidence_review",
                    matches=self._uses_evidence_flow,
                    prepare=model_prepare,
                    execute=lambda runtime, run, case, attempt_no, worker_id: runtime._execute_evidence_flow(
                        run, case, attempt_no, worker_id
                    ),
                    resume_checkpoint=lambda runtime, run, output, attempt_no, worker_id: runtime._resume_evidence_checkpoint(
                        run, output, attempt_no, worker_id
                    ),
                ),
                FlowSpec(
                    route_id="fixture_fallback",
                    flow_id="evidence_flow_v1",
                    flow_version="1.0.0",
                    stage="evidence_review",
                    matches=lambda case: True,
                    prepare=model_prepare,
                    execute=lambda runtime, run, case, attempt_no, worker_id: runtime._execute_default_flow(
                        run, case, attempt_no, worker_id
                    ),
                    resume_checkpoint=lambda runtime, run, output, attempt_no, worker_id: runtime._finalize_checkpoint(
                        run, output, attempt_no, worker_id
                    ),
                ),
            ]
        )

    def execute_tool(self, run: Run, call: ToolCall, context: ContextProjection) -> ToolResult:
        """Execute one tool through the Tool Plane and persist its durable fact.

        Runtime callers must use this boundary instead of invoking a registry
        handler directly. The typed result is retained in the ordered Run log,
        so replay and SSE can observe both success and failure.
        """
        if self.tool_executor is None:
            raise NonRetryableStageError("tool_executor_missing")
        result = self.tool_executor.execute(call, context)
        self._append_tool_result(run, call, result, key_prefix="tool-result")
        return result

    def execute_tool_batch(
        self,
        run: Run,
        calls: Sequence[ToolCall],
        context: ContextProjection,
        *,
        cancel_event: threading.Event | None = None,
    ) -> list[ToolResult]:
        """Execute a scheduled batch and persist results in model order.

        Only the concrete ToolExecutor exposes the registry and
        ``parallel_safe`` opt-in. This keeps generic domain runners from
        silently parallelizing an executor that has not adopted the contract.
        """
        if self.tool_executor is None:
            raise NonRetryableStageError("tool_executor_missing")
        if run.run_id != context.run_id:
            raise ValueError("run.run_id must match context.run_id")
        registry = getattr(self.tool_executor, "registry", None)
        if registry is None:
            raise NonRetryableStageError("tool_executor_scheduler_contract_missing")
        from .tools.scheduler import execute_tool_batches

        effective_cancel_event = cancel_event or self._active_cancel_event(run.run_id)
        results = execute_tool_batches(
            calls,
            registry,
            lambda call, call_context, parallel_safe: self.tool_executor.execute(
                call,
                call_context,
                cancel_event=effective_cancel_event,
                parallel_safe=parallel_safe,
            ),
            context,
            cancel_event=effective_cancel_event,
        )
        for call, result in zip(calls, results, strict=True):
            self._append_tool_result(run, call, result, key_prefix="tool-batch-result")
        return results

    def _append_tool_result(
        self,
        run: Run,
        call: ToolCall,
        result: ToolResult,
        *,
        key_prefix: str,
    ) -> None:
        """Persist one safe tool result without duplicating execution logic."""
        event_type = EventType.TOOL_SUCCEEDED if result.status in {"succeeded", "cached"} else EventType.TOOL_FAILED
        self._append(
            run,
            event_type,
            {
                "tool_call": call.model_dump(mode="json"),
                "tool_result": result.model_dump(mode="json"),
                "error_class": result.error_class,
            },
            "tool_runtime",
            f"{key_prefix}:{call.call_id}:{result.status}",
        )

    def create_case(self, case_id: str, scenario_id: str, inputs: dict[str, Any] | None = None) -> Case:
        """Create a frozen scenario Case."""
        case = Case(case_id=case_id, scenario_id=scenario_id, inputs=inputs or {})
        existing = self.store.get_case(case_id)
        if existing:
            return existing
        return self.store.create_case(case)

    def create_run(self, case_id: str) -> Run:
        """Create a pending Run and its first fact."""
        case = self.store.get_case(case_id)
        if not case:
            raise ValueError(f"Unknown Case: {case_id}")
        run = Run.new(case.case_id, case.scenario_id)
        flow = self.flow_registry.resolve_for_case(case)
        run = run.model_copy(update={"flow_id": flow.flow_id, "flow_version": flow.flow_version})
        self.store.create_run(run)
        self._append(run, EventType.RUN_CREATED, {"scenario_id": run.scenario_id}, "system", "run-created")
        return run

    def run_agent_session(
        self,
        run: Run,
        *,
        stage: str,
        attempt_no: int,
        model: ModelPort,
        tool_executor: ToolExecutorPort,
        context: ContextProjection,
        actor: str = "agent_runtime",
        model_token_cost: int | float = 1,
        max_wall_seconds: float | None = None,
        max_steps: int | None = None,
        max_repeated_calls: int | None = None,
        human_response: dict[str, Any] | None = None,
        permission_granted: bool = False,
        subagent_result: dict[str, Any] | None = None,
        budget: dict[str, int | float] | None = None,
    ) -> AgentLoopResult:
        """Run a generic durable AgentLoop through the Runtime event bridge."""
        from .agent_session import DurableAgentSession

        if run.run_id != context.run_id:
            raise ValueError("run.run_id must match context.run_id")

        session = DurableAgentSession(
            self.store,
            run_id=run.run_id,
            stage=stage,
            attempt_no=attempt_no,
            model=model,
            tool_executor=tool_executor,
            context=context,
            actor=actor,
            model_token_cost=model_token_cost,
            max_wall_seconds=max_wall_seconds,
            max_steps=max_steps,
            max_repeated_calls=max_repeated_calls,
            event_writer=lambda event_type, payload, key: self._append(
                run,
                event_type,
                payload,
                actor,
                key,
            ),
        )
        return session.run(
            human_response=human_response,
            permission_granted=permission_granted,
            subagent_result=subagent_result,
            budget=budget,
        )

    def build_agent_context(
        self,
        run_id: str,
        *,
        allowed_actions: Sequence[str],
        budget: dict[str, int | float] | float | None = None,
        memory_limit: int = 20,
        case_id: str | None = None,
        session_id: str | None = None,
    ) -> ContextProjection:
        """Build bounded context from the Run projection, events, and safe memory refs."""
        projection = self.get_projection(run_id)
        memory_refs: list[str] = []
        if self.memory_store is not None:
            recall = self.recall_memory(
                run_id,
                case_id=case_id or projection.case_id,
                session_id=session_id,
                limit=memory_limit,
            )
            memory_refs = [reference.memory_id for reference in recall.references]
        builder = ContextBuilder(
            projection_reader=lambda identifier: self.get_projection(identifier),
            event_reader=lambda identifier: self.list_events(identifier),
        )
        return builder.build(
            run_id,
            projection=projection,
            events=self.list_events(run_id),
            allowed_actions=allowed_actions,
            budget=budget,
            memory_refs=memory_refs,
        )

    def create_agent_task(
        self,
        run: Run,
        *,
        role: str,
        objective: str,
        input_refs: list[str] | None = None,
        output_schema: dict[str, Any] | None = None,
        permission_scope: list[str] | None = None,
        budget: float | dict[str, float] | None = None,
        dependencies: Sequence[str] = (),
        task_id: str | None = None,
        actor: str = "agent_runtime",
    ) -> AgentTask:
        """Create a durable child task and expose the spawn fact to replay."""
        task = self.task_manager.create_task(
            run.run_id,
            role=role,
            objective=objective,
            input_refs=input_refs,
            output_schema=output_schema,
            permission_scope=permission_scope,
            budget=budget,
            dependencies=dependencies,
            task_id=task_id,
        )
        self._append(
            run,
            EventType.AGENT_SPAWNED,
            {"task": task.model_dump(mode="json")},
            actor,
            f"agent-task-created:{task.task_id}",
        )
        return task

    def claim_agent_task(
        self,
        run: Run,
        worker_id: str,
        *,
        task_id: str | None = None,
        actor: str = "agent_worker",
    ) -> AgentTask | None:
        """Claim one durable child task under the configured parallelism limit."""
        task = self.task_manager.claim(worker_id, task_id=task_id)
        if task is not None:
            self._append(
                run,
                EventType.AGENT_CLAIMED,
                {"task": task.model_dump(mode="json"), "worker_id": worker_id},
                actor,
                f"agent-task-claimed:{task.task_id}:{worker_id}",
            )
        return task

    def complete_agent_task(
        self,
        run: Run,
        task_id: str,
        output: dict[str, Any],
        *,
        worker_id: str,
        actor: str = "agent_worker",
    ) -> AgentTask:
        """Persist a child result and emit metadata-only completion facts."""
        task = self.task_manager.complete(task_id, output, worker_id=worker_id)
        self._append(
            run,
            EventType.AGENT_MESSAGE_CREATED,
            {
                "task_id": task_id,
                "kind": "result",
                "output_keys": sorted(output),
            },
            actor,
            f"agent-task-result:{task_id}",
        )
        self._append(
            run,
            EventType.AGENT_COMPLETED,
            {"task": task.model_dump(mode="json"), "worker_id": worker_id},
            actor,
            f"agent-task-completed:{task_id}",
        )
        return task

    def tool_event_sink(self, run: Run, *, actor: str = "tool_runtime"):
        """Return a safe ToolExecutor sink that appends typed Runtime facts."""
        allowed_types = {
            EventType.TOOL_CALLED,
            EventType.TOOL_SUCCEEDED,
            EventType.TOOL_FAILED,
            EventType.TOOL_PERMISSION_REQUESTED,
            EventType.TOOL_PERMISSION_DECIDED,
            EventType.HOOK_STARTED,
            EventType.HOOK_FINISHED,
        }
        safe_keys = {
            "call_id",
            "tool",
            "decision",
            "reason",
            "error_class",
            "phase",
            "hook_index",
            "status",
        }

        def sink(fact: Any) -> None:
            if not isinstance(fact, dict):
                return
            try:
                event_type = EventType(str(fact.get("event_type")))
            except ValueError:
                return
            if event_type not in allowed_types:
                return
            payload = {
                key: fact[key]
                for key in sorted(safe_keys)
                if key in fact
            }
            fingerprint = hashlib.sha256(
                json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()[:16]
            self._append(
                run,
                event_type,
                payload,
                actor,
                f"tool-observation:{event_type.value}:{fingerprint}",
            )

        return sink

    def write_memory(
        self,
        run: Run,
        record: MemoryRecord,
        *,
        case_id: str | None = None,
        session_id: str | None = None,
        idempotency_key: str | None = None,
        source: Any | None = None,
        actor: str = "memory_runtime",
    ) -> Any:
        """Admit one typed memory record and append metadata-only observability."""
        if self.memory_store is None:
            raise RuntimeError("memory_store is required for durable memory writes")
        stored = self.memory_store.write(
            record,
            case_id=case_id or run.case_id,
            session_id=session_id,
            run_id=run.run_id,
            idempotency_key=idempotency_key,
            source=source,
        )
        self._append(
            run,
            EventType.MEMORY_WRITTEN,
            {
                "memory_id": stored.memory_id,
                "kind": stored.kind,
                "version": stored.version,
                "acceptance_status": stored.acceptance_status.value,
                "provenance": stored.provenance,
            },
            actor,
            f"memory-written:{idempotency_key or stored.memory_id}",
        )
        return stored

    def recall_memory(
        self,
        run_id: str,
        *,
        case_id: str | None = None,
        session_id: str | None = None,
        limit: int = 20,
        actor: str = "memory_runtime",
    ) -> MemoryRecall:
        """Recall bounded memory and record references without copying record content to events."""
        if self.memory_store is None:
            raise RuntimeError("memory_store is required for durable memory recall")
        run = self.store.get_run(run_id)
        if run is None:
            raise ValueError(f"Unknown Run: {run_id}")
        recall = Retriever(self.memory_store).retrieve(
            run_id=run_id,
            case_id=case_id,
            session_id=session_id,
            limit=limit,
        )
        self._append(
            run,
            EventType.MEMORY_RECALLED,
            {
                "memory_refs": [reference.memory_id for reference in recall.references],
                "failure_refs": list(recall.failure_refs),
                "limit": limit,
            },
            actor,
            f"memory-recalled:{case_id or ''}:{session_id or ''}:{limit}",
        )
        return recall

    def run_pending_once(
        self,
        worker_id: str | None = None,
        max_attempts: int | None = None,
    ) -> Run | None:
        """Recover, claim, and execute exactly one pending Run."""
        active_worker = worker_id or self.worker_id
        recovered = self.store.recover_stale_runs(stale_after_seconds=self.lease_seconds)
        for recovered_run in recovered:
            attempt = self.store.get_latest_attempt(recovered_run.run_id)
            self._append(
                recovered_run,
                EventType.RUN_RESUMED,
                {
                    "reason": "stale_lease_recovered",
                    "attempt": attempt.attempt_no if attempt else None,
                },
                "system",
                f"stale-recovered:{attempt.attempt_no if attempt else 'unknown'}",
            )
        run = self.store.claim_pending_run(active_worker, self.lease_seconds)
        if not run:
            return None
        attempt = self.store.get_latest_attempt(run.run_id)
        claim_attempt = attempt.attempt_no if attempt else 1
        self._append(
            run,
            EventType.RUN_CLAIMED,
            {"worker": active_worker, "attempt": claim_attempt},
            "worker",
            f"run-claimed:{claim_attempt}",
        )
        case = self.store.get_case(run.case_id)
        flow = self.flow_registry.resolve_for_case(case) if case else None
        stage = flow.stage if flow else "evidence_review"
        run = self._set_stage(run, stage)
        self.store.set_attempt_stage(run.run_id, claim_attempt, stage)
        self._append(
            run,
            EventType.STAGE_STARTED,
            {"stage": run.current_stage, "attempt": claim_attempt},
            "workflow",
            f"stage-started:{claim_attempt}",
        )
        checkpoint = self.store.get_checkpoint(run.run_id, stage)
        if checkpoint and checkpoint.status == "completed":
            if flow:
                return flow.resume_checkpoint(self, run, checkpoint.output, claim_attempt, active_worker)
            return self._finalize_checkpoint(run, checkpoint.output, claim_attempt, active_worker)
        cancel_event = threading.Event()
        with self._active_cancel_events_lock:
            self._active_cancel_events[run.run_id] = cancel_event
        try:
            return self._execute_stage(
                run,
                claim_attempt,
                active_worker,
                cancel_event=cancel_event,
            )
        except RetryableStageError as error:
            return self._handle_stage_error(
                run,
                claim_attempt,
                active_worker,
                error,
                retryable=True,
                max_attempts=max_attempts or self.max_attempts,
            )
        except CancellationRequested as error:
            self.store.finish_attempt(run.run_id, claim_attempt, "cancelled", type(error).__name__, str(error))
            self.store.release_run_lease(run.run_id, active_worker, "cancelled")
            return self.store.get_run(run.run_id) or run
        except Exception as error:
            return self._handle_stage_error(
                run,
                claim_attempt,
                active_worker,
                error,
                retryable=False,
                max_attempts=max_attempts or self.max_attempts,
            )
        finally:
            with self._active_cancel_events_lock:
                if self._active_cancel_events.get(run.run_id) is cancel_event:
                    self._active_cancel_events.pop(run.run_id, None)

    def _execute_stage(
        self,
        run: Run,
        attempt_no: int,
        worker_id: str,
        *,
        cancel_event: threading.Event | None = None,
    ) -> Run:
        """Execute one logical stage; subclasses/tests may replace this hook."""
        if cancel_event is not None and cancel_event.is_set():
            raise CancellationRequested("run cancelled before stage execution")
        if not self.store.heartbeat_run(run.run_id, worker_id, self.lease_seconds):
            raise RetryableStageError("worker lease was lost before stage execution")
        case = self.store.get_case(run.case_id)
        if not case:
            raise NonRetryableStageError("case_missing")

        flow = self.flow_registry.resolve_for_case(case)
        if flow.prepare is not None:
            flow.prepare(self, run, case, attempt_no)
        return flow.execute(self, run, case, attempt_no, worker_id)

    def _resume_evidence_checkpoint(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        """Preserve the old evidence checkpoint format compatibility branch."""
        if output.get("outcome") == "completed" and "claims" in output:
            return self._finalize_evidence_flow_checkpoint(run, output, attempt_no, worker_id)
        return self._finalize_checkpoint(run, output, attempt_no, worker_id)

    def _execute_default_flow(self, run: Run, case: Case, attempt_no: int, worker_id: str) -> Run:
        """Execute the original fixture or human-provided evidence fallback."""
        fixture_text = case.inputs.get("source_text")
        source_text = fixture_text or self._human_evidence(run.run_id)
        if run.scenario_id == "blocked_evidence_v0" and not source_text:
            return self._request_human(run, attempt_no, worker_id)
        if not source_text:
            raise NonRetryableStageError("evidence_missing")
        return self._complete_evidence_stage(
            run,
            str(source_text),
            "fixture" if fixture_text else "human_review",
            attempt_no,
            worker_id,
        )

    @staticmethod
    def _uses_gaokao_pipeline(case: Case) -> bool:
        """Opt into the five-role product pipeline without changing legacy flow defaults."""
        return case.scenario_id in {"gaokao_pipeline_v1", "quant_decision_v0"} or case.inputs.get("flow") in {
            "gaokao_pipeline",
            "gaokao_pipeline_v1",
            "quant_decision_v0",
        }

    @staticmethod
    def _uses_evidence_flow(case: Case) -> bool:
        """Require an explicit Case opt-in before using the production flow."""
        return case.scenario_id == "evidence_flow_v1" or case.inputs.get("flow") in {
            "evidence",
            "evidence_flow_v1",
        } or bool(case.inputs.get("use_evidence_flow", False))

    @staticmethod
    def _uses_recommendation_flow(case: Case) -> bool:
        """Route product recommendation Cases through the Harness flow."""
        if HarnessRuntime._uses_gaokao_pipeline(case):
            return False
        return case.scenario_id in {"recommendation_v1", "gaokao_recommendation_v1"} or case.inputs.get("flow") in {
            "recommendation",
            "recommendation_v1",
            "gaokao_recommendation",
        } or case.inputs.get("product_flow") == "gaokao_admission_planning"

    @staticmethod
    def _recommendation_input(case: Case, run: Run) -> RecommendationFlowInput:
        """Build the immutable input shared by recommendation and five-role flows."""
        inputs = dict(case.inputs)
        pipeline_input = inputs.get("pipeline_input")
        if isinstance(pipeline_input, dict):
            inputs.update(pipeline_input)
        return RecommendationFlowInput(
            case_id=case.case_id,
            run_id=run.run_id,
            message=str(inputs.get("message") or inputs.get("source_text") or ""),
            score=inputs.get("score"),
            rank=inputs.get("rank"),
            subject_group=str(inputs.get("subject_group") or ""),
            inputs=inputs,
            claim_boundary=case.claim_boundary,
        )

    @staticmethod
    def _gaokao_pipeline_input(case: Case, run: Run) -> Any:
        """Validate the complete product-pipeline input at its own boundary."""
        from .flows.recommendation import RecommendationFlowInput as GaokaoFlowInput

        raw = case.inputs.get("pipeline_input") or case.inputs.get("gaokao_input") or case.inputs
        if not isinstance(raw, dict):
            raise NonRetryableStageError("gaokao_pipeline_input_missing")
        payload = dict(raw)
        payload.update({"case_id": case.case_id, "run_id": run.run_id})
        try:
            return GaokaoFlowInput.model_validate(payload)
        except Exception as error:
            raise NonRetryableStageError("gaokao_pipeline_input_invalid") from error

    @staticmethod
    def _quant_event_summary(quant_plan: Any) -> dict[str, Any]:
        """Project quant provenance into a compact durable Runtime event."""
        if hasattr(quant_plan, "model_dump"):
            quant_plan = quant_plan.model_dump(mode="json")
        if not isinstance(quant_plan, dict):
            quant_plan = {}
        decisions = quant_plan.get("decisions") or []
        if not decisions:
            decisions = [
                item.get("decision")
                for item in quant_plan.get("items") or []
                if isinstance(item, dict) and item.get("decision")
            ]
        factor_count = sum(
            len(item.get("factor_observations") or [])
            for item in decisions
            if isinstance(item, dict)
        )
        return {
            "policy_version": str(quant_plan.get("policy_version") or "unbound"),
            "data_vintage": str(quant_plan.get("data_vintage") or "unbound"),
            "decision_count": len(decisions),
            "factor_observation_count": factor_count,
            "portfolio_decision": bool(quant_plan.get("portfolio_decision")),
        }

    def _append_quant_events(
        self,
        run: Run,
        quant_plan: Any,
        *,
        actor: str,
    ) -> None:
        """Persist factor observations and policy evaluation as replay facts."""
        if hasattr(quant_plan, "model_dump"):
            quant_plan = quant_plan.model_dump(mode="json")
        if not isinstance(quant_plan, dict):
            return
        decisions = quant_plan.get("decisions") or []
        if not decisions:
            decisions = [
                item.get("decision")
                for item in quant_plan.get("items") or []
                if isinstance(item, dict) and item.get("decision")
            ]
        policy_version = str(quant_plan.get("policy_version") or "unbound")
        data_vintage = str(quant_plan.get("data_vintage") or "unbound")
        for decision in decisions:
            if not isinstance(decision, dict):
                continue
            candidate_id = str(decision.get("candidate_id") or "unknown")
            contributions = decision.get("factor_contributions") or {}
            for factor in decision.get("factor_observations") or []:
                if not isinstance(factor, dict):
                    continue
                factor_id = str(factor.get("factor_id") or "unknown")
                self._append(
                    run,
                    EventType.FACTOR_COMPUTED,
                    {
                        "candidate_id": candidate_id,
                        "factor": factor,
                        "contribution": contributions.get(factor_id),
                        "policy_version": policy_version,
                        "data_vintage": data_vintage,
                    },
                    actor,
                    f"quant-factor:{candidate_id}:{factor_id}",
                )
                for evidence_ref in factor.get("evidence_refs") or []:
                    self._append(
                        run,
                        EventType.EVIDENCE_LINKED,
                        {
                            "candidate_id": candidate_id,
                            "factor_id": factor_id,
                            "evidence_ref": evidence_ref,
                            "policy_version": policy_version,
                        },
                        actor,
                        f"quant-evidence:{candidate_id}:{factor_id}:{evidence_ref}",
                    )
            self._append(
                run,
                EventType.POLICY_EVALUATED,
                {
                    "candidate_id": candidate_id,
                    "policy_version": policy_version,
                    "data_vintage": data_vintage,
                    "factor_contributions": contributions,
                    "decision_id": candidate_id,
                },
                actor,
                f"quant-policy:{candidate_id}:{policy_version}",
            )
        portfolio = quant_plan.get("portfolio_decision")
        if isinstance(portfolio, dict):
            self._append(
                run,
                EventType.POLICY_EVALUATED,
                {
                    "scope": "portfolio",
                    "policy_version": policy_version,
                    "data_vintage": data_vintage,
                    "portfolio_decision": portfolio,
                    "policy_evaluation": portfolio.get("policy_evaluation"),
                },
                actor,
                f"quant-portfolio-policy:{policy_version}",
            )

    def _run_gaokao_research_agent(
        self,
        run: Run,
        flow_input: Any,
        recommendation: Any,
        attempt_no: int,
    ) -> ModelProposal:
        """Run the proposal-only ResearchWorker through the durable AgentLoop."""
        adapter = getattr(self.gaokao_pipeline, "model_adapter", None) or self.model_adapter
        if adapter is None:
            raise NonRetryableStageError("gaokao_research_model_missing")
        context = self.build_agent_context(
            run.run_id,
            allowed_actions=[ActionType.FINISH.value],
            budget={"max_steps": 1, "max_tokens": 1},
            case_id=run.case_id,
        ).model_copy(
            update={
                "stage": "gaokao_research",
                "objective": "Return one bounded ResearchWorker proposal without creating evidence.",
            }
        )
        request = ModelRequest(
            messages=[
                {
                    "role": "user",
                    "content": (
                        "Return one bounded research proposal for this deterministic "
                        f"recommendation case: {flow_input.case_id}."
                    ),
                }
            ],
            prompt_version="gaokao-pipeline-research:v1",
            model_version=getattr(adapter, "model", "fixture-model"),
            metadata={
                "case_id": flow_input.case_id,
                "evidence_is_not_created": True,
                "quant_plan_present": getattr(recommendation, "quant_plan", None) is not None,
            },
        )
        model = _GaokaoResearchModel(adapter, request)
        result = self.run_agent_session(
            run,
            stage="gaokao_research",
            attempt_no=attempt_no,
            model=model,
            tool_executor=_GaokaoResearchToolExecutor(),
            context=context,
            actor="research_worker",
            model_token_cost=1,
            max_steps=1,
        )
        if result.status is not AgentLoopStatus.COMPLETED or model.proposal is None:
            raise NonRetryableStageError(
                f"gaokao_research_agent_{result.status.value}:{result.reason or 'no proposal'}"
            )
        return model.proposal

    def _execute_gaokao_pipeline(
        self,
        run: Run,
        case: Case,
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        """Execute and persist the explicit five-role GaokaoAgent pipeline."""
        if self.gaokao_pipeline is None:
            raise NonRetryableStageError("gaokao_pipeline_missing")
        self._append(
            run,
            EventType.TOOL_CALLED,
            {"tool": "gaokao_pipeline", "flow_id": run.flow_id, "role_order": [
                "ProfileWorker", "QuantWorker", "ResearchWorker", "RiskGuardian", "Synthesizer"
            ]},
            "workflow",
            f"gaokao-pipeline-called:{attempt_no}",
        )
        try:
            flow_input = self._gaokao_pipeline_input(case, run)
            result = self.gaokao_pipeline.run(
                flow_input,
                research_stage=lambda stage_input, recommendation: self._run_gaokao_research_agent(
                    run,
                    stage_input,
                    recommendation,
                    attempt_no,
                ),
            )
        except Exception as error:
            if getattr(error, "retryable", False):
                raise RetryableStageError(str(error)) from error
            raise NonRetryableStageError(str(error)) from error

        raw = result.model_dump(mode="json") if hasattr(result, "model_dump") else dict(result)
        recommendation = getattr(result, "recommendation", None)
        recommendation_raw = recommendation.model_dump(mode="json") if hasattr(recommendation, "model_dump") else {}
        quant_summary = self._quant_event_summary(recommendation_raw.get("quant_plan"))
        evidence_items = []
        for item in recommendation_raw.get("evidence", []):
            evidence_items.append(
                Evidence(
                    evidence_id=str(item["evidence_id"]),
                    source_id=str(item["source_id"]),
                    source_version=str(item["source_version"]),
                    content=str(item["content"]),
                    status=str(item.get("status", "draft")),
                    provenance=str(item.get("provenance", "fixture")),
                ).model_dump(mode="json")
            )
        claims = [
            Claim(
                claim_id=str(item["claim_id"]),
                text=str(item["text"]),
                evidence_refs=list(item.get("evidence_refs", [])),
                confidence_boundary=str(item["confidence_boundary"]),
                status="admitted" if item.get("evidence_refs") else "draft",
            ).model_dump(mode="json")
            for item in raw.get("claims", [])
        ]
        gate_raw = (raw.get("gates") or [{}])[-1]
        gate = Gate(
            gate_id=str(gate_raw.get("gate_id") or f"gate_{run.run_id}_gaokao"),
            status=gate_raw.get("status", GateStatus.BLOCKED),
            reason=str(gate_raw.get("reason") or "Gaokao pipeline did not produce a gate reason"),
        )
        decision = Decision(
            decision_id=f"decision_{run.run_id}_gaokao",
            claim_refs=[item["claim_id"] for item in claims],
            gate_refs=[gate.gate_id],
            status="draft",
            rationale="Five-role Harness pipeline output; not an admission outcome.",
        )
        human_task = raw.get("human_task")
        if human_task:
            human_task = HumanTask.model_validate(human_task).model_copy(update={"run_id": run.run_id}).model_dump(mode="json")
        artifact = Artifact(
            artifact_id=f"artifact_{run.run_id}_gaokao_{attempt_no}",
            run_id=run.run_id,
            kind="gaokao_pipeline",
            content={"pipeline": raw, "report_markdown": raw.get("report_draft", ""), "provider_status": raw.get("provider_status", {})},
        )
        output = {
            "artifact": artifact.model_dump(mode="json"),
            "evidence": evidence_items,
            "claims": claims,
            "decision": decision.model_dump(mode="json"),
            "gate": gate.model_dump(mode="json"),
            "human_task": human_task,
            "outcome": str(getattr(getattr(result, "outcome", None), "value", getattr(result, "outcome", "blocked"))),
        }
        self._append(
            run,
            EventType.TOOL_SUCCEEDED,
            {
                "tool": "gaokao_pipeline",
                "outcome": output["outcome"],
                "provider_status": raw.get("provider_status", {}),
                "quant": quant_summary,
            },
            "workflow",
            f"gaokao-pipeline-succeeded:{attempt_no}",
        )
        self._append_quant_events(
            run,
            recommendation_raw.get("quant_plan"),
            actor="quant_worker",
        )
        checkpoint_status = {
            "human_required": "waiting_human",
            "blocked": "blocked",
            "completed": "completed",
        }.get(output["outcome"], output["outcome"])
        self.store.put_checkpoint(run.run_id, "gaokao_pipeline", attempt_no, output, status=checkpoint_status)
        if output["outcome"] == "completed":
            return self._finalize_recommendation_checkpoint(run, output, attempt_no, worker_id)
        if output["outcome"] == "human_required":
            return self._pause_for_recommendation(run, output, attempt_no, worker_id)
        return self._block_for_recommendation(run, output, attempt_no, worker_id)

    def _execute_recommendation_flow(
        self,
        run: Run,
        case: Case,
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        """Execute and checkpoint the real recommendation flow result."""
        flow_input = self._recommendation_input(case, run)
        self._append(
            run,
            EventType.TOOL_CALLED,
            {
                "tool": "recommendation_flow",
                "flow_id": run.flow_id,
                "input_fields": ["message", "score", "rank", "subject_group"],
            },
            "workflow",
            f"recommendation-tool-called:{attempt_no}",
        )
        try:
            result = self.recommendation_flow.run(flow_input)
        except Exception as error:
            if getattr(error, "retryable", False):
                raise RetryableStageError(str(error)) from error
            raise NonRetryableStageError(str(error)) from error
        if not isinstance(result, RecommendationFlowResult):
            result = self._adapt_typed_recommendation_result(result, run)
        if not isinstance(result, RecommendationFlowResult):
            try:
                result = RecommendationFlowResult.model_validate(result)
            except Exception as error:
                raise NonRetryableStageError("recommendation_flow_invalid_result") from error

        quant_summary = self._quant_event_summary(
            (result.artifact_content or {}).get("quant_plan")
            if isinstance(result.artifact_content, dict)
            else None
        )

        self._append(
            run,
            EventType.TOOL_SUCCEEDED,
            {
                "tool": "recommendation_flow",
                "outcome": result.outcome,
                "gate_status": result.gate.status.value,
                "quant": quant_summary,
            },
            "workflow",
            f"recommendation-tool-succeeded:{attempt_no}",
        )
        self._append_quant_events(
            run,
            (result.artifact_content or {}).get("quant_plan")
            if isinstance(result.artifact_content, dict)
            else None,
            actor="quant_domain",
        )

        artifact = Artifact(
            artifact_id=f"artifact_{run.run_id}_recommendation_{attempt_no}",
            run_id=run.run_id,
            kind="recommendation_flow",
            content={
                "report_markdown": result.report_markdown,
                "claim_boundary": result.claim_boundary,
                "flow": result.artifact_content,
                "warnings": result.warnings,
                "blocked_reasons": result.blocked_reasons,
            },
        )
        decision = result.decision or Decision(
            decision_id=f"decision_{run.run_id}_recommendation",
            claim_refs=[claim.claim_id for claim in result.claims],
            gate_refs=[result.gate.gate_id],
            status="draft",
            rationale="Recommendation flow output is a bounded draft; it is not an admission outcome.",
        )
        human_task = result.human_task
        if human_task is not None and human_task.run_id != run.run_id:
            human_task = human_task.model_copy(update={"run_id": run.run_id})
        output = {
            "artifact": artifact.model_dump(mode="json"),
            "evidence": result.evidence,
            "claims": [claim.model_dump(mode="json") for claim in result.claims],
            "decision": decision.model_dump(mode="json"),
            "gate": result.gate.model_dump(mode="json"),
            "human_task": human_task.model_dump(mode="json") if human_task else None,
            "outcome": result.outcome,
        }
        self.store.put_checkpoint(
            run.run_id,
            "recommendation",
            attempt_no,
            output,
            status="completed" if result.outcome == "completed" else result.outcome,
        )
        if result.outcome == "completed":
            return self._finalize_recommendation_checkpoint(run, output, attempt_no, worker_id)
        if result.outcome == "human_required":
            return self._pause_for_recommendation(run, output, attempt_no, worker_id)
        if result.outcome == "blocked":
            return self._block_for_recommendation(run, output, attempt_no, worker_id)
        raise NonRetryableStageError(f"unsupported_recommendation_flow_outcome:{result.outcome}")

    @staticmethod
    def _adapt_typed_recommendation_result(result: Any, run: Run) -> RecommendationFlowResult | Any:
        """Adapt the richer deterministic Recommendation Flow into Runtime's envelope."""
        module_name = type(result).__module__
        if not module_name.endswith(".flows.recommendation") or not hasattr(result, "model_dump"):
            return result
        from .domain import HumanTask

        raw = result.model_dump(mode="json")
        gate_raw = raw.get("gate") or {}
        gate_status = {
            "pass": GateStatus.PASS,
            "blocked": GateStatus.BLOCKED,
            "human_required": GateStatus.HUMAN_REVIEW,
        }.get(str(gate_raw.get("status")), GateStatus.BLOCKED)
        gate = Gate(
            gate_id=str(gate_raw.get("gate_id") or f"gate_{run.run_id}_recommendation"),
            status=gate_status,
            reason=str(gate_raw.get("reason") or "typed recommendation gate"),
        )
        claims = [
            Claim(
                claim_id=str(item.get("claim_id") or f"claim_{run.run_id}_{index}"),
                text=str(item.get("text") or "bounded recommendation claim"),
                evidence_refs=list(item.get("evidence_refs") or []),
                confidence_boundary=str(item.get("confidence_boundary") or "candidate opportunity only"),
                status="draft" if not item.get("evidence_refs") else "admitted",
            )
            for index, item in enumerate(raw.get("claims") or [], start=1)
        ]
        evidence = []
        for item in raw.get("evidence") or []:
            evidence.append(
                Evidence(
                    evidence_id=str(item.get("evidence_id") or f"evidence_{run.run_id}_{len(evidence) + 1}"),
                    source_id=str(item.get("source_id") or "unknown-source"),
                    source_version=str(item.get("source_version") or "unknown-version"),
                    content=str(item.get("content") or ""),
                    status=str(item.get("status") or "draft"),
                    provenance=str(item.get("provenance") or "official_source"),
                ).model_dump(mode="json")
            )
        decision_raw = raw.get("decision") or {}
        decision = Decision(
            decision_id=str(decision_raw.get("decision_id") or f"decision_{run.run_id}_recommendation"),
            claim_refs=[claim.claim_id for claim in claims],
            gate_refs=[gate.gate_id],
            status="draft",
            rationale="Typed deterministic Recommendation Flow result; not an admission outcome.",
        )
        task_raw = raw.get("human_task")
        task = (
            HumanTask(
                task_id=str(task_raw.get("task_id") or f"task_{run.run_id}_recommendation"),
                run_id=run.run_id,
                kind="recommendation_review",
                prompt=str(task_raw.get("prompt") or gate.reason),
                required_fields=list(task_raw.get("required_fields") or raw.get("human_required_fields") or []),
            )
            if task_raw
            else None
        )
        report_raw = raw.get("report_draft") or {}
        report_markdown = "\n\n".join(
            item
            for item in [
                str(report_raw.get("title") or ""),
                str(report_raw.get("summary") or ""),
                "\n".join(str(item) for item in report_raw.get("sections") or []),
                "\n".join(str(item) for item in report_raw.get("warnings") or []),
            ]
            if item
        )
        return RecommendationFlowResult(
            case_id=run.case_id,
            run_id=run.run_id,
            outcome=str(raw.get("outcome") or "blocked"),
            report_markdown=report_markdown,
            artifact_content=raw,
            evidence=evidence,
            claims=claims,
            decision=decision,
            gate=gate,
            human_task=task,
            claim_boundary=str(raw.get("claim_boundary") or "candidate_opportunity_only"),
            blocked_reasons=list(raw.get("blocked_reasons") or []),
            warnings=list(raw.get("warnings") or []),
        )

    def _execute_evidence_flow(
        self,
        run: Run,
        case: Case,
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        """Run the typed Evidence Flow and persist its result as durable facts."""
        flow_input = self._build_evidence_flow_input(run, case)
        try:
            result = self.evidence_flow.run(flow_input)
        except Exception as error:
            if getattr(error, "retryable", False):
                raise RetryableStageError(str(error)) from error
            raise NonRetryableStageError(str(error)) from error
        if not isinstance(result, EvidenceFlowResult):
            try:
                result = EvidenceFlowResult.model_validate(result)
            except Exception as error:
                raise NonRetryableStageError("evidence_flow_invalid_result") from error

        decision = Decision(
            decision_id=f"decision_{run.run_id}_evidence_flow",
            claim_refs=[claim.claim_id for claim in result.claims],
            gate_refs=[result.gate.gate_id],
            status="draft" if result.outcome != "completed" else "bounded",
            rationale=(
                f"Evidence Flow outcome={result.outcome}; "
                f"claim boundary={result.claim_boundary}."
            ),
        )
        artifact = Artifact(
            artifact_id=f"artifact_{run.run_id}_evidence_flow",
            run_id=run.run_id,
            kind="evidence_flow",
            content={
                **result.model_dump(mode="json"),
                "result": result.model_dump(mode="json"),
            },
        )
        output = {
            "artifact": artifact.model_dump(mode="json"),
            "evidence": [item.model_dump(mode="json") for item in result.admitted_evidence],
            "claims": [item.model_dump(mode="json") for item in result.claims],
            "decision": decision.model_dump(mode="json"),
            "gate": result.gate.model_dump(mode="json"),
            "human_task": result.human_task.model_dump(mode="json") if result.human_task else None,
            "outcome": result.outcome,
        }
        if result.outcome == "completed":
            self.store.put_checkpoint(run.run_id, "evidence_review", attempt_no, output)
            return self._finalize_evidence_flow_checkpoint(run, output, attempt_no, worker_id)
        if result.outcome == "human_required":
            self.store.put_checkpoint(
                run.run_id,
                "evidence_review",
                attempt_no,
                output,
                status="waiting_human",
            )
            return self._pause_for_evidence_flow(run, output, attempt_no, worker_id)
        if result.outcome == "blocked":
            self.store.put_checkpoint(
                run.run_id,
                "evidence_review",
                attempt_no,
                output,
                status="blocked",
            )
            return self._block_for_evidence_flow(run, output, attempt_no, worker_id)
        raise NonRetryableStageError(f"unsupported_evidence_flow_outcome:{result.outcome}")

    def _build_evidence_flow_input(self, run: Run, case: Case) -> EvidenceFlowInput:
        """Normalize Case inputs while keeping the flow independent of API models."""
        inputs = case.inputs
        subject = case.subject

        def value(*keys: str, default: Any = "") -> Any:
            for key in keys:
                if key in inputs and inputs[key] not in (None, ""):
                    return inputs[key]
                if key in subject and subject[key] not in (None, ""):
                    return subject[key]
            return default

        reviewed_cards = [
            ReviewedEvidenceCardInput.model_validate(card)
            for card in inputs.get("reviewed_evidence_cards", [])
        ]
        response = self._latest_human_response(run.run_id)
        if response:
            reviewed_cards.extend(self._reviewed_cards_from_response(run, response))
        return EvidenceFlowInput(
            case_id=case.case_id,
            run_id=run.run_id,
            province=str(value("province", default="unknown")),
            school_name=str(value("school_name", "schoolName", default="unknown")),
            major_name=str(value("major_name", "majorName", default="unknown")),
            target_year=int(value("target_year", "targetYear", default=2026)),
            enable_official_source_provider=bool(inputs.get("enable_official_source_provider", False)),
            enable_reviewed_evidence_ledger=bool(inputs.get("enable_reviewed_evidence_ledger", False)),
            reviewed_evidence_cards=reviewed_cards,
            claim_boundary=case.claim_boundary,
        )

    def _latest_human_response(self, run_id: str) -> dict[str, Any] | None:
        for event in reversed(self.store.list_events(run_id)):
            if event.event_type is EventType.HUMAN_RESPONDED:
                response = event.payload.get("task", {}).get("response")
                if isinstance(response, dict):
                    return response
        return None

    def _reviewed_cards_from_response(self, run: Run, response: dict[str, Any]) -> list[ReviewedEvidenceCardInput]:
        """Turn the UI response into a candidate card; admission still runs policy."""
        excerpt = str(response.get("excerpt") or response.get("evidence_text") or "").strip()
        if not excerpt:
            return []
        task_id = str(response.get("task_id") or self._missing_flow_task_id(run.run_id) or "human-evidence")
        task_metadata = self._flow_task_metadata(run.run_id, task_id)
        claim = str(response.get("claim") or task_metadata.get("claim") or task_id)
        return [
            ReviewedEvidenceCardInput(
                task_id=task_id,
                claim=claim,
                status="captured_candidate",
                source_title=str(response.get("source_title") or "Human-reviewed source"),
                source_url=str(response.get("source_url") or ""),
                source_type=str(response.get("source_type") or "official"),
                excerpt=excerpt,
                captured_at=str(response.get("captured_at") or utc_now().isoformat()),
                confidence=str(response.get("confidence") or "medium"),
                review_action=str(response.get("review_action") or "Reviewed by operator"),
                attachments=list(response.get("attachments") or []),
                redaction_status=str(response.get("redaction_status") or "pending"),
            )
        ]

    def _flow_task_metadata(self, run_id: str, task_id: str) -> dict[str, Any]:
        artifact = next(
            (item for item in reversed(self.store.get_artifacts(run_id)) if item.kind == "evidence_flow"),
            None,
        )
        if not artifact:
            return {}
        result = artifact.content.get("result", {})
        for task in result.get("tasks", []):
            if task.get("task_id") == task_id:
                return task
        return {}

    def _missing_flow_task_id(self, run_id: str) -> str | None:
        artifact = next(
            (
                item
                for item in reversed(self.store.get_artifacts(run_id))
                if item.kind == "evidence_flow"
            ),
            None,
        )
        if not artifact:
            return None
        result = artifact.content.get("result", {})
        missing = result.get("missing_p0_task_ids", [])
        return str(missing[0]) if missing else None

    def _run_model_candidate_if_requested(self, run: Run, case: Case, attempt_no: int) -> None:
        """Record an optional model proposal without treating it as evidence."""
        prompt = case.inputs.get("model_prompt")
        if not prompt:
            return
        if self.model_adapter is None:
            raise NonRetryableStageError("model_adapter_missing")
        request = ModelRequest(
            messages=[ChatMessage(role="user", content=str(prompt))],
            prompt_version=str(case.inputs.get("prompt_version", "harness-evidence:v1")),
            model_version=str(case.inputs.get("model_version")) if case.inputs.get("model_version") else None,
            temperature=0,
            max_tokens=int(case.inputs.get("max_tokens", 256)),
        )
        try:
            call = self.model_adapter.complete(request, ModelProposal)
        except Exception as error:
            trace = getattr(error, "trace", None)
            if trace is not None:
                trace_data = trace.model_dump(mode="json") if hasattr(trace, "model_dump") else trace
                artifact = Artifact(
                    artifact_id=f"artifact_{run.run_id}_model_error_{attempt_no}",
                    run_id=run.run_id,
                    kind="model_call_error",
                    content={
                        "error_class": getattr(getattr(error, "error_class", None), "value", type(error).__name__),
                        "trace": trace_data,
                    },
                )
                self.store.put_artifact(artifact)
                self._append(
                    run,
                    EventType.ARTIFACT_CREATED,
                    {"artifact": artifact.model_dump(mode="json")},
                    "model",
                    f"model-error-artifact:{attempt_no}",
                )
            if getattr(error, "retryable", False):
                raise RetryableStageError(str(error)) from error
            raise NonRetryableStageError(str(error)) from error
        output = call.output.model_dump(mode="json") if hasattr(call.output, "model_dump") else call.output
        trace = call.trace.model_dump(mode="json")
        artifact = Artifact(
            artifact_id=f"artifact_{run.run_id}_model_{attempt_no}",
            run_id=run.run_id,
            kind="model_call_trace",
            content={"output": output, "trace": trace},
        )
        self.store.put_artifact(artifact)
        self._append(
            run,
            EventType.ARTIFACT_CREATED,
            {"artifact": artifact.model_dump(mode="json")},
            "model",
            f"model-artifact:{attempt_no}",
        )
        self._append(
            run,
            EventType.MODEL_DECISION,
            {"output": output, "trace": trace, "artifact_refs": [artifact.artifact_id]},
            "model",
            f"model-decision:{attempt_no}",
        )

    def _handle_stage_error(
        self,
        run: Run,
        attempt_no: int,
        worker_id: str,
        error: Exception,
        retryable: bool,
        max_attempts: int,
    ) -> Run:
        current = self.store.get_run(run.run_id)
        if current and current.status is RunStatus.CANCELLED:
            self.store.release_run_lease(run.run_id, worker_id, "cancelled")
            return current
        error_class = type(error).__name__
        message = str(error) or error_class
        self.store.finish_attempt(run.run_id, attempt_no, "retryable_failed" if retryable else "failed", error_class, message)
        self._append(
            run,
            EventType.TOOL_FAILED,
            {"stage": run.current_stage, "attempt": attempt_no, "error_class": error_class, "message": message, "retryable": retryable},
            "workflow",
            f"stage-failed:{attempt_no}",
        )
        self.store.release_run_lease(run.run_id, worker_id, "retryable_failed" if retryable else "failed")
        if retryable and attempt_no < max_attempts:
            return self.store.requeue_run(run)
        return self._fail(run, message, error_class=error_class)

    def _human_evidence(self, run_id: str) -> str | None:
        """Read reviewer-provided evidence from facts without mutating the Case."""
        for event in reversed(self.store.list_events(run_id)):
            if event.event_type is EventType.HUMAN_RESPONDED:
                value = event.payload.get("task", {}).get("response", {}).get("evidence_text")
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return None

    def respond_human_task(self, task_id: str, response: dict[str, Any]) -> HumanTask:
        """Resolve a task, append the human facts, and requeue its Run."""
        task = self.store.get_human_task(task_id)
        if not task:
            raise ValueError(f"Unknown HumanTask: {task_id}")
        if task.status != "open":
            raise ValueError(f"HumanTask is not open: {task.status}")
        resolved = task.model_copy(update={"status": "resolved", "response": response, "resolved_at": utc_now()})
        self.store.put_human_task(resolved)
        run = self.store.get_run(task.run_id)
        if not run:
            raise ValueError(f"Unknown Run: {task.run_id}")
        self._append(run, EventType.HUMAN_RESPONDED, {"task": resolved.model_dump(mode="json")}, "human", f"human-responded:{task_id}")
        pending = run.transition(RunStatus.PENDING)
        self.store.update_run(pending)
        self._append(pending, EventType.RUN_RESUMED, {"task_id": task_id}, "human", f"run-resumed:{task_id}")
        return resolved

    def get_projection(self, run_id: str) -> RunProjection:
        """Read the current projection from persisted state and facts."""
        run = self.store.get_run(run_id)
        if not run:
            raise ValueError(f"Unknown Run: {run_id}")
        return self._project(run, self.store.list_events(run_id))

    def list_events(self, run_id: str) -> list[RunEvent]:
        """List a Run's ordered events."""
        return self.store.list_events(run_id)

    def replay(self, run_id: str) -> ReplayResult:
        """Rebuild the projection from the immutable event stream."""
        run = self.store.get_run(run_id)
        if not run:
            raise ValueError(f"Unknown Run: {run_id}")
        events = self.store.list_events(run_id)
        persisted = self.get_projection(run_id)
        replayed = self._project(run, events, replay=True)
        persisted_fingerprint = self._fingerprint(persisted)
        replayed_fingerprint = self._fingerprint(replayed)
        return ReplayResult(
            run_id=run_id,
            matches=persisted_fingerprint == replayed_fingerprint,
            persisted_fingerprint=persisted_fingerprint,
            replayed_fingerprint=replayed_fingerprint,
        )

    def _complete_evidence_stage(
        self,
        run: Run,
        source_text: str,
        provenance: str,
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        artifact = Artifact(
            artifact_id=f"artifact_{run.run_id}_evidence",
            run_id=run.run_id,
            kind="evidence_bundle",
            content={"source_text": source_text, "provenance": provenance},
        )
        evidence = Evidence(
            evidence_id=f"evidence_{run.run_id}",
            source_id=f"fixture:{run.scenario_id}",
            source_version="v0",
            content=source_text,
            status="admitted",
            provenance=provenance,
        )
        claim = Claim(
            claim_id=f"claim_{run.run_id}",
            text="The case has a source-backed opportunity candidate.",
            evidence_refs=[evidence.evidence_id],
            confidence_boundary="fixture_only; not an admission outcome",
            status="admitted",
        )
        decision = Decision(
            decision_id=f"decision_{run.run_id}",
            claim_refs=[claim.claim_id],
            gate_refs=[f"gate_{run.run_id}"],
            status="draft",
            rationale="Deterministic golden scenario only.",
        )
        gate = Gate(gate_id=f"gate_{run.run_id}", status=GateStatus.PASS, reason="required evidence present")
        output = {
            "artifact": artifact.model_dump(mode="json"),
            "evidence": evidence.model_dump(mode="json"),
            "claim": claim.model_dump(mode="json"),
            "decision": decision.model_dump(mode="json"),
            "gate": gate.model_dump(mode="json"),
        }
        # The checkpoint is written before derived events so a crash between the
        # two leaves enough data to finish the stage without executing it again.
        self.store.put_checkpoint(run.run_id, "evidence_review", attempt_no, output)
        return self._finalize_checkpoint(run, output, attempt_no, worker_id)

    def _finalize_checkpoint(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        current = self.store.get_run(run.run_id)
        if current and current.status is RunStatus.CANCELLED:
            self.store.release_run_lease(run.run_id, worker_id, "cancelled")
            return current
        artifact = Artifact.model_validate(output["artifact"])
        evidence = Evidence.model_validate(output["evidence"])
        claim = Claim.model_validate(output["claim"])
        decision = Decision.model_validate(output["decision"])
        gate = Gate.model_validate(output["gate"])
        self.store.put_artifact(artifact)
        self._append(run, EventType.ARTIFACT_CREATED, {"artifact": artifact.model_dump(mode="json")}, "workflow", "artifact-created")
        self._append(run, EventType.EVIDENCE_ADMITTED, {"evidence": evidence.model_dump(mode="json")}, "workflow", "evidence-admitted")
        self._append(run, EventType.CLAIM_CREATED, {"claim": claim.model_dump(mode="json")}, "workflow", "claim-created")
        self._append(run, EventType.DECISION_CREATED, {"decision": decision.model_dump(mode="json")}, "workflow", "decision-created")
        self._append(run, EventType.GATE_DECIDED, {"gate": gate.model_dump(mode="json")}, "workflow", "gate-decided")
        completed = run.transition(RunStatus.COMPLETED)
        self.store.update_run(completed)
        self._append(completed, EventType.RUN_COMPLETED, {"gate_id": gate.gate_id}, "workflow", "run-completed")
        self.store.finish_attempt(run.run_id, attempt_no, "completed")
        self.store.release_run_lease(run.run_id, worker_id, "completed")
        return completed

    def _persist_evidence_flow_facts(self, run: Run, output: dict[str, Any]) -> None:
        """Persist the common Evidence Flow facts exactly once by idempotency key."""
        artifact = Artifact.model_validate(output["artifact"])
        self.store.put_artifact(artifact)
        self._append(
            run,
            EventType.ARTIFACT_CREATED,
            {"artifact": artifact.model_dump(mode="json")},
            "evidence_flow",
            "evidence-flow-artifact",
        )
        for item in output.get("evidence", []):
            evidence = Evidence.model_validate(item)
            self._append(
                run,
                EventType.EVIDENCE_ADMITTED,
                {"evidence": evidence.model_dump(mode="json")},
                "evidence_flow",
                f"evidence-flow-evidence:{evidence.evidence_id}",
            )
        for item in output.get("claims", []):
            claim = Claim.model_validate(item)
            self._append(
                run,
                EventType.CLAIM_CREATED,
                {"claim": claim.model_dump(mode="json")},
                "evidence_flow",
                f"evidence-flow-claim:{claim.claim_id}",
            )
        decision = Decision.model_validate(output["decision"])
        gate = Gate.model_validate(output["gate"])
        self._append(
            run,
            EventType.DECISION_CREATED,
            {"decision": decision.model_dump(mode="json")},
            "evidence_flow",
            "evidence-flow-decision",
        )
        self._append(
            run,
            EventType.GATE_DECIDED,
            {"gate": gate.model_dump(mode="json")},
            "evidence_flow",
            "evidence-flow-gate",
        )

    def _persist_recommendation_facts(self, run: Run, output: dict[str, Any]) -> None:
        """Persist recommendation artifacts and bounded decision facts once."""
        artifact = Artifact.model_validate(output["artifact"])
        self.store.put_artifact(artifact)
        self._append(
            run,
            EventType.ARTIFACT_CREATED,
            {"artifact": artifact.model_dump(mode="json")},
            "recommendation_flow",
            "recommendation-artifact",
        )
        for item in output.get("evidence", []):
            evidence = Evidence.model_validate(item)
            self._append(
                run,
                EventType.EVIDENCE_ADMITTED,
                {"evidence": evidence.model_dump(mode="json")},
                "recommendation_flow",
                f"recommendation-evidence:{evidence.evidence_id}",
            )
        for item in output.get("claims", []):
            claim = Claim.model_validate(item)
            self._append(
                run,
                EventType.CLAIM_CREATED,
                {"claim": claim.model_dump(mode="json")},
                "recommendation_flow",
                f"recommendation-claim:{claim.claim_id}",
            )
        decision = Decision.model_validate(output["decision"])
        gate = Gate.model_validate(output["gate"])
        self._append(
            run,
            EventType.DECISION_CREATED,
            {"decision": decision.model_dump(mode="json")},
            "recommendation_flow",
            "recommendation-decision",
        )
        self._append(
            run,
            EventType.GATE_DECIDED,
            {"gate": gate.model_dump(mode="json")},
            "recommendation_flow",
            "recommendation-gate",
        )

    def _finalize_recommendation_checkpoint(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        self._persist_recommendation_facts(run, output)
        completed = run.transition(RunStatus.COMPLETED)
        self.store.update_run(completed)
        gate = Gate.model_validate(output["gate"])
        self._append(
            completed,
            EventType.RUN_COMPLETED,
            {"gate_id": gate.gate_id},
            "recommendation_flow",
            "recommendation-run-completed",
        )
        self.store.finish_attempt(run.run_id, attempt_no, "completed")
        self.store.release_run_lease(run.run_id, worker_id, "completed")
        return completed

    def _pause_for_recommendation(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        self._persist_recommendation_facts(run, output)
        task_data = output.get("human_task")
        if task_data:
            task = HumanTask.model_validate(task_data)
            self.store.put_human_task(task)
            self._append(
                run,
                EventType.HUMAN_REQUESTED,
                {"task": task.model_dump(mode="json")},
                "recommendation_flow",
                "recommendation-human-requested",
            )
        waiting = run.transition(RunStatus.WAITING_HUMAN)
        self.store.update_run(waiting)
        gate = Gate.model_validate(output["gate"])
        self._append(
            waiting,
            EventType.RUN_PAUSED,
            {"reason": gate.reason},
            "recommendation_flow",
            "recommendation-run-paused",
        )
        self.store.finish_attempt(run.run_id, attempt_no, "waiting_human")
        self.store.release_run_lease(run.run_id, worker_id, "waiting_human")
        return waiting

    def _block_for_recommendation(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        self._persist_recommendation_facts(run, output)
        blocked = run.transition(RunStatus.BLOCKED)
        self.store.update_run(blocked)
        gate = Gate.model_validate(output["gate"])
        self._append(
            blocked,
            EventType.RUN_FAILED,
            {"reason": gate.reason, "error_class": "recommendation_blocked"},
            "recommendation_flow",
            "recommendation-run-blocked",
        )
        self.store.finish_attempt(run.run_id, attempt_no, "blocked")
        self.store.release_run_lease(run.run_id, worker_id, "blocked")
        return blocked

    def _finalize_evidence_flow_checkpoint(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        current = self.store.get_run(run.run_id)
        if current and current.status is RunStatus.CANCELLED:
            self.store.release_run_lease(run.run_id, worker_id, "cancelled")
            return current
        self._persist_evidence_flow_facts(run, output)
        completed = run.transition(RunStatus.COMPLETED)
        self.store.update_run(completed)
        gate = Gate.model_validate(output["gate"])
        self._append(completed, EventType.RUN_COMPLETED, {"gate_id": gate.gate_id}, "evidence_flow", "run-completed")
        self.store.finish_attempt(run.run_id, attempt_no, "completed")
        self.store.release_run_lease(run.run_id, worker_id, "completed")
        return completed

    def _pause_for_evidence_flow(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        self._persist_evidence_flow_facts(run, output)
        task_data = output.get("human_task")
        if task_data:
            task = HumanTask.model_validate(task_data)
            self.store.put_human_task(task)
            self._append(run, EventType.HUMAN_REQUESTED, {"task": task.model_dump(mode="json")}, "evidence_flow", "human-requested")
        waiting = run.transition(RunStatus.WAITING_HUMAN)
        self.store.update_run(waiting)
        gate = Gate.model_validate(output["gate"])
        self._append(waiting, EventType.RUN_PAUSED, {"reason": gate.reason}, "evidence_flow", "run-paused")
        self.store.finish_attempt(run.run_id, attempt_no, "waiting_human")
        self.store.release_run_lease(run.run_id, worker_id, "waiting_human")
        return waiting

    def _block_for_evidence_flow(
        self,
        run: Run,
        output: dict[str, Any],
        attempt_no: int,
        worker_id: str,
    ) -> Run:
        self._persist_evidence_flow_facts(run, output)
        blocked = run.transition(RunStatus.BLOCKED)
        self.store.update_run(blocked)
        gate = Gate.model_validate(output["gate"])
        self._append(blocked, EventType.RUN_FAILED, {"reason": gate.reason, "error_class": "evidence_blocked"}, "evidence_flow", "run-blocked")
        self.store.finish_attempt(run.run_id, attempt_no, "blocked")
        self.store.release_run_lease(run.run_id, worker_id, "blocked")
        return blocked

    def _request_human(self, run: Run, attempt_no: int, worker_id: str) -> Run:
        task = HumanTask(
            task_id=f"task_{run.run_id}_evidence",
            run_id=run.run_id,
            kind="evidence_needed",
            prompt="Provide the missing source evidence before this case can proceed.",
            required_fields=["evidence_text"],
        )
        self.store.put_human_task(task)
        self._append(run, EventType.HUMAN_REQUESTED, {"task": task.model_dump(mode="json")}, "workflow", "human-requested")
        waiting = run.transition(RunStatus.WAITING_HUMAN)
        self.store.update_run(waiting)
        self._append(waiting, EventType.RUN_PAUSED, {"reason": "evidence_needed"}, "workflow", "run-paused")
        self.store.finish_attempt(run.run_id, attempt_no, "waiting_human")
        self.store.release_run_lease(run.run_id, worker_id, "waiting_human")
        return waiting

    def _fail(self, run: Run, reason: str, error_class: str | None = None) -> Run:
        current = self.store.get_run(run.run_id)
        if current and current.status is RunStatus.CANCELLED:
            return current
        failed = run.transition(RunStatus.FAILED)
        self.store.update_run(failed)
        self._append(
            failed,
            EventType.RUN_FAILED,
            {"reason": reason, "error_class": error_class},
            "workflow",
            f"run-failed:{reason}",
        )
        return failed

    def cancel_run(self, run_id: str, reason: str = "cancelled_by_user") -> Run:
        """Cancel a Run cooperatively and make the terminal fact idempotent."""
        run = self.store.get_run(run_id)
        if not run:
            raise ValueError(f"Unknown Run: {run_id}")
        with self._active_cancel_events_lock:
            cancel_event = self._active_cancel_events.get(run_id)
            if cancel_event is not None:
                cancel_event.set()
        cancelled = self.store.cancel_run(run_id)
        if cancelled is None:
            raise ValueError(f"Unknown Run: {run_id}")
        if cancelled.status is RunStatus.CANCELLED and run.status is not RunStatus.CANCELLED:
            self._append(
                cancelled,
                EventType.RUN_CANCELLED,
                {"reason": reason},
                "human",
                "run-cancelled",
            )
        return cancelled

    def _active_cancel_event(self, run_id: str) -> threading.Event | None:
        with self._active_cancel_events_lock:
            return self._active_cancel_events.get(run_id)

    def _set_stage(self, run: Run, stage: str) -> Run:
        staged = run.model_copy(update={"current_stage": stage, "updated_at": utc_now()})
        self.store.update_run(staged)
        return staged

    def _append(self, run: Run, event_type: EventType, payload: dict[str, Any], actor: str, key: str) -> RunEvent:
        events = self.store.list_events(run.run_id)
        artifact_refs = payload.get("artifact_refs", [])
        if not artifact_refs and "artifact" in payload:
            artifact_refs = [payload["artifact"]["artifact_id"]]
        event = RunEvent(
            event_id=f"evt_{uuid4().hex[:12]}",
            run_id=run.run_id,
            sequence=len(events) + 1,
            event_type=event_type,
            payload=payload,
            artifact_refs=artifact_refs,
            actor=actor,
            idempotency_key=f"{run.run_id}:{key}",
        )
        return self.store.append_event(event)

    def _project(self, run: Run, events: list[RunEvent], replay: bool = False) -> RunProjection:
        artifacts = [Artifact.model_validate(event.payload["artifact"]) for event in events if event.event_type is EventType.ARTIFACT_CREATED]
        evidence = [Evidence.model_validate(event.payload["evidence"]) for event in events if event.event_type is EventType.EVIDENCE_ADMITTED]
        claims = [Claim.model_validate(event.payload["claim"]) for event in events if event.event_type is EventType.CLAIM_CREATED]
        decisions = [Decision.model_validate(event.payload["decision"]) for event in events if event.event_type is EventType.DECISION_CREATED]
        gates = [Gate.model_validate(event.payload["gate"]) for event in events if event.event_type is EventType.GATE_DECIDED]
        tasks = [HumanTask.model_validate(event.payload["task"]) for event in events if event.event_type is EventType.HUMAN_REQUESTED]
        responses = {event.payload["task"]["task_id"]: event.payload["task"] for event in events if event.event_type is EventType.HUMAN_RESPONDED}
        tasks = [HumanTask.model_validate(responses.get(task.task_id, task.model_dump(mode="json"))) for task in tasks]
        return RunProjection(
            run_id=run.run_id,
            case_id=run.case_id,
            scenario_id=run.scenario_id,
            status=run.status,
            current_stage=run.current_stage,
            artifacts=artifacts,
            evidence=evidence,
            claims=claims,
            decision=decisions[-1] if decisions else None,
            gate=gates[-1] if gates else None,
            human_tasks=tasks,
        )

    @staticmethod
    def _fingerprint(projection: RunProjection) -> str:
        data = projection.model_dump(mode="json")
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()
