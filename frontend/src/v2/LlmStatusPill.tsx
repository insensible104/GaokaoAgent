import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Cpu, Eye, Flame, Loader2 } from "lucide-react";
import { getHealth, warmupLlm } from "./api";
import type { HealthResponse } from "./types";

interface LlmStatusPillProps {
  health: HealthResponse | null;
  onHealthChange?: (updated: HealthResponse) => void;
  className?: string;
}

export function LlmStatusPill({ health, onHealthChange, className = "" }: LlmStatusPillProps) {
  const [warming, setWarming] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [warmFeedback, setWarmFeedback] = useState<string | null>(null);
  const [warmError, setWarmError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!warming) return;
    const timer = window.setInterval(() => {
      setElapsedSec((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [warming]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  if (!health) {
    return null;
  }

  const providerLabel = health.llm_provider?.trim() || (health.llm_configured ? "llm" : "deterministic");
  const modelLabel = health.llm_model ? `${providerLabel} · ${health.llm_model}` : providerLabel;
  const isLocalCold = Boolean(health.llm_configured && health.llm_is_local && !health.ollama_warm);

  const handleWarmup = async () => {
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setWarming(true);
    setElapsedSec(0);
    setWarmFeedback(null);
    setWarmError(null);
    try {
      const res = await warmupLlm(ctrl.signal);
      const merged: HealthResponse = {
        ...health,
        ollama_warm: res.ollama_warm,
        llm_model: res.model ?? health.llm_model,
        vision_model: res.vision_model ?? health.vision_model,
      };
      onHealthChange?.(merged);
      if (res.warmed || res.ollama_warm) {
        setWarmFeedback(`已预热 (${(res.latency_ms / 1000).toFixed(1)}s)`);
      } else {
        setWarmError(res.detail || "预热未完成");
      }
      getHealth(ctrl.signal)
        .then((fresh) => onHealthChange?.(fresh))
        .catch(() => {
          // keep merged state if follow-up refresh fails
        });
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setWarmError(err instanceof Error ? err.message : "预热模型失败");
      }
    } finally {
      setWarming(false);
    }
  };

  return (
    <div className={`inline-flex flex-wrap items-center gap-1.5 text-[11px] ${className}`}>
      <span
        className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-medium ${
          health.llm_configured
            ? "border-slate-200 bg-slate-50 text-slate-700"
            : "border-slate-200 bg-slate-100 text-slate-600"
        }`}
        title={health.llm_configured ? `当前推理模型：${modelLabel}` : "未配置在线或本地大模型，使用确定性规则引擎"}
      >
        <Cpu className="h-3 w-3 text-slate-500" />
        <span className="font-mono">{health.llm_configured ? modelLabel : `离线规则 (${providerLabel})`}</span>
      </span>

      {health.llm_configured && (
        <>
          {health.ollama_warm ? (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-emerald-300 bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700"
              title={warmFeedback || "模型已常驻显存，可直接响应"}
            >
              <CheckCircle2 className="h-3 w-3" />
              <span>已预热</span>
            </span>
          ) : health.llm_is_local ? (
            <span
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 font-medium text-amber-800"
              title="本地模型尚未加载到显存，首次推理约需 60–90 秒"
            >
              <Flame className="h-3 w-3 text-amber-600" />
              <span>冷态约66s冷启</span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
              <CheckCircle2 className="h-3 w-3" />
              <span>云端就绪</span>
            </span>
          )}
        </>
      )}

      {health.vision_configured && (
        <span
          className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700"
          title={health.vision_model ? `视觉识别模型：${health.vision_model}` : "视觉识别已就绪"}
        >
          <Eye className="h-3 w-3" />
          <span>{health.vision_model ? `视觉 ${health.vision_model}` : "视觉已就绪"}</span>
        </span>
      )}

      {isLocalCold && (
        <button
          type="button"
          onClick={() => void handleWarmup()}
          disabled={warming}
          className="inline-flex items-center gap-1 rounded-full border border-amber-400 bg-amber-100/80 px-2.5 py-0.5 font-semibold text-amber-900 hover:bg-amber-200 disabled:opacity-60 transition"
        >
          {warming ? <Loader2 className="h-3 w-3 animate-spin" /> : <Flame className="h-3 w-3 text-amber-700" />}
          <span>{warming ? `预热中 ${elapsedSec}s…` : "预热模型"}</span>
        </button>
      )}

      {warmFeedback && health.ollama_warm && (
        <span className="text-[10px] text-emerald-700 font-medium">{warmFeedback}</span>
      )}

      {warmError && (
        <span className="text-[10px] text-rose-600 font-medium" title={warmError}>
          {warmError}
        </span>
      )}
    </div>
  );
}
