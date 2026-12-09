import { useEffect, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Globe,
  MessageSquare,
  Play,
  Scale,
  Send,
  ShieldAlert,
  Sparkles,
  Users,
  Zap,
} from "lucide-react";
import {
  createRun,
  crossExamineMarketPersonas,
  getHealth,
  getRun,
  interviewMarketPersona,
  listRuns,
  runMarketSimulation,
} from "./api";
import { LlmStatusPill } from "./LlmStatusPill";
import type {
  HealthResponse,
  MarketShockEvent,
  MarketSimulationResult,
  PersonaCrossExamResult,
  PersonaInterviewResult,
  ReasoningMode,
  RunMode,
  RunState,
  RunSummaryItem,
  ShockType,
  TimestepSnapshot,
} from "./types";

interface ShockPreset {
  shock_type: ShockType;
  label: string;
  desc: string;
  title: string;
  description: string;
  intensity: number;
  quota_delta_pct: number;
}

const SHOCK_PRESETS: ShockPreset[] = [
  {
    shock_type: "rebound_squeeze",
    label: "大V爆推 / 断档反弹踩踏",
    desc: "模拟去年断档或高性价比校组被攻略刷屏，涌入大量高分段挤兑",
    title: "填报前攻略刷屏：目标高性价比校组突发大年拥挤反弹",
    description: "多个百万粉升学账号点名推荐目标专业组与改码红利组，导致同分段上沿考生提前锁定前序志愿。",
    intensity: 0.72,
    quota_delta_pct: 0.0,
  },
  {
    shock_type: "plan_quota_shock",
    label: "计划缩招 30% 供给冲击",
    desc: "检验核心志愿招生名额大幅缩水时的位次收紧与跨组溢出链条",
    title: "目标专业组突发计划缩招 30% 供给冲击",
    description: "部分核心专业组因转段或拔尖计划分流减少统招名额，原中位次考生被迫向下一档顺延。",
    intensity: 0.65,
    quota_delta_pct: -0.3,
  },
  {
    shock_type: "sector_rotation",
    label: "热门行业板块轮动挤兑",
    desc: "模拟全板块热度集体飙升下的连环跨校拥挤溢出效应",
    title: "计算机/电子信息热门板块集体轮动升温",
    description: "受就业热点影响，跟风盘集中提高同板块多个替代专业组排位，推升关联组投档线。",
    intensity: 0.68,
    quota_delta_pct: 0.0,
  },
  {
    shock_type: "deadline_panic",
    label: "截止前 24h 恐慌求稳踩踏",
    desc: "检验大量中游家长临门保守加码“稳妥保底组”引发的反向踩踏",
    title: "截止前 24 小时家长群集体恐慌保守回撤",
    description: "大量原本可稳录中高分段考生临时下调冲稳期待，重仓挤占后段保底锚点专业组。",
    intensity: 0.75,
    quota_delta_pct: 0.0,
  },
];

const STANCE_BADGE: Record<string, { label: string; cls: string }> = {
  surge_in: { label: "跟风涌入", cls: "bg-rose-50 text-rose-700 border-rose-200" },
  hedge_conservative: { label: "保守加垫", cls: "bg-amber-50 text-amber-700 border-amber-200" },
  flee_out: { label: "理性撤出", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  stay_neutral: { label: "中性观望", cls: "bg-slate-100 text-slate-700 border-slate-200" },
};

function getStanceBadge(stance: string): { label: string; cls: string } {
  if (STANCE_BADGE[stance]) return STANCE_BADGE[stance];
  const lower = stance.toLowerCase();
  if (lower.includes("surge") || lower.includes("pro") || lower.includes("看涨") || lower.includes("涌入")) {
    return { label: stance, cls: "bg-rose-50 text-rose-700 border-rose-200" };
  }
  if (lower.includes("flee") || lower.includes("con") || lower.includes("撤") || lower.includes("反对")) {
    return { label: stance, cls: "bg-emerald-50 text-emerald-700 border-emerald-200" };
  }
  if (lower.includes("hedge") || lower.includes("保守") || lower.includes("避险")) {
    return { label: stance, cls: "bg-amber-50 text-amber-700 border-amber-200" };
  }
  return { label: stance || "立场待定", cls: "bg-slate-100 text-slate-700 border-slate-200" };
}

function getModeBadge(mode: RunMode | string): { label: string; cls: string } {
  if (mode === "llm") {
    return { label: "LLM 语义生成", cls: "border-emerald-300 bg-emerald-50 text-emerald-700" };
  }
  if (mode === "fallback") {
    return { label: "回退规则引擎", cls: "border-amber-300 bg-amber-50 text-amber-800" };
  }
  return { label: "确定性规则", cls: "border-slate-200 bg-slate-100 text-slate-700" };
}

const PHASE_META: Record<TimestepSnapshot["phase"], { label: string; short: string; cls: string }> = {
  initial_shock: {
    label: "初始冲击",
    short: "冲击",
    cls: "border-amber-200 bg-amber-50 text-amber-800",
  },
  crowding_adaptation: {
    label: "拥挤自适应撤离",
    short: "适应",
    cls: "border-sky-200 bg-sky-50 text-sky-800",
  },
  deadline_panic: {
    label: "截止前恐慌",
    short: "恐慌",
    cls: "border-rose-200 bg-rose-50 text-rose-800",
  },
};

function EquilibriumTrajectorySparkline({ trajectory }: { trajectory: TimestepSnapshot[] }) {
  if (!trajectory.length) return null;

  const w = 560;
  const h = 132;
  const padL = 34;
  const padR = 34;
  const padT = 18;
  const padB = 34;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;

  const maxSlip = Math.max(0.05, ...trajectory.map((t) => t.slip_risk_t));
  const maxDelta = Math.max(50, ...trajectory.map((t) => t.cutoff_l_inf_delta));

  const getX = (idx: number) =>
    trajectory.length === 1 ? padL + plotW / 2 : padL + (idx / (trajectory.length - 1)) * plotW;
  const getSlipY = (val: number) => padT + plotH - (Math.min(1, Math.max(0, val / maxSlip)) * plotH);
  const getDeltaY = (val: number) => padT + plotH - (Math.min(1, Math.max(0, val / maxDelta)) * plotH);

  const slipPoints = trajectory.map((t, i) => `${getX(i).toFixed(1)},${getSlipY(t.slip_risk_t).toFixed(1)}`).join(" ");
  const deltaPoints = trajectory
    .map((t, i) => `${getX(i).toFixed(1)},${getDeltaY(t.cutoff_l_inf_delta).toFixed(1)}`)
    .join(" ");

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5 font-medium text-rose-700">
            <span className="inline-block h-2 w-4 rounded-full bg-rose-600" />
            滑档风险率 slip_risk_t（峰值 {(maxSlip * 100).toFixed(1)}%）
          </span>
          <span className="inline-flex items-center gap-1.5 font-medium text-sky-700">
            <span className="inline-block h-2 w-4 rounded-full bg-sky-600" />
            投档线震荡 ||Δcutoff||_∞（峰值 {Math.round(maxDelta)} 名）
          </span>
        </div>
        <span className="font-mono text-[10px] text-slate-500">t = 1 … {trajectory.length}</span>
      </div>

      <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-32 overflow-visible">
        {[0, 0.5, 1].map((frac) => {
          const y = padT + plotH * (1 - frac);
          return (
            <line
              key={frac}
              x1={padL}
              y1={y}
              x2={w - padR}
              y2={y}
              stroke="#e2e8f0"
              strokeWidth={1}
              strokeDasharray={frac === 0 ? undefined : "3 3"}
            />
          );
        })}

        {trajectory.length > 1 && (
          <>
            <polyline fill="none" stroke="#0284c7" strokeWidth={2.2} strokeLinejoin="round" points={deltaPoints} />
            <polyline fill="none" stroke="#e11d48" strokeWidth={2.2} strokeLinejoin="round" points={slipPoints} />
          </>
        )}

        {trajectory.map((snap, idx) => {
          const cx = getX(idx);
          const cySlip = getSlipY(snap.slip_risk_t);
          const cyDelta = getDeltaY(snap.cutoff_l_inf_delta);
          const phaseInfo = PHASE_META[snap.phase];

          return (
            <g key={snap.timestep}>
              <circle cx={cx} cy={cyDelta} r={3.5} fill="#0284c7" stroke="#ffffff" strokeWidth={1.2}>
                <title>{`t${snap.timestep} (${phaseInfo?.label ?? snap.phase}): ||Δcutoff||_∞ = ${Math.round(snap.cutoff_l_inf_delta)} 名`}</title>
              </circle>
              <circle cx={cx} cy={cySlip} r={3.5} fill="#e11d48" stroke="#ffffff" strokeWidth={1.2}>
                <title>{`t${snap.timestep} (${phaseInfo?.label ?? snap.phase}): slip_risk_t = ${(snap.slip_risk_t * 100).toFixed(1)}%`}</title>
              </circle>
              <text x={cx} y={h - 14} textAnchor="middle" className="fill-slate-600 text-[10px] font-mono">
                t{snap.timestep}
              </text>
              <text x={cx} y={h - 3} textAnchor="middle" className="fill-slate-400 text-[9px]">
                {phaseInfo?.short ?? snap.phase}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

const QUICK_QUESTIONS: Array<{ text: string; isCounter?: boolean }> = [
  { text: "你们为什么会在这次事件里集中改变志愿排序？" },
  { text: "哪些保底或中位志愿最容易被挤出溢出连带顶穿？" },
  { text: "如果我是目标位次考生，现在最该把哪一档加厚防滑档？" },
  {
    text: "反证追问：这次拥挤信号会不会只是局部样本噪音，实际不会顶穿保底线？",
    isCounter: true,
  },
  {
    text: "反证追问：如果高校扩招或同分段考生分流到省外，踩踏溢出假设还成立吗？",
    isCounter: true,
  },
  {
    text: "反证追问：哪些冷静群体会趁别人恐慌撤出时反向捡漏？",
    isCounter: true,
  },
];

export function MarketSandboxPage() {
  const { runId: routeRunId } = useParams<{ runId?: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const incomingShock = (location.state as { incomingShock?: MarketShockEvent } | null)?.incomingShock;

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [runsList, setRunsList] = useState<RunSummaryItem[]>([]);
  const [selectedRunId, setSelectedRunId] = useState<string>(routeRunId || "");
  const [runState, setRunState] = useState<RunState | null>(null);
  const [loadingRun, setLoadingRun] = useState(false);

  const [shockType, setShockType] = useState<ShockType>(incomingShock?.shock_type ?? SHOCK_PRESETS[0].shock_type);
  const [title, setTitle] = useState(incomingShock?.title ?? SHOCK_PRESETS[0].title);
  const [description, setDescription] = useState(incomingShock?.description ?? SHOCK_PRESETS[0].description);
  const [intensity, setIntensity] = useState(incomingShock?.intensity ?? SHOCK_PRESETS[0].intensity);
  const [quotaDeltaPct, setQuotaDeltaPct] = useState(incomingShock?.quota_delta_pct ?? SHOCK_PRESETS[0].quota_delta_pct);
  const [nApplicants, setNApplicants] = useState(4000);
  const [nTimesteps, setNTimesteps] = useState(5);
  const [equilibriumDamping, setEquilibriumDamping] = useState(0.45);
  const [enableDeadlinePanic, setEnableDeadlinePanic] = useState(true);
  const [onlyCritical, setOnlyCritical] = useState(false);
  const [useLlmPersonas, setUseLlmPersonas] = useState(false);
  const [reasoningMode, setReasoningMode] = useState<ReasoningMode>("fast");
  const [selectedUnitIds, setSelectedUnitIds] = useState<string[]>(incomingShock?.target_unit_ids ?? []);
  const [seedNotice] = useState<string | null>(
    incomingShock ? `已载入 Deep Research 提取的冲击事件：${incomingShock.title}` : null,
  );
  const incomingHasTargetUnits = Boolean(incomingShock && incomingShock.target_unit_ids.length > 0);

  const [simLoading, setSimLoading] = useState(false);
  const [simElapsed, setSimElapsed] = useState(0);
  const [simResult, setSimResult] = useState<MarketSimulationResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const [activePersonaId, setActivePersonaId] = useState<string>("influencer");
  const [question, setQuestion] = useState<string>(QUICK_QUESTIONS[0].text);
  const [interviewUseLlm, setInterviewUseLlm] = useState(false);
  const [interviewUseLlmTouched, setInterviewUseLlmTouched] = useState(false);
  const [interviewLoading, setInterviewLoading] = useState(false);
  const [interviewElapsed, setInterviewElapsed] = useState(0);
  const [interviews, setInterviews] = useState<PersonaInterviewResult[]>([]);

  const [selectedCrossPersonaIds, setSelectedCrossPersonaIds] = useState<string[]>([]);
  const [crossExamLoading, setCrossExamLoading] = useState(false);
  const [crossExamElapsed, setCrossExamElapsed] = useState(0);
  const [crossExamResult, setCrossExamResult] = useState<PersonaCrossExamResult | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    getHealth(ctrl.signal)
      .then((h) => {
        setHealth(h);
        setInterviewUseLlm((prev) => prev || Boolean(h.llm_configured));
      })
      .catch(() => {
        // ignore
      });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    if (!simLoading) {
      setSimElapsed(0);
      return;
    }
    setSimElapsed(0);
    const timer = window.setInterval(() => setSimElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [simLoading]);

  useEffect(() => {
    if (!interviewLoading) {
      setInterviewElapsed(0);
      return;
    }
    setInterviewElapsed(0);
    const timer = window.setInterval(() => setInterviewElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [interviewLoading]);

  useEffect(() => {
    if (!crossExamLoading) {
      setCrossExamElapsed(0);
      return;
    }
    setCrossExamElapsed(0);
    const timer = window.setInterval(() => setCrossExamElapsed((s) => s + 1), 1000);
    return () => window.clearInterval(timer);
  }, [crossExamLoading]);

  useEffect(() => {
    const ctrl = new AbortController();
    listRuns(30, ctrl.signal)
      .then((res) => {
        const usable = res.runs.filter((r) => (r.choice_count || 0) > 0);
        setRunsList(usable);
        if (!routeRunId && usable.length > 0) {
          setSelectedRunId(usable[0].run_id);
        }
      })
      .catch(() => {
        // ignore
      });
    return () => ctrl.abort();
  }, [routeRunId]);

  useEffect(() => {
    if (!selectedRunId) return;
    const ctrl = new AbortController();
    setLoadingRun(true);
    setErrorMsg(null);
    getRun(selectedRunId, ctrl.signal)
      .then((res) => {
        setRunState(res.state);
        const choices = res.state.quant_result?.choices ?? [];
        if (choices.length > 0 && !incomingHasTargetUnits) {
          setSelectedUnitIds(choices.slice(0, 2).map((c) => c.unit.unit_id));
        }
        setSimResult(null);
        setInterviews([]);
        setCrossExamResult(null);
        setSelectedCrossPersonaIds([]);
      })
      .catch((err) => {
        if ((err as Error).name !== "AbortError") {
          setErrorMsg(err instanceof Error ? err.message : "加载运行记录失败");
        }
      })
      .finally(() => setLoadingRun(false));
    return () => ctrl.abort();
  }, [selectedRunId, incomingHasTargetUnits]);

  const choices = useMemo(() => runState?.quant_result?.choices ?? [], [runState]);

  const applyPreset = (p: ShockPreset) => {
    setShockType(p.shock_type);
    setTitle(p.title);
    setDescription(p.description);
    setIntensity(p.intensity);
    setQuotaDeltaPct(p.quota_delta_pct);
  };

  const toggleTargetUnit = (uid: string) => {
    setSelectedUnitIds((prev) => (prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]));
  };

  const handleQuickCreateSampleRun = async () => {
    setLoadingRun(true);
    setErrorMsg(null);
    try {
      const res = await createRun({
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
      });
      const rid = res.state.run_id;
      setSelectedRunId(rid);
      setRunState(res.state);
      const list = await listRuns(30);
      setRunsList(list.runs.filter((r) => (r.choice_count || 0) > 0));
      navigate(`/sandbox/${rid}`, { replace: true });
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "创建示例方案失败");
    } finally {
      setLoadingRun(false);
    }
  };

  const handleRunSim = async () => {
    if (!selectedRunId || choices.length === 0) return;
    setSimLoading(true);
    setErrorMsg(null);
    try {
      const res = await runMarketSimulation(selectedRunId, {
        shock_type: shockType,
        title: title.trim() || "关键事件市场博弈冲击",
        description: description.trim() || title.trim(),
        target_unit_ids: selectedUnitIds,
        intensity,
        quota_delta_pct: quotaDeltaPct,
        n_applicants: nApplicants,
        n_rounds: 12,
        n_timesteps: nTimesteps,
        equilibrium_damping: equilibriumDamping,
        enable_deadline_panic: enableDeadlinePanic,
        only_critical_triggers: onlyCritical,
        use_llm_personas: useLlmPersonas,
        reasoning_mode: reasoningMode,
      });
      setSimResult(res);
      setInterviews([]);
      setCrossExamResult(null);
      if (res.persona_reactions.length > 0) {
        setActivePersonaId(res.persona_reactions[0].persona_id);
        setSelectedCrossPersonaIds(res.persona_reactions.map((p) => p.persona_id));
      } else {
        setSelectedCrossPersonaIds([]);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "博弈撮合推演失败");
    } finally {
      setSimLoading(false);
    }
  };

  const handleInterview = async (qOverride?: string) => {
    if (!simResult || !selectedRunId) return;
    const ask = (qOverride ?? question).trim();
    if (!ask) return;
    setInterviewLoading(true);
    setErrorMsg(null);
    try {
      const res = await interviewMarketPersona(selectedRunId, {
        simulation_id: simResult.simulation_id,
        persona_id: activePersonaId,
        question: ask,
        use_llm: interviewUseLlm,
        reasoning_mode: reasoningMode,
      });
      setInterviews((prev) => [res, ...prev]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "代表群体访谈失败");
    } finally {
      setInterviewLoading(false);
    }
  };

  const handleCrossExamine = async (qOverride?: string) => {
    if (!simResult || !selectedRunId || selectedCrossPersonaIds.length < 2) return;
    const ask = (qOverride ?? question).trim();
    if (!ask) return;
    setCrossExamLoading(true);
    setErrorMsg(null);
    try {
      const res = await crossExamineMarketPersonas(selectedRunId, {
        simulation_id: simResult.simulation_id,
        question: ask,
        persona_ids: selectedCrossPersonaIds,
        use_llm: interviewUseLlm,
        reasoning_mode: reasoningMode,
      });
      setCrossExamResult(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "多群体正反阵营对质失败");
    } finally {
      setCrossExamLoading(false);
    }
  };

  const toggleCrossPersona = (pid: string) => {
    setSelectedCrossPersonaIds((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid],
    );
  };

  const resolveUnitLabel = (uid: string): string => {
    const fromDelta = simResult?.unit_deltas.find((d) => d.unit_id === uid);
    if (fromDelta) {
      return `${fromDelta.institution_name}${fromDelta.unit_code} (${uid})`;
    }
    const fromChoice = choices.find((c) => c.unit.unit_id === uid);
    if (fromChoice) {
      return `${fromChoice.unit.institution_name}${fromChoice.unit.unit_code} (${uid})`;
    }
    return uid;
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-amber-600 text-white font-semibold">
              <Zap className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-slate-900">
                  关键事件局部博弈沙盘 · Parallel-Admission Market Sandbox
                </h1>
                <LlmStatusPill health={health} onHealthChange={setHealth} />
              </div>
              <p className="text-xs text-slate-500">
                平时靠静态蒙特卡洛保校准，仅在关键相变/舆论冲击点触发数千名参数化考生并行撮合与溢出链追踪
              </p>
            </div>
          </div>

          <nav className="flex items-center gap-2 text-xs">
            <Link
              to={selectedRunId ? `/runs/${selectedRunId}` : "/"}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100"
            >
              志愿规划
            </Link>
            <Link
              to={selectedRunId ? `/sandbox/${selectedRunId}` : "/sandbox"}
              className="inline-flex items-center gap-1 rounded-md bg-amber-600 px-3 py-1.5 font-semibold text-white"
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
              to={selectedRunId ? `/console/runs/${selectedRunId}` : "/console"}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-100"
            >
              审核与评测
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 space-y-6">
        {seedNotice && (
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs font-medium text-amber-900">
            {seedNotice}
          </div>
        )}
        {errorMsg && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            {errorMsg}
          </div>
        )}

        {/* Run Selector & Shock Designer */}
        <section className="grid gap-6 lg:grid-cols-12">
          <div className="lg:col-span-5 rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-slate-900">1. 选择待压测志愿方案</h2>
              <button
                type="button"
                onClick={handleQuickCreateSampleRun}
                disabled={loadingRun}
                className="inline-flex items-center gap-1 rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-[11px] font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50"
              >
                <Sparkles className="h-3 w-3" />
                生成 611分/盘锦204 示例
              </button>
            </div>

            {runsList.length > 0 ? (
              <select
                value={selectedRunId}
                onChange={(e) => {
                  setSelectedRunId(e.target.value);
                  navigate(`/sandbox/${e.target.value}`, { replace: true });
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-800"
              >
                {runsList.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} · {r.province} {r.subject_group} {r.score}分 ({r.rank}名 · {r.choice_count}志愿)
                  </option>
                ))}
              </select>
            ) : (
              <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-3 text-xs text-slate-500">
                暂无已生成志愿方案，请点击右上角按钮一键创建示例方案，或先前往「志愿规划」提交一次推演。
              </div>
            )}

            <div>
              <div className="mb-1.5 text-xs font-medium text-slate-700">2. 选择关键相变事件模板</div>
              <div className="grid gap-2 sm:grid-cols-2">
                {SHOCK_PRESETS.map((p) => (
                  <button
                    key={p.shock_type}
                    type="button"
                    onClick={() => applyPreset(p)}
                    className={`rounded-lg border p-2.5 text-left text-xs transition ${
                      shockType === p.shock_type
                        ? "border-amber-500 bg-amber-50/70 text-slate-900"
                        : "border-slate-200 bg-slate-50 hover:border-slate-300"
                    }`}
                  >
                    <div className="font-semibold text-slate-800">{p.label}</div>
                    <div className="mt-0.5 text-[11px] text-slate-500 leading-snug">{p.desc}</div>
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-medium text-slate-700">冲击事件标题与假设注入</label>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
              <textarea
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
              />
            </div>

            {choices.length > 0 && (
              <div>
                <div className="mb-1.5 text-xs font-medium text-slate-700">
                  定向锁定受冲击专业组（已选 {selectedUnitIds.length} 个，不选则自动识别高危相变组）
                </div>
                <div className="flex flex-wrap gap-1.5 max-h-28 overflow-y-auto">
                  {choices.map((c) => {
                    const active = selectedUnitIds.includes(c.unit.unit_id);
                    return (
                      <button
                        key={c.unit.unit_id}
                        type="button"
                        onClick={() => toggleTargetUnit(c.unit.unit_id)}
                        className={`rounded-md border px-2 py-1 text-[11px] transition ${
                          active
                            ? "border-amber-500 bg-amber-100 text-amber-900 font-semibold"
                            : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                        }`}
                      >
                        #{c.order_index} {c.unit.institution_name}
                        {c.unit.unit_code}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="grid grid-cols-2 gap-3 rounded-lg bg-slate-50 p-3 text-xs">
              <div>
                <div className="flex justify-between text-slate-600">
                  <span>事件冲击强度</span>
                  <span className="font-mono font-semibold">{Math.round(intensity * 100)}%</span>
                </div>
                <input
                  type="range"
                  min={0.1}
                  max={1.0}
                  step={0.05}
                  value={intensity}
                  onChange={(e) => setIntensity(Number(e.target.value))}
                  className="mt-1 w-full accent-amber-600"
                />
              </div>
              <div>
                <div className="flex justify-between text-slate-600">
                  <span>局部考生规模</span>
                  <span className="font-mono font-semibold">{nApplicants} 人</span>
                </div>
                <input
                  type="range"
                  min={1500}
                  max={10000}
                  step={500}
                  value={nApplicants}
                  onChange={(e) => setNApplicants(Number(e.target.value))}
                  className="mt-1 w-full accent-amber-600"
                />
              </div>
                <div className="col-span-2 rounded-md border border-slate-200 bg-white p-2.5 space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-700">多时间步均衡演化设定</span>
                    <div className="inline-flex items-center gap-1">
                      <button
                        type="button"
                        onClick={() => setNTimesteps(1)}
                        className={`rounded border px-2 py-0.5 text-[11px] font-medium transition ${
                          nTimesteps === 1
                            ? "border-amber-600 bg-amber-600 text-white"
                            : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        1 单步
                      </button>
                      <button
                        type="button"
                        onClick={() => setNTimesteps((prev) => (prev < 3 ? 5 : prev))}
                        className={`rounded border px-2 py-0.5 text-[11px] font-medium transition ${
                          nTimesteps >= 3
                            ? "border-amber-600 bg-amber-600 text-white"
                            : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                        }`}
                      >
                        3–8 多时间步均衡
                      </button>
                    </div>
                  </div>

                  {nTimesteps >= 3 && (
                    <div className="grid grid-cols-2 gap-3">
                      <div>
                        <div className="flex justify-between text-slate-600">
                          <span>时间步数 T</span>
                          <span className="font-mono font-semibold">{nTimesteps} 步</span>
                        </div>
                        <input
                          type="range"
                          min={3}
                          max={8}
                          step={1}
                          value={nTimesteps}
                          onChange={(e) => setNTimesteps(Number(e.target.value))}
                          className="mt-1 w-full accent-amber-600"
                        />
                      </div>
                      <div>
                        <div className="flex justify-between text-slate-600">
                          <span>均衡阻尼系数</span>
                          <span className="font-mono font-semibold">{equilibriumDamping.toFixed(2)}</span>
                        </div>
                        <input
                          type="range"
                          min={0.2}
                          max={0.8}
                          step={0.05}
                          value={equilibriumDamping}
                          onChange={(e) => setEquilibriumDamping(Number(e.target.value))}
                          className="mt-1 w-full accent-amber-600"
                        />
                      </div>
                    </div>
                  )}

                  <label className="flex items-center gap-2 text-[11px] text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={enableDeadlinePanic}
                      onChange={(e) => setEnableDeadlinePanic(e.target.checked)}
                      className="rounded border-slate-300 accent-amber-600"
                    />
                    <span>启用末期截止前恐慌回撤冲击（deadline_panic）</span>
                  </label>
                </div>

              {shockType === "plan_quota_shock" && (
                <div className="col-span-2">
                  <div className="flex justify-between text-slate-600">
                    <span>计划扩缩招幅度</span>
                    <span className="font-mono font-semibold">{Math.round(quotaDeltaPct * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min={-0.5}
                    max={0.5}
                    step={0.05}
                    value={quotaDeltaPct}
                    onChange={(e) => setQuotaDeltaPct(Number(e.target.value))}
                    className="mt-1 w-full accent-rose-600"
                  />
                </div>
              )}
              <label className="col-span-2 flex items-center gap-2 text-[11px] text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={onlyCritical}
                  onChange={(e) => setOnlyCritical(e.target.checked)}
                />
                <span>仅对关键相变点（改码 / 断档 / 计划突变 / 高波动组）触发局部撮合</span>
              </label>
              <div className="col-span-2 space-y-2">
                <label className="flex items-center gap-2 text-[11px] text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={useLlmPersonas}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setUseLlmPersonas(checked);
                      if (!interviewUseLlmTouched) {
                        setInterviewUseLlm(checked || Boolean(health?.llm_configured));
                      }
                    }}
                  />
                  <span>启用代表性群体 LLM 语义反应生成（不可用时自动优雅退化为确定性群体规则）</span>
                </label>
                <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className="text-slate-600 font-medium">推理模式：</span>
                  <button
                    type="button"
                    onClick={() => setReasoningMode("fast")}
                    className={`rounded border px-2 py-0.5 font-medium transition ${
                      reasoningMode === "fast"
                        ? "border-amber-600 bg-amber-600 text-white"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    fast · 快速直出
                  </button>
                  <button
                    type="button"
                    onClick={() => setReasoningMode("deep")}
                    className={`rounded border px-2 py-0.5 font-medium transition ${
                      reasoningMode === "deep"
                        ? "border-amber-600 bg-amber-600 text-white"
                        : "border-slate-200 bg-white text-slate-700 hover:bg-slate-100"
                    }`}
                  >
                    deep · 深度思考
                  </button>
                </div>
              </div>
            </div>

            <button
              type="button"
              onClick={handleRunSim}
              disabled={simLoading || !selectedRunId || choices.length === 0}
              className="w-full inline-flex items-center justify-center gap-2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Play className="h-4 w-4" />
              {simLoading ? `正在运行数千人并行撮合… (${simElapsed}s)` : "启动局部平行志愿博弈推演"}
            </button>
            {simLoading && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                正在清算平行志愿撮合与群体反应（已耗时 {simElapsed}s）
                {useLlmPersonas && health?.llm_is_local && !health?.ollama_warm
                  ? " · 本地大模型冷启动约需 60–90 秒，可在顶部点击「预热模型」"
                  : ""}
              </div>
            )}
          </div>

          {/* Right Panel: Emerging Results & Cascades */}
          <div className="lg:col-span-7 space-y-4">
            {!simResult ? (
              <div className="flex h-full min-h-[380px] flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
                <Activity className="h-10 w-10 text-amber-500 mb-3" />
                <h3 className="text-sm font-semibold text-slate-800">
                  在关键时刻注入反事实事件，直接观察平行志愿跨组踩踏链
                </h3>
                <p className="mt-1.5 max-w-md text-xs text-slate-500 leading-relaxed">
                  不同于“全局所有学校 24 小时群聊”，本沙盘在考生同分段局部窗口内构造 {nApplicants} 名异质性数字考生，
                  严格执行「位次优先、遵循志愿、一轮投档」清算规则，精准计算基准线 vs 冲击线的涌现偏差。
                </p>
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs shadow-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-slate-700">本轮博弈生成模式：</span>
                    <span
                      className={`rounded border px-2 py-0.5 text-[11px] font-medium ${getModeBadge(simResult.llm_mode).cls}`}
                    >
                      {getModeBadge(simResult.llm_mode).label} ({simResult.llm_mode})
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-slate-500">
                    sim_id={simResult.simulation_id}
                  </span>
                </div>

                {/* Top 4 Impact KPIs */}
                <div className="grid gap-3 sm:grid-cols-4">
                  <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
                    <div className="text-[11px] text-slate-500">组合录取率变化</div>
                    <div className="mt-1 text-base font-bold text-slate-900">
                      {(simResult.slate_impact.baseline_overall_admit_prob * 100).toFixed(1)}%{" "}
                      <span className="text-slate-400">→</span>{" "}
                      <span
                        className={
                          simResult.slate_impact.shocked_overall_admit_prob <
                          simResult.slate_impact.baseline_overall_admit_prob
                            ? "text-rose-600"
                            : "text-emerald-700"
                        }
                      >
                        {(simResult.slate_impact.shocked_overall_admit_prob * 100).toFixed(1)}%
                      </span>
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
                    <div className="text-[11px] text-slate-500">滑档风险变动</div>
                    <div className="mt-1 text-base font-bold text-slate-900">
                      {(simResult.slate_impact.shocked_slip_risk_rate * 100).toFixed(1)}%
                      <span
                        className={`ml-1.5 text-xs font-mono ${
                          simResult.slate_impact.slip_risk_delta > 0 ? "text-rose-600" : "text-emerald-700"
                        }`}
                      >
                        ({simResult.slate_impact.slip_risk_delta >= 0 ? "+" : ""}
                        {(simResult.slate_impact.slip_risk_delta * 100).toFixed(1)}%)
                      </span>
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
                    <div className="text-[11px] text-slate-500">最脆弱受损志愿</div>
                    <div className="mt-1 text-xs font-semibold text-rose-700 truncate">
                      {simResult.slate_impact.most_vulnerable_label || "未检出明显受损"}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      触发受冲击组：{simResult.slate_impact.critical_trigger_count} 个
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-xs">
                    <div className="text-[11px] text-slate-500">局部沙盘规模与耗时</div>
                    <div className="mt-1 text-sm font-bold text-slate-900">
                      {simResult.n_applicants} 人 × {simResult.n_rounds} 轮
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      {simResult.local_rank_min}–{simResult.local_rank_max} 名 · {simResult.elapsed_ms} ms
                    </div>
                  </div>
                </div>

                {/* Equilibrium Trajectory Section */}
                {simResult.trajectory && simResult.trajectory.length > 0 && (
                  <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Activity className="h-4 w-4 text-sky-600" />
                        <h3 className="text-xs font-semibold text-slate-900">
                          多时间步均衡演化轨迹（Equilibrium Trajectory · {simResult.n_timesteps ?? simResult.trajectory.length} 步）
                        </h3>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            simResult.converged !== false
                              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                              : "border-rose-200 bg-rose-50 text-rose-700"
                          }`}
                        >
                          {simResult.converged !== false ? "已收敛" : "未收敛"}
                        </span>
                      </div>
                      <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] text-slate-500">
                        {simResult.final_cutoff_l_inf_delta != null && (
                          <span>最终 ||Δcutoff||_∞ = {Math.round(simResult.final_cutoff_l_inf_delta)} 名</span>
                        )}
                        {simResult.equilibrium_damping != null && (
                          <span>· 阻尼 {simResult.equilibrium_damping.toFixed(2)}</span>
                        )}
                      </div>
                    </div>

                    <EquilibriumTrajectorySparkline trajectory={simResult.trajectory} />

                    <div className="overflow-x-auto">
                      <table className="w-full text-left text-xs border-collapse">
                        <thead className="border-b border-slate-200 text-[11px] text-slate-500">
                          <tr>
                            <th className="py-1.5 pr-2">时间步</th>
                            <th className="py-1.5 px-2">演化阶段</th>
                            <th className="py-1.5 px-2">||Δcutoff||_∞</th>
                            <th className="py-1.5 px-2">均值偏移</th>
                            <th className="py-1.5 px-2">滑档率</th>
                            <th className="py-1.5 pl-2">最拥挤组需求比</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100">
                          {simResult.trajectory.map((snap) => {
                            const phaseMeta = PHASE_META[snap.phase];
                            return (
                              <tr key={snap.timestep} className="hover:bg-slate-50/70">
                                <td className="py-2 pr-2 font-mono font-semibold text-slate-800">t{snap.timestep}</td>
                                <td className="py-2 px-2">
                                  <span
                                    className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                                      phaseMeta?.cls ?? "border-slate-200 bg-slate-50 text-slate-700"
                                    }`}
                                  >
                                    {phaseMeta?.label ?? snap.phase}
                                  </span>
                                </td>
                                <td className="py-2 px-2 font-mono text-slate-800">
                                  {Math.round(snap.cutoff_l_inf_delta)} 名
                                </td>
                                <td className="py-2 px-2 font-mono text-slate-700">
                                  {snap.mean_cutoff_shift >= 0 ? `+${snap.mean_cutoff_shift.toFixed(1)}` : snap.mean_cutoff_shift.toFixed(1)}
                                </td>
                                <td className="py-2 px-2 font-mono font-semibold text-rose-700">
                                  {(snap.slip_risk_t * 100).toFixed(1)}%
                                </td>
                                <td className="py-2 pl-2">
                                  {snap.top_crowded_units.length === 0 ? (
                                    <span className="text-[11px] text-slate-400">—</span>
                                  ) : (
                                    <div className="flex flex-wrap gap-1">
                                      {snap.top_crowded_units.slice(0, 3).map((u) => (
                                        <span
                                          key={u.unit_id}
                                          className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50/60 px-1.5 py-0.5 text-[10px] font-mono text-slate-800"
                                          title={`${u.unit_id} · P50=${u.cutoff_p50} · 偏移 ${u.shift_vs_base}`}
                                        >
                                          <span className="font-sans font-medium truncate max-w-[96px]">{u.label}</span>
                                          <span className="font-semibold text-amber-800">{u.demand_ratio.toFixed(2)}x</span>
                                          <span className="text-slate-500">
                                            ({u.shift_vs_base >= 0 ? `+${u.shift_vs_base}` : u.shift_vs_base})
                                          </span>
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )}

                {/* Spillover Cascade Chains */}
                <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-4 shadow-xs space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                      <AlertTriangle className="h-4 w-4 text-amber-600" />
                      跨专业组拥挤溢出传导链（Spillover Cascade）
                    </h3>
                    <span className="text-[11px] text-slate-500">追踪“被挤出考生顺延顶穿哪一档”</span>
                  </div>
                  {simResult.spillover_edges.length === 0 ? (
                    <div className="text-xs text-slate-500">
                      当前强度下未观测到超过 1.5 人次的显著跨组集中挤出边。
                    </div>
                  ) : (
                    <div className="grid gap-2 sm:grid-cols-2">
                      {simResult.spillover_edges.slice(0, 6).map((edge, idx) => (
                        <div
                          key={`${edge.from_unit_id}-${edge.to_unit_id}-${idx}`}
                          className="rounded-lg border border-amber-200 bg-white p-2.5 text-xs"
                        >
                          <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                            <span className="truncate">{edge.from_label}</span>
                            <ArrowRight className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                            <span className="truncate text-rose-700">{edge.to_label}</span>
                          </div>
                          <div className="mt-1 text-[11px] text-slate-600 leading-relaxed">{edge.mechanism}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Unit Deltas Table */}
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
                  <h3 className="mb-2.5 text-xs font-semibold text-slate-900">
                    志愿表 & 邻近竞争组投档线漂移（正负方向：位次越小代表门槛越难/涨分）
                  </h3>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-200 text-[11px] text-slate-500">
                        <tr>
                          <th className="py-2 pr-2">志愿/组</th>
                          <th className="py-2 px-2">状态标签</th>
                          <th className="py-2 px-2">基准 P50</th>
                          <th className="py-2 px-2">冲击后 P10–P50–P90</th>
                          <th className="py-2 px-2">门槛漂移</th>
                          <th className="py-2 pl-2">录取率变动</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {simResult.unit_deltas
                          .filter((d) => d.in_user_slate || Math.abs(d.cutoff_rank_shift) >= 100)
                          .slice(0, 14)
                          .map((d) => (
                            <tr key={d.unit_id} className={d.in_user_slate ? "bg-white" : "bg-slate-50/50"}>
                              <td className="py-2 pr-2">
                                <div className="font-medium text-slate-900">
                                  {d.order_index ? `#${d.order_index} ` : "[邻近] "}
                                  {d.institution_name}
                                  <span className="ml-1 font-mono text-slate-500">{d.unit_code}</span>
                                </div>
                                {d.critical_reasons.length > 0 && (
                                  <div className="text-[10px] text-amber-700">{d.critical_reasons[0]}</div>
                                )}
                              </td>
                              <td className="py-2 px-2">
                                <span
                                  className={`rounded px-1.5 py-0.5 text-[10px] ${
                                    d.is_critical_regime
                                      ? "bg-amber-100 text-amber-800 font-semibold"
                                      : "bg-slate-100 text-slate-600"
                                  }`}
                                >
                                  {d.is_critical_regime ? "关键相变组" : "常规平稳组"}
                                </span>
                              </td>
                              <td className="py-2 px-2 font-mono">{d.baseline_cutoff_p50}</td>
                              <td className="py-2 px-2 font-mono text-[11px]">
                                {d.shocked_cutoff_p10} / <b>{d.shocked_cutoff_p50}</b> / {d.shocked_cutoff_p90}
                              </td>
                              <td
                                className={`py-2 px-2 font-mono font-semibold ${
                                  d.cutoff_rank_shift < -80
                                    ? "text-rose-600"
                                    : d.cutoff_rank_shift > 80
                                      ? "text-emerald-700"
                                      : "text-slate-600"
                                }`}
                              >
                                {d.cutoff_rank_shift > 0 ? `+${d.cutoff_rank_shift}` : d.cutoff_rank_shift}
                              </td>
                              <td className="py-2 pl-2 font-mono text-[11px]">
                                {(d.baseline_admit_prob * 100).toFixed(0)}% →{" "}
                                <b>{(d.shocked_admit_prob * 100).toFixed(0)}%</b>
                                <span className="ml-1 text-slate-500">
                                  ({d.prob_delta >= 0 ? "+" : ""}
                                  {(d.prob_delta * 100).toFixed(0)}%)
                                </span>
                              </td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            )}
          </div>
        </section>

        {/* Bottom Section: 5 Representative Personas & Interactive Interview */}
        {simResult && (
          <>
            <section className="grid gap-6 lg:grid-cols-12">
              <div className="lg:col-span-6 rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <Users className="h-4 w-4 text-sky-600" />
                    5 类代表性考生/舆论群体微观反应（已投影到 {simResult.n_applicants} 人效用分布）
                  </h3>
                  <div className="flex items-center gap-2 text-[11px] text-slate-500">
                    <span>
                      对质已勾 {selectedCrossPersonaIds.length}/{simResult.persona_reactions.length}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedCrossPersonaIds(
                          selectedCrossPersonaIds.length === simResult.persona_reactions.length
                            ? []
                            : simResult.persona_reactions.map((p) => p.persona_id),
                        )
                      }
                      className="rounded border border-slate-200 px-1.5 py-0.5 text-[10px] hover:bg-slate-50"
                    >
                      {selectedCrossPersonaIds.length === simResult.persona_reactions.length ? "清空" : "全选"}
                    </button>
                  </div>
                </div>
                <div className="space-y-2.5">
                  {simResult.persona_reactions.map((p) => {
                    const badge = getStanceBadge(p.stance);
                    const modeMeta = getModeBadge(p.mode);
                    const active = activePersonaId === p.persona_id;
                    const checkedForCross = selectedCrossPersonaIds.includes(p.persona_id);
                    return (
                      <div
                        key={p.persona_id}
                        role="button"
                        tabIndex={0}
                        onClick={() => setActivePersonaId(p.persona_id)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            setActivePersonaId(p.persona_id);
                          }
                        }}
                        className={`w-full cursor-pointer rounded-lg border p-3 text-left transition ${
                          active ? "border-sky-500 bg-sky-50/50" : "border-slate-200 hover:border-slate-300"
                        }`}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center gap-2 text-xs font-semibold text-slate-900">
                            <input
                              type="checkbox"
                              checked={checkedForCross}
                              aria-label={`勾选 ${p.name} 参与多群体对质`}
                              onClick={(e) => e.stopPropagation()}
                              onChange={() => toggleCrossPersona(p.persona_id)}
                              className="rounded border-slate-300 accent-amber-600"
                            />
                            <span>{p.name}</span>
                            <span className="text-[11px] font-normal text-slate-500">
                              占比 {(p.population_share * 100).toFixed(0)}%
                            </span>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${modeMeta.cls}`}>
                              {p.mode}
                            </span>
                            <span className={`rounded border px-2 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                              {badge.label}
                            </span>
                          </div>
                        </div>
                        <p className="mt-1 text-xs text-slate-600 leading-relaxed">{p.rationale}</p>
                        <div className="mt-1.5 flex gap-3 text-[11px] font-mono text-slate-500">
                          <span>拥挤偏好 Δ={p.crowding_shift >= 0 ? `+${p.crowding_shift}` : p.crowding_shift}</span>
                          <span>
                            保守安全垫 Δ={p.safety_buffer_shift >= 0 ? `+${p.safety_buffer_shift}` : p.safety_buffer_shift}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="lg:col-span-6 rounded-xl border border-slate-200 bg-white p-5 shadow-xs space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
                    <MessageSquare className="h-4 w-4 text-sky-600" />
                    群体代表交互追问与多方对质
                  </h3>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] text-slate-600">
                    仅引用本轮撮合真实位次与溢出边
                  </span>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px]">
                  <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer font-medium">
                    <input
                      type="checkbox"
                      checked={interviewUseLlm}
                      onChange={(e) => {
                        setInterviewUseLlmTouched(true);
                        setInterviewUseLlm(e.target.checked);
                      }}
                      className="rounded border-slate-300"
                    />
                    <span>访谈/对质启用 LLM 深度回应（独立开关）</span>
                  </label>
                  <div className="inline-flex items-center gap-1">
                    <span className="text-slate-500">推理：</span>
                    <button
                      type="button"
                      onClick={() => setReasoningMode("fast")}
                      className={`rounded px-1.5 py-0.5 font-medium ${
                        reasoningMode === "fast" ? "bg-sky-600 text-white" : "bg-white border border-slate-200 text-slate-600"
                      }`}
                    >
                      fast
                    </button>
                    <button
                      type="button"
                      onClick={() => setReasoningMode("deep")}
                      className={`rounded px-1.5 py-0.5 font-medium ${
                        reasoningMode === "deep" ? "bg-sky-600 text-white" : "bg-white border border-slate-200 text-slate-600"
                      }`}
                    >
                      deep
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {QUICK_QUESTIONS.map((q) => (
                    <button
                      key={q.text}
                      type="button"
                      onClick={() => {
                        setQuestion(q.text);
                        void handleInterview(q.text);
                      }}
                      className={`rounded-md border px-2.5 py-1 text-[11px] text-left transition ${
                        q.isCounter
                          ? "border-amber-300 bg-amber-50/70 text-amber-900 hover:bg-amber-100"
                          : "border-slate-200 bg-slate-50 text-slate-700 hover:bg-slate-100"
                      }`}
                    >
                      {q.text}
                    </button>
                  ))}
                </div>

                <div className="space-y-2">
                  <input
                    type="text"
                    value={question}
                    onChange={(e) => setQuestion(e.target.value)}
                    placeholder="向当前选中的模拟群体追问，或发起多群体正反阵营对质..."
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                  />
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      onClick={() => void handleInterview()}
                      disabled={interviewLoading || !question.trim()}
                      className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
                    >
                      <Send className="h-3.5 w-3.5" />
                      {interviewLoading ? `追问中… (${interviewElapsed}s)` : "追问当前群体"}
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleCrossExamine()}
                      disabled={
                        crossExamLoading || selectedCrossPersonaIds.length < 2 || !question.trim()
                      }
                      className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                    >
                      <Scale className="h-3.5 w-3.5" />
                      {crossExamLoading
                        ? `正反阵营对质中… (${crossExamElapsed}s)`
                        : `多群体正反阵营对质 (${selectedCrossPersonaIds.length})`}
                    </button>
                  </div>
                  {selectedCrossPersonaIds.length < 2 && (
                    <div className="text-[11px] text-amber-700">
                      提示：请在左侧群体卡片勾选至少 2 个群体即可发起正反阵营对质。
                    </div>
                  )}
                  {(interviewLoading || crossExamLoading) && (
                    <div className="rounded-lg border border-sky-200 bg-sky-50 px-3 py-1.5 text-[11px] text-sky-900">
                      正在生成群体推理与交叉反驳（已耗时{" "}
                      {crossExamLoading ? crossExamElapsed : interviewElapsed}s）
                      {interviewUseLlm && health?.llm_is_local && !health?.ollama_warm
                        ? " · 本地模型冷启约需 60–90 秒"
                        : ""}
                    </div>
                  )}
                </div>

                <div className="space-y-2.5 max-h-80 overflow-y-auto">
                  {interviews.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">
                      点击左侧任意群体标签后发送问题，即可听取该群体在本轮沙盘下的真实决策与踩踏解释。
                    </div>
                  ) : (
                    interviews.map((item, idx) => {
                      const replyMode = getModeBadge(item.mode);
                      return (
                        <div key={idx} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-2">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                            <span className="font-semibold text-slate-800">{item.persona_name}</span>
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${replyMode.cls}`}>
                              {replyMode.label} ({item.mode})
                            </span>
                          </div>
                          <div className="text-[11px] font-medium text-sky-800">Q: {item.question}</div>
                          <div className="whitespace-pre-wrap text-slate-700 leading-relaxed">{item.answer}</div>
                          {item.behavioral_summary && (
                            <div className="rounded border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600">
                              <span className="font-semibold text-slate-700">行为决策摘要：</span>
                              {item.behavioral_summary}
                            </div>
                          )}
                          {item.referenced_unit_ids.length > 0 && (
                            <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                              <span className="text-slate-500">引用专业组：</span>
                              {item.referenced_unit_ids.map((uid) => (
                                <span
                                  key={uid}
                                  className="rounded border border-sky-200 bg-sky-50 px-1.5 py-0.5 font-mono text-sky-800"
                                >
                                  {resolveUnitLabel(uid)}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>

                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600 flex items-start gap-2">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-amber-600 mt-0.5" />
                  <span>{simResult.claim_boundary}</span>
                </div>
              </div>
            </section>

            {/* Cross-Examination Side-by-Side Panel */}
            {crossExamResult && (
              <section className="rounded-xl border border-amber-200 bg-white p-5 shadow-xs space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div className="space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <Scale className="h-4 w-4 text-amber-600" />
                      <h3 className="text-sm font-semibold text-slate-900">
                        多群体正反阵营对质结果（{crossExamResult.entries.length} 方立场对照）
                      </h3>
                      <span
                        className={`rounded border px-2 py-0.5 text-[10px] font-medium ${getModeBadge(crossExamResult.mode).cls}`}
                      >
                        {getModeBadge(crossExamResult.mode).label} ({crossExamResult.mode})
                      </span>
                    </div>
                    <div className="text-xs text-sky-800 font-medium">
                      对质议题：{crossExamResult.question}
                    </div>
                  </div>
                  {crossExamResult.vulnerable_unit_ids.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                      <span className="font-semibold text-rose-700">焦点脆弱专业组：</span>
                      {crossExamResult.vulnerable_unit_ids.map((uid) => (
                        <span
                          key={uid}
                          className="rounded border border-rose-200 bg-rose-50 px-2 py-0.5 font-mono text-rose-800"
                        >
                          {resolveUnitLabel(uid)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>

                {crossExamResult.divergence_summary && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-xs text-amber-950">
                    <span className="font-semibold">核心分歧总结：</span>
                    {crossExamResult.divergence_summary}
                  </div>
                )}

                <div className="grid gap-3 md:grid-cols-2">
                  {crossExamResult.entries.map((entry) => {
                    const stanceMeta = getStanceBadge(entry.stance);
                    const entryMode = getModeBadge(entry.mode);
                    return (
                      <div
                        key={entry.persona_id}
                        className="rounded-xl border border-slate-200 bg-slate-50/60 p-4 text-xs space-y-2.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <span className="font-semibold text-slate-900">{entry.persona_name}</span>
                            <span className="ml-2 text-[11px] text-slate-500">{entry.archetype}</span>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className={`rounded border px-1.5 py-0.5 text-[10px] ${entryMode.cls}`}>
                              {entry.mode}
                            </span>
                            <span className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${stanceMeta.cls}`}>
                              {stanceMeta.label}
                            </span>
                          </div>
                        </div>

                        {entry.counterpoint_to && (
                          <div className="rounded border border-rose-200 bg-rose-50/70 px-2.5 py-1 text-[11px] text-rose-800">
                            <span className="font-semibold">针锋反驳对象：</span>
                            {entry.counterpoint_to}
                          </div>
                        )}

                        <div className="whitespace-pre-wrap text-slate-800 leading-relaxed">{entry.argument}</div>

                        {entry.behavioral_summary && (
                          <div className="rounded border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] text-slate-600">
                            <span className="font-semibold text-slate-700">行为触发条件：</span>
                            {entry.behavioral_summary}
                          </div>
                        )}

                        {entry.referenced_unit_ids.length > 0 && (
                          <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                            <span className="text-slate-500">涉及专业组：</span>
                            {entry.referenced_unit_ids.map((uid) => (
                              <span
                                key={uid}
                                className="rounded border border-sky-200 bg-white px-1.5 py-0.5 font-mono text-sky-800"
                              >
                                {resolveUnitLabel(uid)}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>

                <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600 flex items-start gap-2">
                  <ShieldAlert className="h-4 w-4 shrink-0 text-amber-600 mt-0.5" />
                  <span>{crossExamResult.claim_boundary}</span>
                </div>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}
