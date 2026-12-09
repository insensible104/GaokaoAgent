import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  Activity,
  CheckCircle2,
  FileSignature,
  Layers,
  Lock,
  PlusCircle,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import {
  ApiError,
  exportDeliverable,
  getEvalSummary,
  getHealth,
  getRun,
  getRunEventsHistory,
  listRuns,
  replayRun,
  resumeRun,
} from "./api";
import { LlmStatusPill } from "./LlmStatusPill";
import type {
  EvalSummaryResponse,
  HealthResponse,
  RepairAttemptRecord,
  ReplayResult,
  RollingOriginMethodMap,
  RunEvent,
  RunState,
  RunSummaryItem,
} from "./types";

const BASELINE_METHOD_LABELS: Record<string, string> = {
  last_year: "去年同位线 (last_year)",
  robust_multi_year_median: "多年中位数 (robust_multi_year_median)",
  simple_linear_trend: "线性趋势 (simple_linear_trend)",
  quant_engine_calibrated: "本系统校准 Student-t (quant_engine_calibrated)",
};

const BASELINE_METHOD_ORDER = [
  "last_year",
  "robust_multi_year_median",
  "simple_linear_trend",
  "quant_engine_calibrated",
];

function formatEvalNum(val: number | null | undefined, digits = 1): string {
  if (val == null || !Number.isFinite(val)) return "—";
  return digits === 0 ? String(Math.round(val)) : val.toFixed(digits);
}

function formatEvalPct(val: number | null | undefined): string {
  if (val == null || !Number.isFinite(val)) return "—";
  return `${(val * 100).toFixed(2)}%`;
}

export function CounselorHarnessConsole() {
  const { runId: routeRunId } = useParams<{ runId?: string }>();
  const navigate = useNavigate();

  const [activeTab, setActiveTab] = useState<"audit" | "eval">("audit");
  const [baselineSplit, setBaselineSplit] = useState<string>("heldout_2025_summary");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [runs, setRuns] = useState<RunSummaryItem[]>([]);
  const [selectedRun, setSelectedRun] = useState<RunState | null>(null);
  const [allowedActions, setAllowedActions] = useState<string[]>([]);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [replayRes, setReplayRes] = useState<ReplayResult | null>(null);
  const [evalSummary, setEvalSummary] = useState<EvalSummaryResponse | null>(null);

  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  // Interactive Counselor Controls
  const [counselorName, setCounselorName] = useState("张咨询师");
  const [signoffDecision, setSignoffDecision] = useState<"approved" | "rejected" | "needs_evidence">("approved");
  const [signoffNote, setSignoffNote] = useState("已核验谱系变更与专业组内最坏调剂边界");

  const [evUnitId, setEvUnitId] = useState("");
  const [evKind, setEvKind] = useState<"hard_constraint" | "regime_change" | "anchor_backfill" | "counter_evidence">(
    "hard_constraint",
  );
  const [evClaim, setEvClaim] = useState("");
  const [evTitle, setEvTitle] = useState("咨询师人工章程核验");

  const [supplementRank, setSupplementRank] = useState("");
  const [busy, setBusy] = useState(false);

  const refreshSidebar = useCallback(async (signal?: AbortSignal) => {
    const [h, rList, evSum] = await Promise.all([
      getHealth(signal),
      listRuns(50, signal),
      getEvalSummary(signal),
    ]);
    setHealth(h);
    setRuns(rList.runs);
    setEvalSummary(evSum);
    return rList.runs;
  }, []);

  const loadRunDetail = useCallback(async (rid: string, signal?: AbortSignal) => {
    const [runResp, histResp] = await Promise.all([
      getRun(rid, signal),
      getRunEventsHistory(rid, signal),
    ]);
    setSelectedRun(runResp.state);
    setAllowedActions(runResp.allowed_actions);
    setEvents(histResp.events);
    setReplayRes(null);
    const firstUnit = runResp.state.quant_result?.choices[0]?.unit.unit_id ?? "";
    setEvUnitId(firstUnit);
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    (async () => {
      try {
        setErrorMsg(null);
        const runItems = await refreshSidebar(ctrl.signal);
        const targetId = routeRunId || runItems[0]?.run_id;
        if (targetId) {
          await loadRunDetail(targetId, ctrl.signal);
        }
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setErrorMsg(err instanceof Error ? err.message : "加载控制台数据失败");
        }
      }
    })();
    return () => ctrl.abort();
  }, [routeRunId, refreshSidebar, loadRunDetail]);

  const handleReplayVerify = async () => {
    if (!selectedRun) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await replayRun(selectedRun.run_id);
      setReplayRes(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "SHA256 回放失败");
    } finally {
      setBusy(false);
    }
  };

  const handleCounselorResume = async (
    action: "user_input" | "counselor_evidence" | "counselor_signoff",
    payload: Record<string, unknown>,
  ) => {
    if (!selectedRun) return;
    setBusy(true);
    setErrorMsg(null);
    setActionMsg(null);
    try {
      const res = await resumeRun(selectedRun.run_id, {
        action,
        expected_version: selectedRun.version,
        wait_token: action === "user_input" ? selectedRun.pending_wait?.wait_token ?? null : null,
        payload,
        actor: counselorName.trim() || "counselor",
      });
      setSelectedRun(res.state);
      setAllowedActions(res.allowed_actions);
      const hist = await getRunEventsHistory(selectedRun.run_id);
      setEvents(hist.events);
      await refreshSidebar();
      setActionMsg(`动作 ${action} 已入账（当前状态：${res.state.status} · v${res.state.version}）`);
      if (action === "counselor_evidence") setEvClaim("");
      if (action === "user_input") setSupplementRank("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setErrorMsg("CAS 乐观锁冲突（409）：Run 状态已被更新，已刷新最新状态。");
        await loadRunDetail(selectedRun.run_id);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "提交动作失败");
      }
    } finally {
      setBusy(false);
    }
  };

  const handleTestExport = async () => {
    if (!selectedRun) return;
    setErrorMsg(null);
    setActionMsg(null);
    try {
      const res = await exportDeliverable(selectedRun.run_id);
      setActionMsg(
        `交付门禁放行（200）：${res.watermark} · manifest=${res.manifest?.manifest_hash.slice(0, 12)}`,
      );
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setErrorMsg(`交付门禁拦截（403）：${err.detail}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "导出校验失败");
      }
    }
  };

  const gates = evalSummary?.promotion_gates;
  const microbench = gates?.harness_microbench as Record<string, Record<string, unknown>> | undefined;
  const rollingBaselines = evalSummary?.walkforward_calibration?.rolling_origin_baselines ?? null;

  const activeBaselineRows: RollingOriginMethodMap | null = (() => {
    if (!rollingBaselines) return null;
    if (baselineSplit === "overall") return rollingBaselines.overall;
    if (baselineSplit === "pre_2025_fit_summary") return rollingBaselines.pre_2025_fit_summary ?? rollingBaselines.overall;
    if (baselineSplit === "heldout_2025_summary") return rollingBaselines.heldout_2025_summary ?? rollingBaselines.overall;
    if (baselineSplit.startsWith("subject25:") && rollingBaselines.heldout_2025_by_subject) {
      const subjKey = baselineSplit.slice("subject25:".length);
      return rollingBaselines.heldout_2025_by_subject[subjKey] ?? rollingBaselines.overall;
    }
    if (baselineSplit.startsWith("slice:") && rollingBaselines.by_slice) {
      const sliceKey = baselineSplit.slice("slice:".length);
      return rollingBaselines.by_slice[sliceKey] ?? rollingBaselines.overall;
    }
    return rollingBaselines.overall;
  })();

  const selectedRepairHistory: RepairAttemptRecord[] = selectedRun?.repair_history ?? [];
  const selectedStressSummary = selectedRun?.autonomous_stress_summary ?? null;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-base font-semibold text-slate-900">
                咨询师复核与 Harness 审计控制台
              </h1>
              <LlmStatusPill health={health} onHealthChange={setHealth} />
            </div>
            {health && (
              <p className="text-xs text-slate-500">
                后端 {health.version} · 省份适配器 `{health.province}` · LLM{" "}
                {health.llm_configured ? "已配置" : "离线确定性/回退模式"} · VCR `{health.vcr_mode}`
              </p>
            )}
          </div>
          <nav className="flex items-center gap-2 text-sm">
            <button
              type="button"
              onClick={() => setActiveTab("audit")}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
                activeTab === "audit" ? "bg-slate-900 text-white" : "border border-slate-300 bg-white text-slate-700"
              }`}
            >
              运行审计与签发
            </button>
            <button
              type="button"
              onClick={() => setActiveTab("eval")}
              className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
                activeTab === "eval" ? "bg-slate-900 text-white" : "border border-slate-300 bg-white text-slate-700"
              }`}
            >
              评测与 4 大晋级门禁
            </button>
            <Link
              to={selectedRun ? `/runs/${selectedRun.run_id}` : "/"}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
            >
              志愿规划
            </Link>
            <Link
              to={selectedRun ? `/sandbox/${selectedRun.run_id}` : "/sandbox"}
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-100"
            >
              博弈沙盘
            </Link>
            <Link
              to="/research"
              className="rounded-md border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-medium text-sky-800 hover:bg-sky-100"
            >
              深度调研
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 space-y-4">
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">{errorMsg}</div>
        )}
        {actionMsg && (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
            {actionMsg}
          </div>
        )}

        {activeTab === "eval" ? (
          <div className="space-y-6">
            {!evalSummary?.available ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
                尚未检测到 `promotion_gate_summary.json` / `eval_228_v2_summary.json`。
              </div>
            ) : (
              <>
                {/* 4 Promotion Gates */}
                {gates && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
                    <div className="flex items-center justify-between">
                      <h2 className="text-sm font-semibold text-slate-900">外环 4 大晋级门禁状态</h2>
                      <span
                        className={`rounded-full px-3 py-1 text-xs font-semibold ${
                          gates.all_gates_passed
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-rose-100 text-rose-800"
                        }`}
                      >
                        {gates.all_gates_passed ? "ALL 4 GATES PASSED" : "BLOCKED"}
                      </span>
                    </div>
                    <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                      {[
                        { title: "Gate 1 · 真实考生场景 (盘锦204 / 620避广州)", data: gates.gate1_real_student_scenarios },
                        { title: "Gate 2 · 17席vs1席单调性与预算敏感度", data: gates.gate2_monotonicity_and_quality },
                        { title: "Gate 3 · 228例历史基准 + Harness微基准", data: gates.gate3_228_and_harness_benchmark },
                        { title: "Gate 4 · 51行折叠/HITL续跑/SHA256防篡改/签名门禁", data: gates.gate4_engineering_and_safety_invariants },
                      ].map((g) => (
                        <div key={g.title} className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs space-y-2">
                          <div className="flex items-center justify-between font-semibold text-slate-800">
                            <span>{g.title}</span>
                            {g.data.passed ? (
                              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                            ) : (
                              <XCircle className="h-4 w-4 text-rose-600" />
                            )}
                          </div>
                          <pre className="overflow-x-auto rounded bg-white p-2 text-[11px] text-slate-700 border border-slate-100">
                            {JSON.stringify(g.data, null, 2)}
                          </pre>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Walk-Forward Point-in-Time Calibration Card */}
                {evalSummary.walkforward_calibration && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="text-sm font-semibold text-slate-900">
                        金融级 Walk-Forward 分布校准与 Oracle 遗憾值（{evalSummary.walkforward_calibration.cases} 例 /{" "}
                        {evalSummary.walkforward_calibration.evaluated_group_pairs} 组对）
                      </h2>
                      <span className="font-mono text-xs text-slate-500">Point-in-Time Zero-Leakage Eval</span>
                    </div>
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-5 text-xs">
                      <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="text-slate-500">80% / 90% 区间覆盖率</div>
                        <div className="mt-1 font-mono text-base font-bold text-emerald-700">
                          {(evalSummary.walkforward_calibration.interval_coverage_80pct * 100).toFixed(1)}% /{" "}
                          {(evalSummary.walkforward_calibration.interval_coverage_90pct * 100).toFixed(1)}%
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="text-slate-500">进组 Brier Score</div>
                        <div className="mt-1 font-mono text-base font-bold text-sky-700">
                          {evalSummary.walkforward_calibration.brier_score.toFixed(4)}
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="text-slate-500">10-bin ECE 校准误差</div>
                        <div className="mt-1 font-mono text-base font-bold text-slate-900">
                          {evalSummary.walkforward_calibration.ece_10bin.toFixed(4)}
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="text-slate-500">Pinball Loss (P10/P50/P90)</div>
                        <div className="mt-1 font-mono text-xs font-semibold text-slate-800">
                          {Math.round(evalSummary.walkforward_calibration.pinball_loss_p10)} /{" "}
                          {Math.round(evalSummary.walkforward_calibration.pinball_loss_p50_mae)} /{" "}
                          {Math.round(evalSummary.walkforward_calibration.pinball_loss_p90)}
                        </div>
                      </div>
                      <div className="rounded-lg border border-slate-100 bg-slate-50 p-3">
                        <div className="text-slate-500">均值 Oracle Regret</div>
                        <div className="mt-1 font-mono text-base font-bold text-amber-700">
                          {evalSummary.walkforward_calibration.oracle_regret_mean.toFixed(4)}
                        </div>
                      </div>
                    </div>

                    {/* 4-Method Rolling-Origin Baselines Table */}
                    {rollingBaselines && activeBaselineRows && (
                      <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-4 space-y-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <h3 className="text-xs font-semibold text-slate-900">
                              Rolling-Origin 因果跨年四基线对照（{rollingBaselines.total_pairs} 对 · 拟合{" "}
                              {rollingBaselines.fit_years.join("/")} · 评测 {rollingBaselines.eval_years.join("/")}）
                            </h3>
                            {rollingBaselines.lineage_policy && (
                              <p className="text-[11px] text-slate-500 mt-0.5">{rollingBaselines.lineage_policy}</p>
                            )}
                          </div>
                          <div className="flex flex-wrap gap-1 text-[11px]">
                            {[
                              ...(rollingBaselines.heldout_2025_summary
                                ? [{ key: "heldout_2025_summary", label: "2025留出测试" }]
                                : []),
                              ...(rollingBaselines.heldout_2025_by_subject?.["物理"]
                                ? [{ key: "subject25:物理", label: "2025物理" }]
                                : []),
                              ...(rollingBaselines.heldout_2025_by_subject?.["历史"]
                                ? [{ key: "subject25:历史", label: "2025历史" }]
                                : []),
                              { key: "overall", label: "全样本" },
                              ...(rollingBaselines.pre_2025_fit_summary
                                ? [{ key: "pre_2025_fit_summary", label: "2022-24拟合" }]
                                : []),
                              ...(rollingBaselines.by_slice?.["1yr"]
                                ? [{ key: "slice:1yr", label: "1年短史" }]
                                : []),
                              ...(rollingBaselines.by_slice?.["2+yr"]
                                ? [{ key: "slice:2+yr", label: "2+年长史" }]
                                : []),
                              ...(rollingBaselines.by_slice?.regime_break
                                ? [{ key: "slice:regime_break", label: "谱系断裂" }]
                                : []),
                              ...(rollingBaselines.by_slice?.stable
                                ? [{ key: "slice:stable", label: "平稳组" }]
                                : []),
                            ].map((opt) => (
                              <button
                                key={opt.key}
                                type="button"
                                onClick={() => setBaselineSplit(opt.key)}
                                className={`rounded border px-2 py-0.5 font-medium transition ${
                                  baselineSplit === opt.key
                                    ? "border-slate-900 bg-slate-900 text-white"
                                    : "border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                                }`}
                              >
                                {opt.label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="overflow-x-auto">
                          <table className="w-full text-left text-xs border-collapse">
                            <thead>
                              <tr className="border-b border-slate-200 text-[11px] text-slate-500">
                                <th className="py-1.5 pr-3">基线方法</th>
                                <th className="py-1.5 px-2">样本数 n</th>
                                <th className="py-1.5 px-2">P50 MAE</th>
                                <th className="py-1.5 px-2">对去年胜率</th>
                                <th className="py-1.5 px-2">Pinball (P10 / P50 / P90)</th>
                                <th className="py-1.5 px-2">80% 覆盖率</th>
                                <th className="py-1.5 px-2">90% 覆盖率</th>
                                <th className="py-1.5 pl-2">80% 均宽</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                              {BASELINE_METHOD_ORDER.filter((m) => Boolean(activeBaselineRows[m])).map((methodKey) => {
                                const row = activeBaselineRows[methodKey];
                                const isOurs = methodKey === "quant_engine_calibrated";
                                return (
                                  <tr key={methodKey} className={isOurs ? "bg-sky-50/80 font-semibold" : "bg-white"}>
                                    <td className="py-2 pr-3 font-sans text-slate-900">
                                      {BASELINE_METHOD_LABELS[methodKey] ?? methodKey}
                                    </td>
                                    <td className="py-2 px-2">{row.n}</td>
                                    <td className="py-2 px-2">{formatEvalNum(row.p50_mae, 1)}</td>
                                    <td className={`py-2 px-2 ${isOurs ? "text-sky-700" : ""}`}>
                                      {formatEvalPct(row.win_rate_vs_last_year)}
                                    </td>
                                    <td className="py-2 px-2">
                                      {formatEvalNum(row.pinball_p10, 1)} / {formatEvalNum(row.pinball_p50, 1)} /{" "}
                                      {formatEvalNum(row.pinball_p90, 1)}
                                    </td>
                                    <td className={`py-2 px-2 ${isOurs ? "text-emerald-700" : ""}`}>
                                      {formatEvalPct(row.interval_coverage_80pct)}
                                    </td>
                                    <td className={`py-2 px-2 ${isOurs ? "text-emerald-700" : ""}`}>
                                      {formatEvalPct(row.interval_coverage_90pct)}
                                    </td>
                                    <td className="py-2 pl-2">{formatEvalNum(row.mean_interval_width_80pct, 1)}</td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                        {rollingBaselines.baseline_interval_note && (
                          <p className="text-[11px] text-slate-500">{rollingBaselines.baseline_interval_note}</p>
                        )}
                        {rollingBaselines.lineage_coverage?.heldout_2025 && (
                          <div className="rounded-md border border-slate-200 bg-white px-3 py-2 text-[11px] text-slate-700">
                            <span className="font-semibold text-slate-900">谱系覆盖边界：</span>
                            2025 谱系可追溯{" "}
                            <span className="font-mono font-semibold text-slate-900">
                              {rollingBaselines.lineage_coverage.heldout_2025.linked_evaluated_groups} /{" "}
                              {rollingBaselines.lineage_coverage.heldout_2025.total_gt_groups}
                            </span>{" "}
                            组（{formatEvalPct(rollingBaselines.lineage_coverage.heldout_2025.coverage_rate)}
                            ），其余{" "}
                            <span className="font-mono font-semibold">
                              {rollingBaselines.lineage_coverage.heldout_2025.unlinked_new_groups}
                            </span>{" "}
                            个无历史可比新/拆分组走保守宽区间（PROVISIONAL）。
                          </div>
                        )}
                        {rollingBaselines.evaluation_disclosures && (
                          <div className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2.5 text-[11px] text-amber-950 space-y-1">
                            <div className="font-semibold">科研严谨性披露（Method &amp; Evaluation Disclosures）</div>
                            {rollingBaselines.evaluation_disclosures.point_forecast_spec && (
                              <p>• 点估计规格：{rollingBaselines.evaluation_disclosures.point_forecast_spec}</p>
                            )}
                            {rollingBaselines.evaluation_disclosures.proxy_vs_official_basis && (
                              <p>• 基准口径：{rollingBaselines.evaluation_disclosures.proxy_vs_official_basis}</p>
                            )}
                            {rollingBaselines.evaluation_disclosures.unlinked_groups_policy && (
                              <p>• 未关联组策略：{rollingBaselines.evaluation_disclosures.unlinked_groups_policy}</p>
                            )}
                            {rollingBaselines.evaluation_disclosures.test_set_reuse_disclosure && (
                              <p>• 测试集复用边界：{rollingBaselines.evaluation_disclosures.test_set_reuse_disclosure}</p>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}

                {/* 228-case Comparison Table */}
                {evalSummary.eval_228 && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
                    <div>
                      <h2 className="text-sm font-semibold text-slate-900">
                        228 例 2025 冻结历史样本对比（{evalSummary.eval_228.metric_basis}）
                      </h2>
                      <p className="text-xs text-slate-500 mt-0.5">
                        注：真实年份回放属构建期 proxy 验证，不代表未来录取因果收益。
                      </p>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500">
                            <th className="py-2 pr-3">策略变体</th>
                            <th className="py-2 pr-3">进组命中率</th>
                            <th className="py-2 pr-3">已解析 / 未知</th>
                            <th className="py-2 pr-3">已解析首选专业命中</th>
                            <th className="py-2 pr-3">已解析尾档调剂率</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 font-mono">
                          {evalSummary.eval_228.strategies.map((s) => (
                            <tr
                              key={s.variant}
                              className={s.variant === "v2_native_quant" ? "bg-sky-50/70 font-semibold" : ""}
                            >
                              <td className="py-2 pr-3 font-sans">{s.variant}</td>
                              <td className="py-2 pr-3">
                                {s.group_admitted_count}/{s.cases} ({(s.group_admitted_rate * 100).toFixed(1)}%)
                              </td>
                              <td className="py-2 pr-3">
                                {s.major_resolved_count} / {s.major_unknown_count}
                              </td>
                              <td className="py-2 pr-3 text-emerald-700">
                                {s.resolved_preferred_major_hits} ({(s.resolved_preferred_major_hit_rate * 100).toFixed(2)}%)
                              </td>
                              <td className="py-2 pr-3">
                                {s.resolved_tail_assignment_count} ({(s.resolved_tail_assignment_rate * 100).toFixed(2)}%)
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* Full-Catalog 45-Slot Blind Replay + Layer-2 Major Calibration + Unlinked Group Audit */}
                {evalSummary.full_catalog_2025_eval && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h2 className="text-sm font-semibold text-slate-900">
                          2025 广东全库 45 志愿端到端盲测与二层专业线独立校准
                        </h2>
                        <p className="text-xs text-slate-500 mt-0.5">
                          在真实广东 2025 招生目录全量召回 + 10,980 条官方分专业投档线真值上零调参直测
                        </p>
                      </div>
                      <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-700">
                        {evalSummary.full_catalog_2025_eval.policy_version}
                      </span>
                    </div>

                    {/* Part 1: 45-Slot Full-Catalog Replay */}
                    <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-4 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-xs font-semibold text-slate-900">
                          1) 45 志愿广东全库端到端 2025 盲测对照（
                          {evalSummary.full_catalog_2025_eval.full_catalog_45_slot_replay.cases} 个分层考生理化样本）
                        </h3>
                        <span className="font-mono text-[11px] text-slate-500">
                          as_of=2025-06-25 · max_choices=45
                        </span>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs border-collapse">
                          <thead>
                            <tr className="border-b border-slate-200 text-[11px] text-slate-500">
                              <th className="py-1.5 pr-3">策略</th>
                              <th className="py-1.5 px-2">均填充志愿数</th>
                              <th className="py-1.5 px-2">滑档率（越低越好）</th>
                              <th className="py-1.5 px-2">进组率</th>
                              <th className="py-1.5 px-2">已解析首选专业命中</th>
                              <th className="py-1.5 px-2">排斥专业踩雷率</th>
                              <th className="py-1.5 pl-2">中位位次损耗</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                            {(["last_year_greedy_45", "v2_layer1_only_45", "v2_ru_cvar_45"] as const).map((sKey) => {
                              const row = evalSummary.full_catalog_2025_eval?.full_catalog_45_slot_replay.overall[sKey];
                              if (!row) return null;
                              const isFull = sKey === "v2_ru_cvar_45";
                              return (
                                <tr key={sKey} className={isFull ? "bg-sky-50/80 font-semibold" : "bg-white"}>
                                  <td className="py-2 pr-3 font-sans text-slate-900">{sKey}</td>
                                  <td className="py-2 px-2">{formatEvalNum(row.mean_slate_len, 1)}</td>
                                  <td className={`py-2 px-2 ${isFull ? "text-rose-700" : ""}`}>
                                    {formatEvalPct(row.slip_rate)} ({row.slip_count})
                                  </td>
                                  <td className="py-2 px-2">
                                    {row.admitted_count}/{row.cases}
                                  </td>
                                  <td className="py-2 px-2 text-emerald-700">
                                    {formatEvalPct(row.resolved_preferred_major_hit_rate)} ({row.resolved_preferred_major_hits}/
                                    {row.major_resolved_count})
                                  </td>
                                  <td className="py-2 px-2">
                                    {formatEvalPct(row.resolved_excluded_tail_rate)} ({row.resolved_excluded_tail_count})
                                  </td>
                                  <td className="py-2 pl-2">{formatEvalNum(row.median_rank_waste, 0)}</td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* Part 2: Layer-2 Major Calibration */}
                    <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-4 space-y-2.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-xs font-semibold text-slate-900">
                          2) 二层组内专业可达概率独立校准（
                          {evalSummary.full_catalog_2025_eval.layer2_major_calibration.groups_evaluated} 个多专业组 ·{" "}
                          {evalSummary.full_catalog_2025_eval.layer2_major_calibration.overall.n_obs} 条条件样本）
                        </h3>
                        <span className="font-mono text-[11px] text-emerald-700">
                          排斥专业渗入前 6 志愿次数：
                          {
                            evalSummary.full_catalog_2025_eval.layer2_major_calibration.overall.major_order_audit
                              .excluded_leaked_into_top6_count
                          }
                        </span>
                      </div>
                      <div className="overflow-x-auto">
                        <table className="w-full text-left text-xs border-collapse">
                          <thead>
                            <tr className="border-b border-slate-200 text-[11px] text-slate-500">
                              <th className="py-1.5 pr-3">校准分桶</th>
                              <th className="py-1.5 px-2">样本数 n</th>
                              <th className="py-1.5 px-2">实证命中率</th>
                              <th className="py-1.5 px-2">Layer-2 Brier / ECE</th>
                              <th className="py-1.5 px-2">Seat-Share Brier / ECE</th>
                              <th className="py-1.5 pl-2">系统偏差</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                            {[
                              { key: "overall", label: "全部分组 (overall)" },
                              { key: "empirical_major_premium_t4", label: "经验专业溢价 (empirical_major_premium_t4)" },
                              { key: "seat_share_fallback", label: "名额比例回退 (seat_share_fallback)" },
                            ].map(({ key, label }) => {
                              const bucket =
                                key === "overall"
                                  ? evalSummary.full_catalog_2025_eval?.layer2_major_calibration.overall
                                  : evalSummary.full_catalog_2025_eval?.layer2_major_calibration.by_basis[key];
                              if (!bucket) return null;
                              return (
                                <tr key={key} className={key === "empirical_major_premium_t4" ? "bg-sky-50/70 font-semibold" : "bg-white"}>
                                  <td className="py-2 pr-3 font-sans text-slate-900">{label}</td>
                                  <td className="py-2 px-2">{bucket.n_obs}</td>
                                  <td className="py-2 px-2">{formatEvalPct(bucket.empirical_hit_rate)}</td>
                                  <td className="py-2 px-2 text-sky-700">
                                    {formatEvalNum(bucket.layer2_model.brier_score, 4)} /{" "}
                                    {formatEvalNum(bucket.layer2_model.ece_10bin, 4)}
                                  </td>
                                  <td className="py-2 px-2">
                                    {formatEvalNum(bucket.naive_seat_share_baseline.brier_score, 4)} /{" "}
                                    {formatEvalNum(bucket.naive_seat_share_baseline.ece_10bin, 4)}
                                  </td>
                                  <td className="py-2 pl-2">
                                    {bucket.layer2_model.calibration_bias != null
                                      ? `${bucket.layer2_model.calibration_bias >= 0 ? "+" : ""}${bucket.layer2_model.calibration_bias.toFixed(4)}`
                                      : "—"}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    </div>

                    {/* Part 3: Unlinked New/Split Groups Audit */}
                    <div className="rounded-lg border border-amber-200 bg-amber-50/60 px-4 py-3 text-xs text-amber-950 space-y-1.5">
                      <div className="font-semibold">
                        3) 43.5% 无历史新/拆分组盲区审计（
                        {evalSummary.full_catalog_2025_eval.unlinked_groups_audit.unlinked_groups} /{" "}
                        {evalSummary.full_catalog_2025_eval.unlinked_groups_audit.total_2025_gt_groups} 组）
                      </div>
                      <p>
                        • Path-B 召回漏斗：2025 计划表内可对应上的{" "}
                        <span className="font-mono font-semibold">
                          {evalSummary.full_catalog_2025_eval.unlinked_groups_audit.unlinked_in_2025_plan}
                        </span>{" "}
                        个无历史组中，有{" "}
                        <span className="font-mono font-semibold text-rose-700">
                          {evalSummary.full_catalog_2025_eval.unlinked_groups_audit.unlinked_missing_2024_col_dropped_by_path_b}
                        </span>{" "}
                        组（
                        {formatEvalPct(
                          evalSummary.full_catalog_2025_eval.unlinked_groups_audit.unlinked_missing_2024_col_rate_in_plan,
                        )}
                        ）因 2024 位次列为空而被常规位次窗跳过。
                      </p>
                      <p>
                        • 同校跨组可锚定基线：其中{" "}
                        <span className="font-mono font-semibold">
                          {evalSummary.full_catalog_2025_eval.unlinked_groups_audit.school_has_pre2025_history_count}
                        </span>{" "}
                        组（
                        {formatEvalPct(
                          evalSummary.full_catalog_2025_eval.unlinked_groups_audit.school_history_coverage_rate,
                        )}
                        ）所属院校在同科类有 2025 前历史，零拟合同校中位锚点（zero-fit school median）P50 MAE ={" "}
                        <span className="font-mono font-semibold">
                          {formatEvalNum(
                            evalSummary.full_catalog_2025_eval.unlinked_groups_audit.zero_fit_school_median_proxy.overall
                              ?.p50_mae,
                            1,
                          )}
                        </span>
                        、MdAE ={" "}
                        <span className="font-mono font-semibold">
                          {formatEvalNum(
                            evalSummary.full_catalog_2025_eval.unlinked_groups_audit.zero_fit_school_median_proxy.overall
                              ?.mdae,
                            0,
                          )}
                        </span>
                        、MAPE ={" "}
                        <span className="font-mono font-semibold">
                          {formatEvalPct(
                            evalSummary.full_catalog_2025_eval.unlinked_groups_audit.zero_fit_school_median_proxy.overall
                              ?.mape,
                          )}
                        </span>
                        。
                      </p>
                      {evalSummary.full_catalog_2025_eval.evaluation_disclosures?.replay_profile_basis && (
                        <p className="text-[11px] text-amber-900">
                          • 样本披露：{evalSummary.full_catalog_2025_eval.evaluation_disclosures.replay_profile_basis}
                        </p>
                      )}
                    </div>
                  </div>
                )}

                {evalSummary.market_sim_backtest && (
                  <div className="rounded-xl border border-amber-200 bg-white p-5 shadow-xs space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h2 className="text-sm font-semibold text-slate-900">
                        局部万人平行志愿撮合 vs 静态蒙特卡洛回测对比（228 例 · 关键相变切片对照）
                      </h2>
                      <span className="rounded bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-900">
                        {evalSummary.market_sim_backtest.critical_slice_pairs} / {evalSummary.market_sim_backtest.total_pairs} 关键相变对
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 leading-relaxed">
                      {evalSummary.market_sim_backtest.audit_summary}
                    </p>
                    <div className="grid gap-4 md:grid-cols-2 text-xs">
                      <div className="rounded-lg border border-slate-200 p-3">
                        <div className="mb-2 font-semibold text-slate-800">全量 1674 样本表现</div>
                        <table className="w-full text-left">
                          <thead className="border-b border-slate-200 text-[11px] text-slate-500">
                            <tr>
                              <th className="py-1">策略</th>
                              <th className="py-1">P50 MAE</th>
                              <th className="py-1">80% 覆盖</th>
                              <th className="py-1">ECE</th>
                              <th className="py-1">额外耗时</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                            {Object.entries(evalSummary.market_sim_backtest.strategies).map(([name, m]) => (
                              <tr
                                key={name}
                                className={
                                  name === "event_driven_equilibrium"
                                    ? "bg-emerald-50/70 font-semibold"
                                    : name === "event_driven_hybrid"
                                      ? "bg-amber-50/70 font-semibold"
                                      : ""
                                }
                              >
                                <td className="py-1.5 font-sans">{name}</td>
                                <td className="py-1.5">{m.pinball_loss_p50_mae}</td>
                                <td className="py-1.5">{(m.interval_coverage_80pct * 100).toFixed(2)}%</td>
                                <td className="py-1.5">{m.ece_10bin}</td>
                                <td className="py-1.5">{m.avg_extra_runtime_ms_per_case}ms</td>
                              </tr>
                            ))}
                            {evalSummary.market_sim_backtest.event_driven_equilibrium &&
                              !("event_driven_equilibrium" in evalSummary.market_sim_backtest.strategies) && (
                                <tr className="bg-emerald-50/70 font-semibold">
                                  <td className="py-1.5 font-sans">event_driven_equilibrium</td>
                                  <td className="py-1.5">
                                    {evalSummary.market_sim_backtest.event_driven_equilibrium.pinball_loss_p50_mae}
                                  </td>
                                  <td className="py-1.5">
                                    {(
                                      evalSummary.market_sim_backtest.event_driven_equilibrium
                                        .interval_coverage_80pct * 100
                                    ).toFixed(2)}
                                    %
                                  </td>
                                  <td className="py-1.5">
                                    {evalSummary.market_sim_backtest.event_driven_equilibrium.ece_10bin}
                                  </td>
                                  <td className="py-1.5">
                                    {evalSummary.market_sim_backtest.event_driven_equilibrium.avg_extra_runtime_ms_per_case}
                                    ms
                                  </td>
                                </tr>
                              )}
                          </tbody>
                        </table>
                      </div>
                      <div className="rounded-lg border border-amber-200 bg-amber-50/20 p-3">
                        <div className="mb-2 font-semibold text-amber-900">
                          关键相变切片（{evalSummary.market_sim_backtest.critical_slice_pairs} 对）
                        </div>
                        <table className="w-full text-left">
                          <thead className="border-b border-amber-200 text-[11px] text-slate-500">
                            <tr>
                              <th className="py-1">策略</th>
                              <th className="py-1">P10 Loss</th>
                              <th className="py-1">P50 MAE</th>
                              <th className="py-1">80% 覆盖</th>
                              <th className="py-1">ECE</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-amber-100 font-mono text-[11px]">
                            {Object.entries(evalSummary.market_sim_backtest.critical_slice_strategies).map(([name, m]) => (
                              <tr
                                key={name}
                                className={
                                  name === "event_driven_equilibrium"
                                    ? "bg-emerald-50/80 font-semibold"
                                    : name === "event_driven_hybrid"
                                      ? "bg-amber-100/60 font-semibold"
                                      : ""
                                }
                              >
                                <td className="py-1.5 font-sans">{name}</td>
                                <td className="py-1.5">{m.pinball_loss_p10}</td>
                                <td className="py-1.5">{m.pinball_loss_p50_mae}</td>
                                <td className="py-1.5">{(m.interval_coverage_80pct * 100).toFixed(2)}%</td>
                                <td className="py-1.5">{m.ece_10bin}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  </div>
                )}

                {microbench && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs text-xs">
                    <h2 className="text-sm font-semibold text-slate-900 mb-2">Harness 微基准（VoI / 隔离 / 幻觉拦截 / VCR）</h2>
                    <pre className="overflow-x-auto rounded bg-slate-50 p-3 text-[11px] text-slate-700">
                      {JSON.stringify(microbench, null, 2)}
                    </pre>
                  </div>
                )}
              </>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Run List Sidebar */}
            <aside className="lg:col-span-4 space-y-3">
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-sm font-semibold text-slate-900">历史运行账本 ({runs.length})</h2>
                  <button
                    type="button"
                    onClick={() => void refreshSidebar()}
                    className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-xs hover:bg-slate-50"
                  >
                    <RefreshCw className="h-3 w-3" />
                    刷新
                  </button>
                </div>
                <div className="max-h-[640px] overflow-y-auto space-y-2">
                  {runs.map((r) => (
                    <button
                      key={r.run_id}
                      type="button"
                      onClick={() => navigate(`/console/runs/${r.run_id}`)}
                      className={`w-full rounded-lg border p-3 text-left text-xs transition ${
                        selectedRun?.run_id === r.run_id
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-200 bg-slate-50 hover:bg-slate-100"
                      }`}
                    >
                      <div className="flex items-center justify-between font-mono">
                        <span className="truncate font-semibold">{r.run_id}</span>
                        <span>v{r.version}</span>
                      </div>
                      <div className="mt-1 flex items-center justify-between opacity-85">
                        <span>
                          {r.province || "广东"} · {r.subject_group || "-"} · 位次 {r.rank ?? "缺失"}
                        </span>
                        <span>{r.status}</span>
                      </div>
                    </button>
                  ))}
                  {runs.length === 0 && (
                    <div className="py-8 text-center text-xs text-slate-400">暂无运行记录，请先在学生门户发起规划。</div>
                  )}
                </div>
              </div>
            </aside>

            {/* Run Inspector */}
            <section className="lg:col-span-8 space-y-4">
              {!selectedRun ? (
                <div className="rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center text-sm text-slate-500">
                  请从左侧选择一个 Run 查看三智能体审计详情与签发状态。
                </div>
              ) : (
                <>
                  {/* Replay & Status Card */}
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-sm font-semibold">{selectedRun.run_id}</span>
                          <span className="rounded-full bg-slate-900 px-2.5 py-0.5 text-xs font-semibold text-white">
                            {selectedRun.status}
                          </span>
                          {selectedRun.requires_resignoff && (
                            <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
                              签发已失效 · 需重签
                            </span>
                          )}
                        </div>
                        <div className="mt-1 font-mono text-[11px] text-slate-500">
                          persisted_hash={selectedRun.state_hash} · allowed_actions=[{allowedActions.join(", ")}]
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          disabled={busy}
                          onClick={handleReplayVerify}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-sky-300 bg-sky-50 px-3 py-1.5 text-xs font-semibold text-sky-800 hover:bg-sky-100"
                        >
                          <ShieldCheck className="h-4 w-4" />
                          SHA256 重放校验
                        </button>
                        <button
                          type="button"
                          onClick={handleTestExport}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                        >
                          <Lock className="h-3.5 w-3.5" />
                          校验交付门禁
                        </button>
                      </div>
                    </div>

                    {replayRes && (
                      <div
                        className={`rounded-lg border p-3 text-xs font-mono ${
                          replayRes.verified
                            ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                            : "border-rose-300 bg-rose-50 text-rose-900"
                        }`}
                      >
                        verified={String(replayRes.verified)} · chain_valid={String(replayRes.chain_valid)} · events=
                        {replayRes.event_count} · replayed_hash={replayRes.replayed_state_hash}
                        {replayRes.mismatches.length > 0 && (
                          <div className="mt-1 font-semibold">mismatches: {replayRes.mismatches.join("; ")}</div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Interactive Counselor Actions */}
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-4">
                    <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                      <FileSignature className="h-4 w-4 text-sky-600" />
                      咨询师复核、补证与签署（CAS Optimistic Lock v{selectedRun.version}）
                    </h2>

                    {selectedRun.status === "WAITING_USER_INPUT" && (
                      <div className="flex flex-wrap items-end gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs">
                        <label>
                          <span className="text-slate-700">代录考生排位</span>
                          <input
                            type="number"
                            value={supplementRank}
                            onChange={(e) => setSupplementRank(e.target.value)}
                            placeholder="如 12000"
                            className="ml-2 w-32 rounded border border-slate-300 bg-white px-2 py-1"
                          />
                        </label>
                        <button
                          type="button"
                          disabled={busy || !supplementRank.trim()}
                          onClick={() =>
                            void handleCounselorResume("user_input", { rank: Number(supplementRank.trim()) })
                          }
                          className="rounded bg-amber-600 px-3 py-1 font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                        >
                          提交补全并恢复运行
                        </button>
                      </div>
                    )}

                    {/* Append Evidence Card */}
                    {allowedActions.includes("submit_counselor_evidence") && (
                      <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 space-y-2 text-xs">
                        <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                          <PlusCircle className="h-3.5 w-3.5 text-sky-600" />
                          <span>补录核验证据（若此前已签发，提交后将自动使旧签名失效）</span>
                        </div>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          <input
                            value={evUnitId}
                            onChange={(e) => setEvUnitId(e.target.value)}
                            placeholder="unit_id (如 GD-19141-204)"
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          />
                          <select
                            value={evKind}
                            onChange={(e) =>
                              setEvKind(
                                e.target.value as
                                  | "hard_constraint"
                                  | "regime_change"
                                  | "anchor_backfill"
                                  | "counter_evidence",
                              )
                            }
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          >
                            <option value="hard_constraint">hard_constraint (硬性限制)</option>
                            <option value="counter_evidence">counter_evidence (调剂反证)</option>
                            <option value="regime_change">regime_change (谱系变动)</option>
                            <option value="anchor_backfill">anchor_backfill (专业线锚点)</option>
                          </select>
                          <input
                            value={evTitle}
                            onChange={(e) => setEvTitle(e.target.value)}
                            placeholder="来源标题"
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          />
                        </div>
                        <div className="flex gap-2">
                          <input
                            value={evClaim}
                            onChange={(e) => setEvClaim(e.target.value)}
                            placeholder="证据结论摘要（例：核对2026章程，药学不招色盲色弱）"
                            className="flex-1 rounded border border-slate-300 bg-white px-2 py-1"
                          />
                          <button
                            type="button"
                            disabled={busy || !evUnitId.trim() || !evClaim.trim()}
                            onClick={() =>
                              void handleCounselorResume("counselor_evidence", {
                                card_id: `ev_${Date.now()}`,
                                unit_id: evUnitId.trim(),
                                kind: evKind,
                                claim: evClaim.trim(),
                                source_title: evTitle.trim() || "咨询师人工核验",
                                source_type: "counselor_entry",
                                verified_by: counselorName.trim() || "counselor",
                                status: "admitted",
                              })
                            }
                            className="rounded bg-slate-800 px-3 py-1 font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
                          >
                            入账证据并重审计
                          </button>
                        </div>
                      </div>
                    )}

                    {/* Signoff Panel */}
                    {allowedActions.includes("submit_counselor_signoff") && (
                      <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 space-y-2 text-xs">
                        <div className="font-semibold text-emerald-900">咨询师最终签署（绑定 DeliveryManifest）</div>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                          <input
                            value={counselorName}
                            onChange={(e) => setCounselorName(e.target.value)}
                            placeholder="咨询师姓名"
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          />
                          <select
                            value={signoffDecision}
                            onChange={(e) =>
                              setSignoffDecision(e.target.value as "approved" | "rejected" | "needs_evidence")
                            }
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          >
                            <option value="approved">approved (准予交付)</option>
                            <option value="needs_evidence">needs_evidence (需补证)</option>
                            <option value="rejected">rejected (驳回)</option>
                          </select>
                          <input
                            value={signoffNote}
                            onChange={(e) => setSignoffNote(e.target.value)}
                            placeholder="复核意见"
                            className="rounded border border-slate-300 bg-white px-2 py-1"
                          />
                        </div>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            void handleCounselorResume("counselor_signoff", {
                              decision: signoffDecision,
                              note: signoffNote,
                            })
                          }
                          className="rounded bg-emerald-600 px-4 py-1.5 font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          签署并解锁家庭交付
                        </button>
                      </div>
                    )}
                  </div>

                  {/* PlanAuditor 4-Dimension Check & Manifest */}
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs text-xs space-y-2">
                      <h3 className="flex items-center gap-1.5 font-semibold text-slate-900">
                        <Activity className="h-4 w-4 text-sky-600" />
                        <span>PlanAuditor 四维独立审计 ({selectedRun.audit_report?.verdict ?? "-"})</span>
                      </h3>
                      {(selectedRun.audit_report?.dimensions ?? []).map((d) => (
                        <div key={d.dimension} className="rounded border border-slate-100 bg-slate-50 p-2">
                          <div className="flex items-center justify-between font-mono font-semibold">
                            <span>{d.dimension}</span>
                            <span className={d.passed ? "text-emerald-700" : "text-rose-700"}>
                              {d.passed ? "PASS" : "FAIL"}
                            </span>
                          </div>
                          <div className="mt-0.5 text-slate-600">{d.detail}</div>
                        </div>
                      ))}
                    </div>

                    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs text-xs space-y-2">
                      <h3 className="flex items-center gap-1.5 font-semibold text-slate-900">
                        <Layers className="h-4 w-4 text-sky-600" />
                        <span>DeliveryManifest 与三智能体 Trace</span>
                      </h3>
                      {selectedRun.manifest && (
                        <pre className="overflow-x-auto rounded bg-slate-50 p-2 text-[11px] font-mono text-slate-700">
                          {JSON.stringify(selectedRun.manifest, null, 2)}
                        </pre>
                      )}
                      <div className="max-h-40 overflow-y-auto space-y-1">
                        {selectedRun.agent_traces.map((tr, i) => (
                          <div key={i} className="rounded bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                            {JSON.stringify(tr)}
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* Autonomous Stress Summary & Repair History Audit */}
                  {(selectedStressSummary || selectedRepairHistory.length > 0) && (
                    <div className="rounded-xl border border-indigo-200 bg-white p-4 shadow-xs text-xs space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="flex items-center gap-1.5 font-semibold text-slate-900">
                          <ShieldCheck className="h-4 w-4 text-indigo-600" />
                          <span>自主攻防压力测试摘要与帕累托自修复审计记录</span>
                        </h3>
                        <span className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 font-mono text-[11px] text-indigo-800">
                          {selectedRepairHistory.length} 轮尝试 ·{" "}
                          {selectedRepairHistory.filter((r) => r.committed).length} 次采纳
                        </span>
                      </div>

                      {selectedStressSummary && Object.keys(selectedStressSummary).length > 0 && (
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                          {Object.entries(selectedStressSummary).map(([k, v]) => (
                            <div key={k} className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1.5">
                              <div className="text-[10px] text-slate-500 truncate" title={k}>
                                {k}
                              </div>
                              <div className="mt-0.5 font-mono text-[11px] font-semibold text-slate-800 break-words">
                                {typeof v === "object" && v !== null ? JSON.stringify(v) : String(v ?? "—")}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      {selectedRepairHistory.length > 0 && (
                        <div className="space-y-2">
                          {selectedRepairHistory.map((rec) => (
                            <div
                              key={`${rec.proposal_id}-${rec.repair_round}`}
                              className="rounded-lg border border-slate-200 bg-slate-50/60 p-3 space-y-1.5"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="flex flex-wrap items-center gap-2 font-mono">
                                  <span className="font-bold text-slate-800">Round #{rec.repair_round}</span>
                                  <span className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px]">
                                    {rec.strategy}
                                  </span>
                                  <span className="text-[10px] text-slate-400">{rec.proposal_id}</span>
                                </div>
                                <span
                                  className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${
                                    rec.committed
                                      ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                      : rec.accepted
                                        ? "border-sky-200 bg-sky-50 text-sky-800"
                                        : "border-rose-200 bg-rose-50 text-rose-700"
                                  }`}
                                >
                                  {rec.committed ? "已采纳并提交" : rec.accepted ? "通过验证未提交" : "已驳回"}
                                </span>
                              </div>
                              <div className="text-slate-700">{rec.rationale}</div>
                              {rec.rejection_reason && (
                                <div className="text-[11px] text-rose-700">驳回原因：{rec.rejection_reason}</div>
                              )}
                              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 font-mono text-[11px]">
                                <div className="rounded border border-slate-200 bg-white px-2 py-1 text-slate-600">
                                  before: {JSON.stringify(rec.before_metrics)}
                                </div>
                                <div className="rounded border border-slate-200 bg-white px-2 py-1 text-slate-900">
                                  after: {JSON.stringify(rec.after_metrics)}
                                </div>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {/* Full Event Ledger */}
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs text-xs">
                    <h3 className="mb-2 font-semibold text-slate-900">完整事件日志（{events.length} 条）</h3>
                    <div className="max-h-60 overflow-y-auto divide-y divide-slate-100 font-mono">
                      {events.map((ev) => (
                        <div key={ev.seq} className="py-1.5 flex flex-wrap items-center justify-between gap-2">
                          <span>
                            #{ev.seq} <b>{ev.event_type}</b> ({ev.mode}) · actor={ev.actor}
                          </span>
                          <span className="text-[11px] text-slate-400">
                            v{ev.version} · {ev.state_hash.slice(0, 12)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
