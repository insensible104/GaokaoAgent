import type {
  AutonomousRepairResponse,
  ConcessionProfile,
  DeepResearchResult,
  EvalSummaryResponse,
  ExportDeliverable,
  HealthResponse,
  MarketSimulationResult,
  PersonaCrossExamResult,
  PersonaInterviewResult,
  PortfolioSimulationMetrics,
  ReasoningMode,
  ReplayResult,
  RunEvent,
  RunResponse,
  RunSummaryItem,
  ShockType,
  UnitResearchResponse,
  VisionDocType,
  VisionExtractResult,
  WarmupResponse,
  WhatIfPatch,
  WhatIfResult,
} from "./types";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function fetchJson<T>(
  url: string,
  options: RequestInit = {},
  timeoutMs = 30000,
): Promise<T> {
  const timeoutCtrl = new AbortController();
  let didTimeout = false;
  const timer = window.setTimeout(() => {
    didTimeout = true;
    timeoutCtrl.abort();
  }, timeoutMs);

  const onExternalAbort = () => {
    timeoutCtrl.abort(options.signal?.reason);
  };
  if (options.signal) {
    if (options.signal.aborted) {
      timeoutCtrl.abort(options.signal.reason);
    } else {
      options.signal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  try {
    const resp = await fetch(url, {
      ...options,
      signal: timeoutCtrl.signal,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
    const text = await resp.text();
    let parsed: Record<string, unknown> | null = null;
    try {
      parsed = text ? (JSON.parse(text) as Record<string, unknown>) : null;
    } catch {
      parsed = null;
    }
    if (!resp.ok) {
      const detail =
        (parsed && typeof parsed.detail === "string" && parsed.detail) ||
        text ||
        `HTTP ${resp.status}`;
      throw new ApiError(resp.status, detail);
    }
    return (parsed as T) ?? ({} as T);
  } catch (err) {
    if (didTimeout && !options.signal?.aborted) {
      throw new ApiError(
        408,
        "请求超时（本地 qwen4 首次冷启动约需 60–90 秒，可先点击顶部「预热模型」后重试）",
      );
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
    if (options.signal) {
      options.signal.removeEventListener("abort", onExternalAbort);
    }
  }
}

export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return fetchJson<HealthResponse>("/api/health", { signal }, 8000);
}

export function warmupLlm(signal?: AbortSignal): Promise<WarmupResponse> {
  return fetchJson<WarmupResponse>("/api/health/warmup", { method: "POST", signal }, 180000);
}

export function extractVisionDocument(
  body: {
    doc_type: VisionDocType;
    images_base64: string[];
    mime_type?: string;
    context_hint?: string;
  },
  signal?: AbortSignal,
): Promise<VisionExtractResult> {
  return fetchJson<VisionExtractResult>(
    "/api/vision/extract",
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    180000,
  );
}

export function createRun(
  body: {
    profile: ConcessionProfile;
    official_only?: boolean;
    require_evidence_resolution?: boolean;
    enable_web_search?: boolean;
    enable_autonomous_repair?: boolean;
    run_id?: string;
  },
  signal?: AbortSignal,
): Promise<RunResponse> {
  return fetchJson<RunResponse>(
    "/api/runs",
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    180000,
  );
}

export function listRuns(limit = 50, signal?: AbortSignal): Promise<{ runs: RunSummaryItem[] }> {
  return fetchJson<{ runs: RunSummaryItem[] }>(`/api/runs?limit=${limit}`, { signal }, 10000);
}

export function getRun(runId: string, signal?: AbortSignal): Promise<RunResponse> {
  return fetchJson<RunResponse>(`/api/runs/${encodeURIComponent(runId)}`, { signal }, 10000);
}

export function getRunEventsHistory(
  runId: string,
  signal?: AbortSignal,
): Promise<{ run_id: string; events: RunEvent[] }> {
  return fetchJson<{ run_id: string; events: RunEvent[] }>(
    `/api/runs/${encodeURIComponent(runId)}/events/history`,
    { signal },
    10000,
  );
}

export function resumeRun(
  runId: string,
  body: {
    action: "user_input" | "counselor_evidence" | "counselor_signoff";
    expected_version: number;
    payload: Record<string, unknown>;
    wait_token?: string | null;
    actor?: string;
    official_only?: boolean;
  },
  signal?: AbortSignal,
): Promise<RunResponse> {
  return fetchJson<RunResponse>(
    `/api/runs/${encodeURIComponent(runId)}/resume`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    150000,
  );
}

export function replayRun(runId: string, signal?: AbortSignal): Promise<ReplayResult> {
  return fetchJson<ReplayResult>(
    `/api/runs/${encodeURIComponent(runId)}/replay`,
    { method: "POST", signal },
    15000,
  );
}

export function exportDeliverable(
  runId: string,
  signal?: AbortSignal,
): Promise<ExportDeliverable> {
  return fetchJson<ExportDeliverable>(
    `/api/runs/${encodeURIComponent(runId)}/export`,
    { signal },
    15000,
  );
}

export function getEvalSummary(signal?: AbortSignal): Promise<EvalSummaryResponse> {
  return fetchJson<EvalSummaryResponse>("/api/eval/summary", { signal }, 10000);
}

export function runDeepResearch(
  body: {
    topic: string;
    institution_name?: string | null;
    major_name?: string | null;
    target_year?: number;
    max_rounds?: number;
    force_refresh?: boolean;
    reasoning_mode?: ReasoningMode;
  },
  signal?: AbortSignal,
): Promise<DeepResearchResult> {
  return fetchJson<DeepResearchResult>(
    "/api/research/deep",
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    240000,
  );
}

export function researchRunUnit(
  runId: string,
  unitId: string,
  body: {
    max_rounds?: number;
    attach_to_run?: boolean;
    force_refresh?: boolean;
    reasoning_mode?: ReasoningMode;
  } = {},
  signal?: AbortSignal,
): Promise<UnitResearchResponse> {
  return fetchJson<UnitResearchResponse>(
    `/api/runs/${encodeURIComponent(runId)}/research/${encodeURIComponent(unitId)}`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    240000,
  );
}

export function runStressTest(
  runId: string,
  body: { macro_rho: number; sector_rho: number; risk_aversion_lambda: number },
  signal?: AbortSignal,
): Promise<{
  run_id: string;
  portfolio_metrics: PortfolioSimulationMetrics | null;
  choices: Array<{ unit_id: string; marginal_first_hit_prob: number; prefix_cumulative_reach: number }>;
}> {
  return fetchJson(
    `/api/runs/${encodeURIComponent(runId)}/stress_test`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    15000,
  );
}

export function runAutonomousRepair(
  runId: string,
  body: { max_repair_rounds?: number } = {},
  signal?: AbortSignal,
): Promise<AutonomousRepairResponse> {
  return fetchJson<AutonomousRepairResponse>(
    `/api/runs/${encodeURIComponent(runId)}/autonomous_repair`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    150000,
  );
}

export function runWhatIf(
  runId: string,
  body: {
    question?: string | null;
    patch?: WhatIfPatch | null;
    use_llm?: boolean;
    reasoning_mode?: ReasoningMode;
  },
  signal?: AbortSignal,
): Promise<WhatIfResult> {
  return fetchJson<WhatIfResult>(
    `/api/runs/${encodeURIComponent(runId)}/what_if`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    body.use_llm ? 150000 : 30000,
  );
}

const KNOWN_SSE_EVENT_TYPES = [
  "RUN_CREATED",
  "PROFILE_UPDATED",
  "INTENT_RECORDED",
  "OUTCOME_RECORDED",
  "QUANT_COMPUTED",
  "TOOL_BATCH_EXECUTED",
  "EVIDENCE_RECORDED",
  "PLAN_AUDITED",
  "AUTONOMOUS_STRESS_TESTED",
  "REPAIR_PROPOSED",
  "REPAIR_VERIFIED",
  "REPAIR_COMMITTED",
  "DRAFT_COMMITTED",
  "WAIT_SUSPENDED",
  "HUMAN_RESUMED",
  "COUNSELOR_SIGNOFF",
  "SIGNOFF_INVALIDATED",
  "RUN_COMPLETED",
  "RUN_BLOCKED",
  "RUN_CANCELLED",
  "RUN_FAILED",
];

export function subscribeRunEvents(
  runId: string,
  afterSeq: number,
  onEvent: (ev: RunEvent) => void,
  onEnd?: (status: string) => void,
  onError?: () => void,
): () => void {
  const url = `/api/runs/${encodeURIComponent(runId)}/events?after_seq=${afterSeq}`;
  const es = new EventSource(url);

  const handleEvent = (raw: MessageEvent<string>) => {
    try {
      const ev = JSON.parse(raw.data) as RunEvent;
      onEvent(ev);
    } catch {
      // ignore malformed event chunk
    }
  };

  for (const t of KNOWN_SSE_EVENT_TYPES) {
    es.addEventListener(t, handleEvent as EventListener);
  }
  es.addEventListener("stream_end", ((raw: MessageEvent<string>) => {
    try {
      const parsed = JSON.parse(raw.data) as { status?: string };
      onEnd?.(parsed.status || "");
    } catch {
      onEnd?.("");
    }
    es.close();
  }) as EventListener);

  es.onerror = () => {
    es.close();
    onError?.();
  };

  return () => {
    es.close();
  };
}

export function runMarketSimulation(
  runId: string,
  body: {
    shock_type: ShockType;
    title: string;
    description?: string;
    target_unit_ids?: string[];
    target_sector?: string | null;
    intensity?: number;
    quota_delta_pct?: number;
    n_applicants?: number;
    n_rounds?: number;
    n_timesteps?: number;
    equilibrium_damping?: number;
    enable_deadline_panic?: boolean;
    only_critical_triggers?: boolean;
    use_llm_personas?: boolean;
    reasoning_mode?: ReasoningMode;
    seed?: number;
  },
  signal?: AbortSignal,
): Promise<MarketSimulationResult> {
  return fetchJson<MarketSimulationResult>(
    `/api/runs/${encodeURIComponent(runId)}/market_sim`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    body.use_llm_personas ? 180000 : 45000,
  );
}

export function interviewMarketPersona(
  runId: string,
  body: {
    simulation_id: string;
    persona_id: string;
    question: string;
    use_llm?: boolean;
    reasoning_mode?: ReasoningMode;
  },
  signal?: AbortSignal,
): Promise<PersonaInterviewResult> {
  return fetchJson<PersonaInterviewResult>(
    `/api/runs/${encodeURIComponent(runId)}/market_sim/interview`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    body.use_llm ? 150000 : 30000,
  );
}

export function crossExamineMarketPersonas(
  runId: string,
  body: {
    simulation_id: string;
    question: string;
    persona_ids?: string[];
    use_llm?: boolean;
    reasoning_mode?: ReasoningMode;
  },
  signal?: AbortSignal,
): Promise<PersonaCrossExamResult> {
  return fetchJson<PersonaCrossExamResult>(
    `/api/runs/${encodeURIComponent(runId)}/market_sim/cross_examine`,
    {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    },
    body.use_llm ? 180000 : 30000,
  );
}
