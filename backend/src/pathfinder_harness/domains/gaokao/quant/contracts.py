"""Stable contracts for Gaokao quant factors and portfolio decisions.

The generic Harness owns lifecycle, permissions, and persistence contracts.
These models own the meaning of a Gaokao quantitative decision without leaking
the legacy recommendation row into the generic runtime.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import Field, field_validator, model_validator

from ....domain import ContractModel


class FactorDirection(StrEnum):
    """Interpretation of a normalized factor value."""

    SUPPORT = "support"
    RISK = "risk"
    NEUTRAL = "neutral"


class FactorDefinition(ContractModel):
    """Versioned description of one computable Gaokao factor."""

    factor_id: str = Field(min_length=1)
    factor_version: str = Field(min_length=1)
    name: str = Field(min_length=1)
    family: str = Field(min_length=1)
    direction: FactorDirection
    formula_or_rule: str = Field(min_length=1)
    input_fields: list[str] = Field(min_length=1)
    normalization: str = Field(min_length=1)
    missing_policy: str = Field(min_length=1)
    data_vintage: str = Field(min_length=1)
    as_of: str = "prediction_time"
    source_refs: list[str] = Field(default_factory=list)
    prediction_eligible: bool = True


class FactorObservation(ContractModel):
    """One normalized, versioned observation used by a quant decision."""

    case_id: str | None = None
    candidate_id: str | None = None
    factor_id: str = Field(min_length=1)
    factor_version: str = Field(default="1.0.0", min_length=1)
    family: str = Field(min_length=1)
    value: float = Field(ge=0, le=1)
    raw_value: float | None = None
    confidence: float = Field(ge=0, le=1)
    coverage: float = Field(ge=0, le=1)
    direction: FactorDirection = FactorDirection.NEUTRAL
    evidence_refs: list[str] = Field(default_factory=list)
    data_vintage: str = Field(min_length=1)
    prediction_eligible: bool = True
    notes: list[str] = Field(default_factory=list)

    @field_validator("evidence_refs")
    @classmethod
    def validate_unique_evidence_refs(cls, value: list[str]) -> list[str]:
        """Keep factor provenance deterministic and free of duplicate refs."""
        if len(value) != len(set(value)):
            raise ValueError("evidence_refs must contain unique references")
        return value


class GroupAdmissionDecision(ContractModel):
    """Layer 1: probability that the major group admits the student."""

    candidate_id: str = Field(min_length=1)
    group_admission_prob: float = Field(ge=0, le=1)
    rank_buffer: int
    uncertainty_width: float = Field(ge=0)
    risk_band: str = Field(min_length=1)
    factor_refs: list[str] = Field(default_factory=list)
    data_vintage: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)


class MajorAssignmentDecision(ContractModel):
    """Layer 2: conditional assignment quality after group admission."""

    candidate_id: str = Field(min_length=1)
    front_major_hit_prob: float = Field(ge=0, le=1)
    assignment_opportunity: float = Field(ge=0, le=1)
    tail_assignment_risk: float = Field(ge=0, le=1)
    front_major_arbitrage_score: float = Field(ge=0, le=1)
    worst_case_major: str | None = None
    factor_refs: list[str] = Field(default_factory=list)
    data_vintage: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)


class OpportunityDecision(ContractModel):
    """Opportunity layer: market discount plus personalized sacrifice."""

    candidate_id: str = Field(min_length=1)
    arbitrage_score: float = Field(ge=0, le=1)
    relative_lift: float = Field(ge=0, le=1)
    market_discount_score: float = Field(ge=0, le=1)
    personal_acceptability: float = Field(ge=0, le=1)
    sacrifice_cost: float = Field(ge=0, le=1)
    rebound_risk: float = Field(ge=0, le=1)
    opportunity_types: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    factor_refs: list[str] = Field(default_factory=list)
    data_vintage: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)


class QuantDecision(ContractModel):
    """Candidate-level quantitative decision with factor-level provenance."""

    candidate_id: str = Field(min_length=1)
    group_admission_prob: float = Field(ge=0, le=1)
    front_major_hit_prob: float = Field(ge=0, le=1)
    quant_score: float = Field(ge=0, le=1)
    arbitrage_score: float = Field(ge=0, le=1)
    front_major_arbitrage_score: float = Field(ge=0, le=1)
    relative_lift: float = Field(ge=0, le=1)
    personal_acceptability: float = Field(ge=0, le=1)
    sacrifice_cost: float = Field(ge=0, le=1)
    tail_assignment_risk: float = Field(ge=0, le=1)
    rebound_risk: float = Field(ge=0, le=1)
    strategy_role: str = Field(default="candidate", min_length=1)
    strategy_tag: str = Field(default="candidate", min_length=1)
    risk_band: str = Field(default="", min_length=1)
    group_admission: GroupAdmissionDecision | None = None
    assignment: MajorAssignmentDecision | None = None
    opportunity: OpportunityDecision | None = None
    factor_observations: list[FactorObservation] = Field(default_factory=list)
    factor_contributions: dict[str, float] = Field(default_factory=dict)
    opportunity_types: list[str] = Field(default_factory=list)
    arbitrage_breakdown: dict[str, float] = Field(default_factory=dict)
    evidence_refs: list[str] = Field(default_factory=list)
    evidence_cards: list[dict[str, Any]] = Field(default_factory=list)
    market_evidence_strength: float = Field(default=0.0, ge=0, le=1)
    data_vintage: str = Field(min_length=1)
    policy_version: str = Field(default="gaokao_quant_policy_v1", min_length=1)
    claim_boundary: str = "candidate_opportunity_only"

    @field_validator("evidence_refs")
    @classmethod
    def validate_unique_evidence_refs(cls, value: list[str]) -> list[str]:
        """Prevent a decision from claiming the same evidence twice."""
        if len(value) != len(set(value)):
            raise ValueError("evidence_refs must contain unique references")
        return value

    @model_validator(mode="after")
    def fill_layer_fallbacks(self) -> "QuantDecision":
        """Keep older callers readable while making all layers explicit."""
        if self.group_admission is None:
            object.__setattr__(
                self,
                "group_admission",
                GroupAdmissionDecision(
                    candidate_id=self.candidate_id,
                    group_admission_prob=self.group_admission_prob,
                    rank_buffer=0,
                    uncertainty_width=0.0,
                    risk_band=self.risk_band or "unclassified",
                    factor_refs=[],
                    data_vintage=self.data_vintage,
                    policy_version=self.policy_version,
                ),
            )
        if self.assignment is None:
            object.__setattr__(
                self,
                "assignment",
                MajorAssignmentDecision(
                    candidate_id=self.candidate_id,
                    front_major_hit_prob=self.front_major_hit_prob,
                    assignment_opportunity=0.0,
                    tail_assignment_risk=self.tail_assignment_risk,
                    front_major_arbitrage_score=self.front_major_arbitrage_score,
                    factor_refs=[],
                    data_vintage=self.data_vintage,
                    policy_version=self.policy_version,
                ),
            )
        if self.opportunity is None:
            object.__setattr__(
                self,
                "opportunity",
                OpportunityDecision(
                    candidate_id=self.candidate_id,
                    arbitrage_score=self.arbitrage_score,
                    relative_lift=self.relative_lift,
                    market_discount_score=0.0,
                    personal_acceptability=self.personal_acceptability,
                    sacrifice_cost=self.sacrifice_cost,
                    rebound_risk=self.rebound_risk,
                    opportunity_types=list(self.opportunity_types),
                    evidence_refs=list(self.evidence_refs),
                    factor_refs=[],
                    data_vintage=self.data_vintage,
                    policy_version=self.policy_version,
                ),
            )
        return self


class PolicyEvaluation(ContractModel):
    """Result of explicit portfolio constraints, separate from ranking."""

    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    passed: bool
    gate_status: str = Field(min_length=1)
    hard_failures: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    constraints_checked: dict[str, str] = Field(default_factory=dict)
    human_review_required: bool = False


class PortfolioDecision(ContractModel):
    """Portfolio-level selection result derived from candidate decisions."""

    ranked_candidate_ids: list[str] = Field(default_factory=list)
    selected_candidate_ids: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    strategy_mix: dict[str, int] = Field(default_factory=dict)
    constraints_checked: dict[str, str] = Field(default_factory=dict)
    risk_flags: list[str] = Field(default_factory=list)
    policy_evaluation: PolicyEvaluation | None = None
    decision_trace_refs: list[str] = Field(default_factory=list)
    human_review_required: bool = False
    expected_admission_prob: float = Field(ge=0, le=1)
    expected_tail_risk: float = Field(ge=0, le=1)
    gate_status: str = Field(default="pass", min_length=1)
    data_vintage: str = Field(min_length=1)
    policy_version: str = Field(default="gaokao_quant_policy_v1", min_length=1)
    claim_boundary: str = "candidate_opportunity_only"

    @field_validator("ranked_candidate_ids", "selected_candidate_ids", "rejected_candidate_ids")
    @classmethod
    def validate_unique_candidate_ids(cls, value: list[str]) -> list[str]:
        """Make replayed portfolio identity unambiguous."""
        if len(value) != len(set(value)):
            raise ValueError("candidate ids must be unique within a portfolio list")
        return value
