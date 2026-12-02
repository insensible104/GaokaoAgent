from __future__ import annotations

from typing import Any

from models.game_matrix import MajorGroupRow, MajorOption, QuotaBucket, StrategyTag
from models.user_profile import UserProfile
from pathfinder_harness.domains.gaokao.quant.adapter import QuantDomainAdapter
from pathfinder_harness.domains.gaokao.quant.policy import DecisionPolicy
from pathfinder_harness.flows.recommendation import (
    LegacySafeRecommendationAdapter,
    RecommendationEvidenceInput,
    RecommendationFlow,
    RecommendationFlowInput,
    RecommendationOutcome,
)
from recommendation.data_vintage import RecommendationDataVintage


def _row(*, code: str = "G01", admission_prob: float = 0.72) -> MajorGroupRow:
    options = [
        MajorOption(
            school_code="S001",
            school_name="Example University",
            major_group_code=code,
            major_code=f"{code}-01",
            major_name="Computer Science",
            plan_quota=10,
            historical_min_ranks={2024: 12000, 2025: 11800},
        ),
        MajorOption(
            school_code="S001",
            school_name="Example University",
            major_group_code=code,
            major_code=f"{code}-02",
            major_name="Information Engineering",
            plan_quota=8,
            historical_min_ranks={2024: 13500, 2025: 13200},
        ),
    ]
    return MajorGroupRow(
        school_name="Example University",
        school_code="S001",
        major_group_code=code,
        major_list=[option.major_name for option in options],
        major_count=len(options),
        major_options=options,
        admission_prob=admission_prob,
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


def _vintage(*, ready: bool = True) -> RecommendationDataVintage:
    return RecommendationDataVintage(
        target_year=2026,
        latest_historical_admission_year=2025,
        enrollment_plan_year=2026,
        rank_table_year=2026,
        formal_recommendation_ready=ready,
        limitations=[] if ready else ["stale data"],
    )


def _evidence(*, status: str = "admitted") -> RecommendationEvidenceInput:
    return RecommendationEvidenceInput(
        evidence_id="ev-official-plan",
        source_id="official://example/plan-2026",
        source_version="2026-01-01",
        content="Official 2026 enrollment plan excerpt.",
        claim="The 2026 enrollment plan is available for this candidate.",
        status=status,
        provenance="official_source",
    )


def _input(
    *,
    profile: UserProfile | None = None,
    vintage: RecommendationDataVintage | None = None,
    evidence: list[RecommendationEvidenceInput] | None = None,
) -> RecommendationFlowInput:
    return RecommendationFlowInput(
        case_id="case-recommendation",
        run_id="run-recommendation",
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
        data_vintage=vintage or _vintage(),
        evidence=evidence if evidence is not None else [_evidence()],
    )


def test_complete_flow_produces_all_auditable_stages() -> None:
    result = RecommendationFlow().run(_input())

    assert result.outcome is RecommendationOutcome.COMPLETED
    assert result.profile_audit.status == "passed"
    assert len(result.quant_plan.items) == 1
    assert result.portfolio.plan.choices
    assert result.report_draft.recommendation_count == 1
    assert result.decision_trace[0].candidate_id == "candidate-1"
    assert result.claim_boundary.allowed_claims
    assert result.claims[0].evidence_refs == ["ev-official-plan"]
    assert result.gate.status == "pass"


def test_missing_score_rank_or_subject_group_requires_human_input() -> None:
    profile = UserProfile(score=None, rank=None, subject_group="")

    result = RecommendationFlow().run(_input(profile=profile))

    assert result.outcome is RecommendationOutcome.HUMAN_REQUIRED
    assert result.gate.status == "human_required"
    assert result.human_required_fields == ["score", "rank", "subject_group"]
    assert result.portfolio is None
    assert result.report_draft.recommendation_count == 0


def test_unready_data_vintage_blocks_formal_recommendation() -> None:
    result = RecommendationFlow().run(_input(vintage=_vintage(ready=False)))

    assert result.outcome is RecommendationOutcome.BLOCKED
    assert result.gate.status == "blocked"
    assert any("data vintage" in reason for reason in result.blocked_reasons)
    assert result.portfolio is None


def test_missing_evidence_requires_human_review_instead_of_claiming_support() -> None:
    result = RecommendationFlow().run(_input(evidence=[]))

    assert result.outcome is RecommendationOutcome.HUMAN_REQUIRED
    assert result.gate.status == "human_required"
    assert result.claims == []
    assert result.human_task is not None
    assert "evidence" in result.human_task.prompt.lower()


class ExplodingLegacyAdapter(LegacySafeRecommendationAdapter):
    def build_quant_scorecard(self, candidate: Any, profile: UserProfile) -> Any:
        raise RuntimeError("legacy scorecard failed")


def test_legacy_logic_exception_is_blocked_and_is_not_silently_recommended() -> None:
    result = RecommendationFlow(adapter=ExplodingLegacyAdapter()).run(_input())

    assert result.outcome is RecommendationOutcome.BLOCKED
    assert result.gate.status == "blocked"
    assert any("legacy scorecard failed" in reason for reason in result.blocked_reasons)
    assert result.portfolio is None
    assert result.claims == []


def test_claim_boundary_excludes_admission_or_outcome_guarantees() -> None:
    result = RecommendationFlow().run(_input())

    boundary = result.claim_boundary
    assert "ranking candidate" in boundary.allowed_claims
    assert "guaranteed admission" in boundary.forbidden_claims
    assert "2026 admission outcome" in boundary.forbidden_claims
    assert all("guaranteed" not in claim.text.lower() for claim in result.claims)


def test_decision_policy_hard_guard_blocks_delivery_without_changing_quant_math() -> None:
    result = RecommendationFlow(
        quant_adapter=QuantDomainAdapter(
            decision_policy=DecisionPolicy(max_individual_tail_risk=0.10)
        )
    ).run(_input())

    assert result.outcome is RecommendationOutcome.BLOCKED
    assert result.portfolio is None
    assert any("individual_tail_assignment_risk" in reason for reason in result.blocked_reasons)
