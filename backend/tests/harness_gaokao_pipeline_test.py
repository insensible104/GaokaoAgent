from __future__ import annotations

from typing import Any

from models.game_matrix import MajorGroupRow, MajorOption, QuotaBucket, StrategyTag
from models.user_profile import UserProfile
from pathfinder_harness.adapters.model_adapter import FakeModelAdapter, ModelProposal
from pathfinder_harness.flows.recommendation import (
    RecommendationFlow,
    RecommendationFlowInput,
)
from pathfinder_harness.gaokao_pipeline import (
    PIPELINE_ROLE_ORDER,
    GaokaoPipeline,
    PipelineOutcome,
)
from recommendation.data_vintage import RecommendationDataVintage


class _ConfiguredFakeModelAdapter(FakeModelAdapter):
    provider = "test-provider"


class _ConfiguredQwenAdapter(FakeModelAdapter):
    provider = "qwen"


def _row() -> MajorGroupRow:
    options = [
        MajorOption(
            school_code="S001",
            school_name="Example University",
            major_group_code="G01",
            major_code="G01-01",
            major_name="Computer Science",
            plan_quota=10,
            historical_min_ranks={2024: 12000, 2025: 11800},
        ),
        MajorOption(
            school_code="S001",
            school_name="Example University",
            major_group_code="G01",
            major_code="G01-02",
            major_name="Information Engineering",
            plan_quota=8,
            historical_min_ranks={2024: 13500, 2025: 13200},
        ),
    ]
    return MajorGroupRow(
        school_name="Example University",
        school_code="S001",
        major_group_code="G01",
        major_list=[option.major_name for option in options],
        major_count=len(options),
        major_options=options,
        admission_prob=0.72,
        min_rank_pred=12500,
        rank_diff=500,
        rank_ci_lower=11500,
        rank_ci_upper=14000,
        quota=18,
        quota_bucket=QuotaBucket.MEDIUM,
        quota_stability_score=0.8,
        variance_opportunity_score=0.25,
        adjustment_risk=0.1,
        tail_assignment_risk=0.2,
        major_utility_mean=0.72,
        major_utility_min=0.55,
        major_utility_dispersion=0.17,
        strategy_tag=StrategyTag.TARGET,
    )


def _input(*, profile: UserProfile | None = None, evidence: list[dict[str, Any]] | None = None) -> RecommendationFlowInput:
    return RecommendationFlowInput(
        case_id="case-pipeline",
        run_id="run-pipeline",
        target_year=2026,
        profile=profile
        or UserProfile(
            score=620,
            rank=12000,
            subject_group="physics",
            preferred_majors=["Computer Science"],
        ),
        candidates=[
            {
                "candidate_id": "candidate-1",
                "row": _row(),
                "school_major_score": 0.8,
                "city_preference_score": 1.0,
                "historical_data": [
                    {"year": 2024, "min_rank": 12000},
                    {"year": 2025, "min_rank": 11800},
                ],
                "quota_stability": 0.8,
            }
        ],
        data_vintage=RecommendationDataVintage(
            target_year=2026,
            latest_historical_admission_year=2025,
            enrollment_plan_year=2026,
            rank_table_year=2026,
            formal_recommendation_ready=True,
            limitations=[],
        ),
        evidence=(
            evidence
            if evidence is not None
            else [
                {
                    "evidence_id": "ev-official-plan",
                    "source_id": "official://example/plan-2026",
                    "source_version": "2026-01-01",
                    "content": "Official 2026 enrollment plan excerpt.",
                    "claim": "The 2026 enrollment plan is available.",
                    "status": "admitted",
                    "provenance": "official_source",
                }
            ]
        ),
    )


def test_golden_pipeline_runs_fixed_roles_and_returns_bounded_report() -> None:
    result = GaokaoPipeline(recommendation_flow=RecommendationFlow()).run(_input())

    assert result.outcome is PipelineOutcome.COMPLETED
    assert tuple(trace.role for trace in result.role_traces) == PIPELINE_ROLE_ORDER
    assert [message.role for message in result.task_messages] == list(PIPELINE_ROLE_ORDER)
    assert result.provider_status.configured is False
    assert result.provider_status.active_provider == "fixture"
    assert result.report_draft
    assert "admission" not in result.report_draft.lower()
    assert result.human_task is None
    assert result.gates[-1].status.value == "pass"
    quant_message = next(message for message in result.task_messages if message.role == "QuantWorker")
    quant_proposal = quant_message.payload["proposal"]
    assert quant_proposal["policy_version"] == "gaokao_quant_policy_v1"
    assert quant_proposal["data_vintage"] == "target=2026;history=2025;plan=2026;rank=2026"
    assert quant_proposal["factor_observation_count"] > 0


def test_missing_profile_stops_at_human_gate_without_research_provider_call() -> None:
    adapter = FakeModelAdapter(ModelProposal(candidate="unused", rationale="unused"))

    result = GaokaoPipeline(research_adapter=adapter).run(
        _input(profile=UserProfile(score=None, rank=None, subject_group=""))
    )

    assert result.outcome is PipelineOutcome.HUMAN_REQUIRED
    assert result.human_task is not None
    assert set(result.human_task.required_fields) == {"score", "rank", "subject_group"}
    assert result.gates[0].status.value == "human_review"
    assert adapter.calls == []


def test_non_admitted_evidence_is_blocked_by_risk_guardian() -> None:
    result = GaokaoPipeline().run(
        _input(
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
    )

    assert result.outcome is PipelineOutcome.BLOCKED
    assert result.human_task is None
    assert any("admitted evidence" in reason for reason in result.blocked_reasons)
    assert any(gate.status.value == "blocked" for gate in result.gates)
    assert result.role_traces[-1].role == "RiskGuardian"


def test_unconfigured_deepseek_is_not_reported_as_a_real_provider() -> None:
    result = GaokaoPipeline().run(_input())

    assert result.provider_status.requested_provider == "deepseek"
    assert result.provider_status.configured is False
    assert result.provider_status.active_provider == "fixture"
    assert all(trace.provider != "deepseek" for trace in result.role_traces if trace.provider)


def test_pipeline_uses_explicit_model_adapter_and_reports_its_provider() -> None:
    adapter = _ConfiguredFakeModelAdapter(
        ModelProposal(candidate="configured candidate", rationale="configured rationale"),
        model="configured-model",
    )

    result = GaokaoPipeline(model_adapter=adapter).run(_input())

    assert adapter.calls
    assert result.research_proposal is not None
    assert result.research_proposal.candidate == "configured candidate"
    assert result.provider_status.configured is True
    assert result.provider_status.active_provider == "test-provider"
    assert result.provider_status.model == "configured-model"
    assert result.role_traces[2].provider == "test-provider"


def test_pipeline_reports_the_selected_compatible_provider() -> None:
    adapter = _ConfiguredQwenAdapter(
        ModelProposal(candidate="qwen candidate", rationale="qwen rationale"),
        model="qwen-plus",
    )

    result = GaokaoPipeline(model_adapter=adapter).run(_input())

    assert result.provider_status.requested_provider == "qwen"
    assert result.provider_status.active_provider == "qwen"
    assert result.provider_status.configured is True
    assert result.provider_status.model == "qwen-plus"


def test_risk_guardian_preserves_forbidden_2026_outcome_boundary() -> None:
    result = GaokaoPipeline().run(_input())

    boundary = result.claim_boundary
    assert boundary is not None
    assert "2026 admission outcome" in boundary.forbidden_claims
    assert "guaranteed admission" in boundary.forbidden_claims
    assert all("guarantee" not in claim.text.lower() for claim in result.claims)
    assert result.gates[-2].status.value == "pass"
