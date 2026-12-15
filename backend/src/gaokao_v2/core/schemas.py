"""Canonical schemas for the generic durable Agent Harness."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class CoreModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class MajorItem(CoreModel):
    major_code: str = ""
    major_name: str
    plan_quota: int = 0
    tuition_annual: int | None = None
    subject_requirement: str = ""
    notes: str = ""
    historical_min_rank: int | None = None
    historical_year: int | None = None
    is_target_match: bool = False
    is_excluded: bool = False
    restrictions: list[str] = Field(default_factory=list)


class EvidenceGap(CoreModel):
    gap_id: str
    unit_id: str
    category: Literal[
        "missing_major_anchor",
        "regime_break",
        "tuition_or_campus",
        "charter_restriction",
        "proxy_rank_only",
        "profile_missing",
    ]
    severity: Literal["P0", "P1", "P2"]
    question: str
    resolved: bool = False


class PlanDiffSummary(CoreModel):
    prev_year: int | None = None
    prev_plan_quota: int | None = None
    plan_quota_delta: int = 0
    plan_change_rate: float = 0.0
    school_prev_plan_quota: int | None = None
    school_curr_plan_quota: int | None = None
    school_plan_change_rate: float = 0.0
    added_majors: list[str] = Field(default_factory=list)
    removed_majors: list[str] = Field(default_factory=list)
    plan_rank_shift: int = 0


class FactorContribution(CoreModel):
    factor_name: str
    label: str
    score: float
    rationale: str


class SameRankBaseline(CoreModel):
    user_rank: int
    local_score_density: int = 1000
    typical_tier_label: str = ""
    typical_platform_score: float = 0.70
    typical_tuition_median: int = 6000
    reference_schools: list[str] = Field(default_factory=list)


class AdmissionUnit(CoreModel):
    unit_id: str
    province: str
    subject_group: str
    institution_code: str
    institution_name: str
    unit_code: str
    target_year: int
    plan_quota: int = 0
    has_internal_adjustment: bool = True
    city: str = ""
    is_remote_campus: bool = False
    is_sino_foreign: bool = False
    tuition_annual: int | None = None
    school_tags: list[str] = Field(default_factory=list)
    subject_requirements: list[str] = Field(default_factory=list)
    majors: list[MajorItem] = Field(default_factory=list)
    lineage_status: Literal[
        "official_same",
        "lineage_matched_recode",
        "regime_break",
        "new_or_unknown",
    ] = "new_or_unknown"
    lineage_chain: list[str] = Field(default_factory=list)
    historical_cutoffs: list[dict[str, Any]] = Field(default_factory=list)
    annual_bucket_count: int = 0
    official_observation_count: int = 0
    data_status: Literal["OFFICIAL", "PROVISIONAL", "BLOCKED"] = "PROVISIONAL"
    evidence_gaps: list[EvidenceGap] = Field(default_factory=list)
    prev_plan_quota: int | None = None
    plan_diff: PlanDiffSummary | None = None
    sector_tag: str = "general"
    local_rank_density: int = 1000
    single_subject_requirements: dict[str, int] = Field(default_factory=dict)
    foreign_language_req: str | None = None
    transfer_policy: str | None = None
    postgrad_rate_pct: float | None = None


class ConcessionProfile(CoreModel):
    province: str = ""
    subject_group: str = ""
    score: int | None = None
    rank: int | None = None
    target_year: int = 2026
    as_of: str | None = None
    preferred_majors: list[str] = Field(default_factory=list)
    excluded_majors: list[str] = Field(default_factory=list)
    preferred_cities: list[str] = Field(default_factory=list)
    excluded_cities: list[str] = Field(default_factory=list)
    max_annual_tuition: int | None = None
    accept_remote_campus: bool | None = None
    accept_sino_foreign: bool | None = None
    school_vs_major_priority: Literal["school_first", "balanced", "major_first"] = "balanced"
    risk_tolerance: Literal["conservative", "balanced", "aggressive"] = "balanced"
    delivery_mode: Literal["self_service_draft", "counselor_signoff"] = "counselor_signoff"
    max_choices: int = Field(default=12, ge=1, le=45)
    notes: str = ""
    subject_scores: dict[str, int] = Field(default_factory=dict)
    foreign_language: str = "英语"


class MajorRankCushion(CoreModel):
    major_name: str
    plan_quota: int
    has_historical_anchor: bool
    historical_min_rank: int | None = None
    rank_margin: int | None = None
    anchor_note: str = ""
    conditional_reach_prob: float | None = None
    intra_group_log_premium: float | None = None


class HonestIntraUnitMetrics(CoreModel):
    target_seat_count: int
    total_seat_count: int
    target_seat_share: float
    excluded_seat_count: int
    excluded_seat_exposure: float
    major_rank_cushions: list[MajorRankCushion] = Field(default_factory=list)
    risk_tier: Literal[
        "HIGH_SAFETY_CUSHION",
        "BALANCED_CONTEST",
        "BORDERLINE_ADJUSTMENT_RISK",
        "MISSING_ANCHOR_REVIEW",
        "NO_ADJUSTMENT_SINGLE_MAJOR",
    ]
    tier_rule_explanation: str
    worst_case_majors: list[str] = Field(default_factory=list)
    worst_case_conditions: list[str] = Field(default_factory=list)
    conditional_preferred_major_prob: float | None = None
    conditional_excluded_tail_prob: float | None = None
    recommended_major_order: list[str] = Field(default_factory=list)
    layer2_basis: Literal[
        "empirical_major_premium_t4",
        "seat_share_fallback",
        "no_adjustment",
    ] = "seat_share_fallback"
    major_anchor_coverage: float = 0.0


class MonteCarloStats(CoreModel):
    n_simulations: int
    admission_prob: float
    min_rank_p05: int
    min_rank_p10: int
    min_rank_p50: int
    min_rank_p90: int
    min_rank_p95: int
    volatility_std: float
    z_score: float
    skewness: float
    histogram_bins: list[int] = Field(default_factory=list)
    histogram_counts: list[int] = Field(default_factory=list)


class ArbitrageBreakdown(CoreModel):
    arbitrage_score: float
    tuition_discount: float = 0.0
    campus_discount: float = 0.0
    regime_discount: float = 0.0
    front_major_edge: float = 0.0
    rebound_risk: float = 0.0
    active_mechanisms: list[str] = Field(default_factory=list)


class PortfolioSimulationMetrics(CoreModel):
    n_simulations: int
    correlation_rho: float
    sector_rho: float = 0.30
    overall_admission_prob: float
    slip_risk_rate: float
    independent_slip_risk_rate: float = 0.0
    cvar_90_downside_loss: float = 0.0
    robust_portfolio_objective: float = 0.0
    slip_risk_level: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    regret_value: float
    regret_explanation: str
    avg_rank_utilization: float
    utilization_level: Literal["POOR", "FAIR", "GOOD", "EXCELLENT"]
    pareto_frontier_count: int
    dominated_count: int
    expected_admitted_order: int | None = None
    sector_concentration_warning: str = ""


class RankedChoice(CoreModel):
    order_index: int
    unit: AdmissionUnit
    strategy_band: Literal["RUSH", "TARGET", "SAFE"]
    group_rank_p10: int | None = None
    group_rank_p50: int | None = None
    group_rank_p90: int | None = None
    group_admission_score: float
    calibration_status: Literal[
        "uncalibrated_proxy",
        "causal_conformal_proxy",
        "official_uncalibrated",
        "official_calibrated",
    ] = "uncalibrated_proxy"
    internal_ranking_score: float
    concession_acceptability: float
    front_major_signal: float
    voi_score: float = 0.0
    voi_delta_utility: float = 0.0
    intra_unit: HonestIntraUnitMetrics
    prefix_cumulative_reach: float = 0.0
    safe_anchor_eligible: bool = False
    selection_rationale: str = ""
    monte_carlo: MonteCarloStats | None = None
    arbitrage: ArbitrageBreakdown | None = None
    pareto_rank: int = 1
    dominated_by_count: int = 0
    marginal_first_hit_prob: float = 0.0
    utility_min: float = 0.0
    utility_max: float = 1.0
    robust_utility: float = 0.5
    tier_lift_vs_baseline: float = 0.0
    factor_contributions: list[FactorContribution] = Field(default_factory=list)


class QuantSlateResult(CoreModel):
    quant_digest: str
    admission_tier: Literal["OFFICIAL", "PROVISIONAL", "BLOCKED"]
    blocked_reasons: list[str] = Field(default_factory=list)
    provisional_reasons: list[str] = Field(default_factory=list)
    data_version: str
    lineage_version: str
    policy_version: str
    as_of: str
    target_year: int
    candidate_recall_count: int = 0
    filtered_out_summary: dict[str, int] = Field(default_factory=dict)
    choices: list[RankedChoice] = Field(default_factory=list)
    evidence_gaps: list[EvidenceGap] = Field(default_factory=list)
    high_voi_unit_ids: list[str] = Field(default_factory=list)
    portfolio_metrics: PortfolioSimulationMetrics | None = None
    same_rank_baseline: SameRankBaseline | None = None
    optimizer_mode: str = "correlated_ru_cvar_2opt"
    requested_max_choices: int = 12


class EvidenceCard(CoreModel):
    card_id: str
    unit_id: str
    gap_id: str | None = None
    kind: Literal["hard_constraint", "regime_change", "anchor_backfill", "counter_evidence"]
    claim: str
    source_title: str
    source_url: str = ""
    source_excerpt: str = ""
    source_type: Literal[
        "official_pdf",
        "official_plan",
        "curated_verified",
        "counselor_entry",
        "web_search",
    ]
    verified_by: str | None = None
    status: Literal["candidate", "admitted", "rejected"] = "candidate"
    effect_payload: dict[str, Any] = Field(default_factory=dict)


class WebSearchHit(CoreModel):
    title: str
    url: str
    snippet: str = ""
    score: float = 0.0
    source_tier: Literal["official_edu", "semi_official", "web_search", "social_media"] = "web_search"
    fetched_excerpt: str = ""


class ResearchStepLog(CoreModel):
    round_index: int
    phase: Literal["plan", "search", "fetch_parse", "reflect", "synthesize"]
    message: str
    queries: list[str] = Field(default_factory=list)
    hits: int = 0
    duration_ms: float = 0.0


class CompiledFact(CoreModel):
    entity_key: str
    target_year: int
    dimension: Literal["charter_hard_rules", "program_quality", "market_crowding_signal"]
    field_name: str
    value: Any
    fact_year: int | None = None
    source_tier: Literal["official_pdf", "official_edu", "semi_official", "web_search", "social_media"]
    source_url: str = ""
    source_title: str = ""
    quote: str = ""
    confidence: float = 0.7
    ttl_seconds: int = 2592000
    cached: bool = False
    extraction_method: Literal["regex", "llm_verified"] = "regex"


class FactConflict(CoreModel):
    field_name: str
    winning_value: Any
    winning_source_tier: str
    winning_source_url: str = ""
    winning_year: int | None = None
    overridden_value: Any
    overridden_source_tier: str
    overridden_source_url: str = ""
    overridden_year: int | None = None
    reason: str


class DeepResearchResult(CoreModel):
    research_id: str
    topic: str
    unit_id: str | None = None
    entity_key: str | None = None
    rounds_executed: int = 1
    search_provider: str = "offline_stub"
    llm_mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    information_density: float = 0.0
    is_sufficient: bool = False
    cache_hits: int = 0
    cache_misses: int = 0
    sub_questions: list[str] = Field(default_factory=list)
    knowledge_gaps: list[str] = Field(default_factory=list)
    compiled_facts: list[CompiledFact] = Field(default_factory=list)
    fact_conflicts: list[FactConflict] = Field(default_factory=list)
    suggested_market_shocks: list[MarketShockEvent] = Field(default_factory=list)
    evidence_cards: list[EvidenceCard] = Field(default_factory=list)
    steps: list[ResearchStepLog] = Field(default_factory=list)
    report_markdown: str = ""
    sources: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class AuditDimension(CoreModel):
    dimension: Literal[
        "concession_boundary",
        "prefix_truncation",
        "adjustment_floor",
        "evidence_closure",
    ]
    passed: bool
    detail: str


class AuditReport(CoreModel):
    verdict: Literal["PASS", "REVISE_PLAN", "NEED_EVIDENCE", "BLOCK"]
    dimensions: list[AuditDimension] = Field(default_factory=list)
    blocking_issues: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"


class DeliveryManifest(CoreModel):
    manifest_hash: str
    profile_hash: str
    as_of: str
    data_version: str
    lineage_version: str
    quant_digest: str
    policy_version: str
    evidence_digest: str
    slate_digest: str
    report_digest: str


class SignoffRecord(CoreModel):
    signoff_id: str
    counselor_id: str
    decision: Literal["approved", "rejected", "needs_evidence"]
    note: str = ""
    manifest_hash: str
    manifest: DeliveryManifest
    signed_at: str
    valid: bool = True
    invalidated_reason: str | None = None


class PendingWait(CoreModel):
    wait_token: str
    wait_type: Literal["WAITING_USER_INPUT", "WAITING_EVIDENCE", "WAITING_REVIEW"]
    required_fields: list[str] = Field(default_factory=list)
    prompt: str
    target_unit_ids: list[str] = Field(default_factory=list)


class PendingIntent(CoreModel):
    intent_id: str
    idempotency_key: str
    action: str
    args_hash: str
    attempt: int
    recorded_at: str


class ModelResponse(CoreModel):
    content: str = ""
    parsed: dict[str, Any] | None = None
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    model_name: str = ""
    tokens_used: int = 0
    latency_ms: float = 0.0
    fallback_reason: str | None = None


class RunStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_USER_INPUT = "WAITING_USER_INPUT"
    WAITING_EVIDENCE = "WAITING_EVIDENCE"
    WAITING_REVIEW = "WAITING_REVIEW"
    COMPLETED_DRAFT = "COMPLETED_DRAFT"
    COMPLETED_SIGNED = "COMPLETED_SIGNED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class EventType(str, Enum):
    RUN_CREATED = "RUN_CREATED"
    PROFILE_UPDATED = "PROFILE_UPDATED"
    SUPERVISOR_DECIDED = "SUPERVISOR_DECIDED"
    INTENT_RECORDED = "INTENT_RECORDED"
    OUTCOME_RECORDED = "OUTCOME_RECORDED"
    QUANT_COMPUTED = "QUANT_COMPUTED"
    TOOL_BATCH_EXECUTED = "TOOL_BATCH_EXECUTED"
    EVIDENCE_RECORDED = "EVIDENCE_RECORDED"
    PLAN_AUDITED = "PLAN_AUDITED"
    AUTONOMOUS_STRESS_TESTED = "AUTONOMOUS_STRESS_TESTED"
    REPAIR_PROPOSED = "REPAIR_PROPOSED"
    REPAIR_VERIFIED = "REPAIR_VERIFIED"
    REPAIR_COMMITTED = "REPAIR_COMMITTED"
    DRAFT_COMMITTED = "DRAFT_COMMITTED"
    WAIT_SUSPENDED = "WAIT_SUSPENDED"
    HUMAN_RESUMED = "HUMAN_RESUMED"
    COUNSELOR_SIGNOFF = "COUNSELOR_SIGNOFF"
    SIGNOFF_INVALIDATED = "SIGNOFF_INVALIDATED"
    RUN_COMPLETED = "RUN_COMPLETED"
    RUN_BLOCKED = "RUN_BLOCKED"
    RUN_CANCELLED = "RUN_CANCELLED"
    RUN_FAILED = "RUN_FAILED"


class RunEvent(CoreModel):
    seq: int
    version: int
    run_id: str
    event_type: EventType
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    actor: str = "harness"
    idempotency_key: str
    intent_id: str | None = None
    wait_token: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    state_hash: str
    created_at: str = Field(default_factory=utc_now_iso)


class RepairAttemptRecord(CoreModel):
    proposal_id: str
    repair_round: int
    strategy: str
    rationale: str
    params: dict[str, Any] = Field(default_factory=dict)
    before_metrics: dict[str, float] = Field(default_factory=dict)
    after_metrics: dict[str, float] = Field(default_factory=dict)
    accepted: bool = False
    committed: bool = False
    rejection_reason: str | None = None


class RunState(CoreModel):
    run_id: str
    status: RunStatus = RunStatus.PENDING
    version: int = 0
    attempt: int = 1
    state_hash: str = "GENESIS"
    profile: ConcessionProfile | None = None
    quant_result: QuantSlateResult | None = None
    evidence_cards: list[EvidenceCard] = Field(default_factory=list)
    audit_report: AuditReport | None = None
    draft_report: str = ""
    manifest: DeliveryManifest | None = None
    signoff: SignoffRecord | None = None
    requires_resignoff: bool = False
    pending_wait: PendingWait | None = None
    pending_intents: dict[str, PendingIntent] = Field(default_factory=dict)
    agent_traces: list[dict[str, Any]] = Field(default_factory=list)
    autonomous_stress_summary: dict[str, Any] | None = None
    repair_history: list[RepairAttemptRecord] = Field(default_factory=list)
    mode_counts: dict[str, int] = Field(default_factory=lambda: {"deterministic": 0, "llm": 0, "fallback": 0})
    blocked_reasons: list[str] = Field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""


class ReplayResult(CoreModel):
    run_id: str
    verified: bool
    event_count: int
    replayed_status: RunStatus
    persisted_status: RunStatus
    replayed_state_hash: str
    persisted_state_hash: str
    replayed_version: int
    persisted_version: int
    chain_valid: bool
    mismatches: list[str] = Field(default_factory=list)
    step_hashes: list[dict[str, Any]] = Field(default_factory=list)


class MarketShockEvent(CoreModel):
    event_id: str
    shock_type: Literal[
        "crowding_surge",
        "plan_quota_shock",
        "sector_rotation",
        "deadline_panic",
        "rebound_squeeze",
        "custom",
    ]
    title: str
    description: str
    target_unit_ids: list[str] = Field(default_factory=list)
    target_sector: str | None = None
    intensity: float = Field(default=0.5, ge=0.0, le=1.0)
    quota_delta_pct: float = Field(default=0.0, ge=-0.6, le=1.0)


class PersonaReaction(CoreModel):
    persona_id: str
    name: str
    archetype: str
    population_share: float
    stance: Literal["surge_in", "stay_neutral", "flee_out", "hedge_conservative"]
    crowding_shift: float
    safety_buffer_shift: float
    rationale: str
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"


class UnitClearingDelta(CoreModel):
    unit_id: str
    institution_name: str
    unit_code: str
    sector_tag: str = "general"
    in_user_slate: bool = False
    order_index: int | None = None
    is_critical_regime: bool = False
    critical_reasons: list[str] = Field(default_factory=list)
    baseline_cutoff_p50: int
    shocked_cutoff_p50: int
    shocked_cutoff_p10: int
    shocked_cutoff_p90: int
    cutoff_rank_shift: int
    baseline_admit_prob: float
    shocked_admit_prob: float
    prob_delta: float
    displaced_applicants: int = 0


class SpilloverEdge(CoreModel):
    from_unit_id: str
    from_label: str
    to_unit_id: str
    to_label: str
    displaced_count: int
    to_cutoff_shift: int
    mechanism: str


class SlateImpactSummary(CoreModel):
    baseline_overall_admit_prob: float
    shocked_overall_admit_prob: float
    baseline_slip_risk_rate: float
    shocked_slip_risk_rate: float
    slip_risk_delta: float
    baseline_expected_order: float | None = None
    shocked_expected_order: float | None = None
    most_vulnerable_unit_id: str | None = None
    most_vulnerable_label: str = ""
    critical_trigger_count: int = 0
    triggered_only_on_critical: bool = False


class TimestepSnapshot(CoreModel):
    timestep: int
    phase: Literal["initial_shock", "crowding_adaptation", "deadline_panic"]
    cutoff_l_inf_delta: float
    mean_cutoff_shift: float
    slip_risk_t: float
    top_crowded_units: list[dict[str, Any]] = Field(default_factory=list)


class MarketSimulationResult(CoreModel):
    simulation_id: str
    run_id: str | None = None
    n_applicants: int
    n_rounds: int
    n_timesteps: int = 1
    equilibrium_damping: float = 0.45
    converged: bool = True
    final_cutoff_l_inf_delta: float = 0.0
    local_rank_min: int
    local_rank_max: int
    competing_units_count: int
    event: MarketShockEvent
    persona_reactions: list[PersonaReaction] = Field(default_factory=list)
    slate_impact: SlateImpactSummary
    unit_deltas: list[UnitClearingDelta] = Field(default_factory=list)
    spillover_edges: list[SpilloverEdge] = Field(default_factory=list)
    trajectory: list[TimestepSnapshot] = Field(default_factory=list)
    elapsed_ms: float
    llm_mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    claim_boundary: str
    created_at: str = Field(default_factory=utc_now_iso)


class PersonaInterviewResult(CoreModel):
    persona_id: str
    persona_name: str
    question: str
    answer: str
    referenced_unit_ids: list[str] = Field(default_factory=list)
    behavioral_summary: str
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"


class PersonaCrossExamEntry(CoreModel):
    persona_id: str
    persona_name: str
    archetype: str
    stance: str
    argument: str
    counterpoint_to: str = ""
    referenced_unit_ids: list[str] = Field(default_factory=list)
    behavioral_summary: str = ""
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"


class PersonaCrossExamResult(CoreModel):
    simulation_id: str
    question: str
    entries: list[PersonaCrossExamEntry] = Field(default_factory=list)
    divergence_summary: str = ""
    vulnerable_unit_ids: list[str] = Field(default_factory=list)
    mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    claim_boundary: str = (
        "本多群体反证对质严格基于本地反事实清盘沙盘结果与已声明行为假设生成，"
        "仅用于压力测试脆弱点排查，不代表真实录取承诺。"
    )


class VisionExtractResult(CoreModel):
    doc_type: Literal["score_report", "physical_exam", "charter_scan"]
    mode: Literal["llm", "fallback"] = "fallback"
    model_name: str | None = None
    latency_ms: float = 0.0
    fallback_reason: str | None = None
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    quotes: list[str] = Field(default_factory=list)
    confidence_notes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    raw_text_excerpt: str = ""
    requires_human_confirmation: bool = True
    draft_evidence_card: EvidenceCard | None = None


class WhatIfPatch(CoreModel):
    score: int | None = None
    score_delta: int | None = Field(default=None, ge=-100, le=100)
    rank: int | None = Field(default=None, ge=1)
    rank_delta: int | None = Field(default=None, ge=-100000, le=100000)
    max_annual_tuition: int | None = Field(default=None, ge=0)
    clear_tuition_cap: bool = False
    accept_remote_campus: bool | None = None
    accept_sino_foreign: bool | None = None
    school_vs_major_priority: Literal["school_first", "balanced", "major_first"] | None = None
    risk_tolerance: Literal["conservative", "balanced", "aggressive"] | None = None
    max_choices: int | None = Field(default=None, ge=1, le=45)
    add_preferred_majors: list[str] = Field(default_factory=list)
    remove_preferred_majors: list[str] = Field(default_factory=list)
    add_excluded_majors: list[str] = Field(default_factory=list)
    add_excluded_cities: list[str] = Field(default_factory=list)
    remove_excluded_cities: list[str] = Field(default_factory=list)
    exclude_unit_ids: list[str] = Field(default_factory=list)
    min_safe_anchors: int | None = Field(default=None, ge=1, le=12)
    max_per_sector: int | None = Field(default=None, ge=1, le=20)
    macro_rho: float | None = Field(default=None, ge=0.0, le=0.80)
    sector_rho: float | None = Field(default=None, ge=0.0, le=0.60)
    risk_aversion_lambda: float | None = Field(default=None, ge=0.0, le=1.5)


class MetricDelta(CoreModel):
    metric: str
    before: float | int | str | None = None
    after: float | int | str | None = None
    delta: float | int | None = None


class ChoiceDiffEntry(CoreModel):
    unit_id: str
    institution_name: str
    unit_code: str
    change_type: Literal["added", "removed", "moved", "unchanged"]
    before_order: int | None = None
    after_order: int | None = None
    order_delta: int | None = None
    before_band: str | None = None
    after_band: str | None = None
    before_prob: float | None = None
    after_prob: float | None = None
    prob_delta: float | None = None


class WhatIfResult(CoreModel):
    what_if_id: str
    run_id: str
    question: str = ""
    applied_patch: WhatIfPatch
    parse_mode: Literal["structured", "llm", "deterministic_regex", "fallback"]
    before_profile_summary: dict[str, Any] = Field(default_factory=dict)
    after_profile_summary: dict[str, Any] = Field(default_factory=dict)
    before_admission_tier: str
    after_admission_tier: str
    blocked_reasons: list[str] = Field(default_factory=list)
    metric_diffs: list[MetricDelta] = Field(default_factory=list)
    added_units: list[ChoiceDiffEntry] = Field(default_factory=list)
    removed_units: list[ChoiceDiffEntry] = Field(default_factory=list)
    moved_units: list[ChoiceDiffEntry] = Field(default_factory=list)
    after_choices: list[RankedChoice] = Field(default_factory=list)
    after_portfolio_metrics: PortfolioSimulationMetrics | None = None
    explanation: str = ""
    elapsed_ms: float = 0.0
    claim_boundary: str = (
        "本反事实推演（What-If）仅在内存沙盘中基于确定性量化引擎重新评估假设变动，"
        "不修改当前已固化方案状态与签署清单，不构成官方录取承诺。"
    )


DeepResearchResult.model_rebuild()
