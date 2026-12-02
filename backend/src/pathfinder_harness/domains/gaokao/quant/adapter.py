"""Adapter from legacy recommendation math to Gaokao quant contracts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from models.game_matrix import MajorGroupRow, VolunteerPlan
from models.user_profile import UserProfile
from recommendation.arbitrage_adapter import score_major_group_arbitrage
from recommendation.arbitrage_model import ArbitrageScoreResult
from recommendation.quant_scorecard import QuantScorecard

from .contracts import (
    FactorDirection,
    FactorObservation,
    GroupAdmissionDecision,
    MajorAssignmentDecision,
    OpportunityDecision,
    PortfolioDecision,
    QuantDecision,
)
from .policy import DecisionPolicy
from .registry import FactorRegistry, build_default_factor_registry

DEFAULT_QUANT_POLICY_VERSION = "gaokao_quant_policy_v1"


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _unique(values: Sequence[str]) -> list[str]:
    """Preserve evidence order while removing duplicate references."""
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def format_data_vintage(vintage: object) -> str:
    """Serialize the data boundary into a stable replayable identifier."""
    if isinstance(vintage, str):
        if not vintage.strip():
            raise ValueError("data_vintage must be non-empty")
        return vintage
    fields = (
        ("target", "target_year"),
        ("history", "latest_historical_admission_year"),
        ("plan", "enrollment_plan_year"),
        ("rank", "rank_table_year"),
    )
    values = [f"{label}={getattr(vintage, field, None)}" for label, field in fields]
    return ";".join(values)


@dataclass(frozen=True)
class QuantEvaluation:
    """Enriched row plus its typed quant decision."""

    row: MajorGroupRow
    decision: QuantDecision


class QuantDomainAdapter:
    """Expose existing scorecard/arbitrage math behind a domain port.

    The adapter deliberately preserves the existing formulas in this first
    migration slice. Its job is to make inputs, factor observations, policy
    version, evidence refs, and outputs explicit before any weight change.
    """

    def __init__(
        self,
        policy_version: str = DEFAULT_QUANT_POLICY_VERSION,
        *,
        factor_registry: FactorRegistry | None = None,
        decision_policy: DecisionPolicy | None = None,
    ) -> None:
        """Create an adapter pinned to versioned factors and portfolio policy."""
        if not policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        self.policy_version = policy_version
        self.factor_registry = factor_registry or build_default_factor_registry()
        self.decision_policy = decision_policy or DecisionPolicy()

    def evaluate_candidate(
        self,
        *,
        candidate_id: str,
        row: MajorGroupRow,
        profile: UserProfile,
        school_major_score: float,
        city_preference_score: float,
        scorecard: QuantScorecard,
        quota_stability: float,
        data_vintage: str,
        evidence_refs: Sequence[str] = (),
        research_evidence_cards: Sequence[dict] | None = None,
    ) -> QuantEvaluation:
        """Run legacy arbitrage math and bind all factors to a typed decision."""
        vintage = format_data_vintage(data_vintage)
        refs = _unique(evidence_refs)
        enriched_row = row.model_copy(deep=True)
        arbitrage = score_major_group_arbitrage(
            row=enriched_row,
            profile=profile,
            school_major_score=school_major_score,
            city_preference_score=city_preference_score,
            research_evidence_cards=research_evidence_cards,
        )
        if not isinstance(arbitrage, ArbitrageScoreResult):
            raise TypeError("arbitrage adapter returned an unsupported result")

        factors = self._factor_observations(
            candidate_id=candidate_id,
            scorecard=scorecard,
            arbitrage=arbitrage,
            row=enriched_row,
            quota_stability=quota_stability,
            data_vintage=vintage,
            evidence_refs=refs,
        )
        factors = [self.factor_registry.validate_observation(factor) for factor in factors]
        factor_ids = {factor.factor_id for factor in factors}
        group_factor_refs = sorted(
            factor_id
            for factor_id in factor_ids
            if factor_id
            in {
                "gaokao.rank_buffer",
                "gaokao.history_stability",
                "gaokao.data_confidence",
                "gaokao.quota_stability",
                "gaokao.group_admission_probability",
            }
        )
        assignment_factor_refs = sorted(
            factor_id
            for factor_id in factor_ids
            if factor_id
            in {
                "gaokao.front_major_hit_probability",
                "gaokao.assignment_opportunity",
                "gaokao.tail_assignment_risk",
            }
        )
        opportunity_factor_refs = sorted(
            factor_id
            for factor_id in factor_ids
            if factor_id
            in {
                "gaokao.relative_lift",
                "gaokao.market_discount",
                "gaokao.personal_acceptability",
                "gaokao.sacrifice_cost",
                "gaokao.rebound_risk",
            }
        )
        decision = QuantDecision(
            candidate_id=candidate_id,
            group_admission_prob=_clamp(enriched_row.admission_prob),
            front_major_hit_prob=_clamp(arbitrage.front_major_hit_prob),
            quant_score=_clamp(scorecard.quant_score),
            arbitrage_score=_clamp(arbitrage.arbitrage_score),
            front_major_arbitrage_score=_clamp(arbitrage.front_major_arbitrage_score),
            relative_lift=_clamp(arbitrage.relative_lift),
            personal_acceptability=_clamp(arbitrage.personal_acceptability),
            sacrifice_cost=_clamp(arbitrage.sacrifice_cost),
            tail_assignment_risk=_clamp(arbitrage.tail_assignment_risk),
            rebound_risk=_clamp(arbitrage.rebound_risk),
            strategy_role=(enriched_row.recommendation_role or enriched_row.strategy_tag.value),
            strategy_tag=enriched_row.strategy_tag.value,
            risk_band=scorecard.deterministic_risk_band,
            group_admission=GroupAdmissionDecision(
                candidate_id=candidate_id,
                group_admission_prob=_clamp(enriched_row.admission_prob),
                rank_buffer=scorecard.rank_buffer,
                uncertainty_width=scorecard.uncertainty_width,
                risk_band=scorecard.deterministic_risk_band,
                factor_refs=group_factor_refs,
                data_vintage=vintage,
                policy_version=self.policy_version,
            ),
            assignment=MajorAssignmentDecision(
                candidate_id=candidate_id,
                front_major_hit_prob=_clamp(arbitrage.front_major_hit_prob),
                assignment_opportunity=_clamp(arbitrage.assignment_opportunity),
                tail_assignment_risk=_clamp(arbitrage.tail_assignment_risk),
                front_major_arbitrage_score=_clamp(arbitrage.front_major_arbitrage_score),
                worst_case_major=enriched_row.worst_case_major,
                factor_refs=assignment_factor_refs,
                data_vintage=vintage,
                policy_version=self.policy_version,
            ),
            opportunity=OpportunityDecision(
                candidate_id=candidate_id,
                arbitrage_score=_clamp(arbitrage.arbitrage_score),
                relative_lift=_clamp(arbitrage.relative_lift),
                market_discount_score=_clamp(arbitrage.market_discount_score),
                personal_acceptability=_clamp(arbitrage.personal_acceptability),
                sacrifice_cost=_clamp(arbitrage.sacrifice_cost),
                rebound_risk=_clamp(arbitrage.rebound_risk),
                opportunity_types=list(arbitrage.opportunity_types),
                evidence_refs=refs,
                factor_refs=opportunity_factor_refs,
                data_vintage=vintage,
                policy_version=self.policy_version,
            ),
            factor_observations=factors,
            factor_contributions=self._factor_contributions(
                scorecard=scorecard,
                arbitrage=arbitrage,
                quota_stability=quota_stability,
            ),
            opportunity_types=list(arbitrage.opportunity_types),
            arbitrage_breakdown=dict(arbitrage.breakdown),
            evidence_refs=refs,
            evidence_cards=list(enriched_row.market_evidence_cards),
            market_evidence_strength=_clamp(enriched_row.market_evidence_strength),
            data_vintage=vintage,
            policy_version=self.policy_version,
        )
        return QuantEvaluation(row=enriched_row, decision=decision)

    def build_portfolio_decision(
        self,
        *,
        decisions: Sequence[QuantDecision],
        ranked_candidate_ids: Sequence[str],
        selected_candidate_ids: Sequence[str],
        expected_admission_prob: float,
        expected_tail_risk: float,
        data_vintage: str,
        plan: VolunteerPlan | None = None,
        probability_is_calibrated: bool = False,
        max_choices: int | None = None,
    ) -> PortfolioDecision:
        """Record portfolio selection, strategy mix, constraints, and risks."""
        vintage = format_data_vintage(data_vintage)
        ranked = _unique(ranked_candidate_ids)
        selected = _unique(selected_candidate_ids)
        selected_set = set(selected)
        decision_by_id = {decision.candidate_id: decision for decision in decisions}
        strategy_mix: dict[str, int] = {}
        for candidate_id in selected:
            decision = decision_by_id.get(candidate_id)
            role = decision.strategy_role if decision else "unclassified"
            strategy_mix[role] = strategy_mix.get(role, 0) + 1

        risk_flags: list[str] = []
        if not probability_is_calibrated:
            risk_flags.append("uncalibrated_probability")
        if expected_tail_risk >= 0.30:
            risk_flags.append("elevated_tail_assignment_risk")
        if len(selected) < len(ranked):
            risk_flags.append("portfolio_truncated_to_choice_limit")

        constraints = {
            "rank_order_preserved": "pass",
            "claim_boundary": "pass",
            "data_vintage": "bound",
            "choice_count": "pass" if max_choices is None or len(selected) <= max_choices else "blocked",
        }
        rejected = [candidate_id for candidate_id in ranked if candidate_id not in selected_set]
        policy_evaluation = self.decision_policy.evaluate(
            plan=plan,
            decisions=decisions,
            selected_candidate_ids=selected,
            max_choices=max_choices,
        )
        risk_flags.extend(policy_evaluation.warnings)
        constraints["decision_policy"] = policy_evaluation.gate_status
        return PortfolioDecision(
            ranked_candidate_ids=ranked,
            selected_candidate_ids=selected,
            rejected_candidate_ids=rejected,
            strategy_mix=strategy_mix,
            constraints_checked=constraints,
            risk_flags=risk_flags,
            policy_evaluation=policy_evaluation,
            decision_trace_refs=[f"quant:{candidate_id}" for candidate_id in selected],
            human_review_required=policy_evaluation.human_review_required,
            expected_admission_prob=_clamp(expected_admission_prob),
            expected_tail_risk=_clamp(expected_tail_risk),
            gate_status=(
                "pass"
                if all(value != "blocked" for value in constraints.values())
                and policy_evaluation.passed
                else "blocked"
            ),
            data_vintage=vintage,
            policy_version=self.policy_version,
        )

    def _factor_observations(
        self,
        *,
        candidate_id: str,
        scorecard: QuantScorecard,
        arbitrage: ArbitrageScoreResult,
        row: MajorGroupRow,
        quota_stability: float,
        data_vintage: str,
        evidence_refs: Sequence[str],
    ) -> list[FactorObservation]:
        """Build stable names for the factors used by the current policy."""
        refs = list(evidence_refs)
        return [
            self._factor(
                "gaokao.rank_buffer",
                "admission_margin",
                scorecard.rank_buffer_score,
                scorecard.rank_buffer,
                FactorDirection.SUPPORT if scorecard.rank_buffer_score >= 0.5 else FactorDirection.RISK,
                scorecard.rank_buffer_score,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.history_stability",
                "historical_cutoff",
                scorecard.history_stability_score,
                scorecard.history_stability_score,
                FactorDirection.SUPPORT,
                scorecard.history_stability_score,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.data_confidence",
                "data_quality",
                scorecard.data_confidence_score,
                scorecard.data_confidence_score,
                FactorDirection.SUPPORT,
                scorecard.data_confidence_score,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.trend",
                "historical_cutoff",
                scorecard.trend_score,
                scorecard.trend_score,
                FactorDirection.SUPPORT if scorecard.trend_score >= 0.5 else FactorDirection.RISK,
                scorecard.trend_score,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.quota_stability",
                "enrollment_plan",
                quota_stability,
                quota_stability,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.group_admission_probability",
                "admission_probability",
                row.admission_prob,
                row.admission_prob,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.relative_lift",
                "market_arbitrage",
                arbitrage.relative_lift,
                arbitrage.relative_lift,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.market_discount",
                "market_arbitrage",
                arbitrage.market_discount_score,
                arbitrage.market_discount_score,
                FactorDirection.SUPPORT,
                row.market_evidence_strength,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.personal_acceptability",
                "student_fit",
                arbitrage.personal_acceptability,
                arbitrage.personal_acceptability,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.sacrifice_cost",
                "student_fit",
                arbitrage.sacrifice_cost,
                arbitrage.sacrifice_cost,
                FactorDirection.RISK,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.front_major_hit_probability",
                "within_group_assignment",
                arbitrage.front_major_hit_prob,
                arbitrage.front_major_hit_prob,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.assignment_opportunity",
                "within_group_assignment",
                arbitrage.assignment_opportunity,
                arbitrage.assignment_opportunity,
                FactorDirection.SUPPORT,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.tail_assignment_risk",
                "within_group_assignment",
                arbitrage.tail_assignment_risk,
                arbitrage.tail_assignment_risk,
                FactorDirection.RISK,
                1.0,
                data_vintage,
                refs,
                candidate_id,
            ),
            self._factor(
                "gaokao.rebound_risk",
                "market_arbitrage",
                arbitrage.rebound_risk,
                arbitrage.rebound_risk,
                FactorDirection.RISK,
                row.market_evidence_strength,
                data_vintage,
                refs,
                candidate_id,
            ),
        ]

    @staticmethod
    def _factor(
        factor_id: str,
        family: str,
        value: float,
        raw_value: float,
        direction: FactorDirection,
        confidence: float,
        data_vintage: str,
        evidence_refs: Sequence[str],
        candidate_id: str,
    ) -> FactorObservation:
        return FactorObservation(
            candidate_id=candidate_id,
            factor_id=factor_id,
            family=family,
            value=_clamp(value),
            raw_value=float(raw_value),
            confidence=_clamp(confidence),
            coverage=1.0,
            direction=direction,
            evidence_refs=list(evidence_refs),
            data_vintage=data_vintage,
        )

    @staticmethod
    def _factor_contributions(
        *,
        scorecard: QuantScorecard,
        arbitrage: ArbitrageScoreResult,
        quota_stability: float,
    ) -> dict[str, float]:
        """Expose the current formula weights without changing them."""
        return {
            "gaokao.rank_buffer": round(scorecard.rank_buffer_score * 0.40, 6),
            "gaokao.history_stability": round(scorecard.history_stability_score * 0.22, 6),
            "gaokao.data_confidence": round(scorecard.data_confidence_score * 0.18, 6),
            "gaokao.quota_stability": round(_clamp(quota_stability) * 0.12, 6),
            "gaokao.trend": round(scorecard.trend_score * 0.08, 6),
            "gaokao.relative_lift": round(arbitrage.relative_lift * 0.26, 6),
            "gaokao.market_discount": round(arbitrage.market_discount_score * 0.20, 6),
            "gaokao.personal_acceptability": round(arbitrage.personal_acceptability * 0.20, 6),
            "gaokao.group_admission_probability": round(
                arbitrage.breakdown.get("group_admission_prob", 0.0) * 0.18,
                6,
            ),
            "gaokao.front_major_hit_probability": round(arbitrage.front_major_hit_prob * 0.12, 6),
            "gaokao.assignment_opportunity": round(arbitrage.assignment_opportunity * 0.16, 6),
            "gaokao.arbitrage.base": 0.12,
            "gaokao.sacrifice_cost": round(-arbitrage.sacrifice_cost * 0.32, 6),
            "gaokao.tail_assignment_risk": round(-arbitrage.tail_assignment_risk * 0.18, 6),
            "gaokao.rebound_risk": round(-arbitrage.rebound_risk * 0.16, 6),
        }


__all__ = [
    "DEFAULT_QUANT_POLICY_VERSION",
    "QuantDomainAdapter",
    "QuantEvaluation",
    "format_data_vintage",
]
