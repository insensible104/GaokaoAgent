from __future__ import annotations

from pathlib import Path

from pathfinder_harness.domain import EventType, Gate, GateStatus, HumanTask
from pathfinder_harness.flows.recommendation_runtime import (
    RecommendationFlowInput,
    RecommendationFlowResult,
)
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


class FakeRecommendationFlow:
    def __init__(self, result: RecommendationFlowResult):
        self.result = result
        self.inputs: list[RecommendationFlowInput] = []

    def run(self, flow_input: RecommendationFlowInput) -> RecommendationFlowResult:
        self.inputs.append(flow_input)
        return self.result.model_copy(update={"run_id": flow_input.run_id, "case_id": flow_input.case_id})


def _runtime(tmp_path: Path, flow: FakeRecommendationFlow) -> HarnessRuntime:
    return HarnessRuntime(
        SQLiteStore(tmp_path / "harness.db"),
        recommendation_flow=flow,
    )


def test_recommendation_flow_is_executed_by_worker_and_projected(tmp_path: Path) -> None:
    flow = FakeRecommendationFlow(
        RecommendationFlowResult.completed(
            case_id="case",
            run_id="pending",
            report_markdown="# Recommendation draft",
            claim_boundary="construction_process_only",
        )
    )
    runtime = _runtime(tmp_path, flow)
    runtime.create_case(
        "case",
        "recommendation_v1",
        {
            "flow": "recommendation",
            "message": "620 score, rank 12000, physics",
            "score": 620,
            "rank": 12000,
            "subject_group": "physics",
        },
    )
    run = runtime.create_run("case")

    completed = runtime.run_pending_once()
    assert completed is not None
    assert completed.status.value == "completed"
    assert flow.inputs[0].score == 620
    assert any(event.event_type is EventType.ARTIFACT_CREATED for event in runtime.list_events(run.run_id))
    projection = runtime.get_projection(run.run_id)
    assert projection.status.value == "completed"
    assert projection.artifacts[0].kind == "recommendation_flow"
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.PASS


def test_recommendation_flow_human_gate_is_resumable(tmp_path: Path) -> None:
    task = HumanTask(
        task_id="task_pending",
        run_id="pending",
        kind="profile_missing",
        prompt="Please provide rank",
        required_fields=["rank"],
    )
    flow = FakeRecommendationFlow(
        RecommendationFlowResult(
            case_id="case",
            run_id="pending",
            outcome="human_required",
            report_markdown="",
            claim_boundary="construction_process_only",
            gate=Gate(
                gate_id="gate_pending",
                status=GateStatus.HUMAN_REVIEW,
                reason="rank is required",
            ),
            human_task=task,
        )
    )
    runtime = _runtime(tmp_path, flow)
    runtime.create_case("case", "recommendation_v1", {"flow": "recommendation", "score": 620})
    run = runtime.create_run("case")

    waiting = runtime.run_pending_once()
    assert waiting is not None
    assert waiting.status.value == "waiting_human"
    tasks = runtime.store.get_human_tasks(run.run_id)
    assert tasks and tasks[0].status == "open"

