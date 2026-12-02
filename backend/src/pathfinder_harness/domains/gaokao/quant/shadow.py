"""Typed shadow-evaluation and promotion gates for quant policies."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pydantic import Field

from ....domain import ContractModel


def _metric(summary: Mapping[str, object], key: str) -> float | None:
    value = summary.get(key)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class QuantShadowEvaluation(ContractModel):
    """Result of comparing one candidate policy with the current policy."""

    gate_id: str = Field(min_length=1)
    candidate_policy_version: str = Field(min_length=1)
    baseline_policy_version: str = Field(min_length=1)
    status: str = Field(min_length=1)
    passed: bool
    evaluation_scope: str = "offline_shadow"
    claim_boundary: str = "model_behavior_only"
    holdout_available: bool
    replay_mismatches: int = Field(ge=0)
    hard_constraint_violations: int = Field(ge=0)
    critical_slice_regression_count: int = Field(ge=0)
    success_delta: float = 0.0
    preferred_major_delta: float = 0.0
    utility_delta: float = 0.0
    blacklist_delta: float = 0.0
    tail_risk_delta: float = 0.0
    failures: list[str] = Field(default_factory=list)


class QuantPromotionGate(ContractModel):
    """Guardrails that a shadow policy must satisfy before human staging."""

    gate_id: str = Field(default="gaokao_quant_promotion_gate_v1", min_length=1)
    min_success_delta: float = 0.0
    max_blacklist_delta: float = 0.0
    max_tail_delta: float = 0.03
    min_preferred_or_utility_delta: float = 0.0
    max_replay_mismatches: int = Field(default=0, ge=0)
    max_hard_constraint_violations: int = Field(default=0, ge=0)
    require_holdout: bool = True

    def evaluate(
        self,
        *,
        candidate_policy_version: str,
        baseline_policy_version: str,
        candidate_summary: Mapping[str, object],
        baseline_summary: Mapping[str, object],
        holdout_available: bool,
        replay_mismatches: int,
        hard_constraint_violations: int,
        critical_slice_regressions: Sequence[Mapping[str, object]] = (),
    ) -> QuantShadowEvaluation:
        """Evaluate promotion guardrails without mutating runtime policy."""
        required = (
            "success_rate",
            "preferred_major_hit_rate",
            "blacklist_hit_rate",
            "tail_assignment_rate",
            "average_assigned_major_utility",
        )
        missing = [
            key
            for key in required
            if _metric(candidate_summary, key) is None or _metric(baseline_summary, key) is None
        ]
        if missing:
            return QuantShadowEvaluation(
                gate_id=self.gate_id,
                candidate_policy_version=candidate_policy_version,
                baseline_policy_version=baseline_policy_version,
                status="not_evaluable",
                passed=False,
                holdout_available=holdout_available,
                replay_mismatches=max(0, replay_mismatches),
                hard_constraint_violations=max(0, hard_constraint_violations),
                critical_slice_regression_count=len(critical_slice_regressions),
                failures=[f"missing_metric:{key}" for key in missing],
            )

        success_delta = float(_metric(candidate_summary, "success_rate") - _metric(baseline_summary, "success_rate"))
        preferred_delta = float(
            _metric(candidate_summary, "preferred_major_hit_rate")
            - _metric(baseline_summary, "preferred_major_hit_rate")
        )
        utility_delta = float(
            _metric(candidate_summary, "average_assigned_major_utility")
            - _metric(baseline_summary, "average_assigned_major_utility")
        )
        blacklist_delta = float(
            _metric(candidate_summary, "blacklist_hit_rate")
            - _metric(baseline_summary, "blacklist_hit_rate")
        )
        tail_delta = float(
            _metric(candidate_summary, "tail_assignment_rate")
            - _metric(baseline_summary, "tail_assignment_rate")
        )
        failures: list[str] = []
        if self.require_holdout and not holdout_available:
            failures.append("holdout_unavailable")
        if success_delta < self.min_success_delta:
            failures.append("success_regression")
        if blacklist_delta > self.max_blacklist_delta:
            failures.append("blacklist_regression")
        if tail_delta > self.max_tail_delta:
            failures.append("tail_risk_regression")
        if max(preferred_delta, utility_delta) < self.min_preferred_or_utility_delta:
            failures.append("no_preferred_or_utility_gain")
        if replay_mismatches > self.max_replay_mismatches:
            failures.append("replay_mismatch")
        if hard_constraint_violations > self.max_hard_constraint_violations:
            failures.append("hard_constraint_violation")
        if critical_slice_regressions:
            failures.append("critical_slice_regression")

        failures = list(dict.fromkeys(failures))
        return QuantShadowEvaluation(
            gate_id=self.gate_id,
            candidate_policy_version=candidate_policy_version,
            baseline_policy_version=baseline_policy_version,
            status="passed" if not failures else "blocked",
            passed=not failures,
            holdout_available=holdout_available,
            replay_mismatches=max(0, replay_mismatches),
            hard_constraint_violations=max(0, hard_constraint_violations),
            critical_slice_regression_count=len(critical_slice_regressions),
            success_delta=round(success_delta, 6),
            preferred_major_delta=round(preferred_delta, 6),
            utility_delta=round(utility_delta, 6),
            blacklist_delta=round(blacklist_delta, 6),
            tail_risk_delta=round(tail_delta, 6),
            failures=failures,
        )


__all__ = ["QuantPromotionGate", "QuantShadowEvaluation"]

