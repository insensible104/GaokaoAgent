import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Cpu,
  FlaskConical,
  Loader2,
  Play,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import { ApiError, runWhatIf } from "./api";
import type {
  ChoiceDiffEntry,
  ConcessionProfile,
  HealthResponse,
  MetricDelta,
  ReasoningMode,
  WhatIfPatch,
  WhatIfResult,
} from "./types";

interface WhatIfDrawerProps {
  runId: string;
  profile: ConcessionProfile | null;
  health: HealthResponse | null;
  defaultOpen?: boolean;
}

interface QuickChip {
  id: string;
  label: string;
  question: string;
  patch: WhatIfPatch;
}

const PARSE_MODE_META: Record<WhatIfResult["parse_mode"], { label: string; cls: string }> = {
  structured: { label: "结构化参数直出 (structured)", cls: "border-indigo-200 bg-indigo-50 text-indigo-800" },
  llm: { label: "LLM 语义解析 (llm)", cls: "border-emerald-200 bg-emerald-50 text-emerald-800" },
  deterministic_regex: {
    label: "确定性规则解析 (deterministic_regex)",
    cls: "border-sky-200 bg-sky-50 text-sky-800",
  },
  fallback: { label: "回退规则解析 (fallback)", cls: "border-amber-200 bg-amber-50 text-amber-800" },
};

const BAND_TEXT: Record<string, string> = {
  RUSH: "冲",
  TARGET: "稳",
  SAFE: "保",
};

const METRIC_LABELS: Record<string, { label: string; kind: "pct" | "float3" | "int" | "raw"; lowerIsBetter?: boolean }> = {
  overall_admission_prob: { label: "组合进档率", kind: "pct" },
  slip_risk_rate: { label: "相关滑档风险", kind: "pct", lowerIsBetter: true },
  independent_slip_risk_rate: { label: "独立假定滑档率", kind: "pct", lowerIsBetter: true },
  cvar_90_downside_loss: { label: "CVaR₉₀ 尾部损失", kind: "pct", lowerIsBetter: true },
  robust_portfolio_objective: { label: "鲁棒组合目标", kind: "float3" },
  avg_rank_utilization: { label: "位次利用率", kind: "pct" },
  regret_value: { label: "遗憾跨度", kind: "int", lowerIsBetter: true },
  pareto_frontier_count: { label: "帕累托前沿数", kind: "int" },
  expected_admitted_order: { label: "预期落位序", kind: "float3", lowerIsBetter: true },
  choices_count: { label: "入选志愿组数", kind: "int" },
  choice_count: { label: "入选志愿组数", kind: "int" },
  user_rank: { label: "有效省排位", kind: "int", lowerIsBetter: true },
  user_score: { label: "参考总分", kind: "int" },
};

function formatMetricValue(val: number | string | null | undefined, kind: "pct" | "float3" | "int" | "raw"): string {
  if (val == null || val === "") return "—";
  if (typeof val === "string") return val;
  if (!Number.isFinite(val)) return String(val);
  if (kind === "pct") return `${(val * 100).toFixed(1)}%`;
  if (kind === "float3") return val.toFixed(3);
  if (kind === "int") return String(Math.round(val));
  return Number.isInteger(val) ? String(val) : val.toFixed(3);
}

function formatMetricDelta(delta: number | null | undefined, kind: "pct" | "float3" | "int" | "raw"): string {
  if (delta == null || !Number.isFinite(delta)) return "—";
  const sign = delta > 0 ? "+" : "";
  if (kind === "pct") return `${sign}${(delta * 100).toFixed(1)}%`;
  if (kind === "float3") return `${sign}${delta.toFixed(3)}`;
  if (kind === "int") return `${sign}${Math.round(delta)}`;
  return `${sign}${Number.isInteger(delta) ? delta : delta.toFixed(3)}`;
}

function inferMetricKind(m: MetricDelta): { label: string; kind: "pct" | "float3" | "int" | "raw"; lowerIsBetter?: boolean } {
  if (METRIC_LABELS[m.metric]) return METRIC_LABELS[m.metric];
  const lower = m.metric.toLowerCase();
  if (lower.includes("prob") || lower.includes("rate") || lower.includes("risk") || lower.includes("loss") || lower.includes("utilization")) {
    return {
      label: m.metric,
      kind: "pct",
      lowerIsBetter: lower.includes("risk") || lower.includes("loss") || lower.includes("slip"),
    };
  }
  return { label: m.metric, kind: "raw" };
}

function formatAppliedPatchTags(patch: WhatIfPatch): string[] {
  const tags: string[] = [];
  if (patch.score != null) tags.push(`总分=${patch.score}`);
  if (patch.score_delta != null) tags.push(`总分 ${patch.score_delta >= 0 ? `+${patch.score_delta}` : patch.score_delta} 分`);
  if (patch.rank != null) tags.push(`位次=${patch.rank}`);
  if (patch.rank_delta != null) tags.push(`位次 ${patch.rank_delta >= 0 ? `+${patch.rank_delta}` : patch.rank_delta}`);
  if (patch.clear_tuition_cap) {
    tags.push("解除学费上限");
  } else if (patch.max_annual_tuition != null) {
    tags.push(`学费上限 ${patch.max_annual_tuition} 元/年`);
  }
  if (patch.accept_remote_campus === true) tags.push("接受异地校区");
  if (patch.accept_remote_campus === false) tags.push("排除异地校区");
  if (patch.accept_sino_foreign === true) tags.push("接受中外合作");
  if (patch.accept_sino_foreign === false) tags.push("排除中外合作");
  if (patch.school_vs_major_priority) {
    const map: Record<string, string> = {
      major_first: "专业优先",
      balanced: "校专均衡",
      school_first: "平台优先",
    };
    tags.push(`取舍=${map[patch.school_vs_major_priority] || patch.school_vs_major_priority}`);
  }
  if (patch.risk_tolerance) {
    const map: Record<string, string> = {
      conservative: "稳妥保底",
      balanced: "冲稳保均衡",
      aggressive: "积极冲刺",
    };
    tags.push(`风险=${map[patch.risk_tolerance] || patch.risk_tolerance}`);
  }
  if (patch.max_choices != null) tags.push(`志愿容量=${patch.max_choices}席`);
  if (patch.add_preferred_majors?.length) tags.push(`+偏好专业: ${patch.add_preferred_majors.join("、")}`);
  if (patch.remove_preferred_majors?.length) tags.push(`-偏好专业: ${patch.remove_preferred_majors.join("、")}`);
  if (patch.add_excluded_majors?.length) tags.push(`+排斥专业: ${patch.add_excluded_majors.join("、")}`);
  if (patch.add_excluded_cities?.length) tags.push(`+排除城市: ${patch.add_excluded_cities.join("、")}`);
  if (patch.remove_excluded_cities?.length) tags.push(`-排除城市: ${patch.remove_excluded_cities.join("、")}`);
  if (patch.exclude_unit_ids?.length) tags.push(`排除组: ${patch.exclude_unit_ids.join("、")}`);
  if (patch.min_safe_anchors != null) tags.push(`最少保底锚=${patch.min_safe_anchors}`);
  if (patch.max_per_sector != null) tags.push(`单板块上限=${patch.max_per_sector}`);
  if (patch.macro_rho != null) tags.push(`ρ_macro=${patch.macro_rho}`);
  if (patch.sector_rho != null) tags.push(`ρ_sector=${patch.sector_rho}`);
  if (patch.risk_aversion_lambda != null) tags.push(`λ=${patch.risk_aversion_lambda}`);
  return tags;
}

export function WhatIfDrawer({ runId, profile, health, defaultOpen = true }: WhatIfDrawerProps) {
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const [question, setQuestion] = useState("");
  const [useLlm, setUseLlm] = useState(false);
  const [reasoningMode, setReasoningMode] = useState<ReasoningMode>("fast");
  const [loading, setLoading] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [result, setResult] = useState<WhatIfResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setResult(null);
    setErrorMsg(null);
    abortRef.current?.abort();
  }, [runId]);

  useEffect(() => {
    if (!loading) {
      setElapsedSec(0);
      return;
    }
    setElapsedSec(0);
    const timer = window.setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [loading]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const quickChips = useMemo<QuickChip[]>(() => {
    const baseTuition = profile?.max_annual_tuition;
    const nextTuition = baseTuition != null ? baseTuition + 20000 : 30000;
    return [
      {
        id: "score_plus_5",
        label: "提高5分",
        question: "如果总分多考 5 分，志愿梯队和进档把握会怎么变化？",
        patch: { score_delta: 5 },
      },
      {
        id: "expand_45",
        label: "扩至45志愿",
        question: "如果将志愿表扩充至 45 席完整广东平行志愿，滑档风险与尾部覆盖如何改善？",
        patch: { max_choices: 45 },
      },
      {
        id: "tuition_plus_20k",
        label: "预算+2万",
        question:
          baseTuition != null
            ? `如果年学费预算提高 2 万元至 ${nextTuition} 元，会解锁哪些高性价比替代组？`
            : `如果将年学费预算设为 ${nextTuition} 元（对比高学费/合作办学），志愿表有何变化？`,
        patch: { max_annual_tuition: nextTuition },
      },
      {
        id: "no_remote_conservative",
        label: "不去异地+更保守",
        question: "如果不接受异地校区，且风险偏好切换为稳妥保底（conservative）会怎样？",
        patch: { accept_remote_campus: false, risk_tolerance: "conservative" },
      },
    ];
  }, [profile?.max_annual_tuition]);

  const executeWhatIf = async (payload: { question?: string | null; patch?: WhatIfPatch | null }) => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setIsOpen(true);
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await runWhatIf(
        runId,
        {
          question: payload.question ?? null,
          patch: payload.patch ?? null,
          use_llm: useLlm,
          reasoning_mode: reasoningMode,
        },
        ctrl.signal,
      );
      setResult(res);
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        if (err instanceof ApiError) {
          setErrorMsg(err.detail);
        } else {
          setErrorMsg(err instanceof Error ? err.message : "反事实推演失败");
        }
      }
    } finally {
      setLoading(false);
    }
  };

  const handleChipClick = (chip: QuickChip) => {
    setQuestion(chip.question);
    void executeWhatIf({ question: chip.question, patch: chip.patch });
  };

  const handleSubmitQuestion = () => {
    const trimmed = question.trim();
    if (!trimmed) return;
    void executeWhatIf({ question: trimmed, patch: null });
  };

  const patchTags = useMemo(
    () => (result ? formatAppliedPatchTags(result.applied_patch) : []),
    [result],
  );

  const combinedDiffs = useMemo<ChoiceDiffEntry[]>(() => {
    if (!result) return [];
    return [...result.added_units, ...result.moved_units, ...result.removed_units];
  }, [result]);

  return (
    <div className="rounded-xl border border-indigo-200 bg-white shadow-xs overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-indigo-100 bg-indigo-50/50 px-4 py-3">
        <div className="flex flex-wrap items-center gap-2">
          <FlaskConical className="h-4 w-4 text-indigo-600" />
          <h2 className="text-sm font-semibold text-slate-900">
            What-If 反事实沙盘推演（非破坏性内存试算）
          </h2>
          <span className="rounded-full border border-indigo-200 bg-white px-2 py-0.5 text-[10px] font-medium text-indigo-700">
            不修改已生成方案与签署清单
          </span>
        </div>

        <button
          type="button"
          onClick={() => setIsOpen((v) => !v)}
          className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-white px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-50"
        >
          {isOpen ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" />
              收起试算面板
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              展开试算面板
            </>
          )}
        </button>
      </div>

      {isOpen && (
        <div className="p-4 space-y-4">
          {/* Quick Chips */}
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500">
              <Sparkles className="h-3.5 w-3.5 text-indigo-500" />
              一键反事实假设：
            </span>
            {quickChips.map((chip) => (
              <button
                key={chip.id}
                type="button"
                disabled={loading}
                onClick={() => handleChipClick(chip)}
                className="rounded-full border border-indigo-200 bg-indigo-50/70 px-3 py-1 text-xs font-medium text-indigo-800 hover:bg-indigo-100 disabled:opacity-50 transition"
              >
                {chip.label}
              </button>
            ))}
          </div>

          {/* Natural Language Question Input + LLM Controls */}
          <div className="space-y-2">
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !loading && question.trim()) {
                    e.preventDefault();
                    handleSubmitQuestion();
                  }
                }}
                placeholder="如：多考 8 分并且不接受异地校区，预算降到 2 万会怎样？"
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none"
              />
              <button
                type="button"
                disabled={loading || !question.trim()}
                onClick={handleSubmitQuestion}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 transition shrink-0"
              >
                {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                {loading ? `推演中… (${elapsedSec}s)` : "运行反事实推演"}
              </button>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px]">
              <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer font-medium">
                <input
                  type="checkbox"
                  checked={useLlm}
                  onChange={(e) => setUseLlm(e.target.checked)}
                  className="rounded border-slate-300 accent-indigo-600"
                />
                <Cpu className="h-3.5 w-3.5 text-slate-500" />
                <span>
                  启用 LLM 语义解析与归因解释
                  {!health?.llm_configured && (
                    <span className="ml-1 text-slate-400">（未配置将自动回退规则解析）</span>
                  )}
                </span>
              </label>

              <div className="inline-flex items-center gap-1.5">
                <span className="text-slate-500">推理深度：</span>
                <button
                  type="button"
                  onClick={() => setReasoningMode("fast")}
                  className={`rounded border px-2 py-0.5 font-medium transition ${
                    reasoningMode === "fast"
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  fast
                </button>
                <button
                  type="button"
                  onClick={() => setReasoningMode("deep")}
                  className={`rounded border px-2 py-0.5 font-medium transition ${
                    reasoningMode === "deep"
                      ? "border-indigo-600 bg-indigo-600 text-white"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  deep
                </button>
              </div>
            </div>

            {loading && (
              <div className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-[11px] text-indigo-900">
                正在沙盘内重算蒙特卡洛分布与相关性滑档指标（已耗时 {elapsedSec}s）
                {useLlm && health?.llm_is_local && !health?.ollama_warm
                  ? " · 本地大模型冷启动约需 60–90 秒"
                  : ""}
              </div>
            )}
          </div>

          {errorMsg && (
            <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
              <ShieldAlert className="h-4 w-4 shrink-0 text-rose-600 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Counterfactual Results */}
          {result && (
            <div className="space-y-4 border-t border-slate-100 pt-4">
              {/* Parse Mode & Applied Patch Tags */}
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                      PARSE_MODE_META[result.parse_mode]?.cls ?? "border-slate-200 bg-slate-100 text-slate-700"
                    }`}
                  >
                    {PARSE_MODE_META[result.parse_mode]?.label ?? result.parse_mode}
                  </span>
                  <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-700">
                    准入层：{result.before_admission_tier} → {result.after_admission_tier}
                  </span>
                </div>
                <span className="font-mono text-[11px] text-slate-400">
                  {result.what_if_id} · {Math.round(result.elapsed_ms)} ms
                </span>
              </div>

              {patchTags.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className="font-medium text-slate-500">已注入参数变动：</span>
                  {patchTags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-mono text-indigo-800"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              )}

              {result.blocked_reasons.length > 0 && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800 space-y-1">
                  <div className="font-semibold text-rose-900">反事实条件下触发准入阻断：</div>
                  {result.blocked_reasons.map((r) => (
                    <div key={r}>• {r}</div>
                  ))}
                </div>
              )}

              {/* Before / After Portfolio Metric Delta Grid */}
              {result.metric_diffs.length > 0 && (
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 text-xs">
                  {result.metric_diffs.map((m) => {
                    const meta = inferMetricKind(m);
                    const deltaNum = typeof m.delta === "number" ? m.delta : null;
                    let deltaCls = "text-slate-500";
                    if (deltaNum != null && Math.abs(deltaNum) > 1e-6) {
                      const improved = meta.lowerIsBetter ? deltaNum < 0 : deltaNum > 0;
                      deltaCls = improved ? "text-emerald-700" : "text-rose-600";
                    }
                    return (
                      <div key={m.metric} className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5">
                        <div className="text-[11px] text-slate-500 truncate" title={m.metric}>
                          {meta.label}
                        </div>
                        <div className="mt-1 flex flex-wrap items-baseline gap-1 font-mono">
                          <span className="text-slate-500">{formatMetricValue(m.before, meta.kind)}</span>
                          <ArrowRight className="h-3 w-3 text-slate-400 inline shrink-0" />
                          <span className="font-bold text-slate-900">{formatMetricValue(m.after, meta.kind)}</span>
                        </div>
                        {deltaNum != null && (
                          <div className={`mt-0.5 font-mono text-[11px] font-semibold ${deltaCls}`}>
                            Δ {formatMetricDelta(deltaNum, meta.kind)}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Added / Removed / Moved Choice Diffs Table */}
              <div className="rounded-lg border border-slate-200 bg-white p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-semibold text-slate-800">志愿表结构变动明细</span>
                  <div className="flex flex-wrap items-center gap-1.5 font-mono text-[11px]">
                    <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700 border border-emerald-200">
                      +{result.added_units.length} 新增
                    </span>
                    <span className="rounded bg-sky-50 px-2 py-0.5 text-sky-700 border border-sky-200">
                      ~{result.moved_units.length} 顺位/概率变动
                    </span>
                    <span className="rounded bg-rose-50 px-2 py-0.5 text-rose-700 border border-rose-200">
                      -{result.removed_units.length} 移出
                    </span>
                  </div>
                </div>

                {combinedDiffs.length === 0 ? (
                  <div className="rounded border border-dashed border-slate-200 bg-slate-50 py-3 text-center text-xs text-slate-500">
                    本次反事实假设未改变已入选专业组的构成与相对顺位（仅指标微调或已落入稳定区间）。
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs border-collapse">
                      <thead>
                        <tr className="border-b border-slate-200 text-[11px] text-slate-500">
                          <th className="py-1.5 pr-2">变更</th>
                          <th className="py-1.5 px-2">院校与专业组</th>
                          <th className="py-1.5 px-2">志愿序变化</th>
                          <th className="py-1.5 px-2">梯度变化</th>
                          <th className="py-1.5 pl-2">进组概率变动</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {combinedDiffs.map((d) => {
                          const badgeCls =
                            d.change_type === "added"
                              ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                              : d.change_type === "removed"
                                ? "bg-rose-50 text-rose-700 border-rose-200"
                                : "bg-sky-50 text-sky-700 border-sky-200";
                          const badgeLabel =
                            d.change_type === "added" ? "新增" : d.change_type === "removed" ? "移出" : "调序";

                          const beforeBand = d.before_band ? (BAND_TEXT[d.before_band] ?? d.before_band) : "—";
                          const afterBand = d.after_band ? (BAND_TEXT[d.after_band] ?? d.after_band) : "—";

                          return (
                            <tr key={`${d.change_type}-${d.unit_id}`} className="hover:bg-slate-50/70">
                              <td className="py-1.5 pr-2">
                                <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${badgeCls}`}>
                                  {badgeLabel}
                                </span>
                              </td>
                              <td className="py-1.5 px-2">
                                <div className="font-medium text-slate-900">
                                  {d.institution_name} · {d.unit_code}组
                                </div>
                                <div className="font-mono text-[10px] text-slate-400">{d.unit_id}</div>
                              </td>
                              <td className="py-1.5 px-2 font-mono">
                                <span>{d.before_order != null ? `#${d.before_order}` : "—"}</span>
                                <span className="mx-1 text-slate-400">→</span>
                                <span className="font-semibold text-slate-900">
                                  {d.after_order != null ? `#${d.after_order}` : "—"}
                                </span>
                                {d.order_delta != null && d.order_delta !== 0 && (
                                  <span
                                    className={`ml-1.5 text-[11px] ${
                                      d.order_delta < 0 ? "text-emerald-700" : "text-amber-700"
                                    }`}
                                  >
                                    ({d.order_delta < 0 ? `提前${Math.abs(d.order_delta)}` : `后移${d.order_delta}`})
                                  </span>
                                )}
                              </td>
                              <td className="py-1.5 px-2 font-mono text-[11px]">
                                {beforeBand} → <b>{afterBand}</b>
                              </td>
                              <td className="py-1.5 pl-2 font-mono text-[11px]">
                                <span>{d.before_prob != null ? `${(d.before_prob * 100).toFixed(1)}%` : "—"}</span>
                                <span className="mx-1 text-slate-400">→</span>
                                <span className="font-semibold">
                                  {d.after_prob != null ? `${(d.after_prob * 100).toFixed(1)}%` : "—"}
                                </span>
                                {d.prob_delta != null && Math.abs(d.prob_delta) >= 0.001 && (
                                  <span
                                    className={`ml-1 ${
                                      d.prob_delta > 0 ? "text-emerald-700" : "text-rose-600"
                                    }`}
                                  >
                                    ({d.prob_delta > 0 ? "+" : ""}
                                    {(d.prob_delta * 100).toFixed(1)}%)
                                  </span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Grounded Explanation */}
              {result.explanation && (
                <div className="rounded-lg border border-indigo-100 bg-indigo-50/40 p-3 text-xs text-slate-800 leading-relaxed whitespace-pre-wrap">
                  <div className="mb-1 font-semibold text-indigo-900">反事实归因解读：</div>
                  {result.explanation}
                </div>
              )}

              {/* Claim Boundary */}
              {result.claim_boundary && (
                <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-[11px] text-slate-600">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-amber-600 mt-0.5" />
                  <span>{result.claim_boundary}</span>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
