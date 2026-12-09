export type DeliveryMode = "self_service_draft" | "counselor_signoff";
export type RiskTolerance = "conservative" | "balanced" | "aggressive";
export type PriorityPreference = "school_first" | "balanced" | "major_first";
export type AdmissionTier = "OFFICIAL" | "PROVISIONAL" | "BLOCKED";
export type RunMode = "deterministic" | "llm" | "fallback";
export type ReasoningMode = "fast" | "deep";

export type RunStatus =
  | "PENDING"
  | "RUNNING"
  | "WAITING_USER_INPUT"
  | "WAITING_EVIDENCE"
  | "WAITING_REVIEW"
  | "COMPLETED_DRAFT"
  | "COMPLETED_SIGNED"
  | "BLOCKED"
  | "FAILED"
  | "CANCELLED";

export interface ConcessionProfile {
  province: string;
  subject_group: string;
  score: number | null;
  rank: number | null;
  target_year: number;
  as_of?: string | null;
  preferred_majors: string[];
  excluded_majors: string[];
  preferred_cities: string[];
  excluded_cities: string[];
  max_annual_tuition: number | null;
  accept_remote_campus: boolean | null;
  accept_sino_foreign: boolean | null;
  school_vs_major_priority: PriorityPreference;
  risk_tolerance: RiskTolerance;
  delivery_mode: DeliveryMode;
  max_choices?: number;
  notes?: string;
  subject_scores?: Record<string, number>;
  foreign_language?: string;
}

export interface MajorItem {
  major_code: string;
  major_name: string;
  plan_quota: number;
  tuition_annual?: number | null;
  subject_requirement?: string;
  notes?: string;
  historical_min_rank?: number | null;
  historical_year?: number | null;
  is_target_match?: boolean;
  is_excluded?: boolean;
}

export interface EvidenceGap {
  gap_id: string;
  unit_id: string;
  gap_type: string;
  severity: "P0" | "P1" | "P2";
  question: string;
  resolved: boolean;
}

export interface PlanDiffSummary {
  prev_year?: number | null;
  prev_plan_quota?: number | null;
  plan_quota_delta: number;
  plan_change_rate: number;
  added_majors: string[];
  removed_majors: string[];
  plan_rank_shift: number;
}

export interface FactorContribution {
  factor_name: string;
  label: string;
  score: number;
  rationale: string;
}

export interface SameRankBaseline {
  user_rank: number;
  local_score_density: number;
  typical_tier_label: string;
  typical_platform_score: number;
  typical_tuition_median: number;
  reference_schools: string[];
}

export interface AdmissionUnit {
  unit_id: string;
  province: string;
  subject_group: string;
  institution_code: string;
  institution_name: string;
  unit_code: string;
  target_year: number;
  plan_quota: number;
  has_internal_adjustment: boolean;
  city: string;
  is_remote_campus: boolean;
  is_sino_foreign: boolean;
  tuition_annual?: number | null;
  school_tags: string[];
  subject_requirements: string[];
  majors: MajorItem[];
  lineage_status: string;
  lineage_chain: string[];
  annual_bucket_count: number;
  official_observation_count: number;
  data_status: AdmissionTier;
  evidence_gaps: EvidenceGap[];
  prev_plan_quota?: number | null;
  plan_diff?: PlanDiffSummary | null;
  sector_tag?: string;
  local_rank_density?: number;
}

export interface MajorRankCushion {
  major_name: string;
  plan_quota: number;
  has_historical_anchor: boolean;
  historical_min_rank?: number | null;
  rank_margin?: number | null;
  anchor_note: string;
  conditional_reach_prob?: number | null;
  intra_group_log_premium?: number | null;
}

export interface HonestIntraUnitMetrics {
  target_seat_count: number;
  total_seat_count: number;
  target_seat_share: number;
  excluded_seat_count: number;
  excluded_seat_exposure: number;
  major_rank_cushions: MajorRankCushion[];
  risk_tier:
    | "HIGH_SAFETY_CUSHION"
    | "BALANCED_CONTEST"
    | "BORDERLINE_ADJUSTMENT_RISK"
    | "MISSING_ANCHOR_REVIEW"
    | "NO_ADJUSTMENT_SINGLE_MAJOR";
  tier_rule_explanation: string;
  worst_case_majors: string[];
  worst_case_conditions: string[];
  conditional_preferred_major_prob?: number | null;
  conditional_excluded_tail_prob?: number | null;
  recommended_major_order?: string[];
  layer2_basis?: "empirical_major_premium_t4" | "seat_share_fallback" | "no_adjustment";
  major_anchor_coverage?: number;
}

export interface MonteCarloStats {
  n_simulations: number;
  admission_prob: number;
  min_rank_p05: number;
  min_rank_p10: number;
  min_rank_p50: number;
  min_rank_p90: number;
  min_rank_p95: number;
  volatility_std: number;
  z_score: number;
  skewness: number;
  histogram_bins: number[];
  histogram_counts: number[];
}

export interface ArbitrageBreakdown {
  arbitrage_score: number;
  tuition_discount: number;
  campus_discount: number;
  regime_discount: number;
  front_major_edge: number;
  rebound_risk: number;
  active_mechanisms: string[];
}

export interface PortfolioSimulationMetrics {
  n_simulations: number;
  correlation_rho: number;
  sector_rho?: number;
  overall_admission_prob: number;
  slip_risk_rate: number;
  independent_slip_risk_rate?: number;
  cvar_90_downside_loss?: number;
  robust_portfolio_objective?: number;
  slip_risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  regret_value: number;
  regret_explanation: string;
  avg_rank_utilization: number;
  utilization_level: "POOR" | "FAIR" | "GOOD" | "EXCELLENT";
  pareto_frontier_count: number;
  dominated_count: number;
  expected_admitted_order?: number | null;
  sector_concentration_warning?: string;
}

export interface RankedChoice {
  order_index: number;
  unit: AdmissionUnit;
  strategy_band: "RUSH" | "TARGET" | "SAFE";
  group_rank_p10?: number | null;
  group_rank_p50?: number | null;
  group_rank_p90?: number | null;
  group_admission_score: number;
  calibration_status: string;
  internal_ranking_score: number;
  concession_acceptability: number;
  front_major_signal: number;
  voi_score: number;
  voi_delta_utility?: number;
  intra_unit: HonestIntraUnitMetrics;
  prefix_cumulative_reach: number;
  safe_anchor_eligible: boolean;
  selection_rationale: string;
  monte_carlo?: MonteCarloStats | null;
  arbitrage?: ArbitrageBreakdown | null;
  pareto_rank: number;
  dominated_by_count: number;
  marginal_first_hit_prob: number;
  utility_min?: number;
  utility_max?: number;
  robust_utility?: number;
  tier_lift_vs_baseline?: number;
  factor_contributions?: FactorContribution[];
}

export interface QuantSlateResult {
  quant_digest: string;
  admission_tier: AdmissionTier;
  blocked_reasons: string[];
  provisional_reasons: string[];
  data_version: string;
  lineage_version: string;
  policy_version: string;
  as_of: string;
  target_year: number;
  candidate_recall_count: number;
  filtered_out_summary: Record<string, number>;
  choices: RankedChoice[];
  evidence_gaps: EvidenceGap[];
  high_voi_unit_ids: string[];
  portfolio_metrics?: PortfolioSimulationMetrics | null;
  same_rank_baseline?: SameRankBaseline | null;
  optimizer_mode?: string;
  requested_max_choices?: number;
}

export interface EvidenceCard {
  card_id: string;
  unit_id: string;
  gap_id?: string | null;
  kind: "hard_constraint" | "regime_change" | "anchor_backfill" | "counter_evidence";
  claim: string;
  source_title: string;
  source_url?: string;
  source_excerpt?: string;
  source_type: string;
  verified_by?: string | null;
  status: "candidate" | "admitted" | "rejected";
}

export interface AuditDimension {
  dimension: string;
  passed: boolean;
  detail: string;
}

export interface AuditReport {
  verdict: "PASS" | "REVISE_PLAN" | "NEED_EVIDENCE" | "BLOCK";
  dimensions: AuditDimension[];
  blocking_issues: string[];
  warnings: string[];
  mode: RunMode;
}

export interface DeliveryManifest {
  manifest_hash: string;
  profile_hash: string;
  as_of: string;
  data_version: string;
  lineage_version: string;
  quant_digest: string;
  policy_version: string;
  evidence_digest: string;
  slate_digest: string;
  report_digest: string;
}

export interface SignoffRecord {
  signoff_id: string;
  counselor_id: string;
  decision: "approved" | "rejected" | "needs_evidence";
  note: string;
  manifest_hash: string;
  signed_at: string;
  valid: boolean;
  invalidated_reason?: string | null;
}

export interface PendingWait {
  wait_token: string;
  wait_type: "WAITING_USER_INPUT" | "WAITING_EVIDENCE" | "WAITING_REVIEW";
  required_fields: string[];
  prompt: string;
  target_unit_ids: string[];
}

export interface RunEvent {
  seq: number;
  version: number;
  run_id: string;
  event_type: string;
  mode: RunMode;
  actor: string;
  idempotency_key: string;
  intent_id?: string | null;
  wait_token?: string | null;
  payload: Record<string, unknown>;
  prev_hash: string;
  state_hash: string;
  created_at: string;
}

export interface RepairAttemptRecord {
  proposal_id: string;
  repair_round: number;
  strategy: string;
  rationale: string;
  params: Record<string, unknown>;
  before_metrics: Record<string, number>;
  after_metrics: Record<string, number>;
  accepted: boolean;
  committed: boolean;
  rejection_reason?: string | null;
}

export interface RunState {
  run_id: string;
  status: RunStatus;
  version: number;
  attempt: number;
  state_hash: string;
  profile: ConcessionProfile | null;
  quant_result: QuantSlateResult | null;
  evidence_cards: EvidenceCard[];
  audit_report: AuditReport | null;
  draft_report: string;
  manifest: DeliveryManifest | null;
  signoff: SignoffRecord | null;
  requires_resignoff: boolean;
  pending_wait: PendingWait | null;
  agent_traces: Array<Record<string, unknown>>;
  autonomous_stress_summary?: Record<string, unknown> | null;
  repair_history?: RepairAttemptRecord[];
  mode_counts: Record<string, number>;
  blocked_reasons: string[];
  created_at: string;
  updated_at: string;
}

export interface RunResponse {
  run_id?: string;
  state: RunState;
  allowed_actions: string[];
}

export interface AutonomousRepairResponse {
  state: RunState;
  allowed_actions: string[];
  repaired: boolean;
  repair_history: RepairAttemptRecord[];
  stress_summary?: Record<string, unknown> | null;
}

export interface RunSummaryItem {
  run_id: string;
  status: RunStatus;
  version: number;
  state_hash: string;
  province?: string;
  subject_group?: string;
  rank?: number | null;
  score?: number | null;
  target_year?: number | null;
  admission_tier?: AdmissionTier | null;
  choice_count?: number;
  created_at: string;
  updated_at: string;
}

export interface ReplayResult {
  run_id: string;
  verified: boolean;
  event_count: number;
  replayed_status: RunStatus;
  persisted_status: RunStatus;
  replayed_state_hash: string;
  persisted_state_hash: string;
  replayed_version: number;
  persisted_version: number;
  chain_valid: boolean;
  mismatches: string[];
}

export interface ExportDeliverable {
  allowed: boolean;
  run_id: string;
  status: RunStatus;
  watermark: string;
  manifest: DeliveryManifest | null;
  signoff: SignoffRecord | null;
  markdown_report: string;
  quant_digest: string | null;
  replay_hash: string;
}

export interface EvalStrategyRow {
  variant: string;
  cases: number;
  group_admitted_count: number;
  group_admitted_rate: number;
  major_resolved_count: number;
  major_unknown_count: number;
  resolved_preferred_major_hits: number;
  resolved_preferred_major_hit_rate: number;
  resolved_tail_assignment_count: number;
  resolved_tail_assignment_rate: number;
  metrics_comparable: boolean;
}

export interface RollingOriginMethodMetrics {
  n: number;
  p50_mae: number | null;
  pinball_p10: number | null;
  pinball_p50: number | null;
  pinball_p90: number | null;
  interval_coverage_80pct: number | null;
  interval_coverage_90pct: number | null;
  mean_interval_width_80pct: number | null;
  win_rate_vs_last_year?: number | null;
  active_vs_last_year_n?: number;
}

export type RollingOriginMethodMap = Record<string, RollingOriginMethodMetrics>;

export interface LineageCoverageStats {
  total_gt_groups: number;
  linked_evaluated_groups: number;
  unlinked_new_groups: number;
  coverage_rate: number;
}

export interface EvaluationDisclosures {
  point_forecast_spec?: string;
  proxy_vs_official_basis?: string;
  unlinked_groups_policy?: string;
  test_set_reuse_disclosure?: string;
}

export interface RollingOriginBaselines {
  fit_years: number[];
  eval_years: number[];
  lineage_policy?: string;
  as_of_policy?: string;
  baseline_interval_note?: string;
  total_pairs: number;
  pre_2025_fit_pairs?: number;
  heldout_2025_pairs?: number;
  overall: RollingOriginMethodMap;
  pre_2025_fit_summary?: RollingOriginMethodMap;
  heldout_2025_summary?: RollingOriginMethodMap;
  by_year?: Record<string, RollingOriginMethodMap>;
  by_slice?: Record<string, RollingOriginMethodMap>;
  by_eval_split_and_slice?: Record<string, Record<string, RollingOriginMethodMap>>;
  by_subject?: Record<string, RollingOriginMethodMap>;
  heldout_2025_by_subject?: Record<string, RollingOriginMethodMap>;
  lineage_coverage?: {
    by_year?: Record<string, LineageCoverageStats>;
    heldout_2025?: LineageCoverageStats | null;
    overall?: LineageCoverageStats;
  };
  evaluation_disclosures?: EvaluationDisclosures;
}

export interface WalkForwardCalibrationSummary {
  benchmark: string;
  cases: number;
  evaluated_group_pairs: number;
  pinball_loss_p10: number;
  pinball_loss_p50_mae: number;
  pinball_loss_p90: number;
  true_p50_mae?: number;
  mean_interval_width_80pct?: number;
  interval_coverage_80pct: number;
  interval_coverage_90pct: number;
  brier_score: number;
  ece_10bin: number;
  oracle_regret_mean: number;
  calibration_fit_years?: number[];
  rolling_origin_baselines?: RollingOriginBaselines | null;
}

export interface Layer2MajorCalBucket {
  n_obs: number;
  groups_evaluated: number;
  empirical_hit_rate: number | null;
  layer2_model: {
    mean_pred_prob: number | null;
    calibration_bias: number | null;
    brier_score: number | null;
    ece_10bin: number | null;
  };
  naive_seat_share_baseline: {
    mean_pred_prob: number | null;
    brier_score: number | null;
    ece_10bin: number | null;
  };
  naive_always_admit_baseline: {
    brier_score: number | null;
  };
  excluded_tail: {
    empirical_tail_rate: number | null;
    model_mean_prob: number | null;
    model_brier: number | null;
    model_ece_10bin: number | null;
    seat_share_brier: number | null;
  };
  major_order_audit: {
    excluded_leaked_into_top6_count: number;
    naive_plan_top6_contains_excluded_rate: number | null;
    recommended_top1_preferred_hit_rate: number | null;
    naive_plan_top1_preferred_hit_rate: number | null;
  };
}

export interface FullCatalogReplayStrategyMetrics {
  cases: number;
  mean_recalled_units: number | null;
  mean_slate_len: number | null;
  admitted_count: number;
  slip_count: number;
  slip_rate: number | null;
  major_resolved_count: number;
  major_unknown_count: number;
  resolved_preferred_major_hits: number;
  resolved_preferred_major_hit_rate: number | null;
  resolved_excluded_tail_count: number;
  resolved_excluded_tail_rate: number | null;
  mean_admitted_slot: number | null;
  median_rank_waste: number | null;
  mean_rel_rank_waste: number | null;
}

export interface UnlinkedGroupsAuditSlice {
  n: number;
  p50_mae: number | null;
  mdae: number | null;
  mape: number | null;
  within_20pct_rate: number | null;
}

export interface FullCatalog2025EvalSummary {
  benchmark: string;
  policy_version: string;
  layer2_major_calibration: {
    benchmark: string;
    elapsed_s: number;
    groups_evaluated: number;
    overall: Layer2MajorCalBucket;
    by_basis: Record<string, Layer2MajorCalBucket>;
    by_cushion_band: Record<string, Layer2MajorCalBucket>;
    by_subject: Record<string, Layer2MajorCalBucket>;
  };
  full_catalog_45_slot_replay: {
    benchmark: string;
    elapsed_s: number;
    cases: number;
    overall: Record<string, FullCatalogReplayStrategyMetrics>;
    by_subject: Record<string, Record<string, FullCatalogReplayStrategyMetrics>>;
    v2_failure_cases: Array<{
      profile_id: string;
      subject_group: string;
      rank: number;
      outcome: string;
      admitted_unit: string | null;
      admitted_slot: number | null;
      slate_len: number;
    }>;
  };
  unlinked_groups_audit: {
    benchmark: string;
    total_2025_gt_groups: number;
    linked_groups: number;
    unlinked_groups: number;
    unlinked_rate: number;
    unlinked_in_2025_plan: number;
    unlinked_missing_2024_col_dropped_by_path_b: number;
    unlinked_missing_2024_col_rate_in_plan: number;
    school_has_pre2025_history_count: number;
    school_history_coverage_rate: number;
    zero_fit_school_median_proxy: Record<string, UnlinkedGroupsAuditSlice>;
  };
  evaluation_disclosures?: Record<string, string>;
}

export interface EvalSummaryResponse {
  available: boolean;
  promotion_gates: {
    all_gates_passed: boolean;
    gate1_real_student_scenarios: Record<string, unknown>;
    gate2_monotonicity_and_quality: Record<string, unknown>;
    gate3_228_and_harness_benchmark: Record<string, unknown>;
    gate4_engineering_and_safety_invariants: Record<string, unknown>;
    harness_microbench?: Record<string, unknown>;
  } | null;
  eval_228: {
    benchmark: string;
    metric_basis: string;
    strategies: EvalStrategyRow[];
  } | null;
  walkforward_calibration?: WalkForwardCalibrationSummary | null;
  market_sim_backtest?: MarketSimBacktestSummary | null;
  full_catalog_2025_eval?: FullCatalog2025EvalSummary | null;
}

export interface ResearchStepLog {
  round_index: number;
  phase: "plan" | "search" | "fetch_parse" | "reflect" | "synthesize";
  message: string;
  queries: string[];
  hits: number;
  duration_ms: number;
}

export interface WebSearchSourceItem {
  title: string;
  url: string;
  snippet: string;
  score: number;
  source_tier: "official_edu" | "semi_official" | "web_search" | "social_media";
  fetched_excerpt?: string;
}

export interface CompiledFact {
  entity_key: string;
  target_year: number;
  dimension: "charter_hard_rules" | "program_quality" | "market_crowding_signal";
  field_name: string;
  value: unknown;
  fact_year?: number | null;
  source_tier: "official_pdf" | "official_edu" | "semi_official" | "web_search" | "social_media";
  source_url: string;
  source_title: string;
  quote: string;
  confidence: number;
  ttl_seconds: number;
  cached: boolean;
  extraction_method?: "regex" | "llm_verified";
}

export interface FactConflict {
  field_name: string;
  winning_value: unknown;
  winning_source_tier: string;
  winning_source_url: string;
  winning_year?: number | null;
  overridden_value: unknown;
  overridden_source_tier: string;
  overridden_source_url: string;
  overridden_year?: number | null;
  reason: string;
}

export interface DeepResearchResult {
  research_id: string;
  topic: string;
  unit_id?: string | null;
  entity_key?: string | null;
  rounds_executed: number;
  search_provider: string;
  llm_mode: RunMode;
  information_density: number;
  is_sufficient: boolean;
  cache_hits?: number;
  cache_misses?: number;
  sub_questions: string[];
  knowledge_gaps: string[];
  compiled_facts?: CompiledFact[];
  fact_conflicts?: FactConflict[];
  suggested_market_shocks?: MarketShockEvent[];
  evidence_cards: EvidenceCard[];
  steps: ResearchStepLog[];
  report_markdown: string;
  sources: WebSearchSourceItem[];
  created_at: string;
}

export interface UnitResearchResponse {
  research: DeepResearchResult;
  state: RunState;
  allowed_actions: string[];
}

export interface HealthResponse {
  status: string;
  version: string;
  province: string;
  db_path: string;
  llm_configured: boolean;
  llm_provider?: string;
  llm_model?: string | null;
  llm_is_local?: boolean;
  vision_model?: string | null;
  vision_configured?: boolean;
  ollama_warm?: boolean;
  search_provider?: string;
  search_configured?: boolean;
  vcr_mode: string;
}

export interface WarmupResponse {
  warmed: boolean;
  ollama_warm: boolean;
  model?: string | null;
  vision_model?: string | null;
  latency_ms: number;
  detail: string;
}

export type VisionDocType = "score_report" | "physical_exam" | "charter_scan";

export interface VisionExtractResult {
  doc_type: VisionDocType;
  mode: "llm" | "fallback";
  model_name?: string | null;
  latency_ms: number;
  fallback_reason?: string | null;
  extracted_fields: Record<string, unknown>;
  quotes: string[];
  confidence_notes: string[];
  warnings: string[];
  raw_text_excerpt: string;
  requires_human_confirmation: boolean;
  draft_evidence_card?: EvidenceCard | null;
}

export type ShockType =
  | "crowding_surge"
  | "plan_quota_shock"
  | "sector_rotation"
  | "deadline_panic"
  | "rebound_squeeze"
  | "custom";

export interface MarketShockEvent {
  event_id: string;
  shock_type: ShockType;
  title: string;
  description: string;
  target_unit_ids: string[];
  target_sector?: string | null;
  intensity: number;
  quota_delta_pct: number;
}

export interface PersonaReaction {
  persona_id: string;
  name: string;
  archetype: string;
  population_share: number;
  stance: "surge_in" | "stay_neutral" | "flee_out" | "hedge_conservative";
  crowding_shift: number;
  safety_buffer_shift: number;
  rationale: string;
  mode: RunMode;
}

export interface UnitClearingDelta {
  unit_id: string;
  institution_name: string;
  unit_code: string;
  sector_tag: string;
  in_user_slate: boolean;
  order_index?: number | null;
  is_critical_regime: boolean;
  critical_reasons: string[];
  baseline_cutoff_p50: number;
  shocked_cutoff_p50: number;
  shocked_cutoff_p10: number;
  shocked_cutoff_p90: number;
  cutoff_rank_shift: number;
  baseline_admit_prob: number;
  shocked_admit_prob: number;
  prob_delta: number;
  displaced_applicants: number;
}

export interface SpilloverEdge {
  from_unit_id: string;
  from_label: string;
  to_unit_id: string;
  to_label: string;
  displaced_count: number;
  to_cutoff_shift: number;
  mechanism: string;
}

export interface SlateImpactSummary {
  baseline_overall_admit_prob: number;
  shocked_overall_admit_prob: number;
  baseline_slip_risk_rate: number;
  shocked_slip_risk_rate: number;
  slip_risk_delta: number;
  baseline_expected_order?: number | null;
  shocked_expected_order?: number | null;
  most_vulnerable_unit_id?: string | null;
  most_vulnerable_label: string;
  critical_trigger_count: number;
  triggered_only_on_critical: boolean;
}

export interface TimestepTopCrowdedUnit {
  unit_id: string;
  label: string;
  demand_ratio: number;
  cutoff_p50: number;
  shift_vs_base: number;
}

export interface TimestepSnapshot {
  timestep: number;
  phase: "initial_shock" | "crowding_adaptation" | "deadline_panic";
  cutoff_l_inf_delta: number;
  mean_cutoff_shift: number;
  slip_risk_t: number;
  top_crowded_units: TimestepTopCrowdedUnit[];
}

export interface MarketSimulationResult {
  simulation_id: string;
  run_id?: string | null;
  n_applicants: number;
  n_rounds: number;
  n_timesteps?: number;
  equilibrium_damping?: number;
  converged?: boolean;
  final_cutoff_l_inf_delta?: number;
  local_rank_min: number;
  local_rank_max: number;
  competing_units_count: number;
  event: MarketShockEvent;
  persona_reactions: PersonaReaction[];
  slate_impact: SlateImpactSummary;
  unit_deltas: UnitClearingDelta[];
  spillover_edges: SpilloverEdge[];
  trajectory?: TimestepSnapshot[];
  elapsed_ms: number;
  llm_mode: RunMode;
  claim_boundary: string;
  created_at: string;
}

export interface PersonaInterviewResult {
  persona_id: string;
  persona_name: string;
  question: string;
  answer: string;
  referenced_unit_ids: string[];
  behavioral_summary: string;
  mode: RunMode;
}

export interface PersonaCrossExamEntry {
  persona_id: string;
  persona_name: string;
  archetype: string;
  stance: string;
  argument: string;
  counterpoint_to: string;
  referenced_unit_ids: string[];
  behavioral_summary: string;
  mode: "deterministic" | "llm" | "fallback";
}

export interface PersonaCrossExamResult {
  simulation_id: string;
  question: string;
  entries: PersonaCrossExamEntry[];
  divergence_summary: string;
  vulnerable_unit_ids: string[];
  mode: "deterministic" | "llm" | "fallback";
  claim_boundary: string;
}

export interface MarketSimStrategyMetrics {
  pairs: number;
  pinball_loss_p10: number;
  pinball_loss_p50_mae: number;
  pinball_loss_p90: number;
  interval_coverage_80pct: number;
  brier_score: number;
  ece_10bin: number;
  avg_extra_runtime_ms_per_case: number;
  clearinghouse_trigger_rate: number;
}

export interface MarketSimBacktestSummary {
  benchmark: string;
  cases: number;
  total_pairs: number;
  critical_slice_pairs: number;
  normal_slice_pairs: number;
  strategies: Record<string, MarketSimStrategyMetrics>;
  critical_slice_strategies: Record<string, MarketSimStrategyMetrics>;
  normal_slice_strategies: Record<string, MarketSimStrategyMetrics>;
  event_driven_equilibrium?: MarketSimStrategyMetrics | null;
  default_policy_changed: boolean;
  audit_summary: string;
}

export interface WhatIfPatch {
  score?: number | null;
  score_delta?: number | null;
  rank?: number | null;
  rank_delta?: number | null;
  max_annual_tuition?: number | null;
  clear_tuition_cap?: boolean;
  accept_remote_campus?: boolean | null;
  accept_sino_foreign?: boolean | null;
  school_vs_major_priority?: PriorityPreference | null;
  risk_tolerance?: RiskTolerance | null;
  max_choices?: number | null;
  add_preferred_majors?: string[];
  remove_preferred_majors?: string[];
  add_excluded_majors?: string[];
  add_excluded_cities?: string[];
  remove_excluded_cities?: string[];
  exclude_unit_ids?: string[];
  min_safe_anchors?: number | null;
  max_per_sector?: number | null;
  macro_rho?: number | null;
  sector_rho?: number | null;
  risk_aversion_lambda?: number | null;
}

export interface MetricDelta {
  metric: string;
  before?: number | string | null;
  after?: number | string | null;
  delta?: number | null;
}

export interface ChoiceDiffEntry {
  unit_id: string;
  institution_name: string;
  unit_code: string;
  change_type: "added" | "removed" | "moved" | "unchanged";
  before_order?: number | null;
  after_order?: number | null;
  order_delta?: number | null;
  before_band?: string | null;
  after_band?: string | null;
  before_prob?: number | null;
  after_prob?: number | null;
  prob_delta?: number | null;
}

export interface WhatIfResult {
  what_if_id: string;
  run_id: string;
  question: string;
  applied_patch: WhatIfPatch;
  parse_mode: "structured" | "llm" | "deterministic_regex" | "fallback";
  before_profile_summary: Record<string, unknown>;
  after_profile_summary: Record<string, unknown>;
  before_admission_tier: string;
  after_admission_tier: string;
  blocked_reasons: string[];
  metric_diffs: MetricDelta[];
  added_units: ChoiceDiffEntry[];
  removed_units: ChoiceDiffEntry[];
  moved_units: ChoiceDiffEntry[];
  after_choices: RankedChoice[];
  after_portfolio_metrics?: PortfolioSimulationMetrics | null;
  explanation: string;
  elapsed_ms: number;
  claim_boundary: string;
}
