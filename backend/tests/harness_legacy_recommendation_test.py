from pathfinder_harness.adapters.legacy import LegacyFlowAdapter
from pathfinder_harness.domain import GateStatus
from pathfinder_harness.flows.legacy_recommendation import LegacyRecommendationFlow
from pathfinder_harness.flows.recommendation_runtime import RecommendationFlowInput


def _input(**updates):
    value = {
        "case_id": "case-legacy",
        "run_id": "run-legacy",
        "message": "score 620, rank 12000, physics",
        "score": 620,
        "rank": 12000,
        "subject_group": "physics",
        "inputs": {},
        "claim_boundary": "construction_process_only",
    }
    value.update(updates)
    return RecommendationFlowInput(**value)


def test_legacy_graph_output_is_wrapped_as_bounded_artifact() -> None:
    flow = LegacyRecommendationFlow(
        LegacyFlowAdapter(
            runner=lambda _payload: {
                "report_draft": {"full_markdown": "# Draft"},
                "game_matrix": {"choices": []},
            }
        )
    )

    result = flow.run(_input())

    assert result.outcome == "completed"
    assert result.report_markdown == "# Draft"
    assert result.gate.status is GateStatus.PASS
    assert result.claims[0].status == "draft"
    assert result.claims[0].evidence_refs == []
    assert result.artifact_content["legacy_response"]["status"] == "completed"


def test_missing_profile_is_human_required_before_legacy_graph_invocation() -> None:
    called = False

    def runner(_payload):
        nonlocal called
        called = True
        return {}

    flow = LegacyRecommendationFlow(LegacyFlowAdapter(runner=runner))
    result = flow.run(_input(score=None, rank=None, subject_group=""))

    assert result.outcome == "human_required"
    assert result.gate.status is GateStatus.HUMAN_REVIEW
    assert result.human_task is not None
    assert called is False


def test_legacy_failure_keeps_typed_failure_and_trace_in_artifact() -> None:
    flow = LegacyRecommendationFlow(LegacyFlowAdapter(runner=None))

    result = flow.run(_input())

    assert result.outcome == "blocked"
    assert result.artifact_content["legacy_failure"]["code"] == "legacy_runner_unconfigured"
    assert result.artifact_content["legacy_trace"]["runner_configured"] is False


def test_rejected_history_cannot_become_a_completed_research_draft() -> None:
    blocker = {"code": "history_not_admitted", "reasons": ["unknown_lineage"]}
    state = {
        "quantitative_blocker": blocker,
        "research_report": "source checking only",
        "report_draft": {"full_markdown": "stale report"},
        "game_matrix": {"stale": True},
    }
    flow = LegacyRecommendationFlow(LegacyFlowAdapter(runner=lambda _: state))
    result = flow.run(_input())
    assert result.outcome == "blocked"
    assert result.gate.status is GateStatus.BLOCKED
    assert not result.report_markdown
    assert not result.claims
    assert result.artifact_content["state"]["quantitative_blocker"] == blocker
    assert result.artifact_content["state"]["research_report"] == state["research_report"]
    assert result.artifact_content["state"]["game_matrix"] is None
    assert result.artifact_content["state"]["report_draft"] is None


def test_worker_projection_preserves_quantitative_rejection(tmp_path):
    from pathfinder_harness.runtime import HarnessRuntime
    from pathfinder_harness.store import SQLiteStore

    blocker = {"code": "history_not_admitted", "reasons": ["unknown_lineage"]}
    flow = LegacyRecommendationFlow(LegacyFlowAdapter(runner=lambda _: {
        "quantitative_blocker": blocker, "research_report": "source checking only",
    }))
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "harness.db"), recommendation_flow=flow)
    runtime.create_case("case-rejected", "recommendation_v1", {
        "flow": "recommendation", "score": 620, "rank": 12000, "subject_group": "physics",
    })
    run = runtime.create_run("case-rejected")
    finished = runtime.run_pending_once()
    assert finished.status.value == "blocked"
    projection = runtime.get_projection(run.run_id)
    assert projection.status.value == "blocked"
    assert projection.gate.status is GateStatus.BLOCKED
    artifact = next(item for item in projection.artifacts if item.kind == "recommendation_flow")
    assert artifact.content["report_markdown"] == ""
    assert artifact.content["flow"]["state"]["quantitative_blocker"] == blocker
