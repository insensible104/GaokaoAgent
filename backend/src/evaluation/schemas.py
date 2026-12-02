"""Schemas for 2025 prospective backtesting.

The evaluation layer intentionally separates prediction-time artifacts from
outcome-time labels. A valid 2025 backtest may use 2025 enrollment plans during
recommendation, but only reads these outcome schemas after a plan is frozen.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

AssignmentStatus = Literal["not_admitted", "unresolved", "resolved"]


class ActualMajorGroupOutcome(BaseModel):
    """Actual 2025 admission result for one school-major group."""

    school_code: str = ""
    school_name: str
    major_group_code: str
    actual_group_min_rank: int = Field(description="Worst admitted rank for the major group")
    major_min_ranks: Dict[str, int] = Field(
        default_factory=dict,
        description="Actual worst admitted rank by in-group major name",
    )
    major_codes: Dict[str, str] = Field(
        default_factory=dict,
        description="Actual in-group major code by major name",
    )
    metadata: Dict[str, str] = Field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, str]:
        return (
            str(self.school_code or "").strip(),
            self.school_name.strip(),
            str(self.major_group_code).strip(),
        )


class ChoiceBacktestOutcome(BaseModel):
    """Outcome of one ordered volunteer choice under actual 2025 labels."""

    choice_index: int
    school_code: str = ""
    school_name: str
    major_group_code: str
    group_admitted: bool
    group_rank_margin: Optional[int] = None
    assigned_major_name: Optional[str] = None
    assigned_major_code: Optional[str] = None
    assigned_major_rank_margin: Optional[int] = None
    assigned_major_utility: float = 0.0
    selected_major_hit: bool = False
    preferred_major_hit: bool = False
    blacklist_hit: bool = False
    major_assignment_status: Optional[AssignmentStatus] = None
    assignment_metric_version: Optional[str] = None
    tail_assignment_hit: Optional[bool] = None
    is_first_hit: bool = False
    failure_reason: str = ""


class PlanBacktestResult(BaseModel):
    """Backtest result for one generated volunteer plan."""

    case_id: str = ""
    user_rank: int
    success: bool
    first_hit_index: Optional[int] = None
    first_hit_school: Optional[str] = None
    first_hit_major_group: Optional[str] = None
    assigned_major_name: Optional[str] = None
    assigned_major_code: Optional[str] = None
    first_hit_margin: Optional[int] = None
    assigned_major_utility: float = 0.0
    selected_major_hit: bool = False
    preferred_major_hit: bool = False
    blacklist_hit: bool = False
    major_assignment_status: Optional[AssignmentStatus] = None
    assignment_metric_version: Optional[str] = None
    tail_assignment_hit: Optional[bool] = None
    wasted_score_risk: bool = False
    sliding: bool = False
    failure_reason: str = ""
    choice_outcomes: List[ChoiceBacktestOutcome] = Field(default_factory=list)
    metrics: Dict[str, Optional[float]] = Field(default_factory=dict)


class BacktestAggregateMetrics(BaseModel):
    """Aggregate metrics across many plan-level backtest results."""

    case_count: int
    success_rate: float
    sliding_rate: float
    selected_major_hit_rate: Optional[float]
    preferred_major_hit_rate: Optional[float]
    blacklist_hit_rate: Optional[float]
    tail_assignment_rate: Optional[float]
    wasted_score_rate: float
    average_first_hit_index: float
    average_first_hit_margin: float
    average_assigned_major_utility: Optional[float]
    group_admitted_count: int = 0
    major_assignment_resolved_count: int = 0
    major_assignment_unknown_count: int = 0
    tail_assignment_count: int = 0
    tail_assignment_denominator: int = 0
    major_assignment_metrics_comparable: bool = False
    major_assignment_metrics_status: str = "no_resolved_assignments"
    assignment_metric_denominator: str = "resolved_admitted"
    assignment_metric_version: str = "resolved-assignment-v2"
    assignment_outcome_basis: str = "cutoff_replay_proxy"
    legacy_assignment_consumers_require_migration: bool = True
