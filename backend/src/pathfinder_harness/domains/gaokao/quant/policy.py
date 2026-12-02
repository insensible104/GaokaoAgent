"""Explicit portfolio constraints for Gaokao quantitative decisions."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import Field

from models.game_matrix import VolunteerPlan

from ....domain import ContractModel
from .contracts import PolicyEvaluation, QuantDecision


class DecisionPolicy(ContractModel):
    """Versioned hard constraints and review warnings for a portfolio."""

    policy_id: str = Field(default="gaokao_portfolio_policy", min_length=1)
    policy_version: str = Field(default="gaokao_portfolio_policy_v1", min_length=1)
    max_choice_count: int = Field(default=45, ge=1, le=45)
    min_safe_anchor_count: int = Field(default=0, ge=0, le=45)
    recommended_safe_anchor_count: int = Field(default=1, ge=0, le=45)
    max_expected_tail_risk: float = Field(default=0.55, ge=0, le=1)
    max_individual_tail_risk: float = Field(default=0.75, ge=0, le=1)
    max_sacrifice_cost: float = Field(default=0.85, ge=0, le=1)
    max_blacklist_violation_count: int = Field(default=0, ge=0)
    min_evidence_coverage: float = Field(default=1.0, ge=0, le=1)

    def evaluate(
        self,
        *,
        plan: VolunteerPlan | None,
        decisions: Sequence[QuantDecision],
        selected_candidate_ids: Sequence[str],
        max_choices: int | None = None,
    ) -> PolicyEvaluation:
        """Evaluate hard constraints without changing portfolio ordering."""
        selected = list(selected_candidate_ids)
        unique_selected = list(dict.fromkeys(selected))
        selected_set = set(unique_selected)
        decision_by_id = {decision.candidate_id: decision for decision in decisions}
        selected_decisions = [
            decision_by_id[item]
            for item in unique_selected
            if item in decision_by_id
        ]
        checked: dict[str, str] = {}
        failures: list[str] = []
        warnings: list[str] = []

        effective_max_choices = min(self.max_choice_count, max_choices or self.max_choice_count)
        if len(selected) > effective_max_choices:
            failures.append("choice_count")
            checked["choice_count"] = "blocked"
        else:
            checked["choice_count"] = "pass"

        safe_count = 0
        blacklist_count = 0
        plan_tail = 0.0
        individual_tail = 0.0
        if plan is not None:
            safe_count = sum(1 for choice in plan.choices if choice.strategy_tag.value == "safe")
            blacklist_count = int(plan.blacklist_violation_count)
            plan_tail = float(plan.expected_tail_risk)
            individual_tail = max(
                (float(choice.tail_assignment_risk) for choice in plan.choices),
                default=0.0,
            )
        decision_tail = max(
            (float(decision.tail_assignment_risk) for decision in selected_decisions),
            default=0.0,
        )
        individual_tail = max(individual_tail, decision_tail)
        expected_tail = max(plan_tail, decision_tail)

        if safe_count < self.min_safe_anchor_count:
            failures.append("safe_anchor_count")
            checked["safe_anchor_count"] = "blocked"
        else:
            checked["safe_anchor_count"] = "pass"
        if selected and safe_count < self.recommended_safe_anchor_count:
            warnings.append("safe_anchor_count_below_recommended")

        if expected_tail > self.max_expected_tail_risk:
            failures.append("expected_tail_assignment_risk")
            checked["expected_tail_assignment_risk"] = "blocked"
        else:
            checked["expected_tail_assignment_risk"] = "pass"
        if individual_tail > self.max_individual_tail_risk:
            failures.append("individual_tail_assignment_risk")
            checked["individual_tail_assignment_risk"] = "blocked"
        else:
            checked["individual_tail_assignment_risk"] = "pass"

        if blacklist_count > self.max_blacklist_violation_count:
            failures.append("blacklist_violation_count")
            checked["blacklist_violation_count"] = "blocked"
        else:
            checked["blacklist_violation_count"] = "pass"

        sacrifice = max(
            (float(decision.sacrifice_cost) for decision in selected_decisions),
            default=0.0,
        )
        if sacrifice > self.max_sacrifice_cost:
            failures.append("sacrifice_cost")
            checked["sacrifice_cost"] = "blocked"
        else:
            checked["sacrifice_cost"] = "pass"

        evidence_coverage = (
            sum(bool(decision.evidence_refs) for decision in selected_decisions) / len(selected_decisions)
            if selected_decisions
            else 1.0
        )
        if evidence_coverage < self.min_evidence_coverage:
            failures.append("evidence_coverage")
            checked["evidence_coverage"] = "blocked"
        else:
            checked["evidence_coverage"] = "pass"

        unknown_ids = [item for item in unique_selected if item not in decision_by_id]
        identity_ok = len(selected_set) == len(selected) and not unknown_ids
        checked["candidate_identity"] = "pass" if identity_ok else "blocked"
        if not identity_ok:
            failures.append("candidate_identity")

        failures = list(dict.fromkeys(failures))
        warnings = list(dict.fromkeys(warnings))
        return PolicyEvaluation(
            policy_id=self.policy_id,
            policy_version=self.policy_version,
            passed=not failures,
            gate_status="pass" if not failures else "blocked",
            hard_failures=failures,
            warnings=warnings,
            constraints_checked=checked,
            human_review_required=bool(failures),
        )


__all__ = ["DecisionPolicy"]
