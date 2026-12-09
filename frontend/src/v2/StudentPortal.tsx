import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  ExternalLink,
  GitBranch,
  Globe,
  Lock,
  Play,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Table2,
  Zap,
} from "lucide-react";
import {
  ApiError,
  createRun,
  exportDeliverable,
  getHealth,
  getRun,
  getRunEventsHistory,
  researchRunUnit,
  resumeRun,
  runAutonomousRepair,
  runStressTest,
  subscribeRunEvents,
} from "./api";
import { LlmStatusPill } from "./LlmStatusPill";
import { VisionIntakeCard } from "./VisionIntakeCard";
import { WhatIfDrawer } from "./WhatIfDrawer";
import type {
  ConcessionProfile,
  DeepResearchResult,
  DeliveryMode,
  EvidenceCard,
  HealthResponse,
  MonteCarloStats,
  PortfolioSimulationMetrics,
  PriorityPreference,
  RankedChoice,
  RepairAttemptRecord,
  RiskTolerance,
  RunEvent,
  RunState,
  VisionExtractResult,
} from "./types";

interface PresetScenario {
  label: string;
  desc: string;
  profile: ConcessionProfile;
}

const PRESETS: PresetScenario[] = [
  {
    label: "盘锦 204 谱系验证 (611分 / 数理基础科学)",
    desc: "验证 2025-207→2026-204 跨年改码追踪与蒙特卡洛分布",
    profile: {
      province: "广东",
      subject_group: "物理",
      score: 611,
      rank: 18888,
      target_year: 2026,
      preferred_majors: ["数理基础科学"],
      excluded_majors: [],
      preferred_cities: [],
      excluded_cities: [],
      max_annual_tuition: null,
      accept_remote_campus: true,
      accept_sino_foreign: true,
      school_vs_major_priority: "major_first",
      risk_tolerance: "balanced",
      delivery_mode: "self_service_draft",
    },
  },
  {
    label: "高分避广州计算机 (620分 / 排除广州)",
    desc: "硬过滤广州与高学费，计算帕累托前沿与组合滑档风险",
    profile: {
      province: "广东",
      subject_group: "物理",
      score: 620,
      rank: 12000,
      target_year: 2026,
      preferred_majors: ["计算机"],
      excluded_majors: [],
      preferred_cities: [],
      excluded_cities: ["广州"],
      max_annual_tuition: 15000,
      accept_remote_campus: true,
      accept_sino_foreign: false,
      school_vs_major_priority: "major_first",
      risk_tolerance: "balanced",
      delivery_mode: "self_service_draft",
    },
  },
  {
    label: "缺失位次 HITL + 咨询师签发闭环",
    desc: "交互式补充位次续跑与咨询师复核签署流程",
    profile: {
      province: "广东",
      subject_group: "物理",
      score: null,
      rank: null,
      target_year: 2026,
      preferred_majors: ["计算机", "人工智能"],
      excluded_majors: [],
      preferred_cities: [],
      excluded_cities: [],
      max_annual_tuition: 20000,
      accept_remote_campus: null,
      accept_sino_foreign: null,
      school_vs_major_priority: "balanced",
      risk_tolerance: "balanced",
      delivery_mode: "counselor_signoff",
    },
  },
];

const BAND_LABEL: Record<RankedChoice["strategy_band"], { text: string; cls: string }> = {
  RUSH: { text: "冲", cls: "bg-amber-100 text-amber-800 border-amber-300" },
  TARGET: { text: "稳", cls: "bg-sky-100 text-sky-800 border-sky-300" },
  SAFE: { text: "保", cls: "bg-emerald-100 text-emerald-800 border-emerald-300" },
};

const RISK_LABEL: Record<RankedChoice["intra_unit"]["risk_tier"], { text: string; cls: string }> = {
  HIGH_SAFETY_CUSHION: { text: "安全垫充裕", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  BALANCED_CONTEST: { text: "组内均衡竞争", cls: "bg-sky-50 text-sky-700 border-sky-200" },
  BORDERLINE_ADJUSTMENT_RISK: { text: "含排斥调剂风险", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  MISSING_ANCHOR_REVIEW: { text: "待核分专业锚点", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  NO_ADJUSTMENT_SINGLE_MAJOR: { text: "专业直录无调剂", cls: "bg-indigo-50 text-indigo-700 border-indigo-200" },
};

const LAYER2_BASIS_META: Record<
  NonNullable<RankedChoice["intra_unit"]["layer2_basis"]>,
  { label: string; cls: string; note: string }
> = {
  empirical_major_premium_t4: {
    label: "实证专业溢价 (Student-t)",
    cls: "border-emerald-200 bg-emerald-50 text-emerald-800",
    note: "基于历年分专业最低位次对数溢价估计（t 分布自由度 4 稳健化）",
  },
  seat_share_fallback: {
    label: "席位占比回退估计",
    cls: "border-amber-200 bg-amber-50 text-amber-800",
    note: "缺少足够分专业历年锚点，诚实回退至招生席位占比（不伪造精确专业线）",
  },
  no_adjustment: {
    label: "单专业直录无调剂",
    cls: "border-indigo-200 bg-indigo-50 text-indigo-800",
    note: "组内仅含单一专业或明确不设组内专业调剂",
  },
};

const BAND_GROUPS: Array<{
  band: RankedChoice["strategy_band"];
  title: string;
  desc: string;
  headerCls: string;
}> = [
  {
    band: "RUSH",
    title: "冲刺段 (RUSH)",
    desc: "高平台冲高与套利窗口，需关注尾部调剂边界",
    headerCls: "border-amber-200 bg-amber-50/70 text-amber-900",
  },
  {
    band: "TARGET",
    title: "稳妥段 (TARGET)",
    desc: "主力落位区间与首选目标专业核心承载区",
    headerCls: "border-sky-200 bg-sky-50/70 text-sky-900",
  },
  {
    band: "SAFE",
    title: "保底段 (SAFE)",
    desc: "抗相关踩踏安全锚，守住滑档与排斥底线",
    headerCls: "border-emerald-200 bg-emerald-50/70 text-emerald-900",
  },
];

const REPAIR_METRIC_LABELS: Record<string, { label: string; isPct: boolean; lowerIsBetter?: boolean }> = {
  slip_risk_rate: { label: "相关滑档率", isPct: true, lowerIsBetter: true },
  shocked_slip_risk_rate: { label: "冲击后滑档率", isPct: true, lowerIsBetter: true },
  overall_admission_prob: { label: "组合进档率", isPct: true },
  cvar_90_downside_loss: { label: "CVaR₉₀ 损失", isPct: true, lowerIsBetter: true },
  robust_portfolio_objective: { label: "鲁棒目标", isPct: false },
  avg_rank_utilization: { label: "位次利用率", isPct: true },
  regret_value: { label: "遗憾跨度", isPct: false, lowerIsBetter: true },
};

function formatRepairMetricVal(key: string, val: unknown): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return String(val ?? "—");
  const meta = REPAIR_METRIC_LABELS[key];
  if (meta?.isPct || (key.includes("prob") || key.includes("risk") || key.includes("loss"))) {
    return `${(val * 100).toFixed(1)}%`;
  }
  return Math.abs(val) >= 100 ? String(Math.round(val)) : val.toFixed(3);
}

function MonteCarloHistogram({ mc, userRank }: { mc: MonteCarloStats; userRank: number | null | undefined }) {
  const counts = mc.histogram_counts;
  const bins = mc.histogram_bins;
  if (!counts.length || bins.length < 2) return null;
  const maxC = Math.max(1, ...counts);
  const minEdge = bins[0];
  const maxEdge = bins[bins.length - 1];
  const span = Math.max(1, maxEdge - minEdge);
  const w = 260;
  const h = 44;
  const barW = w / counts.length;
  const userX =
    userRank && userRank > 0
      ? Math.max(2, Math.min(w - 2, ((userRank - minEdge) / span) * w))
      : null;

  return (
    <div className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-[11px]">
      <div className="flex flex-wrap items-center justify-between gap-2 text-slate-600 mb-1">
        <span className="font-medium text-slate-700">
          蒙特卡洛 {mc.n_simulations.toLocaleString()} 次位次分布（进组 {(mc.admission_prob * 100).toFixed(1)}% · Z=
          {mc.z_score >= 0 ? `+${mc.z_score}` : mc.z_score}）
        </span>
        <span className="font-mono text-slate-500">
          P10 {mc.min_rank_p10} / P50 {mc.min_rank_p50} / P90 {mc.min_rank_p90}
        </span>
      </div>
      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-11 overflow-visible">
        {counts.map((c, idx) => {
          const bh = Math.max(2, (c / maxC) * (h - 6));
          const x = idx * barW + 1;
          const midRank = (bins[idx] + bins[Math.min(bins.length - 1, idx + 1)]) / 2;
          const admittedBin = userRank ? userRank <= midRank : false;
          return (
            <rect
              key={idx}
              x={x}
              y={h - bh}
              width={Math.max(2, barW - 2)}
              height={bh}
              rx={1.5}
              fill={admittedBin ? "#0ea5e9" : "#cbd5e1"}
            />
          );
        })}
        {userX !== null && (
          <line
            x1={userX}
            y1={0}
            x2={userX}
            y2={h}
            stroke="#e11d48"
            strokeWidth={1.8}
            strokeDasharray="3 2"
          />
        )}
      </svg>
      {userRank ? (
        <div className="flex justify-between text-[10px] text-slate-500 mt-0.5">
          <span>红虚线：考生位次 {userRank}（蓝色区域为可录取分布）</span>
          <span>σ={mc.volatility_std}</span>
        </div>
      ) : null}
    </div>
  );
}

function splitTags(val: string): string[] {
  return val
    .split(/[,，、\s]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function boolSelectToTriState(val: string): boolean | null {
  if (val === "true") return true;
  if (val === "false") return false;
  return null;
}

function triStateToString(val: boolean | null): string {
  if (val === true) return "true";
  if (val === false) return "false";
  return "unset";
}

interface ChoiceDetailCardProps {
  choice: RankedChoice;
  userRank: number | null | undefined;
  runId: string;
  unitCards: EvidenceCard[];
  isExpanded: boolean;
  onToggleExpand: () => void;
  drRes?: DeepResearchResult;
  drLoading: boolean;
  unitResearchElapsed: number;
  onRunDeepResearch: () => void;
}

function ChoiceDetailCard({
  choice: ch,
  userRank,
  runId,
  unitCards,
  isExpanded,
  onToggleExpand,
  drRes,
  drLoading,
  unitResearchElapsed,
  onRunDeepResearch,
}: ChoiceDetailCardProps) {
  const band = BAND_LABEL[ch.strategy_band];
  const risk = RISK_LABEL[ch.intra_unit.risk_tier];
  const basisMeta = ch.intra_unit.layer2_basis ? LAYER2_BASIS_META[ch.intra_unit.layer2_basis] : null;
  const recOrder = ch.intra_unit.recommended_major_order ?? [];
  const cushionByMajor = new Map(ch.intra_unit.major_rank_cushions.map((m) => [m.major_name, m]));

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-bold text-slate-500">#{ch.order_index}</span>
            <span className={`rounded border px-2 py-0.5 text-xs font-semibold ${band.cls}`}>{band.text}</span>
            <h3 className="text-base font-semibold text-slate-900">
              {ch.unit.institution_name} · {ch.unit.unit_code}组
            </h3>
            {ch.pareto_rank === 1 ? (
              <span className="rounded-full bg-emerald-100 border border-emerald-300 px-2 py-0.5 text-[11px] font-semibold text-emerald-800">
                帕累托前沿 L1
              </span>
            ) : (
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-600">
                Pareto L{ch.pareto_rank}
              </span>
            )}
            <span className={`rounded border px-2 py-0.5 text-[11px] font-medium ${risk.cls}`}>{risk.text}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span>{ch.unit.city || "未标城市"}</span>
            <span>· 计划 {ch.unit.plan_quota} 人</span>
            {ch.unit.plan_diff && ch.unit.plan_diff.prev_plan_quota != null && (
              <span
                className={`rounded px-1.5 py-0.5 font-mono text-[11px] ${
                  ch.unit.plan_diff.plan_quota_delta > 0
                    ? "bg-emerald-50 text-emerald-700"
                    : ch.unit.plan_diff.plan_quota_delta < 0
                      ? "bg-amber-50 text-amber-700"
                      : "bg-slate-100 text-slate-600"
                }`}
              >
                {ch.unit.plan_diff.prev_year}→{ch.unit.target_year}: {ch.unit.plan_diff.prev_plan_quota}→
                {ch.unit.plan_quota}席
              </span>
            )}
            <span>· 学费 {ch.unit.tuition_annual ? `${ch.unit.tuition_annual}元/年` : "公办常规/待核"}</span>
            <span className="font-mono text-sky-700">
              · 首中 {(ch.marginal_first_hit_prob * 100).toFixed(1)}% / 累计{" "}
              {(ch.prefix_cumulative_reach * 100).toFixed(1)}%
            </span>
            {typeof ch.tier_lift_vs_baseline === "number" && ch.tier_lift_vs_baseline !== 0 && (
              <span
                className={`font-mono text-[11px] ${
                  ch.tier_lift_vs_baseline > 0 ? "text-emerald-700" : "text-slate-500"
                }`}
              >
                · 平台跃升{" "}
                {ch.tier_lift_vs_baseline > 0
                  ? `+${ch.tier_lift_vs_baseline.toFixed(2)}`
                  : ch.tier_lift_vs_baseline.toFixed(2)}
              </span>
            )}
            {ch.utility_min != null && ch.utility_max != null && (
              <span className="font-mono text-[11px] text-slate-600">
                · 效用区间 [{ch.utility_min.toFixed(2)}, {ch.utility_max.toFixed(2)}]
              </span>
            )}
            {ch.unit.is_remote_campus && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px]">异地校区</span>}
            {ch.unit.is_sino_foreign && <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px]">中外合作</span>}
          </div>
        </div>

        <button
          type="button"
          disabled={drLoading}
          onClick={onRunDeepResearch}
          className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-800 hover:bg-sky-100 disabled:opacity-50"
        >
          <Search className="h-3.5 w-3.5" />
          {drLoading ? `联网深挖中… (${unitResearchElapsed}s)` : "联网深度调研"}
        </button>
      </div>

      {/* Lineage Chain + Arbitrage Badges */}
      {(ch.unit.lineage_chain.length > 0 || (ch.arbitrage?.active_mechanisms.length ?? 0) > 0) && (
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {ch.unit.lineage_chain.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 rounded-lg bg-slate-50 px-2.5 py-1 text-slate-700">
              <GitBranch className="h-3.5 w-3.5 text-sky-600" />
              {ch.unit.lineage_chain.map((step) => (
                <span key={step} className="rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[11px]">
                  {step}
                </span>
              ))}
            </div>
          )}
          {ch.arbitrage?.active_mechanisms.map((mech) => (
            <span
              key={mech}
              className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-800"
            >
              {mech}
            </span>
          ))}
        </div>
      )}

      {/* Inline Monte Carlo Histogram */}
      {ch.monte_carlo && <MonteCarloHistogram mc={ch.monte_carlo} userRank={userRank} />}

      {/* Layer-2 Intra-Unit Recommended 6-Major Order & Honest Provenance */}
      {(recOrder.length > 0 ||
        ch.intra_unit.conditional_preferred_major_prob != null ||
        ch.intra_unit.conditional_excluded_tail_prob != null ||
        basisMeta) && (
        <div className="rounded-lg border border-indigo-100 bg-indigo-50/35 p-3 text-xs space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold text-slate-800">Layer-2 组内 6 专业推荐志愿序</span>
              {basisMeta && (
                <span
                  title={basisMeta.note}
                  className={`rounded border px-2 py-0.5 text-[10px] font-medium ${basisMeta.cls}`}
                >
                  {basisMeta.label}
                </span>
              )}
              {typeof ch.intra_unit.major_anchor_coverage === "number" && (
                <span className="font-mono text-[10px] text-slate-500">
                  锚点覆盖 {(ch.intra_unit.major_anchor_coverage * 100).toFixed(0)}%
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
              {ch.intra_unit.conditional_preferred_major_prob != null && (
                <span className="rounded border border-emerald-200 bg-white px-2 py-0.5 text-emerald-800">
                  P(目标专业|进组) {(ch.intra_unit.conditional_preferred_major_prob * 100).toFixed(1)}%
                </span>
              )}
              {ch.intra_unit.conditional_excluded_tail_prob != null && (
                <span
                  className={`rounded border bg-white px-2 py-0.5 ${
                    ch.intra_unit.conditional_excluded_tail_prob > 0.05
                      ? "border-rose-200 text-rose-700"
                      : "border-slate-200 text-slate-600"
                  }`}
                >
                  P(排斥尾调剂|进组) {(ch.intra_unit.conditional_excluded_tail_prob * 100).toFixed(1)}%
                </span>
              )}
            </div>
          </div>

          {recOrder.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {recOrder.slice(0, 6).map((mName, idx) => {
                const cushion = cushionByMajor.get(mName);
                return (
                  <span
                    key={`${mName}-${idx}`}
                    title={
                      cushion?.conditional_reach_prob != null
                        ? `${mName} · 进组后条件可达 ${(cushion.conditional_reach_prob * 100).toFixed(1)}%`
                        : mName
                    }
                    className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-white px-2 py-1 text-[11px] text-slate-800"
                  >
                    <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-indigo-600 font-mono text-[10px] font-bold text-white">
                      {idx + 1}
                    </span>
                    <span className="font-medium">{mName}</span>
                    {cushion?.conditional_reach_prob != null && (
                      <span className="font-mono text-[10px] text-sky-700">
                        {(cushion.conditional_reach_prob * 100).toFixed(0)}%
                      </span>
                    )}
                  </span>
                );
              })}
            </div>
          )}

          {ch.intra_unit.layer2_basis === "seat_share_fallback" && (
            <div className="text-[10px] text-amber-800">
              说明：因该组缺乏分专业历年位次锚点，上述条件概率系基于各专业计划席位占比回退估计，不冒充实证分专业录取线。
            </div>
          )}
        </div>
      )}

      {/* 4 Intra-Unit Indicators */}
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 text-xs">
        <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5">
          <div className="font-semibold text-slate-700">目标专业席位结构</div>
          <div className="mt-1 text-slate-900">
            目标占 <span className="font-mono font-bold">{ch.intra_unit.target_seat_count}</span> /{" "}
            {ch.intra_unit.total_seat_count} 席（{(ch.intra_unit.target_seat_share * 100).toFixed(1)}%），排斥{" "}
            {ch.intra_unit.excluded_seat_count} 席
          </div>
        </div>

        <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5">
          <div className="font-semibold text-slate-700">分专业历年位次余量</div>
          <div className="mt-1 space-y-0.5 text-slate-700">
            {ch.intra_unit.major_rank_cushions.slice(0, 3).map((mc) => (
              <div key={mc.major_name} className="truncate">
                {mc.major_name}（{mc.plan_quota}席）：
                {mc.has_historical_anchor && mc.rank_margin != null
                  ? ` 历年${mc.historical_min_rank}（${mc.rank_margin >= 0 ? `+${mc.rank_margin}` : mc.rank_margin}）`
                  : " 缺分专业锚点"}
                {mc.conditional_reach_prob != null ? ` · 可达 ${(mc.conditional_reach_prob * 100).toFixed(0)}%` : ""}
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5">
          <div className="font-semibold text-slate-700">组内风险评估</div>
          <div className="mt-1 text-slate-700">{ch.intra_unit.tier_rule_explanation}</div>
        </div>

        <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-2.5">
          <div className="font-semibold text-slate-700">最坏调剂兜底与条件</div>
          <div className="mt-1 text-slate-700">
            兜底：{ch.intra_unit.worst_case_majors.join("、") || "无"}
            {ch.intra_unit.worst_case_conditions.length > 0 && (
              <div className="text-rose-700 mt-0.5">{ch.intra_unit.worst_case_conditions.join("；")}</div>
            )}
          </div>
        </div>
      </div>

      {/* Evidence + Live Deep Research Drawer */}
      {(unitCards.length > 0 || ch.unit.evidence_gaps.length > 0 || drRes) && (
        <div className="border-t border-slate-100 pt-2">
          <button
            type="button"
            onClick={onToggleExpand}
            className="flex items-center gap-1 text-xs font-medium text-sky-700 hover:text-sky-900"
          >
            {isExpanded ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
            <span>
              查看核验证据（{unitCards.length} 条）
              {drRes
                ? ` · 已完成 ${drRes.rounds_executed} 轮联网深挖（密度 ${(drRes.information_density * 100).toFixed(0)}%）`
                : ""}
            </span>
          </button>

          {isExpanded && (
            <div className="mt-2 space-y-2.5 text-xs">
              {ch.factor_contributions && ch.factor_contributions.length > 0 && (
                <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 space-y-1.5">
                  <div className="font-semibold text-slate-800">
                    可插拔机会因子分解（Arbitrage {ch.arbitrage?.arbitrage_score.toFixed(2) ?? "-"} · VoI ΔU=
                    {(ch.voi_delta_utility ?? ch.voi_score).toFixed(3)}）
                  </div>
                  <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                    {ch.factor_contributions.map((fc) => (
                      <div key={fc.factor_name} className="rounded border border-slate-100 bg-white px-2 py-1.5">
                        <div className="flex justify-between font-medium text-slate-800">
                          <span>{fc.label}</span>
                          <span
                            className={`font-mono ${
                              fc.score > 0
                                ? "text-emerald-700"
                                : fc.score < 0
                                  ? "text-rose-700"
                                  : "text-slate-400"
                            }`}
                          >
                            {fc.score > 0 ? `+${fc.score.toFixed(2)}` : fc.score.toFixed(2)}
                          </span>
                        </div>
                        <div className="text-[11px] text-slate-500 mt-0.5">{fc.rationale}</div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {drRes && (
                <div className="rounded-lg border border-sky-200 bg-sky-50/40 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="font-semibold text-sky-900">
                      Deep Research 多轮调研摘要（{drRes.sources.length} 条真实信源 · 实体库命中 {drRes.cache_hits ?? 0}）
                    </div>
                    {drRes.suggested_market_shocks && drRes.suggested_market_shocks.length > 0 && (
                      <Link
                        to={`/sandbox/${runId}`}
                        state={{ incomingShock: drRes.suggested_market_shocks[0] }}
                        className="inline-flex items-center gap-1 rounded bg-amber-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-amber-700"
                      >
                        <Zap className="h-3 w-3" />
                        带入博弈沙盘压测
                      </Link>
                    )}
                  </div>
                  {drRes.compiled_facts && drRes.compiled_facts.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {drRes.compiled_facts.map((cf, i) => (
                        <span
                          key={`${cf.field_name}-${i}`}
                          className="inline-flex items-center gap-1 rounded border border-emerald-200 bg-white px-2 py-0.5 text-[11px] font-mono text-emerald-800"
                        >
                          <span>
                            {cf.field_name}={JSON.stringify(cf.value)} ({cf.source_tier})
                          </span>
                          {cf.extraction_method && (
                            <span
                              className={`rounded px-1 font-sans text-[10px] ${
                                cf.extraction_method === "llm_verified"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-slate-100 text-slate-600"
                              }`}
                            >
                              {cf.extraction_method === "llm_verified" ? "LLM引文核验" : "规则抽取"}
                            </span>
                          )}
                        </span>
                      ))}
                    </div>
                  )}
                  {drRes.fact_conflicts && drRes.fact_conflicts.length > 0 && (
                    <div className="rounded border border-rose-200 bg-rose-50 px-2 py-1 text-[11px] text-rose-800">
                      冲突仲裁：{drRes.fact_conflicts[0].field_name} 已采信 {drRes.fact_conflicts[0].winning_source_tier}
                      ，否决 {drRes.fact_conflicts[0].overridden_source_tier}
                    </div>
                  )}
                  <div className="prose prose-xs max-w-none prose-slate">
                    <ReactMarkdown>{drRes.report_markdown}</ReactMarkdown>
                  </div>
                </div>
              )}
              {unitCards.map((card) => (
                <div
                  key={card.card_id}
                  className={`rounded-lg border p-2.5 ${
                    card.kind === "counter_evidence"
                      ? "border-amber-200 bg-amber-50/60"
                      : "border-emerald-200 bg-emerald-50/50"
                  }`}
                >
                  <div className="font-semibold text-slate-900">
                    [{card.kind}] {card.claim}
                  </div>
                  {card.source_excerpt && <p className="mt-1 text-slate-600">{card.source_excerpt}</p>}
                  <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-500">
                    <span>来源：{card.source_title}</span>
                    {card.source_url && (
                      <a
                        href={card.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-0.5 text-sky-700 hover:underline"
                      >
                        原文 <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function StudentPortal() {
  const { runId: routeRunId } = useParams<{ runId?: string }>();
  const navigate = useNavigate();

  const [province, setProvince] = useState("广东");
  const [subjectGroup, setSubjectGroup] = useState("物理");
  const [scoreInput, setScoreInput] = useState("611");
  const [rankInput, setRankInput] = useState("18888");
  const [targetYear, setTargetYear] = useState(2026);
  const [prefMajors, setPrefMajors] = useState("数理基础科学");
  const [exclMajors, setExclMajors] = useState("");
  const [prefCities, setPrefCities] = useState("");
  const [exclCities, setExclCities] = useState("");
  const [maxTuition, setMaxTuition] = useState("");
  const [acceptRemote, setAcceptRemote] = useState("true");
  const [acceptSino, setAcceptSino] = useState("true");
  const [priority, setPriority] = useState<PriorityPreference>("major_first");
  const [riskTol, setRiskTol] = useState<RiskTolerance>("balanced");
  const [deliveryMode, setDeliveryMode] = useState<DeliveryMode>("self_service_draft");
  const [maxChoices, setMaxChoices] = useState<number>(12);
  const [officialOnly, setOfficialOnly] = useState(false);
  const [enableWebSearch, setEnableWebSearch] = useState(true);
  const [enableAutonomousRepair, setEnableAutonomousRepair] = useState(false);
  const [searchAvailable, setSearchAvailable] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [foreignLanguage, setForeignLanguage] = useState("");
  const [subjectScores, setSubjectScores] = useState<Record<string, number>>({});
  const [notes, setNotes] = useState("");

  const [submitting, setSubmitting] = useState(false);
  const [submitElapsed, setSubmitElapsed] = useState(0);
  const [runState, setRunState] = useState<RunState | null>(null);
  const [allowedActions, setAllowedActions] = useState<string[]>([]);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [expandedCards, setExpandedCards] = useState<Record<string, boolean>>({});
  const [unitResearchLoading, setUnitResearchLoading] = useState<Record<string, boolean>>({});
  const [unitResearchElapsed, setUnitResearchElapsed] = useState(0);
  const [unitResearchMap, setUnitResearchMap] = useState<Record<string, DeepResearchResult>>({});

  const [resumeRankInput, setResumeRankInput] = useState("");
  const [resumeScoreInput, setResumeScoreInput] = useState("");
  const [resuming, setResuming] = useState(false);
  const [resumeElapsed, setResumeElapsed] = useState(0);
  const [exportNotice, setExportNotice] = useState<string | null>(null);

  // Interactive 2-factor correlation & CVaR stress test state
  const [macroRho, setMacroRho] = useState(0.40);
  const [sectorRho, setSectorRho] = useState(0.30);
  const [riskLambda, setRiskLambda] = useState(0.35);
  const [stressPm, setStressPm] = useState<PortfolioSimulationMetrics | null>(null);
  const [stressBusy, setStressBusy] = useState(false);

  const [repairBusy, setRepairBusy] = useState(false);
  const [repairElapsed, setRepairElapsed] = useState(0);
  const [repairNotice, setRepairNotice] = useState<string | null>(null);
  const [repairPanelOpen, setRepairPanelOpen] = useState(true);

  const [viewMode, setViewMode] = useState<"auto" | "compact" | "cards">("auto");
  const [expandedChoiceDetail, setExpandedChoiceDetail] = useState<Record<string, boolean>>({});

  const sseCleanupRef = useRef<(() => void) | null>(null);
  const anyUnitResearching = Object.values(unitResearchLoading).some(Boolean);

  useEffect(() => {
    if (!submitting) {
      setSubmitElapsed(0);
      return;
    }
    setSubmitElapsed(0);
    const timer = window.setInterval(() => setSubmitElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [submitting]);

  useEffect(() => {
    if (!resuming) {
      setResumeElapsed(0);
      return;
    }
    setResumeElapsed(0);
    const timer = window.setInterval(() => setResumeElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [resuming]);

  useEffect(() => {
    if (!anyUnitResearching) {
      setUnitResearchElapsed(0);
      return;
    }
    setUnitResearchElapsed(0);
    const timer = window.setInterval(() => setUnitResearchElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [anyUnitResearching]);

  useEffect(() => {
    if (!repairBusy) {
      setRepairElapsed(0);
      return;
    }
    setRepairElapsed(0);
    const timer = window.setInterval(() => setRepairElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [repairBusy]);

  useEffect(() => {
    const ctrl = new AbortController();
    getHealth(ctrl.signal)
      .then((h) => {
        setHealth(h);
        const avail = Boolean(h.search_configured);
        setSearchAvailable(avail);
        setEnableWebSearch(avail);
      })
      .catch(() => {
        // ignore
      });
    return () => ctrl.abort();
  }, []);

  const startEventSubscription = (rid: string, afterSeq: number) => {
    if (sseCleanupRef.current) {
      sseCleanupRef.current();
      sseCleanupRef.current = null;
    }
    sseCleanupRef.current = subscribeRunEvents(
      rid,
      afterSeq,
      (ev) => {
        setEvents((prev) => (prev.some((x) => x.seq === ev.seq) ? prev : [...prev, ev]));
      },
      async () => {
        try {
          const latest = await getRun(rid);
          setRunState(latest.state);
          setAllowedActions(latest.allowed_actions);
        } catch {
          // ignore
        }
      },
    );
  };

  useEffect(() => {
    if (!routeRunId) return;
    const ctrl = new AbortController();
    (async () => {
      try {
        setErrorMsg(null);
        const [runResp, histResp] = await Promise.all([
          getRun(routeRunId, ctrl.signal),
          getRunEventsHistory(routeRunId, ctrl.signal),
        ]);
        setRunState(runResp.state);
        setAllowedActions(runResp.allowed_actions);
        setEvents(histResp.events);
        setStressPm(null);
        setRepairNotice(null);
        setExpandedChoiceDetail({});
        const maxSeq = histResp.events.reduce((acc, e) => Math.max(acc, e.seq), 0);
        if (runResp.state.status === "PENDING" || runResp.state.status === "RUNNING") {
          startEventSubscription(routeRunId, maxSeq);
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setErrorMsg(err instanceof Error ? err.message : "加载运行记录失败");
        }
      }
    })();
    return () => {
      ctrl.abort();
      if (sseCleanupRef.current) sseCleanupRef.current();
    };
  }, [routeRunId]);

  const applyPreset = (p: PresetScenario) => {
    const prof = p.profile;
    setProvince(prof.province);
    setSubjectGroup(prof.subject_group);
    setScoreInput(prof.score != null ? String(prof.score) : "");
    setRankInput(prof.rank != null ? String(prof.rank) : "");
    setTargetYear(prof.target_year);
    setPrefMajors(prof.preferred_majors.join(", "));
    setExclMajors(prof.excluded_majors.join(", "));
    setPrefCities(prof.preferred_cities.join(", "));
    setExclCities(prof.excluded_cities.join(", "));
    setMaxTuition(prof.max_annual_tuition != null ? String(prof.max_annual_tuition) : "");
    setAcceptRemote(triStateToString(prof.accept_remote_campus));
    setAcceptSino(triStateToString(prof.accept_sino_foreign));
    setPriority(prof.school_vs_major_priority);
    setRiskTol(prof.risk_tolerance);
    setDeliveryMode(prof.delivery_mode);
    setMaxChoices(prof.max_choices ?? 12);
    setForeignLanguage(prof.foreign_language ?? "");
    setSubjectScores(prof.subject_scores ?? {});
    setNotes(prof.notes ?? "");
    setErrorMsg(null);
    setExportNotice(null);
    setRepairNotice(null);
  };

  const handleVisionApplyToForm = (
    _res: VisionExtractResult,
    editedFields: Record<string, unknown>,
  ) => {
    if (typeof editedFields.province === "string" && editedFields.province.trim()) {
      setProvince(editedFields.province.trim());
    }
    if (typeof editedFields.subject_group === "string" && editedFields.subject_group.trim()) {
      const rawSg = editedFields.subject_group.trim();
      if (rawSg.includes("历史")) {
        setSubjectGroup("历史");
      } else if (rawSg.includes("物理")) {
        setSubjectGroup("物理");
      } else {
        setSubjectGroup(rawSg);
      }
    }
    if (editedFields.score != null && String(editedFields.score).trim() !== "") {
      setScoreInput(String(editedFields.score));
    }
    if (editedFields.rank != null && String(editedFields.rank).trim() !== "") {
      setRankInput(String(editedFields.rank));
    }
    if (typeof editedFields.foreign_language === "string" && editedFields.foreign_language.trim()) {
      setForeignLanguage(editedFields.foreign_language.trim());
    }
    if (
      editedFields.subject_scores &&
      typeof editedFields.subject_scores === "object" &&
      !Array.isArray(editedFields.subject_scores)
    ) {
      const nextScores: Record<string, number> = {};
      for (const [k, v] of Object.entries(editedFields.subject_scores as Record<string, unknown>)) {
        const num = Number(v);
        if (k.trim() && Number.isFinite(num)) {
          nextScores[k.trim()] = num;
        }
      }
      if (Object.keys(nextScores).length > 0) {
        setSubjectScores(nextScores);
      }
    }

    const incomingExcluded: string[] = [];
    if (Array.isArray(editedFields.excluded_majors)) {
      for (const m of editedFields.excluded_majors) {
        if (String(m).trim()) incomingExcluded.push(String(m).trim());
      }
    }
    if (incomingExcluded.length > 0) {
      const merged = Array.from(new Set([...splitTags(exclMajors), ...incomingExcluded]));
      setExclMajors(merged.join(", "));
    }

    const noteParts: string[] = [];
    if (Array.isArray(editedFields.charter_restriction_flags) && editedFields.charter_restriction_flags.length > 0) {
      noteParts.push(
        `体检受限标识：${editedFields.charter_restriction_flags.map((x) => String(x)).join("、")}`,
      );
    }
    if (typeof editedFields.notes === "string" && editedFields.notes.trim()) {
      noteParts.push(editedFields.notes.trim());
    }
    if (noteParts.length > 0) {
      setNotes((prev) => {
        const existing = prev.trim();
        const additions = noteParts.filter((p) => !existing.includes(p));
        if (additions.length === 0) return prev;
        return existing ? `${existing}；${additions.join("；")}` : additions.join("；");
      });
    }
  };

  const handleVisionApplyToWaitInput = (
    res: VisionExtractResult,
    editedFields: Record<string, unknown>,
  ) => {
    if (editedFields.rank != null && String(editedFields.rank).trim() !== "") {
      setResumeRankInput(String(editedFields.rank));
    }
    if (editedFields.score != null && String(editedFields.score).trim() !== "") {
      setResumeScoreInput(String(editedFields.score));
    }
    handleVisionApplyToForm(res, editedFields);
  };

  const handleCreateRun = async () => {
    setSubmitting(true);
    setErrorMsg(null);
    setExportNotice(null);
    setRepairNotice(null);
    setStressPm(null);
    setExpandedChoiceDetail({});
    setViewMode("auto");
    setUnitResearchMap({});
    try {
      const profile: ConcessionProfile = {
        province: province.trim() || "广东",
        subject_group: subjectGroup,
        score: scoreInput.trim() ? Number(scoreInput.trim()) : null,
        rank: rankInput.trim() ? Number(rankInput.trim()) : null,
        target_year: targetYear,
        as_of: targetYear === 2025 ? "2025-06-25T12:00:00Z" : null,
        preferred_majors: splitTags(prefMajors),
        excluded_majors: splitTags(exclMajors),
        preferred_cities: splitTags(prefCities),
        excluded_cities: splitTags(exclCities),
        max_annual_tuition: maxTuition.trim() ? Number(maxTuition.trim()) : null,
        accept_remote_campus: boolSelectToTriState(acceptRemote),
        accept_sino_foreign: boolSelectToTriState(acceptSino),
        school_vs_major_priority: priority,
        risk_tolerance: riskTol,
        delivery_mode: deliveryMode,
        max_choices: maxChoices,
        ...(foreignLanguage.trim() ? { foreign_language: foreignLanguage.trim() } : {}),
        ...(Object.keys(subjectScores).length > 0 ? { subject_scores: subjectScores } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
      };
      const res = await createRun({
        profile,
        official_only: officialOnly,
        enable_web_search: enableWebSearch && searchAvailable,
        enable_autonomous_repair: enableAutonomousRepair,
      });
      const rid = res.state.run_id;
      setRunState(res.state);
      setAllowedActions(res.allowed_actions);
      const hist = await getRunEventsHistory(rid);
      setEvents(hist.events);
      navigate(`/runs/${rid}`, { replace: true });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "提交运行失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleUnitDeepResearch = async (unitId: string) => {
    if (!runState) return;
    setUnitResearchLoading((prev) => ({ ...prev, [unitId]: true }));
    setErrorMsg(null);
    try {
      const res = await researchRunUnit(runState.run_id, unitId, {
        max_rounds: 2,
        attach_to_run: true,
      });
      setUnitResearchMap((prev) => ({ ...prev, [unitId]: res.research }));
      setRunState(res.state);
      setAllowedActions(res.allowed_actions);
      setExpandedCards((prev) => ({ ...prev, [unitId]: true }));
      const hist = await getRunEventsHistory(runState.run_id);
      setEvents(hist.events);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "联网深度调研失败");
    } finally {
      setUnitResearchLoading((prev) => ({ ...prev, [unitId]: false }));
    }
  };

  const handleStressTest = async (mRho: number, sRho: number, lam: number) => {
    if (!runState) return;
    setMacroRho(mRho);
    setSectorRho(sRho);
    setRiskLambda(lam);
    setStressBusy(true);
    try {
      const res = await runStressTest(runState.run_id, {
        macro_rho: mRho,
        sector_rho: sRho,
        risk_aversion_lambda: lam,
      });
      if (res.portfolio_metrics) {
        setStressPm(res.portfolio_metrics);
      }
    } catch {
      // ignore rapid slider aborts
    } finally {
      setStressBusy(false);
    }
  };

  const handleAutonomousRepair = async () => {
    if (!runState) return;
    setRepairBusy(true);
    setErrorMsg(null);
    setRepairNotice(null);
    try {
      const res = await runAutonomousRepair(runState.run_id, { max_repair_rounds: 3 });
      setRunState(res.state);
      setAllowedActions(res.allowed_actions);
      setStressPm(null);
      setRepairPanelOpen(true);
      const hist = await getRunEventsHistory(runState.run_id);
      setEvents(hist.events);
      if (res.repaired) {
        setRepairNotice(
          `自主攻防修复完成：执行 ${res.repair_history.length} 轮探测并采纳帕累托改进方案${
            res.state.requires_resignoff ? "（旧签署已失效，需控制台重签）" : ""
          }`,
        );
      } else {
        setRepairNotice(
          `自主压力测试完成（${res.repair_history.length} 轮）：当前志愿表已满足边界或未见更优帕累托替代`,
        );
      }
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(`自主攻防修复失败：${err.detail}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "自主攻防修复失败");
      }
    } finally {
      setRepairBusy(false);
    }
  };

  const handleSubmitUserInput = async () => {
    if (!runState) return;
    setResuming(true);
    setErrorMsg(null);
    try {
      const payload: Record<string, unknown> = {};
      if (resumeRankInput.trim()) payload.rank = Number(resumeRankInput.trim());
      if (resumeScoreInput.trim()) payload.score = Number(resumeScoreInput.trim());
      const res = await resumeRun(runState.run_id, {
        action: "user_input",
        expected_version: runState.version,
        wait_token: runState.pending_wait?.wait_token ?? null,
        payload,
        actor: "student",
        official_only: officialOnly,
      });
      setRunState(res.state);
      setAllowedActions(res.allowed_actions);
      const hist = await getRunEventsHistory(runState.run_id);
      setEvents(hist.events);
      setResumeRankInput("");
      setResumeScoreInput("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setErrorMsg("页面状态已更新，正在同步最新版本…");
        const latest = await getRun(runState.run_id);
        setRunState(latest.state);
        setAllowedActions(latest.allowed_actions);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "续跑失败");
      }
    } finally {
      setResuming(false);
    }
  };

  const handleExport = async () => {
    if (!runState) return;
    setExportNotice(null);
    setErrorMsg(null);
    try {
      const res = await exportDeliverable(runState.run_id);
      const content = [
        `<!-- watermark: ${res.watermark} -->`,
        `<!-- manifest_hash: ${res.manifest?.manifest_hash ?? ""} -->`,
        "",
        res.markdown_report,
      ].join("\n");
      const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `gaokao_slate_${runState.run_id}.md`;
      a.click();
      URL.revokeObjectURL(url);
      setExportNotice(`已导出方案 Markdown（${res.watermark}）`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setErrorMsg(`当前方案尚需咨询师签署放行：${err.detail}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "导出失败");
      }
    }
  };

  const cardsByUnit = useMemo(() => {
    const map: Record<string, EvidenceCard[]> = {};
    for (const card of runState?.evidence_cards ?? []) {
      if (card.status !== "admitted") continue;
      if (!map[card.unit_id]) map[card.unit_id] = [];
      map[card.unit_id].push(card);
    }
    return map;
  }, [runState?.evidence_cards]);

  const canExport = allowedActions.includes("export_deliverable");
  const pm = stressPm ?? runState?.quant_result?.portfolio_metrics;
  const baseline = runState?.quant_result?.same_rank_baseline;
  const choices = runState?.quant_result?.choices ?? [];
  const isCompactTable = viewMode === "compact" || (viewMode === "auto" && choices.length > 12);
  const bandCounts = {
    RUSH: choices.filter((c) => c.strategy_band === "RUSH").length,
    TARGET: choices.filter((c) => c.strategy_band === "TARGET").length,
    SAFE: choices.filter((c) => c.strategy_band === "SAFE").length,
  };
  const repairHistory: RepairAttemptRecord[] = runState?.repair_history ?? [];
  const stressSummary = runState?.autonomous_stress_summary ?? null;
  const hasRepairAudit = Boolean(stressSummary) || repairHistory.length > 0;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-900 text-white font-semibold">
              G2
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-slate-900">
                  GaokaoAgent · 高考志愿量化与深度调研系统
                </h1>
                <LlmStatusPill health={health} onHealthChange={setHealth} />
              </div>
              <p className="text-xs text-slate-500">
                10,000 次蒙特卡洛仿真 · 帕累托前沿组合优化 · 跨年改码谱系追踪 · 实时联网 Deep Research
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-2 text-xs">
            <Link to="/" className="rounded-md bg-slate-900 px-3 py-1.5 font-semibold text-white">
              志愿规划
            </Link>
            <Link
              to={runState ? `/sandbox/${runState.run_id}` : "/sandbox"}
              className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 font-medium text-amber-800 hover:bg-amber-100"
            >
              <Zap className="h-3.5 w-3.5" />
              博弈沙盘
            </Link>
            <Link
              to="/research"
              className="inline-flex items-center gap-1 rounded-md border border-sky-300 bg-sky-50 px-3 py-1.5 font-medium text-sky-800 hover:bg-sky-100"
            >
              <Globe className="h-3.5 w-3.5" />
              深度调研
            </Link>
            <Link
              to={runState ? `/console/runs/${runState.run_id}` : "/console"}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100"
            >
              审核与评测
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">
        <section className="mb-6 rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
          <div className="mb-2 flex items-center gap-2 text-xs font-medium text-slate-600">
            <Sparkles className="h-4 w-4 text-sky-600" />
            <span>快速测试场景：</span>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => applyPreset(p)}
                title={p.desc}
                className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-sky-300 hover:bg-sky-50 hover:text-sky-800 transition"
              >
                {p.label}
              </button>
            ))}
          </div>
        </section>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          {/* Left Form */}
          <section className="lg:col-span-4 space-y-4">
            <VisionIntakeCard
              allowedDocTypes={["score_report", "physical_exam"]}
              contextHint={`${province} ${subjectGroup} ${targetYear}`}
              onApplyExtraction={handleVisionApplyToForm}
            />

            <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-5">
              <div>
                <h2 className="text-sm font-semibold text-slate-900 mb-3">1. 考情与志愿偏好</h2>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <label className="block">
                    <span className="text-slate-600">省份</span>
                    <input
                      value={province}
                      onChange={(e) => setProvince(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">科类</span>
                    <select
                      value={subjectGroup}
                      onChange={(e) => setSubjectGroup(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    >
                      <option value="物理">物理类</option>
                      <option value="历史">历史类</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-slate-600">总分</span>
                    <input
                      type="number"
                      placeholder="如 611"
                      value={scoreInput}
                      onChange={(e) => setScoreInput(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">省排位（留空可触发续问）</span>
                    <input
                      type="number"
                      placeholder="如 18888"
                      value={rankInput}
                      onChange={(e) => setRankInput(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block col-span-2">
                    <span className="text-slate-600">目标录取年份</span>
                    <select
                      value={targetYear}
                      onChange={(e) => setTargetYear(Number(e.target.value))}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    >
                      <option value={2026}>2026 年（最新招生计划与跨年谱系）</option>
                      <option value={2025}>2025 年（冻结历史时点检验）</option>
                    </select>
                  </label>
                  <label className="block col-span-2">
                    <span className="text-slate-600">首选目标专业（逗号分隔）</span>
                    <input
                      value={prefMajors}
                      onChange={(e) => setPrefMajors(e.target.value)}
                      placeholder="计算机, 软件工程, 数理基础科学"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block col-span-2">
                    <span className="text-slate-600">排斥专业（红线）</span>
                    <input
                      value={exclMajors}
                      onChange={(e) => setExclMajors(e.target.value)}
                      placeholder="土木, 护理, 农学"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">偏好城市</span>
                    <input
                      value={prefCities}
                      onChange={(e) => setPrefCities(e.target.value)}
                      placeholder="深圳, 杭州"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">排除城市</span>
                    <input
                      value={exclCities}
                      onChange={(e) => setExclCities(e.target.value)}
                      placeholder="广州"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">外语语种（选填）</span>
                    <input
                      value={foreignLanguage}
                      onChange={(e) => setForeignLanguage(e.target.value)}
                      placeholder="英语 / 日语"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">体检与档案备注（选填）</span>
                    <input
                      value={notes}
                      onChange={(e) => setNotes(e.target.value)}
                      placeholder="色觉/视力/特殊说明"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  {Object.keys(subjectScores).length > 0 && (
                    <div className="col-span-2 rounded-lg border border-indigo-100 bg-indigo-50/50 px-2.5 py-1.5 text-[11px] text-indigo-900 flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-semibold">单科分：</span>
                        {Object.entries(subjectScores).map(([subj, val]) => (
                          <span
                            key={subj}
                            className="rounded border border-indigo-200 bg-white px-1.5 py-0.5 font-mono text-[10px]"
                          >
                            {subj} {val}
                          </span>
                        ))}
                      </div>
                      <button
                        type="button"
                        onClick={() => setSubjectScores({})}
                        className="text-[10px] text-slate-500 hover:text-rose-600"
                      >
                        清除
                      </button>
                    </div>
                  )}
                </div>
              </div>

              <div className="border-t border-slate-100 pt-4">
                <h2 className="text-sm font-semibold text-slate-900 mb-3">2. 让步边界与套利设定</h2>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <label className="block col-span-2">
                    <span className="text-slate-600">年学费上限（元/年，留空=不限）</span>
                    <input
                      type="number"
                      value={maxTuition}
                      onChange={(e) => setMaxTuition(e.target.value)}
                      placeholder="如 15000"
                      className="mt-1 w-full rounded-md border border-slate-300 px-2.5 py-1.5 text-sm"
                    />
                  </label>
                  <label className="block">
                    <span className="text-slate-600">异地校区</span>
                    <select
                      value={acceptRemote}
                      onChange={(e) => setAcceptRemote(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
                    >
                      <option value="unset">待定（排序考量）</option>
                      <option value="true">接受</option>
                      <option value="false">硬过滤不接受</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-slate-600">中外合作</span>
                    <select
                      value={acceptSino}
                      onChange={(e) => setAcceptSino(e.target.value)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
                    >
                      <option value="unset">待定（排序考量）</option>
                      <option value="true">接受</option>
                      <option value="false">硬过滤不接受</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-slate-600">校专取舍</span>
                    <select
                      value={priority}
                      onChange={(e) => setPriority(e.target.value as PriorityPreference)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
                    >
                      <option value="major_first">专业优先</option>
                      <option value="balanced">校专均衡</option>
                      <option value="school_first">平台优先</option>
                    </select>
                  </label>
                  <label className="block">
                    <span className="text-slate-600">风险偏好</span>
                    <select
                      value={riskTol}
                      onChange={(e) => setRiskTol(e.target.value as RiskTolerance)}
                      className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm"
                    >
                      <option value="conservative">稳妥保底</option>
                      <option value="balanced">冲稳保均衡</option>
                      <option value="aggressive">积极冲刺</option>
                    </select>
                  </label>
                </div>
                <div className="mt-3">
                  <div className="text-xs text-slate-600 mb-1.5">志愿表容量（广东普通批平行志愿）</div>
                  <div className="grid grid-cols-2 gap-2 text-xs">
                    <button
                      type="button"
                      onClick={() => setMaxChoices(12)}
                      className={`rounded-lg border p-2 text-left transition ${
                        maxChoices <= 12
                          ? "border-sky-600 bg-sky-50 text-sky-900 font-semibold"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      <div>12 席精简</div>
                      <div className="text-[10px] font-normal opacity-80 mt-0.5">聚焦核心冲稳保梯队</div>
                    </button>
                    <button
                      type="button"
                      onClick={() => setMaxChoices(45)}
                      className={`rounded-lg border p-2 text-left transition ${
                        maxChoices > 12
                          ? "border-sky-600 bg-sky-50 text-sky-900 font-semibold"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      <div>45 席完整广东平行志愿</div>
                      <div className="text-[10px] font-normal opacity-80 mt-0.5">全梯度填满防滑档分层表</div>
                    </button>
                  </div>
                </div>
              </div>

              <div className="border-t border-slate-100 pt-4 space-y-3">
                <h2 className="text-sm font-semibold text-slate-900">3. 联网调研与生成模式</h2>
                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={enableWebSearch && searchAvailable}
                    disabled={!searchAvailable}
                    onChange={(e) => setEnableWebSearch(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  <span>
                    生成时自动触发实时联网章程核验（Tavily）
                    {!searchAvailable && <span className="text-slate-400"> · 未检测到 Key</span>}
                  </span>
                </label>

                <div className="grid grid-cols-2 gap-2 text-xs">
                  <button
                    type="button"
                    onClick={() => setDeliveryMode("self_service_draft")}
                    className={`rounded-lg border p-2 text-left transition ${
                      deliveryMode === "self_service_draft"
                        ? "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-700"
                    }`}
                  >
                    <div className="font-semibold">即时规划导出</div>
                    <div className="opacity-80 mt-0.5">生成后即可导出 Markdown</div>
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeliveryMode("counselor_signoff")}
                    className={`rounded-lg border p-2 text-left transition ${
                      deliveryMode === "counselor_signoff"
                        ? "border-slate-900 bg-slate-900 text-white"
                        : "border-slate-200 bg-slate-50 text-slate-700"
                    }`}
                  >
                    <div className="font-semibold">咨询师复核签发</div>
                    <div className="opacity-80 mt-0.5">需控制台复核签署后导出</div>
                  </button>
                </div>

                <label className="flex items-center gap-2 text-xs text-slate-500">
                  <input
                    type="checkbox"
                    checked={officialOnly}
                    onChange={(e) => setOfficialOnly(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  <span>仅保留官方多年同码组线（严格模式）</span>
                </label>

                <label className="flex items-center gap-2 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={enableAutonomousRepair}
                    onChange={(e) => setEnableAutonomousRepair(e.target.checked)}
                    className="rounded border-slate-300 accent-indigo-600"
                  />
                  <span>开启自主压力测试与帕累托自修复闭环</span>
                </label>

                <button
                  type="button"
                  disabled={submitting}
                  onClick={handleCreateRun}
                  className="flex w-full items-center justify-center gap-2 rounded-lg bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-60 transition"
                >
                  <Play className="h-4 w-4" />
                  {submitting ? `量化仿真与联网检索中… (${submitElapsed}s)` : "运行量化志愿规划"}
                </button>
                {submitting && (
                  <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-[11px] text-sky-900">
                    正在计算蒙特卡洛组合与执行审查（已耗时 {submitElapsed}s）
                    {health?.llm_is_local && !health?.ollama_warm
                      ? " · 本地大模型冷启动约需 60–90 秒，可在顶部先点击「预热模型」"
                      : ""}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* Right Results */}
          <section className="lg:col-span-8 space-y-5">
            {errorMsg && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
                <ShieldAlert className="h-5 w-5 shrink-0 text-rose-600" />
                <div>{errorMsg}</div>
              </div>
            )}

            {exportNotice && (
              <div className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
                <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
                <span>{exportNotice}</span>
              </div>
            )}

            {repairNotice && (
              <div className="flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 p-3 text-sm text-indigo-900">
                <ShieldCheck className="h-4 w-4 shrink-0 text-indigo-600" />
                <span>{repairNotice}</span>
              </div>
            )}

            {!runState ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center text-slate-500 space-y-2">
                <p className="text-sm font-medium text-slate-700">
                  输入考情与偏好后点击「运行量化志愿规划」，即可查看 10,000 次蒙特卡洛分布、帕累托前沿分析与一键深度调研。
                </p>
                <p className="text-xs">
                  想单独调研特定学校/专业招生章程或保研就业？也可直接前往顶部「深度调研」工作台。
                </p>
              </div>
            ) : (
              <>
                {/* Status Bar */}
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs text-slate-500">{runState.run_id}</span>
                      <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-xs font-semibold text-white">
                        {runState.status}
                      </span>
                      {runState.quant_result && (
                        <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                          召回 {runState.quant_result.candidate_recall_count} 组 → 入选{" "}
                          {runState.quant_result.choices.length} 组
                        </span>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      {runState.quant_result && runState.quant_result.choices.length > 0 && (
                        <button
                          type="button"
                          disabled={repairBusy}
                          onClick={() => void handleAutonomousRepair()}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100 disabled:opacity-50"
                        >
                          <ShieldCheck className="h-3.5 w-3.5" />
                          {repairBusy ? `自主攻防修复中… (${repairElapsed}s)` : "自主攻防修复"}
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={handleExport}
                        className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                          canExport
                            ? "bg-emerald-600 text-white hover:bg-emerald-700"
                            : "border border-slate-300 bg-slate-100 text-slate-600"
                        }`}
                      >
                        {canExport ? <Download className="h-3.5 w-3.5" /> : <Lock className="h-3.5 w-3.5" />}
                        {canExport ? "导出完整报告 (.md)" : "需咨询师签署后导出"}
                      </button>
                      {runState.quant_result && runState.quant_result.choices.length > 0 && (
                        <Link
                          to={`/sandbox/${runState.run_id}`}
                          className="inline-flex items-center gap-1 rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-800 hover:bg-amber-100"
                        >
                          <Zap className="h-3.5 w-3.5" />
                          去博弈沙盘压测
                        </Link>
                      )}
                      <Link
                        to={`/console/runs/${runState.run_id}`}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                      >
                        审计与重放
                      </Link>
                    </div>
                  </div>
                </div>

                {/* Inline HITL Resume Panel */}
                {runState.status === "WAITING_USER_INPUT" && runState.pending_wait && (
                  <div className="rounded-xl border-2 border-amber-300 bg-amber-50/70 p-5 space-y-3">
                    <div className="flex items-center gap-2 text-amber-900 font-semibold text-sm">
                      <AlertTriangle className="h-5 w-5 text-amber-600" />
                      <span>请补充考生位次后继续生成方案</span>
                    </div>
                    <div className="flex flex-wrap items-end gap-3 text-xs">
                      <label className="block">
                        <span className="text-slate-700">省排位 *</span>
                        <input
                          type="number"
                          placeholder="如 12000"
                          value={resumeRankInput}
                          onChange={(e) => setResumeRankInput(e.target.value)}
                          className="mt-1 block w-40 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                        />
                      </label>
                      <label className="block">
                        <span className="text-slate-700">参考分数（选填）</span>
                        <input
                          type="number"
                          placeholder="如 620"
                          value={resumeScoreInput}
                          onChange={(e) => setResumeScoreInput(e.target.value)}
                          className="mt-1 block w-36 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                        />
                      </label>
                      <button
                        type="button"
                        disabled={resuming || !resumeRankInput.trim()}
                        onClick={handleSubmitUserInput}
                        className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                      >
                        {resuming ? `计算中… (${resumeElapsed}s)` : "补充并继续"}
                      </button>
                    </div>
                    {resuming && (
                      <div className="text-[11px] text-amber-800">
                        正在续跑量化评估与审计（已耗时 {resumeElapsed}s）
                        {health?.llm_is_local && !health?.ollama_warm ? " · 本地模型冷启约需 60–90 秒" : ""}
                      </div>
                    )}
                    <VisionIntakeCard
                      allowedDocTypes={["score_report"]}
                      compact
                      title="上传成绩单 / 排位截图快速识别并填入上方输入框"
                      contextHint={`${province} ${subjectGroup} ${targetYear}`}
                      onApplyExtraction={handleVisionApplyToWaitInput}
                    />
                  </div>
                )}

                {runState.status === "BLOCKED" && (
                  <div className="rounded-xl border border-rose-300 bg-rose-50 p-5 space-y-2 text-xs text-rose-800">
                    <div className="font-semibold text-sm text-rose-900">未生成推荐方案</div>
                    {runState.blocked_reasons.map((r) => (
                      <div key={r}>• {r}</div>
                    ))}
                  </div>
                )}

                {/* Same-Rank Conventional Baseline */}
                {baseline && (
                  <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div>
                      <span className="font-semibold text-slate-900">
                        同分段常规去向标尺（位次 {baseline.user_rank}）：
                      </span>
                      <span className="text-sky-800 font-medium">{baseline.typical_tier_label}</span>
                      {baseline.reference_schools.length > 0 && (
                        <span className="text-slate-600 ml-2">
                          代表院校：{baseline.reference_schools.join("、")}
                        </span>
                      )}
                    </div>
                    <div className="font-mono text-slate-500">
                      局部一分一段密度约 {baseline.local_score_density} 人/分 · 常规平台均分{" "}
                      {baseline.typical_platform_score.toFixed(2)}
                    </div>
                  </div>
                )}

                {/* Correlated Portfolio Monte Carlo & Interactive Stress Test Dashboard */}
                {pm && (
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                        <BarChart3 className="h-4 w-4 text-sky-600" />
                        <span>
                          两因子相关组合仿真（{pm.n_simulations.toLocaleString()} 次 · 宏观 ρ={pm.correlation_rho} / 板块 ρ=
                          {pm.sector_rho ?? 0.30}）
                        </span>
                      </h2>
                      <span className="text-xs text-slate-500">
                        帕累托前沿：{pm.pareto_frontier_count} 组（L1 最优）
                        {stressBusy ? " · 重算中…" : ""}
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                      <div className="rounded-lg bg-slate-50 p-3 border border-slate-100">
                        <div className="text-slate-500">组合整体进档把握</div>
                        <div className="mt-1 text-lg font-bold font-mono text-emerald-700">
                          {(pm.overall_admission_prob * 100).toFixed(1)}%
                        </div>
                        <div className="text-[11px] text-slate-500">
                          预期落位第 {pm.expected_admitted_order ?? "-"} 志愿
                        </div>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-3 border border-slate-100">
                        <div className="text-slate-500">相关滑档 vs 独立天真估计</div>
                        <div
                          className={`mt-1 text-base font-bold font-mono ${
                            pm.slip_risk_level === "LOW"
                              ? "text-emerald-700"
                              : pm.slip_risk_level === "MEDIUM"
                                ? "text-amber-600"
                                : "text-rose-600"
                          }`}
                        >
                          {(pm.slip_risk_rate * 100).toFixed(1)}% ({pm.slip_risk_level})
                        </div>
                        <div className="text-[11px] text-slate-500">
                          独立假定低估值：{((pm.independent_slip_risk_rate ?? 0) * 100).toFixed(2)}%
                        </div>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-3 border border-slate-100">
                        <div className="text-slate-500">CVaR₉₀ 最坏10%尾部损失</div>
                        <div className="mt-1 text-lg font-bold font-mono text-rose-700">
                          {((pm.cvar_90_downside_loss ?? 0) * 100).toFixed(1)}%
                        </div>
                        <div className="text-[11px] text-slate-500">
                          鲁棒目标函数 {(pm.robust_portfolio_objective ?? 0).toFixed(3)}
                        </div>
                      </div>
                      <div className="rounded-lg bg-slate-50 p-3 border border-slate-100">
                        <div className="text-slate-500">位次利用 / 遗憾跨度</div>
                        <div className="mt-1 text-base font-bold font-mono text-sky-700">
                          {(pm.avg_rank_utilization * 100).toFixed(1)}% · {Math.round(pm.regret_value)}名
                        </div>
                        <div className="text-[11px] text-slate-500 line-clamp-1" title={pm.regret_explanation}>
                          {pm.regret_explanation}
                        </div>
                      </div>
                    </div>

                    {pm.sector_concentration_warning && (
                      <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs text-amber-800">
                        ⚠️ {pm.sector_concentration_warning}
                      </div>
                    )}

                    {/* Interactive Stress Test Sliders */}
                    <div className="rounded-lg border border-slate-100 bg-slate-50/70 p-3 grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs">
                      <label className="block">
                        <div className="flex justify-between text-slate-700 mb-1">
                          <span>宏观年份相关性 ρ_macro</span>
                          <span className="font-mono font-semibold">{macroRho.toFixed(2)}</span>
                        </div>
                        <input
                          type="range"
                          min={0}
                          max={0.65}
                          step={0.05}
                          value={macroRho}
                          onChange={(e) => void handleStressTest(Number(e.target.value), sectorRho, riskLambda)}
                          className="w-full accent-sky-600"
                        />
                      </label>
                      <label className="block">
                        <div className="flex justify-between text-slate-700 mb-1">
                          <span>学科板块共振强度 ρ_sector</span>
                          <span className="font-mono font-semibold">{sectorRho.toFixed(2)}</span>
                        </div>
                        <input
                          type="range"
                          min={0}
                          max={0.45}
                          step={0.05}
                          value={sectorRho}
                          onChange={(e) => void handleStressTest(macroRho, Number(e.target.value), riskLambda)}
                          className="w-full accent-sky-600"
                        />
                      </label>
                      <label className="block">
                        <div className="flex justify-between text-slate-700 mb-1">
                          <span>下行风险厌恶权重 λ</span>
                          <span className="font-mono font-semibold">{riskLambda.toFixed(2)}</span>
                        </div>
                        <input
                          type="range"
                          min={0}
                          max={1.0}
                          step={0.05}
                          value={riskLambda}
                          onChange={(e) => void handleStressTest(macroRho, sectorRho, Number(e.target.value))}
                          className="w-full accent-sky-600"
                        />
                      </label>
                    </div>
                  </div>
                )}

                {/* Autonomous Stress Test & Pareto Repair Audit Panel */}
                {hasRepairAudit && (
                  <div className="rounded-xl border border-indigo-200 bg-white shadow-xs overflow-hidden">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50/40 px-4 py-3">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <ShieldCheck className="h-4 w-4 text-indigo-600" />
                        <span className="text-sm font-semibold text-slate-900">
                          自主攻防压力测试与帕累托自修复审计
                        </span>
                        <span className="rounded-full border border-indigo-200 bg-white px-2 py-0.5 font-mono text-[11px] text-indigo-800">
                          {repairHistory.length} 轮尝试 · {repairHistory.filter((r) => r.committed).length} 次采纳生效
                        </span>
                      </div>
                      <button
                        type="button"
                        onClick={() => setRepairPanelOpen((v) => !v)}
                        className="inline-flex items-center gap-1 rounded border border-indigo-200 bg-white px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
                      >
                        {repairPanelOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                        {repairPanelOpen ? "收起审计详情" : "展开审计详情"}
                      </button>
                    </div>

                    {repairPanelOpen && (
                      <div className="p-4 space-y-3 text-xs">
                        {stressSummary && Object.keys(stressSummary).length > 0 && (
                          <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-2">
                            <div className="font-semibold text-slate-800">自主压力测试摘要</div>
                            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                              {Object.entries(stressSummary).map(([k, v]) => (
                                <div key={k} className="rounded border border-slate-200 bg-white px-2.5 py-1.5">
                                  <div className="text-[10px] text-slate-500 truncate" title={k}>
                                    {REPAIR_METRIC_LABELS[k]?.label ?? k}
                                  </div>
                                  <div className="mt-0.5 font-mono text-xs font-semibold text-slate-900 break-words">
                                    {typeof v === "number"
                                      ? formatRepairMetricVal(k, v)
                                      : typeof v === "object" && v !== null
                                        ? JSON.stringify(v)
                                        : String(v ?? "—")}
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {repairHistory.length > 0 && (
                          <div className="space-y-2">
                            <div className="font-semibold text-slate-800">帕累托自修复历史轨迹</div>
                            {repairHistory.map((rec) => {
                              const verdictBadge = rec.committed
                                ? { text: "已采纳并提交", cls: "border-emerald-200 bg-emerald-50 text-emerald-800" }
                                : rec.accepted
                                  ? { text: "验证通过未提交", cls: "border-sky-200 bg-sky-50 text-sky-800" }
                                  : { text: "已驳回", cls: "border-rose-200 bg-rose-50 text-rose-700" };
                              const metricKeys = Array.from(
                                new Set([...Object.keys(rec.before_metrics), ...Object.keys(rec.after_metrics)]),
                              );
                              return (
                                <div
                                  key={`${rec.proposal_id}-${rec.repair_round}`}
                                  className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 space-y-2"
                                >
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <span className="font-mono font-bold text-slate-700">
                                        Round #{rec.repair_round}
                                      </span>
                                      <span className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-800">
                                        {rec.strategy}
                                      </span>
                                      <span className="font-mono text-[10px] text-slate-400">{rec.proposal_id}</span>
                                    </div>
                                    <span className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${verdictBadge.cls}`}>
                                      {verdictBadge.text}
                                    </span>
                                  </div>

                                  <div className="text-slate-700">{rec.rationale}</div>

                                  {rec.rejection_reason && (
                                    <div className="rounded border border-rose-200 bg-rose-50 px-2.5 py-1 text-[11px] text-rose-700">
                                      驳回原因：{rec.rejection_reason}
                                    </div>
                                  )}

                                  {metricKeys.length > 0 && (
                                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                                      {metricKeys.map((mk) => {
                                        const beforeVal = rec.before_metrics[mk];
                                        const afterVal = rec.after_metrics[mk];
                                        const hasBoth =
                                          typeof beforeVal === "number" && typeof afterVal === "number";
                                        const delta = hasBoth ? afterVal - beforeVal : null;
                                        const meta = REPAIR_METRIC_LABELS[mk];
                                        let deltaCls = "text-slate-500";
                                        if (delta != null && Math.abs(delta) > 1e-6) {
                                          const improved = meta?.lowerIsBetter ? delta < 0 : delta > 0;
                                          deltaCls = improved ? "text-emerald-700" : "text-rose-600";
                                        }
                                        return (
                                          <div
                                            key={mk}
                                            className="rounded border border-slate-200 bg-white px-2 py-1.5 font-mono text-[11px]"
                                          >
                                            <div className="font-sans text-[10px] text-slate-500 truncate">
                                              {meta?.label ?? mk}
                                            </div>
                                            <div className="mt-0.5 text-slate-800">
                                              {formatRepairMetricVal(mk, beforeVal)} →{" "}
                                              <b>{formatRepairMetricVal(mk, afterVal)}</b>
                                            </div>
                                            {delta != null && (
                                              <div className={`text-[10px] font-semibold ${deltaCls}`}>
                                                Δ{" "}
                                                {meta?.isPct || mk.includes("prob") || mk.includes("risk") || mk.includes("loss")
                                                  ? `${delta >= 0 ? "+" : ""}${(delta * 100).toFixed(1)}%`
                                                  : `${delta >= 0 ? "+" : ""}${delta.toFixed(3)}`}
                                              </div>
                                            )}
                                          </div>
                                        );
                                      })}
                                    </div>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* Counterfactual What-If Drawer */}
                {runState.quant_result && choices.length > 0 && (
                  <WhatIfDrawer runId={runState.run_id} profile={runState.profile} health={health} />
                )}

                {/* Slate Choice List / 45-Slot Grouped Overview Table */}
                {runState.quant_result && choices.length > 0 && (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        <Table2 className="h-4 w-4 text-sky-600" />
                        <span className="font-semibold text-slate-900">
                          推荐志愿表（共 {choices.length} 席
                          {runState.quant_result.requested_max_choices
                            ? ` / 请求 ${runState.quant_result.requested_max_choices} 席`
                            : ""}
                          ）
                        </span>
                        <span className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                          冲 {bandCounts.RUSH}
                        </span>
                        <span className="rounded border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800">
                          稳 {bandCounts.TARGET}
                        </span>
                        <span className="rounded border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
                          保 {bandCounts.SAFE}
                        </span>
                        {runState.quant_result.optimizer_mode && (
                          <span className="font-mono text-[10px] text-slate-400">
                            {runState.quant_result.optimizer_mode}
                          </span>
                        )}
                      </div>

                      <div className="inline-flex items-center gap-1 text-xs">
                        <button
                          type="button"
                          onClick={() => setViewMode("compact")}
                          className={`rounded-md border px-2.5 py-1 font-medium transition ${
                            isCompactTable
                              ? "border-slate-900 bg-slate-900 text-white"
                              : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                          }`}
                        >
                          45席分层总览表
                        </button>
                        <button
                          type="button"
                          onClick={() => setViewMode("cards")}
                          className={`rounded-md border px-2.5 py-1 font-medium transition ${
                            !isCompactTable
                              ? "border-slate-900 bg-slate-900 text-white"
                              : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                          }`}
                        >
                          全量展开卡片
                        </button>
                      </div>
                    </div>

                    {isCompactTable ? (
                      <div className="space-y-4">
                        {BAND_GROUPS.map((group) => {
                          const groupChoices = choices.filter((c) => c.strategy_band === group.band);
                          if (groupChoices.length === 0) return null;
                          const bandTailReach = groupChoices[groupChoices.length - 1]?.prefix_cumulative_reach ?? 0;

                          return (
                            <div
                              key={group.band}
                              className="rounded-xl border border-slate-200 bg-white shadow-xs overflow-hidden"
                            >
                              <div
                                className={`flex flex-wrap items-center justify-between gap-2 border-b px-4 py-2.5 text-xs ${group.headerCls}`}
                              >
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="font-semibold">{group.title}</span>
                                  <span className="rounded-full bg-white/80 px-2 py-0.5 font-mono text-[11px]">
                                    {groupChoices.length} 席
                                  </span>
                                  <span className="text-[11px] opacity-85">{group.desc}</span>
                                </div>
                                <span className="font-mono text-[11px] font-semibold">
                                  段末累计触达 {(bandTailReach * 100).toFixed(1)}%
                                </span>
                              </div>

                              <div className="overflow-x-auto">
                                <table className="w-full text-left text-xs border-collapse">
                                  <thead>
                                    <tr className="border-b border-slate-200 bg-slate-50/70 text-[11px] text-slate-500">
                                      <th className="py-2 pl-4 pr-2">志愿序</th>
                                      <th className="py-2 px-2">院校与专业组</th>
                                      <th className="py-2 px-2">位次 / 进组概率</th>
                                      <th className="py-2 px-2">Layer-2 组内推荐序与概率</th>
                                      <th className="py-2 pl-2 pr-4 text-right">详情</th>
                                    </tr>
                                  </thead>
                                  <tbody className="divide-y divide-slate-100">
                                    {groupChoices.map((ch) => {
                                      const risk = RISK_LABEL[ch.intra_unit.risk_tier];
                                      const basisMeta = ch.intra_unit.layer2_basis
                                        ? LAYER2_BASIS_META[ch.intra_unit.layer2_basis]
                                        : null;
                                      const recOrder = ch.intra_unit.recommended_major_order ?? [];
                                      const detailOpen = Boolean(expandedChoiceDetail[ch.unit.unit_id]);
                                      const unitCards = cardsByUnit[ch.unit.unit_id] ?? [];

                                      return (
                                        <Fragment key={ch.unit.unit_id}>
                                          <tr className={`hover:bg-slate-50/80 ${detailOpen ? "bg-sky-50/30" : ""}`}>
                                            <td className="py-2.5 pl-4 pr-2 align-top font-mono">
                                              <div className="font-bold text-slate-800">#{ch.order_index}</div>
                                              {ch.pareto_rank === 1 && (
                                                <span className="mt-0.5 inline-block rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                                                  L1
                                                </span>
                                              )}
                                            </td>
                                            <td className="py-2.5 px-2 align-top">
                                              <div className="flex flex-wrap items-center gap-1.5">
                                                <span className="font-semibold text-slate-900">
                                                  {ch.unit.institution_name} · {ch.unit.unit_code}组
                                                </span>
                                                <span className={`rounded border px-1.5 py-0.5 text-[10px] ${risk.cls}`}>
                                                  {risk.text}
                                                </span>
                                              </div>
                                              <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
                                                <span>{ch.unit.city || "未标城市"}</span>
                                                <span>· {ch.unit.plan_quota}席</span>
                                                <span>
                                                  · {ch.unit.tuition_annual ? `${ch.unit.tuition_annual}元/年` : "常规学费"}
                                                </span>
                                                {ch.unit.is_remote_campus && (
                                                  <span className="rounded bg-slate-100 px-1 text-[10px]">异地</span>
                                                )}
                                                {ch.unit.is_sino_foreign && (
                                                  <span className="rounded bg-slate-100 px-1 text-[10px]">中外</span>
                                                )}
                                              </div>
                                            </td>
                                            <td className="py-2.5 px-2 align-top font-mono text-[11px]">
                                              <div className="text-slate-900">
                                                进组 <b>{(ch.group_admission_score * 100).toFixed(1)}%</b>
                                                <span className="ml-1.5 text-sky-700">
                                                  (首中 {(ch.marginal_first_hit_prob * 100).toFixed(1)}% / 累计{" "}
                                                  {(ch.prefix_cumulative_reach * 100).toFixed(1)}%)
                                                </span>
                                              </div>
                                              {ch.monte_carlo && (
                                                <div className="text-[10px] text-slate-500 mt-0.5">
                                                  P10 {ch.monte_carlo.min_rank_p10} / P50 {ch.monte_carlo.min_rank_p50} / P90{" "}
                                                  {ch.monte_carlo.min_rank_p90}
                                                </div>
                                              )}
                                            </td>
                                            <td className="py-2.5 px-2 align-top">
                                              <div className="flex flex-wrap items-center gap-1 mb-1">
                                                {basisMeta && (
                                                  <span
                                                    title={basisMeta.note}
                                                    className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${basisMeta.cls}`}
                                                  >
                                                    {basisMeta.label}
                                                  </span>
                                                )}
                                                {ch.intra_unit.conditional_preferred_major_prob != null && (
                                                  <span className="rounded border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] text-emerald-800">
                                                    首选 {(ch.intra_unit.conditional_preferred_major_prob * 100).toFixed(0)}%
                                                  </span>
                                                )}
                                                {ch.intra_unit.conditional_excluded_tail_prob != null && (
                                                  <span
                                                    className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${
                                                      ch.intra_unit.conditional_excluded_tail_prob > 0.05
                                                        ? "border-rose-200 bg-rose-50 text-rose-700"
                                                        : "border-slate-200 bg-slate-50 text-slate-600"
                                                    }`}
                                                  >
                                                    排斥 {(ch.intra_unit.conditional_excluded_tail_prob * 100).toFixed(0)}%
                                                  </span>
                                                )}
                                              </div>
                                              {recOrder.length > 0 && (
                                                <div className="flex flex-wrap gap-1">
                                                  {recOrder.slice(0, 6).map((mName, idx) => (
                                                    <span
                                                      key={`${mName}-${idx}`}
                                                      className="inline-flex items-center gap-0.5 rounded border border-indigo-200 bg-indigo-50/50 px-1.5 py-0.5 text-[10px] text-slate-800"
                                                    >
                                                      <span className="font-mono font-bold text-indigo-700">{idx + 1}.</span>
                                                      <span className="max-w-[96px] truncate" title={mName}>
                                                        {mName}
                                                      </span>
                                                    </span>
                                                  ))}
                                                </div>
                                              )}
                                            </td>
                                            <td className="py-2.5 pl-2 pr-4 align-top text-right">
                                              <button
                                                type="button"
                                                onClick={() =>
                                                  setExpandedChoiceDetail((prev) => ({
                                                    ...prev,
                                                    [ch.unit.unit_id]: !prev[ch.unit.unit_id],
                                                  }))
                                                }
                                                className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                                              >
                                                {detailOpen ? (
                                                  <>
                                                    <ChevronUp className="h-3 w-3" />
                                                    收起
                                                  </>
                                                ) : (
                                                  <>
                                                    <ChevronDown className="h-3 w-3" />
                                                    分布与详情
                                                  </>
                                                )}
                                              </button>
                                            </td>
                                          </tr>
                                          {detailOpen && (
                                            <tr className="bg-slate-50/60">
                                              <td colSpan={5} className="p-3">
                                                <ChoiceDetailCard
                                                  choice={ch}
                                                  userRank={runState.profile?.rank}
                                                  runId={runState.run_id}
                                                  unitCards={unitCards}
                                                  isExpanded={Boolean(expandedCards[ch.unit.unit_id])}
                                                  onToggleExpand={() =>
                                                    setExpandedCards((prev) => ({
                                                      ...prev,
                                                      [ch.unit.unit_id]: !prev[ch.unit.unit_id],
                                                    }))
                                                  }
                                                  drRes={unitResearchMap[ch.unit.unit_id]}
                                                  drLoading={Boolean(unitResearchLoading[ch.unit.unit_id])}
                                                  unitResearchElapsed={unitResearchElapsed}
                                                  onRunDeepResearch={() => void handleUnitDeepResearch(ch.unit.unit_id)}
                                                />
                                              </td>
                                            </tr>
                                          )}
                                        </Fragment>
                                      );
                                    })}
                                  </tbody>
                                </table>
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {choices.map((ch) => (
                          <ChoiceDetailCard
                            key={ch.unit.unit_id}
                            choice={ch}
                            userRank={runState.profile?.rank}
                            runId={runState.run_id}
                            unitCards={cardsByUnit[ch.unit.unit_id] ?? []}
                            isExpanded={Boolean(expandedCards[ch.unit.unit_id])}
                            onToggleExpand={() =>
                              setExpandedCards((prev) => ({
                                ...prev,
                                [ch.unit.unit_id]: !prev[ch.unit.unit_id],
                              }))
                            }
                            drRes={unitResearchMap[ch.unit.unit_id]}
                            drLoading={Boolean(unitResearchLoading[ch.unit.unit_id])}
                            unitResearchElapsed={unitResearchElapsed}
                            onRunDeepResearch={() => void handleUnitDeepResearch(ch.unit.unit_id)}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {runState.draft_report && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                    <h2 className="mb-3 text-sm font-semibold text-slate-900">完整白盒分析报告</h2>
                    <div className="prose prose-sm max-w-none prose-slate">
                      <ReactMarkdown>{runState.draft_report}</ReactMarkdown>
                    </div>
                  </div>
                )}

                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                  <h2 className="mb-2 text-xs font-semibold text-slate-500">
                    执行追踪与事件账本（{events.length} 条）
                  </h2>
                  <div className="max-h-48 overflow-y-auto divide-y divide-slate-100 text-xs">
                    {events.map((ev) => (
                      <div key={ev.seq} className="flex items-center justify-between py-1.5 font-mono">
                        <div className="flex items-center gap-2">
                          <span className="text-slate-400">#{ev.seq}</span>
                          <span className="font-semibold text-slate-800">{ev.event_type}</span>
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                            {ev.mode}
                          </span>
                        </div>
                        <span className="text-[11px] text-slate-400">v{ev.version}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
