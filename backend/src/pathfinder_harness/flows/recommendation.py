"""Recommendation Flow Harness.

This module is the orchestration boundary for deterministic recommendation
logic. It does not know about FastAPI, React, LangGraph, or Harness storage.
Legacy recommendation functions are called only through the explicit adapter
protocol, so a later native planner can replace them without changing the
flow contracts.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Protocol

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from models.game_matrix import MajorGroupRow, MajorOption, VolunteerPlan
from models.user_profile import UserProfile
from recommendation.data_vintage import RecommendationDataVintage
from recommendation.decision_trace import build_decision_trace
from recommendation.major_choice_planner import (
    build_volunteer_plan,
    choose_six_majors,
)
from recommendation.major_utility import score_major_options
from recommendation.quant_scorecard import QuantScorecard, build_quant_scorecard
from recommendation.tradeoff_policy import TradeoffScoreResult, score_tradeoff

from ..domains.gaokao.quant.adapter import (
    QuantDomainAdapter,
    format_data_vintage,
)
from ..domains.gaokao.quant.contracts import PortfolioDecision, QuantDecision


class RecommendationOutcome(StrEnum):
    """Terminal outcome of one recommendation flow execution."""

    COMPLETED = "completed"
    BLOCKED = "blocked"
    HUMAN_REQUIRED = "human_required"


class RecommendationGateStatus(StrEnum):
    """Formal recommendation gate status."""

    PASS = "pass"
    BLOCKED = "blocked"
    HUMAN_REQUIRED = "human_required"


class HistoricalAdmissionPoint(BaseModel):
    """One historical cutoff observation used by the deterministic scorecard."""

    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2000, le=2100)
    min_rank: int = Field(gt=0)


class RecommendationCandidateInput(BaseModel):
    """Typed candidate input passed to the legacy-safe recommendation adapter."""

    model_config = ConfigDict(arbitrary_types_allowed=False, extra="forbid")

    candidate_id: str = Field(min_length=1)
    row: MajorGroupRow
    school_major_score: float = Field(ge=0, le=1)
    city_preference_score: float = Field(ge=0)
    historical_data: list[HistoricalAdmissionPoint] = Field(default_factory=list)
    quota_stability: float = Field(ge=0, le=1)


class RecommendationEvidenceInput(BaseModel):
    """Evidence eligible for claim binding after an upstream review step."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    source_version: str = Field(min_length=1)
    content: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    status: str = "admitted"
    provenance: str = Field(min_length=1)


class RecommendationClaim(BaseModel):
    """A bounded claim whose support is explicit and replayable."""

    claim_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)
    confidence_boundary: str = Field(min_length=1)


class RecommendationClaimBoundary(BaseModel):
    """Allowed and forbidden claim classes for this flow."""

    allowed_claims: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    evidence_requirement: str = Field(min_length=1)
    statement: str = Field(min_length=1)


class RecommendationProfileAudit(BaseModel):
    """Audit of critical student inputs before any planner is called."""

    status: str
    checked_fields: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RecommendationQuantItem(BaseModel):
    """Quant scorecard plus the candidate identity it belongs to."""

    candidate_id: str
    scorecard: QuantScorecard
    decision: QuantDecision | None = None


class RecommendationQuantPlan(BaseModel):
    """All deterministic quant outputs, kept separate from tradeoff policy."""

    items: list[RecommendationQuantItem] = Field(default_factory=list)
    decisions: list[QuantDecision] = Field(default_factory=list)
    portfolio_decision: PortfolioDecision | None = None
    policy_version: str = "gaokao_quant_policy_v1"
    data_vintage: str = "unbound"


class RecommendationPortfolio(BaseModel):
    """Tradeoff-scored rows and the ordered volunteer plan."""

    ranked_rows: list[MajorGroupRow] = Field(default_factory=list)
    plan: VolunteerPlan


class RecommendationReportDraft(BaseModel):
    """Deterministic report skeleton; it is not a family-facing guarantee."""

    title: str
    summary: str
    recommendation_count: int = Field(ge=0)
    sections: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class RecommendationDecisionTrace(BaseModel):
    """One candidate's explainable decision trace."""

    candidate_id: str
    trace: dict[str, Any]


class RecommendationGate(BaseModel):
    """Gate decision for downstream Runtime projection."""

    gate_id: str
    status: RecommendationGateStatus
    reason: str
    checks: dict[str, str] = Field(default_factory=dict)


class RecommendationHumanTask(BaseModel):
    """Human input required before this flow can produce a formal result."""

    task_id: str
    prompt: str
    required_fields: list[str] = Field(default_factory=list)
    status: str = "open"


class RecommendationFlowInput(BaseModel):
    """Complete immutable request snapshot for one Recommendation Flow."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    target_year: int = Field(ge=2020, le=2100)
    profile: UserProfile
    candidates: list[RecommendationCandidateInput] = Field(default_factory=list)
    data_vintage: RecommendationDataVintage
    evidence: list[RecommendationEvidenceInput] = Field(default_factory=list)
    max_choices: int = Field(default=6, ge=1, le=45)


class RecommendationFlowResult(BaseModel):
    """Complete typed output for Runtime/API projection or replay."""

    case_id: str
    run_id: str
    outcome: RecommendationOutcome
    profile_audit: RecommendationProfileAudit
    quant_plan: RecommendationQuantPlan
    portfolio: RecommendationPortfolio | None = None
    report_draft: RecommendationReportDraft
    decision_trace: list[RecommendationDecisionTrace] = Field(default_factory=list)
    claim_boundary: RecommendationClaimBoundary
    claims: list[RecommendationClaim] = Field(default_factory=list)
    evidence: list[RecommendationEvidenceInput] = Field(default_factory=list)
    gate: RecommendationGate
    human_task: RecommendationHumanTask | None = None
    human_required_fields: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)


class RecommendationFlowAdapter(Protocol):
    """Callable ports for deterministic planner, scorecard, and portfolio logic."""

    def score_major_options(
        self, options: list[MajorOption], profile: UserProfile
    ) -> list[MajorOption]:
        """Score individual major options for one profile."""
        ...

    def build_quant_scorecard(
        self, candidate: RecommendationCandidateInput, profile: UserProfile
    ) -> QuantScorecard:
        """Build the deterministic rank and history scorecard."""
        ...

    def score_tradeoff(
        self, candidate: RecommendationCandidateInput, row: MajorGroupRow, profile: UserProfile
    ) -> TradeoffScoreResult:
        """Score school, major, city, safety, and tail-risk tradeoffs."""
        ...

    def build_portfolio(
        self, rows: list[MajorGroupRow], profile: UserProfile, max_choices: int
    ) -> VolunteerPlan:
        """Build an ordered volunteer portfolio from scored rows."""
        ...

    def build_decision_trace(self, row: MajorGroupRow) -> dict[str, Any]:
        """Build the auditable support and risk trace for one row."""
        ...


class LegacySafeRecommendationAdapter:
    """Default adapter around the existing deterministic recommendation modules."""

    def score_major_options(
        self, options: list[MajorOption], profile: UserProfile
    ) -> list[MajorOption]:
        """Use the existing deterministic major utility scorer."""
        return score_major_options(options, profile)

    def build_quant_scorecard(
        self, candidate: RecommendationCandidateInput, profile: UserProfile
    ) -> QuantScorecard:
        """Use the existing deterministic quant scorecard."""
        history = pd.DataFrame(
            [point.model_dump() for point in candidate.historical_data],
            columns=["year", "min_rank"],
        )
        row = candidate.row
        return build_quant_scorecard(
            hist_data=history,
            user_rank=int(profile.rank),
            min_rank_pred=row.min_rank_pred,
            rank_ci_lower=row.rank_ci_lower,
            rank_ci_upper=row.rank_ci_upper,
            quota_stability=candidate.quota_stability,
        )

    def score_tradeoff(
        self, candidate: RecommendationCandidateInput, row: MajorGroupRow, profile: UserProfile
    ) -> TradeoffScoreResult:
        """Use the existing rank-band tradeoff policy."""
        return score_tradeoff(
            row=row,
            profile=profile,
            school_major_score=candidate.school_major_score,
            city_preference_score=candidate.city_preference_score,
        )

    def build_portfolio(
        self, rows: list[MajorGroupRow], profile: UserProfile, max_choices: int
    ) -> VolunteerPlan:
        """Use the existing volunteer-plan builder without prefix optimization."""
        return build_volunteer_plan(
            rows,
            profile,
            max_choices=max_choices,
            optimize_prefix=False,
        )

    def build_decision_trace(self, row: MajorGroupRow) -> dict[str, Any]:
        """Use the existing deterministic decision trace builder."""
        return build_decision_trace(row)


class RecommendationFlow:
    """Execute the full deterministic recommendation stage with hard gates."""

    def __init__(
        self,
        adapter: RecommendationFlowAdapter | None = None,
        quant_adapter: QuantDomainAdapter | None = None,
    ) -> None:
        """Create a flow with explicit legacy and Gaokao-domain adapters."""
        self.adapter = adapter or LegacySafeRecommendationAdapter()
        self.quant_adapter = quant_adapter or QuantDomainAdapter()

    def run(self, flow_input: RecommendationFlowInput) -> RecommendationFlowResult:
        """Run all stages, stopping before recommendation on failed gates."""
        boundary = self._claim_boundary()
        audit = self._audit_profile(flow_input.profile)
        base = self._base_result(flow_input, audit, boundary)

        if audit.missing_fields:
            return self._human_required(
                base,
                fields=audit.missing_fields,
                reason="critical profile fields require human input",
                prompt="Provide the missing score, rank, and subject group before recommendation.",
            )

        vintage_reasons = self._audit_vintage(flow_input)
        if vintage_reasons:
            return self._blocked(
                base,
                reasons=vintage_reasons,
                checks={"profile": "pass", "data_vintage": "blocked"},
            )

        if not flow_input.candidates:
            return self._blocked(
                base,
                reasons=["no recommendation candidates supplied"],
                checks={"profile": "pass", "data_vintage": "pass", "candidates": "blocked"},
            )

        admitted_evidence = self._admitted_evidence(flow_input.evidence)
        if not admitted_evidence:
            return self._human_required(
                base,
                fields=["evidence"],
                reason="no admitted evidence is available for recommendation claims",
                prompt="Provide reviewed evidence before using recommendation output.",
            )

        try:
            quant_items: list[RecommendationQuantItem] = []
            quant_decisions: list[QuantDecision] = []
            scored_rows: list[MajorGroupRow] = []
            candidate_ids_by_row_key: dict[tuple[str, str], str] = {}
            data_vintage = format_data_vintage(flow_input.data_vintage)
            evidence_refs = [item.evidence_id for item in admitted_evidence]
            for candidate in flow_input.candidates:
                scorecard = self.adapter.build_quant_scorecard(candidate, flow_input.profile)
                options = self.adapter.score_major_options(
                    candidate.row.major_options,
                    flow_input.profile,
                )
                row = candidate.row.model_copy(
                    update={
                        "major_options": options,
                        "suggested_major_choices": choose_six_majors(options),
                        "quant_score": scorecard.quant_score,
                        "rank_buffer_score": scorecard.rank_buffer_score,
                        "history_stability_score": scorecard.history_stability_score,
                        "data_confidence_score": scorecard.data_confidence_score,
                        "trend_score": scorecard.trend_score,
                        "deterministic_risk_band": scorecard.deterministic_risk_band,
                        "quant_evidence": list(scorecard.evidence),
                    }
                )
                tradeoff = self.adapter.score_tradeoff(
                    candidate,
                    row,
                    flow_input.profile,
                )
                breakdown = dict(tradeoff.breakdown)
                breakdown.update(
                    {
                        "quant_score": scorecard.quant_score,
                        "data_confidence_score": scorecard.data_confidence_score,
                    }
                )
                row = row.model_copy(
                    update={
                        "score_band": tradeoff.score_band,
                        "tradeoff_breakdown": breakdown,
                        "pain_point_flags": list(tradeoff.pain_point_flags),
                        "market_behavior_notes": list(tradeoff.market_behavior_notes),
                        "tradeoff_summary": tradeoff.summary,
                        "comprehensive_score": round(
                            tradeoff.final_score * 0.6 + scorecard.quant_score * 0.4,
                            4,
                        ),
                    }
                )
                evaluation = self.quant_adapter.evaluate_candidate(
                    candidate_id=candidate.candidate_id,
                    row=row,
                    profile=flow_input.profile,
                    school_major_score=candidate.school_major_score,
                    city_preference_score=candidate.city_preference_score,
                    scorecard=scorecard,
                    quota_stability=candidate.quota_stability,
                    data_vintage=data_vintage,
                    evidence_refs=evidence_refs,
                )
                row = evaluation.row
                quant_items.append(
                    RecommendationQuantItem(
                        candidate_id=candidate.candidate_id,
                        scorecard=scorecard,
                        decision=evaluation.decision,
                    )
                )
                quant_decisions.append(evaluation.decision)
                scored_rows.append(row)
                candidate_ids_by_row_key.setdefault(
                    (row.school_code, row.major_group_code),
                    candidate.candidate_id,
                )

            ranked_rows = sorted(
                scored_rows,
                key=lambda item: item.comprehensive_score,
                reverse=True,
            )
            plan = self.adapter.build_portfolio(
                ranked_rows,
                flow_input.profile,
                flow_input.max_choices,
            )
            ranked_candidate_ids = [
                candidate_ids_by_row_key[(row.school_code, row.major_group_code)]
                for row in ranked_rows
            ]
            selected_candidate_ids: list[str] = []
            for choice in plan.choices:
                candidate_id = candidate_ids_by_row_key.get(
                    (choice.school_code, choice.major_group_code)
                )
                if candidate_id and candidate_id not in selected_candidate_ids:
                    selected_candidate_ids.append(candidate_id)
            portfolio_decision = self.quant_adapter.build_portfolio_decision(
                decisions=quant_decisions,
                ranked_candidate_ids=ranked_candidate_ids,
                selected_candidate_ids=selected_candidate_ids,
                expected_admission_prob=plan.expected_admission_prob,
                expected_tail_risk=plan.expected_tail_risk,
                data_vintage=data_vintage,
                plan=plan,
                probability_is_calibrated=plan.probability_is_calibrated,
                max_choices=flow_input.max_choices,
            )
            traces = [
                RecommendationDecisionTrace(
                    candidate_id=flow_input.candidates[index].candidate_id,
                    trace=self.adapter.build_decision_trace(row),
                )
                for index, row in enumerate(scored_rows)
            ]
        except Exception as exc:
            return self._blocked(
                base,
                reasons=[f"legacy recommendation logic failed: {exc}"],
                checks={"profile": "pass", "data_vintage": "pass", "recommendation_logic": "blocked"},
            )

        quant_plan = RecommendationQuantPlan(
            items=quant_items,
            decisions=quant_decisions,
            portfolio_decision=portfolio_decision,
            policy_version=self.quant_adapter.policy_version,
            data_vintage=data_vintage,
        )
        if portfolio_decision.gate_status == "blocked":
            policy_failures = (
                portfolio_decision.policy_evaluation.hard_failures
                if portfolio_decision.policy_evaluation
                else ["decision_policy"]
            )
            reasons = [f"decision policy: {failure}" for failure in policy_failures]
            return base.model_copy(
                update={
                    "outcome": RecommendationOutcome.BLOCKED,
                    "quant_plan": quant_plan,
                    "decision_trace": traces,
                    "evidence": admitted_evidence,
                    "blocked_reasons": reasons,
                    "gate": RecommendationGate(
                        gate_id=base.gate.gate_id,
                        status=RecommendationGateStatus.BLOCKED,
                        reason="; ".join(reasons),
                        checks={
                            "profile": "pass",
                            "data_vintage": "pass",
                            "recommendation_logic": "pass",
                            "decision_policy": "blocked",
                        },
                    ),
                }
            )
        portfolio = RecommendationPortfolio(ranked_rows=ranked_rows, plan=plan)
        claims = self._claims(flow_input, admitted_evidence, boundary)
        report = self._report(portfolio, claims)
        gate = RecommendationGate(
            gate_id=f"gate_{flow_input.run_id}_recommendation",
            status=RecommendationGateStatus.PASS,
            reason="critical profile, data vintage, deterministic logic, and reviewed evidence passed",
            checks={
                "profile": "pass",
                "data_vintage": "pass",
                "recommendation_logic": "pass",
                "evidence": "pass",
                "claim_boundary": "pass",
            },
        )
        return base.model_copy(
            update={
                "outcome": RecommendationOutcome.COMPLETED,
                "quant_plan": quant_plan,
                "portfolio": portfolio,
                "report_draft": report,
                "decision_trace": traces,
                "claims": claims,
                "evidence": admitted_evidence,
                "gate": gate,
            }
        )

    def _base_result(
        self,
        flow_input: RecommendationFlowInput,
        audit: RecommendationProfileAudit,
        boundary: RecommendationClaimBoundary,
    ) -> RecommendationFlowResult:
        return RecommendationFlowResult(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            outcome=RecommendationOutcome.BLOCKED,
            profile_audit=audit,
            quant_plan=RecommendationQuantPlan(),
            report_draft=self._empty_report(),
            claim_boundary=boundary,
            gate=RecommendationGate(
                gate_id=f"gate_{flow_input.run_id}_recommendation",
                status=RecommendationGateStatus.BLOCKED,
                reason="recommendation prerequisites have not passed",
            ),
        )

    def _audit_profile(self, profile: UserProfile) -> RecommendationProfileAudit:
        checked = ["score", "rank", "subject_group"]
        missing: list[str] = []
        if profile.score is None or profile.score <= 0:
            missing.append("score")
        if profile.rank is None or profile.rank <= 0:
            missing.append("rank")
        if not profile.subject_group.strip():
            missing.append("subject_group")
        return RecommendationProfileAudit(
            status="passed" if not missing else "human_required",
            checked_fields=checked,
            missing_fields=missing,
            notes=["critical values are user-provided or explicitly validated"],
        )

    def _audit_vintage(self, flow_input: RecommendationFlowInput) -> list[str]:
        vintage = flow_input.data_vintage
        reasons: list[str] = []
        if vintage.target_year != flow_input.target_year:
            reasons.append("data vintage target year does not match flow target year")
        if not vintage.formal_recommendation_ready:
            reasons.extend(vintage.limitations or ["data vintage is not ready for formal recommendation"])
        if vintage.enrollment_plan_year != flow_input.target_year:
            reasons.append("data vintage enrollment plan year is not current")
        if vintage.rank_table_year != flow_input.target_year:
            reasons.append("data vintage rank table year is not current")
        if (
            vintage.latest_historical_admission_year is None
            or vintage.latest_historical_admission_year < flow_input.target_year - 1
        ):
            reasons.append("data vintage lacks the prior-year admission outcome")
        return list(dict.fromkeys(f"data vintage: {reason}" for reason in reasons))

    def _admitted_evidence(
        self, evidence: list[RecommendationEvidenceInput]
    ) -> list[RecommendationEvidenceInput]:
        return [
            item
            for item in evidence
            if item.status == "admitted"
            and item.provenance != "generated"
            and item.content.strip()
        ]

    def _claims(
        self,
        flow_input: RecommendationFlowInput,
        evidence: list[RecommendationEvidenceInput],
        boundary: RecommendationClaimBoundary,
    ) -> list[RecommendationClaim]:
        del boundary
        return [
            RecommendationClaim(
                claim_id=f"claim_{flow_input.run_id}_{item.evidence_id}",
                text=item.claim,
                evidence_refs=[item.evidence_id],
                confidence_boundary="reviewed evidence only; not an admission outcome",
            )
            for item in evidence
        ]

    def _claim_boundary(self) -> RecommendationClaimBoundary:
        return RecommendationClaimBoundary(
            allowed_claims=[
                "ranking candidate",
                "describing deterministic tradeoffs",
                "citing reviewed source evidence",
            ],
            forbidden_claims=[
                "guaranteed admission",
                "2026 admission outcome",
                "causal effect of the recommendation",
            ],
            evidence_requirement="Every factual claim must reference admitted non-generated evidence.",
            statement="This flow produces a planning draft and audit trace, not an admission prediction guarantee.",
        )

    def _empty_report(self) -> RecommendationReportDraft:
        return RecommendationReportDraft(
            title="Recommendation Flow Draft",
            summary="No formal recommendation was produced.",
            recommendation_count=0,
            sections=[],
            warnings=[],
        )

    def _report(
        self,
        portfolio: RecommendationPortfolio,
        claims: list[RecommendationClaim],
    ) -> RecommendationReportDraft:
        return RecommendationReportDraft(
            title="Recommendation Flow Draft",
            summary=(
                f"Generated {len(portfolio.plan.choices)} ordered choices from "
                f"{len(portfolio.ranked_rows)} deterministic candidate rows."
            ),
            recommendation_count=len(portfolio.ranked_rows),
            sections=["profile audit", "quant plan", "tradeoff portfolio", "decision trace"],
            warnings=[
                "This draft is not a 2026 admission outcome guarantee.",
                f"{len(claims)} reviewed evidence claims were bound.",
            ],
        )

    def _blocked(
        self,
        base: RecommendationFlowResult,
        *,
        reasons: list[str],
        checks: dict[str, str],
    ) -> RecommendationFlowResult:
        return base.model_copy(
            update={
                "outcome": RecommendationOutcome.BLOCKED,
                "blocked_reasons": reasons,
                "gate": RecommendationGate(
                    gate_id=base.gate.gate_id,
                    status=RecommendationGateStatus.BLOCKED,
                    reason="; ".join(reasons),
                    checks=checks,
                ),
            }
        )

    def _human_required(
        self,
        base: RecommendationFlowResult,
        *,
        fields: list[str],
        reason: str,
        prompt: str,
    ) -> RecommendationFlowResult:
        return base.model_copy(
            update={
                "outcome": RecommendationOutcome.HUMAN_REQUIRED,
                "human_required_fields": fields,
                "human_task": RecommendationHumanTask(
                    task_id=f"{base.run_id}-recommendation-review",
                    prompt=prompt,
                    required_fields=fields,
                ),
                "gate": RecommendationGate(
                    gate_id=base.gate.gate_id,
                    status=RecommendationGateStatus.HUMAN_REQUIRED,
                    reason=reason,
                    checks={"human_input": "required"},
                ),
            }
        )


__all__ = [
    "HistoricalAdmissionPoint",
    "LegacySafeRecommendationAdapter",
    "RecommendationCandidateInput",
    "RecommendationClaim",
    "RecommendationClaimBoundary",
    "RecommendationDecisionTrace",
    "RecommendationEvidenceInput",
    "RecommendationFlow",
    "RecommendationFlowAdapter",
    "RecommendationFlowInput",
    "RecommendationFlowResult",
    "RecommendationGate",
    "RecommendationGateStatus",
    "RecommendationHumanTask",
    "RecommendationOutcome",
    "RecommendationPortfolio",
    "RecommendationProfileAudit",
    "RecommendationQuantItem",
    "RecommendationQuantPlan",
    "RecommendationReportDraft",
]
