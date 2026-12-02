from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from pathfinder_harness.contracts import (
    ActionProposal,
    AgentMessage,
    AgentTask,
    ContextProjection,
    MemoryRecord,
    PermissionDecision,
    ToolCall,
    ToolResult,
    ToolSpec,
)
from pathfinder_harness.domain import (
    AGENT_RUNTIME_EVENT_TYPES,
    EventType,
    Evidence,
    Run,
    RunStatus,
)


def _tool_call(run_id: str = "run-1") -> ToolCall:
    return ToolCall(
        call_id="call-1",
        tool_name="quant.score_candidates",
        tool_version="1.0.0",
        arguments={"candidates": []},
        requested_by="agent:quant",
        run_id=run_id,
    )


def _contract_instances() -> list[tuple[type, callable]]:
    """Build one valid instance for every Task 1 contract."""
    call = _tool_call()
    return [
        (
            ToolSpec,
            lambda: ToolSpec(
                name="demo.tool",
                version="1.0.0",
                description="A deterministic tool.",
                input_schema={},
                output_schema={},
                provenance="pathfinder",
                permission="demo.read",
                timeout_seconds=30,
                cost_class="low",
                side_effects=["filesystem"],
            ),
        ),
        (ToolCall, lambda: call),
        (
            ToolResult,
            lambda: ToolResult(
                call_id=call.call_id,
                status="succeeded",
                output={},
                provenance="deterministic",
            ),
        ),
        (
            ActionProposal,
            lambda: ActionProposal(
                action="call_tool",
                tool_call=call,
                rationale="The tool is required.",
                allowed_next_actions=["finish"],
            ),
        ),
        (
            PermissionDecision,
            lambda: PermissionDecision(
                call_id=call.call_id,
                decision="allow",
                reason="Allowed by policy.",
                policy_version="policy-v1",
                actor="policy",
            ),
        ),
        (
            ContextProjection,
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                evidence_refs=["evidence-1"],
                claims=["claim-1"],
                failures=["failure-1"],
                allowed_actions=["call_tool"],
                budget={},
                memory_refs=["memory-1"],
            ),
        ),
        (
            AgentTask,
            lambda: AgentTask(
                task_id="task-1",
                parent_run_id="run-1",
                role="QuantWorker",
                objective="objective",
                input_refs=["input-1"],
                output_schema={},
                permission_scope=["quant.read"],
                budget={},
                status="pending",
            ),
        ),
        (
            AgentMessage,
            lambda: AgentMessage(
                message_id="message-1",
                task_id="task-1",
                role="QuantWorker",
                kind="proposal",
                payload={},
                refs=["claim-1"],
            ),
        ),
        (
            MemoryRecord,
            lambda: MemoryRecord(
                memory_id="memory-1",
                kind="case",
                source_run_id="run-1",
                content={},
                provenance="reviewed",
                acceptance_status="accepted",
                version="1.0.0",
            ),
        ),
    ]


def test_task_one_contracts_round_trip_with_strict_fields() -> None:
    call = _tool_call()
    spec = ToolSpec(
        name="quant.score_candidates",
        version="1.0.0",
        description="Score candidate opportunities.",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        provenance="pathfinder",
        permission="quant.read",
        timeout_seconds=30,
        cost_class="low",
        side_effects=[],
    )
    result = ToolResult(
        call_id=call.call_id,
        status="succeeded",
        output={"items": []},
        provenance="deterministic",
        started_at=datetime(2026, 8, 6, tzinfo=timezone.utc),
        finished_at=datetime(2026, 8, 6, 0, 0, 1, tzinfo=timezone.utc),
    )
    proposal = ActionProposal(
        action="call_tool",
        tool_call=call,
        rationale="The scorecard is required for the next stage.",
        allowed_next_actions=["call_tool", "finish"],
    )
    permission = PermissionDecision(
        call_id=call.call_id,
        decision="allow",
        reason="Tool is in the stage allowlist.",
        policy_version="policy-v1",
        actor="policy:default",
    )
    context = ContextProjection(
        run_id="run-1",
        stage="quant",
        objective="Score the candidate set.",
        facts={"candidate_count": 0},
        evidence_refs=["evidence-1"],
        claims=["claim-1"],
        failures=[],
        allowed_actions=["call_tool"],
        budget={"remaining_steps": 3, "remaining_tokens": 1000},
        memory_refs=["memory-1"],
    )
    task = AgentTask(
        task_id="task-1",
        parent_run_id="run-1",
        role="QuantWorker",
        objective="Produce a bounded scorecard.",
        input_refs=["evidence-1"],
        output_schema={"type": "object"},
        permission_scope=["quant.read"],
        budget={"max_steps": 3},
        status="pending",
    )
    message = AgentMessage(
        message_id="message-1",
        task_id=task.task_id,
        role=task.role,
        kind="proposal",
        payload={"decision_id": "decision-1"},
        refs=["evidence-1", "claim-1"],
    )
    memory = MemoryRecord(
        memory_id="memory-1",
        kind="case",
        source_run_id="run-1",
        content={"fact": "bounded"},
        provenance="reviewed",
        acceptance_status="accepted",
        version="1.0.0",
    )

    assert spec.name == call.tool_name
    assert result.call_id == call.call_id
    assert proposal.tool_call == call
    assert permission.decision == "allow"
    assert context.budget["remaining_steps"] == 3
    assert task.parent_run_id == context.run_id
    assert message.task_id == task.task_id
    assert memory.source_run_id == context.run_id

@pytest.mark.parametrize("model_type,factory", _contract_instances())
def test_all_task_one_contracts_forbid_undeclared_fields(model_type, factory) -> None:
    payload = factory().model_dump(mode="json")
    payload["undeclared"] = True

    with pytest.raises(ValidationError, match="extra_forbidden"):
        model_type.model_validate(payload)


@pytest.mark.parametrize(
    "factory,field_name",
    [
        (
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                evidence_refs=["same", "same"],
                budget={},
            ),
            "evidence_refs",
        ),
        (
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                claims=["same", "same"],
                budget={},
            ),
            "claims",
        ),
        (
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                failures=["same", "same"],
                budget={},
            ),
            "failures",
        ),
        (
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                allowed_actions=["same", "same"],
                budget={},
            ),
            "allowed_actions",
        ),
        (
            lambda: ContextProjection(
                run_id="run-1",
                stage="stage",
                objective="objective",
                memory_refs=["same", "same"],
                budget={},
            ),
            "memory_refs",
        ),
        (
            lambda: AgentTask(
                task_id="task-1",
                parent_run_id="run-1",
                role="ResearchWorker",
                objective="objective",
                input_refs=["same", "same"],
                output_schema={},
                permission_scope=[],
                budget={},
                status="pending",
            ),
            "input_refs",
        ),
        (
            lambda: AgentTask(
                task_id="task-1",
                parent_run_id="run-1",
                role="ResearchWorker",
                objective="objective",
                input_refs=[],
                output_schema={},
                permission_scope=["same", "same"],
                budget={},
                status="pending",
            ),
            "permission_scope",
        ),
        (
            lambda: AgentMessage(
                message_id="message-1",
                task_id="task-1",
                role="ResearchWorker",
                kind="summary",
                payload={},
                refs=["same", "same"],
            ),
            "refs",
        ),
        (
            lambda: ActionProposal(
                action="finish",
                rationale="done",
                allowed_next_actions=["same", "same"],
            ),
            "allowed_next_actions",
        ),
        (
            lambda: ToolSpec(
                name="demo.tool",
                version="1.0.0",
                description="tool",
                input_schema={},
                output_schema={},
                provenance="test",
                permission="test",
                timeout_seconds=1,
                cost_class="low",
                side_effects=["same", "same"],
            ),
            "side_effects",
        ),
    ],
)
def test_contracts_reject_duplicate_references(factory, field_name) -> None:
    with pytest.raises(ValidationError, match=f"{field_name}.*unique"):
        factory()


@pytest.mark.parametrize(
    "model_type,factory,field_name,bad_value",
    [
        (ActionProposal, lambda: ActionProposal(action="finish", rationale="done"), "action", "invent"),
        (
            PermissionDecision,
            lambda: PermissionDecision(
                call_id="call-1",
                decision="allow",
                reason="ok",
                policy_version="v1",
                actor="policy",
            ),
            "decision",
            "invent",
        ),
        (
            ToolResult,
            lambda: ToolResult(call_id="call-1", status="succeeded", provenance="test"),
            "status",
            "invent",
        ),
        (
            AgentTask,
            lambda: AgentTask(
                task_id="task-1",
                parent_run_id="run-1",
                role="QuantWorker",
                objective="objective",
                output_schema={},
                budget={},
                status="pending",
            ),
            "status",
            "invent",
        ),
        (
            AgentMessage,
            lambda: AgentMessage(
                message_id="message-1",
                task_id="task-1",
                role="QuantWorker",
                kind="proposal",
            ),
            "kind",
            "invent",
        ),
        (
            MemoryRecord,
            lambda: MemoryRecord(
                memory_id="memory-1",
                kind="case",
                source_run_id="run-1",
                provenance="reviewed",
                acceptance_status="accepted",
                version="1.0.0",
            ),
            "acceptance_status",
            "invent",
        ),
    ],
)
def test_closed_contract_status_fields_reject_unknown_values(
    model_type, factory, field_name, bad_value
) -> None:
    payload = factory().model_dump(mode="json")
    payload[field_name] = bad_value

    with pytest.raises(ValidationError):
        model_type.model_validate(payload)


def test_contracts_reject_negative_budgets_and_unbounded_timeouts() -> None:
    with pytest.raises(ValidationError, match="non-negative"):
        AgentTask(
            task_id="task-1",
            parent_run_id="run-1",
            role="QuantWorker",
            objective="objective",
            input_refs=[],
            output_schema={},
            permission_scope=[],
            budget={"max_steps": -1},
            status="pending",
        )

    with pytest.raises(ValidationError, match="non-negative"):
        ContextProjection(
            run_id="run-1",
            stage="stage",
            objective="objective",
            budget={"remaining_tokens": -1},
        )

    with pytest.raises(ValidationError, match="timeout_seconds"):
        ToolSpec(
            name="slow.tool",
            version="1.0.0",
            description="slow",
            input_schema={},
            output_schema={},
            provenance="test",
            permission="test",
            timeout_seconds=301,
            cost_class="high",
            side_effects=[],
        )


def test_tool_call_requires_explicit_runtime_run_validation() -> None:
    call = _tool_call()

    assert call.validate_for_run("run-1") == call
    with pytest.raises(ValueError, match="run_id"):
        call.validate_for_run("run-2")


def test_tool_call_construction_does_not_claim_external_runtime_validation() -> None:
    mismatched_call = _tool_call(run_id="run-from-payload")

    assert mismatched_call.run_id == "run-from-payload"
    with pytest.raises(ValueError, match="does not match"):
        mismatched_call.validate_for_run("current-runtime-run")


@pytest.mark.parametrize(
    "status,provenance",
    [
        ("ADMITTED", "GENERATED"),
        ("admitted", "Model"),
        ("AdMiTtEd", "LLM"),
        ("admitted", "model-generated"),
        ("admitted", "generated_by_llm"),
        ("admitted", "AI_GENERATED"),
    ],
)
def test_generated_evidence_cannot_be_admitted_after_canonicalization(status, provenance) -> None:
    with pytest.raises(ValidationError, match="draft evidence"):
        Evidence(
            evidence_id="evidence-generated",
            source_id="model",
            source_version="1.0.0",
            content="generated text",
            status=status,
            provenance=provenance,
        )


def test_evidence_status_and_provenance_are_canonicalized() -> None:
    evidence = Evidence(
        evidence_id="evidence-official",
        source_id="official",
        source_version="1.0.0",
        content="official text",
        status=" ADMITTED ",
        provenance=" Official ",
    )

    assert evidence.status == "admitted"
    assert evidence.provenance == "official"


def test_task_one_event_types_are_exactly_frozen() -> None:
    expected = (
        "tool_permission_requested",
        "tool_permission_decided",
        "hook_started",
        "hook_finished",
        "context_built",
        "context_compacted",
        "agent_spawned",
        "agent_claimed",
        "agent_message_created",
        "agent_completed",
        "memory_recalled",
        "memory_written",
        "policy_evaluated",
        "policy_promoted",
        "policy_rolled_back",
    )

    assert len(AGENT_RUNTIME_EVENT_TYPES) == 15
    assert tuple(event.value for event in AGENT_RUNTIME_EVENT_TYPES) == expected
    assert set(AGENT_RUNTIME_EVENT_TYPES).issubset(set(EventType))


def test_waiting_subagent_and_budget_have_no_direct_terminal_transitions() -> None:
    terminal_statuses = (
        RunStatus.COMPLETED,
        RunStatus.BLOCKED,
        RunStatus.FAILED,
    )

    for waiting_status in (RunStatus.WAITING_SUBAGENT, RunStatus.WAITING_BUDGET):
        waiting = Run.new(case_id="case-1", scenario_id="scenario-1").transition(
            RunStatus.RUNNING
        ).transition(waiting_status)

        with pytest.raises(ValueError, match="Invalid Run transition"):
            waiting.transition(RunStatus.COMPLETED)
        for terminal_status in terminal_statuses[1:]:
            with pytest.raises(ValueError, match="Invalid Run transition"):
                waiting.transition(terminal_status)
        assert waiting.transition(RunStatus.PENDING).status is RunStatus.PENDING
        assert waiting.transition(RunStatus.CANCELLED).status is RunStatus.CANCELLED


def test_waiting_subagent_and_budget_can_only_be_entered_from_running() -> None:
    pending = Run.new(case_id="case-1", scenario_id="scenario-1")

    for waiting_status in (RunStatus.WAITING_SUBAGENT, RunStatus.WAITING_BUDGET):
        with pytest.raises(ValueError, match="Invalid Run transition"):
            pending.transition(waiting_status)

    running = pending.transition(RunStatus.RUNNING)
    assert running.transition(RunStatus.WAITING_SUBAGENT).status is RunStatus.WAITING_SUBAGENT
    assert running.transition(RunStatus.WAITING_BUDGET).status is RunStatus.WAITING_BUDGET

    run = Run.new(case_id="case-1", scenario_id="scenario-1")
    running = run.transition(RunStatus.RUNNING)
    waiting_permission = running.transition(RunStatus.WAITING_PERMISSION)
    assert waiting_permission.status is RunStatus.WAITING_PERMISSION
    pending = waiting_permission.transition(RunStatus.PENDING)
    running_again = pending.transition(RunStatus.RUNNING)
    assert running_again.transition(RunStatus.WAITING_SUBAGENT).status is RunStatus.WAITING_SUBAGENT
    assert running_again.transition(RunStatus.WAITING_BUDGET).status is RunStatus.WAITING_BUDGET

    with pytest.raises(ValueError, match="Invalid Run transition"):
        waiting_permission.transition(RunStatus.COMPLETED)
