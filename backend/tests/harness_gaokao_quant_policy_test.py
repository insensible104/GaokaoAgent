from __future__ import annotations

import pytest

from models.game_matrix import (
    AdjustmentAdvice,
    StrategyTag,
    VolunteerChoice,
    VolunteerPlan,
)
from pathfinder_harness.domains.gaokao.quant.contracts import (
    FactorDefinition,
    FactorObservation,
    GroupAdmissionDecision,
    MajorAssignmentDecision,
    OpportunityDecision,
    PolicyEvaluation,
    QuantDecision,
)
from pathfinder_harness.domains.gaokao.quant.policy import DecisionPolicy
from pathfinder_harness.domains.gaokao.quant.registry import (
    build_default_factor_registry,
)
from pathfinder_harness.domains.gaokao.quant.shadow import QuantPromotionGate


def _decision(*, candidate_id: str = "candidate-1", tail: float = 0.2, evidence: bool = True) -> QuantDecision:
    return QuantDecision(
        candidate_id=candidate_id,
        group_admission_prob=0.72,
        front_major_hit_prob=0.55,
        quant_score=0.70,
        arbitrage_score=0.60,
        front_major_arbitrage_score=0.40,
        relative_lift=0.50,
        personal_acceptability=0.70,
        sacrifice_cost=0.20,
        tail_assignment_risk=tail,
        rebound_risk=0.10,
        strategy_role="target",
        strategy_tag="target",
        risk_band="thin_target",
        evidence_refs=["ev-1"] if evidence else [],
        data_vintage="target=2026;history=2025;plan=2026;rank=2026",
    )


def _plan(*, tail: float = 0.2, blacklist: int = 0) -> VolunteerPlan:
    return VolunteerPlan(
        choices=[
            VolunteerChoice(
                choice_index=1,
                school_code="S001",
                school_name="Example University",
                major_group_code="G01",
                strategy_tag=StrategyTag.TARGET,
                adjustment_advice=AdjustmentAdvice.CAUTIOUS,
                tail_assignment_risk=tail,
            )
        ],
        expected_admission_prob=0.72,
        expected_tail_risk=tail,
        blacklist_violation_count=blacklist,
    )


def test_factor_registry_requires_definition_for_observation() -> None:
    registry = build_default_factor_registry()
    observation = FactorObservation(
        candidate_id="candidate-1",
        factor_id="gaokao.rank_buffer",
        family="admission_margin",
        value=0.7,
        confidence=0.8,
        coverage=1.0,
        data_vintage="target=2026",
    )

    assert registry.require("gaokao.rank_buffer").formula_or_rule
    assert registry.validate_observation(observation) == observation
    with pytest.raises(KeyError, match="Unknown factor"):
        registry.validate_observation(observation.model_copy(update={"factor_id": "gaokao.unknown"}))

    with pytest.raises(ValueError):
        FactorDefinition(
            factor_id="bad",
            factor_version="1.0.0",
            name="bad",
            family="bad",
            direction="support",
            formula_or_rule="",
            input_fields=[],
            normalization="none",
            missing_policy="fail",
            data_vintage="target=2026",
        )


def test_quant_decision_exposes_group_assignment_and_opportunity_layers() -> None:
    decision = _decision()
    assert isinstance(decision.group_admission, GroupAdmissionDecision)
    assert isinstance(decision.assignment, MajorAssignmentDecision)
    assert isinstance(decision.opportunity, OpportunityDecision)


def test_decision_policy_blocks_hard_tail_and_blacklist_violations() -> None:
    evaluation = DecisionPolicy(max_individual_tail_risk=0.6).evaluate(
        plan=_plan(tail=0.8, blacklist=1),
        decisions=[_decision(tail=0.8)],
        selected_candidate_ids=["candidate-1"],
        max_choices=6,
    )

    assert isinstance(evaluation, PolicyEvaluation)
    assert evaluation.passed is False
    assert "individual_tail_assignment_risk" in evaluation.hard_failures
    assert "blacklist_violation_count" in evaluation.hard_failures


def test_decision_policy_blocks_duplicate_or_unknown_candidate_identity() -> None:
    evaluation = DecisionPolicy().evaluate(
        plan=_plan(),
        decisions=[_decision()],
        selected_candidate_ids=["candidate-1", "candidate-1", "unknown"],
        max_choices=6,
    )

    assert evaluation.passed is False
    assert "candidate_identity" in evaluation.hard_failures


def test_shadow_promotion_requires_guardrails_and_holdout_evidence() -> None:
    gate = QuantPromotionGate()
    blocked = gate.evaluate(
        candidate_policy_version="gaokao_quant_policy_shadow_v2",
        baseline_policy_version="gaokao_quant_policy_v1",
        candidate_summary={
            "success_rate": 0.60,
            "preferred_major_hit_rate": 0.20,
            "blacklist_hit_rate": 0.02,
            "tail_assignment_rate": 0.13,
            "average_assigned_major_utility": 0.70,
        },
        baseline_summary={
            "success_rate": 0.60,
            "preferred_major_hit_rate": 0.20,
            "blacklist_hit_rate": 0.01,
            "tail_assignment_rate": 0.08,
            "average_assigned_major_utility": 0.70,
        },
        holdout_available=True,
        replay_mismatches=0,
        hard_constraint_violations=0,
        critical_slice_regressions=[{"slice": "rank_boundary_or_lower", "delta_vs_full": -0.04}],
    )

    assert blocked.status == "blocked"
    assert "blacklist_regression" in blocked.failures
    assert "tail_risk_regression" in blocked.failures
    assert "critical_slice_regression" in blocked.failures


def test_shadow_promotion_can_pass_only_with_holdout_and_no_regression() -> None:
    evaluation = QuantPromotionGate().evaluate(
        candidate_policy_version="gaokao_quant_policy_shadow_v2",
        baseline_policy_version="gaokao_quant_policy_v1",
        candidate_summary={
            "success_rate": 0.62,
            "preferred_major_hit_rate": 0.24,
            "blacklist_hit_rate": 0.01,
            "tail_assignment_rate": 0.08,
            "average_assigned_major_utility": 0.72,
        },
        baseline_summary={
            "success_rate": 0.60,
            "preferred_major_hit_rate": 0.20,
            "blacklist_hit_rate": 0.01,
            "tail_assignment_rate": 0.08,
            "average_assigned_major_utility": 0.70,
        },
        holdout_available=True,
        replay_mismatches=0,
        hard_constraint_violations=0,
    )

    assert evaluation.status == "passed"
    assert evaluation.passed is True
    assert evaluation.failures == []
