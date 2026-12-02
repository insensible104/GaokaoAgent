from __future__ import annotations

import pandas as pd
import pytest

from models.game_matrix import MajorGroupRow, MajorOption, QuotaBucket, StrategyTag
from models.user_profile import UserProfile
from pathfinder_harness.domains.gaokao.quant.adapter import QuantDomainAdapter
from pathfinder_harness.domains.gaokao.quant.contracts import (
    FactorObservation,
    PortfolioDecision,
    QuantDecision,
)
from pathfinder_harness.flows.recommendation import (
    RecommendationFlow,
    RecommendationFlowInput,
)
from recommendation.data_vintage import RecommendationDataVintage
from recommendation.quant_scorecard import build_quant_scorecard


def _profile() -> UserProfile:
    return UserProfile(
        score=620,
        rank=12000,
        subject_group="physics",
        preferred_majors=["Computer Science"],
    )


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
            user_utility=0.85,
        ),
        MajorOption(
            school_code="S001",
            school_name="Example University",
            major_group_code="G01",
            major_code="G01-02",
            major_name="Information Engineering",
            plan_quota=8,
            historical_min_ranks={2024: 13500, 2025: 13200},
            user_utility=0.65,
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


def _scorecard(row: MajorGroupRow):
    return build_quant_scorecard(
        hist_data=pd.DataFrame(
            [
                {"year": 2024, "min_rank": 12000},
                {"year": 2025, "min_rank": 11800},
            ]
        ),
        user_rank=12000,
        min_rank_pred=row.min_rank_pred,
        rank_ci_lower=row.rank_ci_lower,
        rank_ci_upper=row.rank_ci_upper,
        quota_stability=0.8,
    )


def test_quant_contracts_reject_invalid_factor_values() -> None:
    with pytest.raises(ValueError):
        FactorObservation(
            factor_id="gaokao.rank_buffer",
            family="admission_margin",
            value=1.2,
            confidence=0.8,
            coverage=1.0,
            data_vintage="target=2026",
        )

    decision = QuantDecision(
        candidate_id="candidate-1",
        group_admission_prob=0.72,
        front_major_hit_prob=0.55,
        quant_score=0.70,
        arbitrage_score=0.60,
        front_major_arbitrage_score=0.40,
        relative_lift=0.50,
        personal_acceptability=0.70,
        sacrifice_cost=0.20,
        tail_assignment_risk=0.20,
        rebound_risk=0.10,
        data_vintage="target=2026",
    )
    assert decision.claim_boundary == "candidate_opportunity_only"


def test_quant_domain_adapter_binds_factor_observations_to_legacy_scores() -> None:
    row = _row()
    evaluation = QuantDomainAdapter().evaluate_candidate(
        candidate_id="candidate-1",
        row=row,
        profile=_profile(),
        school_major_score=0.8,
        city_preference_score=1.0,
        scorecard=_scorecard(row),
        quota_stability=0.8,
        data_vintage="target=2026;history=2025;plan=2026;rank=2026",
        evidence_refs=["ev-official-plan"],
    )

    factor_ids = {factor.factor_id for factor in evaluation.decision.factor_observations}
    assert evaluation.decision.candidate_id == "candidate-1"
    assert evaluation.decision.arbitrage_score == evaluation.row.arbitrage_score
    assert evaluation.decision.front_major_hit_prob == evaluation.row.front_major_hit_prob
    assert evaluation.decision.group_admission.factor_refs
    assert evaluation.decision.assignment.tail_assignment_risk == evaluation.decision.tail_assignment_risk
    assert evaluation.decision.opportunity.factor_refs
    assert all(
        factor.factor_id in evaluation.decision.factor_contributions
        for factor in evaluation.decision.factor_observations
    )
    assert {"gaokao.rank_buffer", "gaokao.market_discount", "gaokao.tail_assignment_risk"} <= factor_ids
    assert evaluation.decision.evidence_refs == ["ev-official-plan"]
    assert evaluation.decision.policy_version == "gaokao_quant_policy_v1"
    assert evaluation.row.market_evidence_cards


def test_portfolio_decision_records_selection_and_risk_boundary() -> None:
    row = _row()
    adapter = QuantDomainAdapter()
    evaluation = adapter.evaluate_candidate(
        candidate_id="candidate-1",
        row=row,
        profile=_profile(),
        school_major_score=0.8,
        city_preference_score=1.0,
        scorecard=_scorecard(row),
        quota_stability=0.8,
        data_vintage="target=2026;history=2025;plan=2026;rank=2026",
        evidence_refs=["ev-official-plan"],
    )
    portfolio = adapter.build_portfolio_decision(
        decisions=[evaluation.decision],
        ranked_candidate_ids=["candidate-1"],
        selected_candidate_ids=["candidate-1"],
        expected_admission_prob=0.72,
        expected_tail_risk=0.20,
        data_vintage="target=2026;history=2025;plan=2026;rank=2026",
    )

    assert isinstance(portfolio, PortfolioDecision)
    assert portfolio.selected_candidate_ids == ["candidate-1"]
    assert portfolio.strategy_mix == {"target": 1}
    assert portfolio.constraints_checked["claim_boundary"] == "pass"
    assert "uncalibrated_probability" in portfolio.risk_flags


def test_recommendation_flow_exposes_native_quant_decisions() -> None:
    vintage = RecommendationDataVintage(
        target_year=2026,
        latest_historical_admission_year=2025,
        enrollment_plan_year=2026,
        rank_table_year=2026,
        formal_recommendation_ready=True,
    )
    result = RecommendationFlow().run(
        RecommendationFlowInput(
            case_id="case-quant",
            run_id="run-quant",
            target_year=2026,
            profile=_profile(),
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
            data_vintage=vintage,
            evidence=[
                {
                    "evidence_id": "ev-official-plan",
                    "source_id": "official://example/plan-2026",
                    "source_version": "2026-01-01",
                    "content": "Official 2026 enrollment plan excerpt.",
                    "claim": "The 2026 enrollment plan is available.",
                    "provenance": "official_source",
                }
            ],
        )
    )

    assert result.quant_plan.policy_version == "gaokao_quant_policy_v1"
    assert result.quant_plan.data_vintage == "target=2026;history=2025;plan=2026;rank=2026"
    assert result.quant_plan.decisions[0].factor_observations
    assert result.quant_plan.items[0].decision == result.quant_plan.decisions[0]
    assert result.quant_plan.portfolio_decision is not None
    assert result.portfolio.ranked_rows[0].arbitrage_score > 0
