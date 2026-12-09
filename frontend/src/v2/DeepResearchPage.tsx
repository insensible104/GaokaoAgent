import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  ExternalLink,
  FileSearch,
  Globe,
  Search,
  Sparkles,
  Zap,
} from "lucide-react";
import { getHealth, runDeepResearch } from "./api";
import { LlmStatusPill } from "./LlmStatusPill";
import { VisionIntakeCard } from "./VisionIntakeCard";
import type { DeepResearchResult, HealthResponse, ReasoningMode, VisionExtractResult } from "./types";

const QUICK_TOPICS = [
  {
    label: "大工盘锦 204 组 · 招生章程与保研就业",
    topic: "大连理工大学盘锦校区 204组 数理基础科学 中外合作 转专业 保研 就业与调剂风险",
    institution_name: "大连理工大学(盘锦校区)",
    major_name: "数理基础科学",
  },
  {
    label: "华工 vs 哈工大(深圳) 计算机培养对比",
    topic: "华南理工大学 计算机科学与技术 vs 哈尔滨工业大学(深圳) 计算机 培养方案 保研率与就业",
    institution_name: "哈尔滨工业大学(深圳)",
    major_name: "计算机科学与技术",
  },
  {
    label: "成电沙河格拉斯哥学院 · 学费与深造去向",
    topic: "电子科技大学(沙河校区) 格拉斯哥学院 中外合作 电子信息 学费 全英文授课与保研深造",
    institution_name: "电子科技大学(沙河校区)",
    major_name: "电子信息类",
  },
];

const TIER_BADGE: Record<string, { label: string; cls: string }> = {
  official_edu: { label: "高校官网 / 教育域", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  semi_official: { label: "权威高招平台", cls: "bg-sky-50 text-sky-700 border-sky-200" },
  web_search: { label: "公开网页", cls: "bg-slate-100 text-slate-700 border-slate-200" },
  social_media: { label: "考生/校友社区", cls: "bg-amber-50 text-amber-700 border-amber-200" },
};

export function DeepResearchPage() {
  const navigate = useNavigate();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [topic, setTopic] = useState(QUICK_TOPICS[0].topic);
  const [institution, setInstitution] = useState(QUICK_TOPICS[0].institution_name);
  const [majorName, setMajorName] = useState(QUICK_TOPICS[0].major_name);
  const [maxRounds, setMaxRounds] = useState(2);
  const [reasoningMode, setReasoningMode] = useState<ReasoningMode>("fast");
  const [forceRefresh, setForceRefresh] = useState(false);

  const [loading, setLoading] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [result, setResult] = useState<DeepResearchResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [reviewedCharter, setReviewedCharter] = useState<{
    res: VisionExtractResult;
    editedFields: Record<string, unknown>;
  } | null>(null);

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
    const ctrl = new AbortController();
    getHealth(ctrl.signal)
      .then(setHealth)
      .catch(() => {
        // ignore
      });
    return () => ctrl.abort();
  }, []);

  const handleRun = async () => {
    if (!topic.trim()) return;
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await runDeepResearch({
        topic: topic.trim(),
        institution_name: institution.trim() || null,
        major_name: majorName.trim() || null,
        target_year: 2026,
        max_rounds: maxRounds,
        force_refresh: forceRefresh,
        reasoning_mode: reasoningMode,
      });
      setResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "深度调研请求失败");
    } finally {
      setLoading(false);
    }
  };

  const handleCharterExtractionApply = (
    res: VisionExtractResult,
    editedFields: Record<string, unknown>,
  ) => {
    const inst =
      typeof editedFields.institution_name === "string" ? editedFields.institution_name.trim() : "";
    const major =
      typeof editedFields.major_name === "string" ? editedFields.major_name.trim() : "";
    if (inst) setInstitution(inst);
    if (major) setMajorName(major);

    const topicParts: string[] = [];
    if (inst) topicParts.push(inst);
    if (major) topicParts.push(major);
    if (editedFields.tuition_annual != null && String(editedFields.tuition_annual).trim()) {
      topicParts.push(`学费${editedFields.tuition_annual}元`);
    }
    if (typeof editedFields.foreign_language === "string" && editedFields.foreign_language.trim()) {
      topicParts.push(`外语要求:${editedFields.foreign_language.trim()}`);
    }
    if (Array.isArray(editedFields.charter_restrictions) && editedFields.charter_restrictions.length > 0) {
      topicParts.push(editedFields.charter_restrictions.map((x) => String(x)).join(" "));
    }
    if (typeof editedFields.notes === "string" && editedFields.notes.trim()) {
      topicParts.push(editedFields.notes.trim());
    }
    if (topicParts.length > 0) {
      setTopic(`${topicParts.join(" ")} 2026 招生章程核验`);
    }
    setReviewedCharter({ res, editedFields });
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-sky-600 text-white font-semibold">
              DR
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-semibold text-slate-900">
                  院校专业联网 Deep Research 工作台
                </h1>
                {health && (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium border ${
                      health.search_configured
                        ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                        : "border-amber-300 bg-amber-50 text-amber-700"
                    }`}
                  >
                    {health.search_configured ? "Tavily 实时联网已就绪" : "联网密钥未配置"}
                  </span>
                )}
                <LlmStatusPill health={health} onHealthChange={setHealth} />
              </div>
              <p className="text-xs text-slate-500">
                子问题拆解 → 并发联网检索 → 网页/PDF 原文抓取解析 → 信息密度反思与二轮追搜 → 证据卡归档
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-2 text-xs">
            <Link
              to="/"
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100"
            >
              志愿规划
            </Link>
            <Link
              to="/sandbox"
              className="rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 font-medium text-amber-800 hover:bg-amber-100"
            >
              博弈沙盘
            </Link>
            <Link
              to="/research"
              className="rounded-md bg-slate-900 px-3 py-1.5 font-semibold text-white"
            >
              深度调研
            </Link>
            <Link
              to="/console"
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100"
            >
              审核与评测
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 space-y-6">
        {/* Search Input Box */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
          <div className="flex flex-wrap items-center gap-2">
            <Sparkles className="h-4 w-4 text-sky-600" />
            <span className="text-xs font-medium text-slate-600">常用调研主题：</span>
            {QUICK_TOPICS.map((q) => (
              <button
                key={q.label}
                type="button"
                onClick={() => {
                  setTopic(q.topic);
                  setInstitution(q.institution_name);
                  setMajorName(q.major_name);
                }}
                className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-sky-300 hover:bg-sky-50"
              >
                {q.label}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-12 text-xs">
            <label className="md:col-span-6 block">
              <span className="text-slate-600 font-medium">调研主题 / 目标问题</span>
              <input
                value={topic}
                onChange={(e) => setTopic(e.target.value)}
                placeholder="输入你想联网深挖的院校、专业组、招生章程或就业情况"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </label>
            <label className="md:col-span-2 block">
              <span className="text-slate-600 font-medium">目标高校（选填）</span>
              <input
                value={institution}
                onChange={(e) => setInstitution(e.target.value)}
                placeholder="院校名"
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
              />
            </label>
            <label className="md:col-span-2 block">
              <span className="text-slate-600 font-medium">重点专业（选填）</span>
              <input
                value={majorName}
                onChange={(e) => setMajorName(e.target.value)}
                placeholder="专业名"
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
              />
            </label>
            <label className="md:col-span-2 block">
              <span className="text-slate-600 font-medium">调研轮次</span>
              <select
                value={maxRounds}
                onChange={(e) => setMaxRounds(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm"
              >
                <option value={1}>1 轮快速核验</option>
                <option value={2}>2 轮反思追搜（推荐）</option>
                <option value={3}>3 轮深度追查</option>
              </select>
            </label>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-4">
              <div className="inline-flex items-center gap-1.5 text-xs">
                <span className="font-medium text-slate-600">推理模式：</span>
                <button
                  type="button"
                  onClick={() => setReasoningMode("fast")}
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                    reasoningMode === "fast"
                      ? "border-sky-600 bg-sky-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  fast · 快速直出
                </button>
                <button
                  type="button"
                  onClick={() => setReasoningMode("deep")}
                  className={`rounded-md border px-2.5 py-1 text-[11px] font-medium transition ${
                    reasoningMode === "deep"
                      ? "border-sky-600 bg-sky-600 text-white"
                      : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                  }`}
                >
                  deep · 深度思考
                </button>
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  checked={forceRefresh}
                  onChange={(e) => setForceRefresh(e.target.checked)}
                  className="rounded border-slate-300"
                />
                <span>跳过实体库分层 TTL 缓存（强制实时重搜）</span>
              </label>
            </div>
            <button
              type="button"
              disabled={loading || !topic.trim()}
              onClick={handleRun}
              className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
            >
              <Search className="h-4 w-4" />
              {loading ? `正在分级联网检索与编译事实… (${elapsedSec}s)` : "开始 Deep Research"}
            </button>
          </div>

          {loading && (
            <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
              正在执行多轮拆解、网页抓取与结构化事实编译（已耗时 {elapsedSec}s）
              {health?.llm_is_local && !health?.ollama_warm
                ? " · 若本地大模型处于冷态，首次加载约需 60–90 秒，可在顶部先点击「预热模型」"
                : ""}
            </div>
          )}

          <VisionIntakeCard
            allowedDocTypes={["charter_scan"]}
            compact
            title="上传招生章程 / 专业目录截图辅助提取（人工确认后填入上方主题）"
            contextHint={`${institution} ${majorName}`.trim()}
            onApplyExtraction={handleCharterExtractionApply}
          />

          {reviewedCharter && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/50 p-3.5 text-xs space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-emerald-900">
                  已人工确认的章程候选草稿（已同步至调研输入框，可点击「开始 Deep Research」联网交叉复核）
                </div>
                <button
                  type="button"
                  onClick={() => setReviewedCharter(null)}
                  className="text-[11px] text-slate-500 hover:text-slate-800"
                >
                  收起草稿
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {Object.entries(reviewedCharter.editedFields).map(([k, v]) => (
                  <span
                    key={k}
                    className="rounded border border-emerald-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-800"
                  >
                    {k}: {Array.isArray(v) ? v.join("、") : String(v)}
                  </span>
                ))}
              </div>
              {reviewedCharter.res.draft_evidence_card && (
                <div className="rounded border border-emerald-200 bg-white p-2 text-slate-700">
                  <span className="font-semibold">
                    [{reviewedCharter.res.draft_evidence_card.kind}]
                  </span>{" "}
                  {reviewedCharter.res.draft_evidence_card.claim}
                </div>
              )}
              {reviewedCharter.res.quotes.length > 0 && (
                <div className="text-[11px] text-slate-600">
                  引文：{reviewedCharter.res.quotes.map((q) => `“${q}”`).join("；")}
                </div>
              )}
            </div>
          )}
        </section>

        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">{errorMsg}</div>
        )}

        {result && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left: Pipeline Trace + Compiled Facts + Conflicts + Gaps */}
            <div className="lg:col-span-5 space-y-4">
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-1.5">
                    <Clock className="h-4 w-4 text-sky-600" />
                    <span>执行链路（{result.rounds_executed} 轮）</span>
                  </h2>
                  <div className="flex items-center gap-2">
                    <span className="inline-flex items-center gap-1 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-mono text-slate-700">
                      <Database className="h-3 w-3 text-sky-600" />
                      实体库命中 {result.cache_hits ?? 0} / 检索 {result.cache_misses ?? 0}
                    </span>
                    <span className="font-mono text-xs text-slate-500">
                      {result.search_provider} · {result.llm_mode}
                    </span>
                  </div>
                </div>

                {/* Density Gauge */}
                <div className="space-y-1 text-xs">
                  <div className="flex justify-between text-slate-600">
                    <span>信源信息密度（Information Density）</span>
                    <span className="font-mono font-bold text-slate-900">
                      {(result.information_density * 100).toFixed(0)}%
                    </span>
                  </div>
                  <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className="h-full bg-emerald-500 transition-all"
                      style={{ width: `${Math.round(result.information_density * 100)}%` }}
                    />
                  </div>
                </div>

                {/* Step Logs */}
                <div className="space-y-2 text-xs">
                  {result.steps.map((st, idx) => (
                    <div key={idx} className="rounded-lg border border-slate-100 bg-slate-50 p-2.5">
                      <div className="flex items-center justify-between font-mono text-[11px] text-slate-500">
                        <span>
                          R{st.round_index} · {st.phase.toUpperCase()}
                        </span>
                        <span>{st.duration_ms} ms</span>
                      </div>
                      <div className="mt-1 font-medium text-slate-800">{st.message}</div>
                      {st.queries.length > 0 && (
                        <ul className="mt-1 space-y-0.5 text-[11px] text-slate-500">
                          {st.queries.slice(0, 4).map((q) => (
                            <li key={q} className="truncate">
                              • {q}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
              </div>

              {/* Compiled Typed Facts & Seed-to-Sandbox Shocks */}
              {result.compiled_facts && result.compiled_facts.length > 0 && (
                <div className="rounded-xl border border-emerald-200 bg-white p-4 shadow-xs text-xs space-y-2">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold text-slate-900">
                      Schema-First 可执行编译事实（{result.compiled_facts.length} 项）
                    </h3>
                    <span className="text-[11px] text-slate-400">{result.entity_key}</span>
                  </div>
                  <div className="space-y-1.5">
                    {result.compiled_facts.map((cf, idx) => (
                      <div key={`${cf.field_name}-${idx}`} className="rounded-lg border border-slate-100 bg-slate-50 p-2">
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span className="font-mono font-semibold text-slate-800">
                            {cf.field_name}: {JSON.stringify(cf.value)}
                          </span>
                          <div className="flex flex-wrap items-center gap-1">
                            {cf.extraction_method && (
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                                  cf.extraction_method === "llm_verified"
                                    ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                                    : "border-slate-200 bg-white text-slate-600"
                                }`}
                              >
                                {cf.extraction_method === "llm_verified" ? "LLM引文核验" : "规则抽取"}
                              </span>
                            )}
                            <span className="rounded bg-white border border-slate-200 px-1.5 py-0.5 text-[10px] text-slate-600">
                              {cf.source_tier}{cf.fact_year ? ` · ${cf.fact_year}` : ""}{cf.cached ? " · 缓存" : ""}
                            </span>
                          </div>
                        </div>
                        {cf.quote && <div className="mt-1 text-[11px] text-slate-500">{cf.quote}</div>}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Authority & Temporal Conflicts */}
              {result.fact_conflicts && result.fact_conflicts.length > 0 && (
                <div className="rounded-xl border border-rose-200 bg-rose-50/50 p-4 text-xs space-y-2">
                  <div className="flex items-center gap-1.5 font-semibold text-rose-900">
                    <AlertTriangle className="h-4 w-4 text-rose-600" />
                    <span>权威/时效冲突仲裁（{result.fact_conflicts.length} 项已自动消解）</span>
                  </div>
                  {result.fact_conflicts.map((c, idx) => (
                    <div key={`${c.field_name}-${idx}`} className="rounded border border-rose-200 bg-white p-2 text-slate-700">
                      <div>
                        <b>{c.field_name}</b>：采信 <code>{JSON.stringify(c.winning_value)}</code>（{c.winning_source_tier}/{c.winning_year ?? "-"}）
                        ，否决 <code>{JSON.stringify(c.overridden_value)}</code>（{c.overridden_source_tier}/{c.overridden_year ?? "-"}）
                      </div>
                      <div className="mt-0.5 text-[11px] text-rose-700">{c.reason}</div>
                    </div>
                  ))}
                </div>
              )}

              {/* Seed-to-Sandbox Bridge */}
              {result.suggested_market_shocks && result.suggested_market_shocks.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs space-y-2">
                  <div className="font-semibold text-amber-900">已提取博弈沙盘冲击种子事件</div>
                  <div className="text-slate-700">{result.suggested_market_shocks[0].title}</div>
                  <button
                    type="button"
                    onClick={() =>
                      navigate("/sandbox", { state: { incomingShock: result.suggested_market_shocks?.[0] } })
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                  >
                    <Zap className="h-3.5 w-3.5" />
                    用调研信号一键进入博弈沙盘
                  </button>
                </div>
              )}

              {/* Knowledge Gaps */}
              {result.knowledge_gaps.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs space-y-1.5">
                  <div className="font-semibold text-amber-900">反思检出的待核要点</div>
                  {result.knowledge_gaps.map((g) => (
                    <div key={g} className="text-amber-800">
                      • {g}
                    </div>
                  ))}
                </div>
              )}

              {/* Evidence Cards */}
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-2.5 text-xs">
                <h3 className="font-semibold text-slate-900 flex items-center gap-1.5">
                  <FileSearch className="h-4 w-4 text-sky-600" />
                  <span>抽取证据卡（{result.evidence_cards.length} 张）</span>
                </h3>
                {result.evidence_cards.map((c) => (
                  <div
                    key={c.card_id}
                    className={`rounded-lg border p-2.5 space-y-1 ${
                      c.kind === "counter_evidence"
                        ? "border-amber-200 bg-amber-50/50"
                        : "border-emerald-200 bg-emerald-50/40"
                    }`}
                  >
                    <div className="font-semibold text-slate-900">
                      [{c.kind}] {c.claim}
                    </div>
                    {c.source_excerpt && <p className="text-slate-600 leading-relaxed">{c.source_excerpt}</p>}
                    {c.source_url && (
                      <a
                        href={c.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-sky-700 hover:underline"
                      >
                        <span>{c.source_title}</span>
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Right: Report & Sources */}
            <div className="lg:col-span-7 space-y-4">
              <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
                <div className="mb-3 flex items-center justify-between border-b border-slate-100 pb-2">
                  <span className="text-sm font-semibold text-slate-900 flex items-center gap-1.5">
                    <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                    结构化深度调研报告
                  </span>
                  <span className="font-mono text-[11px] text-slate-400">{result.research_id}</span>
                </div>
                <div className="prose prose-sm max-w-none prose-slate">
                  <ReactMarkdown>{result.report_markdown}</ReactMarkdown>
                </div>
              </div>

              {result.sources.length > 0 && (
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs text-xs space-y-2">
                  <h3 className="font-semibold text-slate-900 flex items-center gap-1.5">
                    <Globe className="h-4 w-4 text-sky-600" />
                    <span>原始检索网页与信源分级（{result.sources.length} 条）</span>
                  </h3>
                  <div className="divide-y divide-slate-100">
                    {result.sources.map((s) => {
                      const badge = TIER_BADGE[s.source_tier] ?? TIER_BADGE.web_search;
                      return (
                        <div key={s.url} className="py-2 space-y-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                              {badge.label}
                            </span>
                            <a
                              href={s.url}
                              target="_blank"
                              rel="noreferrer"
                              className="font-semibold text-sky-700 hover:underline flex items-center gap-1"
                            >
                              <span>{s.title}</span>
                              <ExternalLink className="h-3 w-3" />
                            </a>
                          </div>
                          <p className="text-slate-600 line-clamp-2">{s.fetched_excerpt || s.snippet}</p>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
