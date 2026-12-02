from __future__ import annotations

from pathlib import Path

from harness_gaokao_pipeline_test import _input

from models.user_profile import UserProfile
from pathfinder_harness.acceptance import accept_run
from pathfinder_harness.domain import EventType, GateStatus, RunStatus
from pathfinder_harness.gaokao_pipeline import GaokaoPipeline
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.scenario_registry import QUANT_DECISION_RUN
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.worker import run_once


def _runtime(tmp_path: Path) -> HarnessRuntime:
    return HarnessRuntime(
        SQLiteStore(tmp_path / "harness.db"),
        worker_id="gaokao-test-worker",
        gaokao_pipeline=GaokaoPipeline(),
    )


def _create_gaokao_case(runtime: HarnessRuntime, case_id: str, flow_input) -> object:
    case = runtime.create_case(
        case_id,
        "gaokao_pipeline_v1",
        {"pipeline_input": flow_input.model_dump(mode="json")},
    )
    return case


def test_gaokao_opt_in_routes_worker_to_injected_pipeline_and_projects_completed_result(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    case = _create_gaokao_case(runtime, "gaokao-complete", _input())
    run = runtime.create_run(case.case_id)

    assert run.flow_id == "gaokao_pipeline_v1"
    assert run.flow_version == "1.0.0"
    assert run_once(runtime=runtime, worker_id="gaokao-worker") == run.run_id

    completed = runtime.store.get_run(run.run_id)
    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    checkpoint = runtime.store.get_checkpoint(run.run_id, "gaokao_pipeline")
    assert checkpoint is not None
    assert checkpoint.status == "completed"
    projection = runtime.get_projection(run.run_id)
    assert projection.status is RunStatus.COMPLETED
    assert projection.current_stage == "gaokao_pipeline"
    assert projection.artifacts[0].kind == "gaokao_pipeline"
    assert projection.evidence
    assert projection.claims
    assert projection.decision is not None
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.PASS
    assert runtime.replay(run.run_id).matches
    pipeline_events = [
        event
        for event in runtime.list_events(run.run_id)
        if event.event_type is EventType.TOOL_SUCCEEDED
        and event.payload.get("tool") == "gaokao_pipeline"
    ]
    assert pipeline_events[0].payload["quant"]["policy_version"] == "gaokao_quant_policy_v1"
    assert pipeline_events[0].payload["quant"]["factor_observation_count"] > 0
    factor_events = [
        event for event in runtime.list_events(run.run_id) if event.event_type is EventType.FACTOR_COMPUTED
    ]
    policy_events = [
        event for event in runtime.list_events(run.run_id) if event.event_type is EventType.POLICY_EVALUATED
    ]
    assert len(factor_events) == pipeline_events[0].payload["quant"]["factor_observation_count"]
    assert factor_events[0].payload["candidate_id"] == "candidate-1"
    assert factor_events[0].payload["contribution"] is not None
    assert policy_events[0].payload["policy_version"] == "gaokao_quant_policy_v1"
    assert any(event.payload.get("scope") == "portfolio" for event in policy_events)
    assert [event.event_type for event in runtime.list_events(run.run_id)].count(
        EventType.RUN_COMPLETED
    ) == 1


def test_gaokao_research_worker_uses_durable_agent_stage_without_admitting_model_text(
    tmp_path: Path,
) -> None:
    runtime = _runtime(tmp_path)
    case = _create_gaokao_case(runtime, "gaokao-agent-research", _input())
    run = runtime.create_run(case.case_id)

    completed = runtime.run_pending_once()

    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    events = runtime.list_events(run.run_id)
    agent_events = [
        event
        for event in events
        if event.payload.get("stage") == "gaokao_research"
        and event.event_type in {EventType.CONTEXT_BUILT, EventType.AGENT_COMPLETED}
    ]
    assert [event.event_type for event in agent_events] == [
        EventType.CONTEXT_BUILT,
        EventType.AGENT_COMPLETED,
    ]
    assert agent_events[-1].payload["status"] == "completed"

    projection = runtime.get_projection(run.run_id)
    assert projection.artifacts
    pipeline = projection.artifacts[0].content["pipeline"]
    assert pipeline["research_proposal"]["candidate"] == "fixture research candidate"
    assert all(
        "fixture research candidate" not in repr(evidence.model_dump(mode="json"))
        for evidence in projection.evidence
    )
    assert any(
        event.event_type is EventType.POLICY_EVALUATED
        and event.payload.get("policy_version") == "gaokao_quant_policy_v1"
        for event in events
    )
    assert runtime.replay(run.run_id).matches


def test_gaokao_pipeline_human_required_is_durable_and_replayable(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    incomplete = _input(
        profile=UserProfile(score=None, rank=None, subject_group="")
    )
    case = _create_gaokao_case(runtime, "gaokao-human", incomplete)
    run = runtime.create_run(case.case_id)

    waiting = runtime.run_pending_once()

    assert waiting is not None
    assert waiting.status is RunStatus.WAITING_HUMAN
    checkpoint = runtime.store.get_checkpoint(run.run_id, "gaokao_pipeline")
    assert checkpoint is not None
    assert checkpoint.status == "waiting_human"
    projection = runtime.get_projection(run.run_id)
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.HUMAN_REVIEW
    assert len(projection.human_tasks) == 1
    assert runtime.replay(run.run_id).matches
    assert EventType.HUMAN_REQUESTED in [event.event_type for event in runtime.list_events(run.run_id)]


def test_quant_decision_v0_routes_native_pipeline_and_passes_acceptance(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    case = runtime.create_case(
        "quant-decision-v0",
        "quant_decision_v0",
        {"pipeline_input": _input().model_dump(mode="json")},
    )
    run = runtime.create_run(case.case_id)

    completed = runtime.run_pending_once()

    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    report = accept_run(
        QUANT_DECISION_RUN,
        runtime.get_projection(run.run_id),
        runtime.list_events(run.run_id),
        inputs=case.inputs,
        replay=runtime.replay(run.run_id),
    )
    assert report.accepted is True
    assert report.replay_mismatch is False


def test_gaokao_pipeline_blocked_is_durable_without_network(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    blocked_input = _input(
        evidence=[
            {
                "evidence_id": "ev-generated",
                "source_id": "model://draft",
                "source_version": "fixture-1",
                "content": "Generated research text.",
                "claim": "A generated claim.",
                "status": "draft",
                "provenance": "generated",
            }
        ]
    )
    case = _create_gaokao_case(runtime, "gaokao-blocked", blocked_input)
    run = runtime.create_run(case.case_id)

    blocked = runtime.run_pending_once()

    assert blocked is not None
    assert blocked.status is RunStatus.BLOCKED
    checkpoint = runtime.store.get_checkpoint(run.run_id, "gaokao_pipeline")
    assert checkpoint is not None
    assert checkpoint.status == "blocked"
    projection = runtime.get_projection(run.run_id)
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.BLOCKED
    assert projection.decision is not None
    assert runtime.replay(run.run_id).matches


def test_non_gaokao_case_does_not_call_injected_gaokao_pipeline(tmp_path: Path) -> None:
    class ShouldNotRun:
        def run(self, _flow_input):
            raise AssertionError("default Case unexpectedly entered GaokaoPipeline")

    runtime = HarnessRuntime(
        SQLiteStore(tmp_path / "harness.db"),
        gaokao_pipeline=ShouldNotRun(),
    )
    case = runtime.create_case(
        "fixture-default",
        "real_case_v0",
        {"source_text": "offline fixture evidence"},
    )
    run = runtime.create_run(case.case_id)

    completed = runtime.run_pending_once()

    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    assert runtime.store.get_checkpoint(run.run_id, "gaokao_pipeline") is None
