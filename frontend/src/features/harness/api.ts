import type {
  Artifact,
  HarnessEvent,
  HumanTaskResponse,
  ReplayResult,
  RetryResult,
  RunProjection,
} from "./types";

export class HarnessApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "HarnessApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const request = async <T>(path: string, init?: RequestInit): Promise<T> => {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!response.ok) {
    let payload: { error?: { code?: string; message?: string; details?: unknown } } | null = null;
    try {
      payload = await response.json();
    } catch {
      // Preserve a useful error even when an upstream proxy returns non-JSON.
    }
    const error = payload?.error;
    throw new HarnessApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `Harness request failed: ${response.status}`,
      error?.details,
    );
  }
  return response.json() as Promise<T>;
};

export const createCase = (payload: {
  case_id: string;
  scenario_id: string;
  inputs: Record<string, unknown>;
}) => request<{ case_id: string }>("/api/v1/cases", { method: "POST", body: JSON.stringify(payload) });

export const createRun = (caseId: string) =>
  request<{ run_id: string }>("/api/v1/runs", { method: "POST", body: JSON.stringify({ case_id: caseId }) });

export const fetchProjection = (runId: string) => request<RunProjection>(`/api/v1/runs/${runId}`);

export const fetchEvents = (runId: string) => request<HarnessEvent[]>(`/api/v1/runs/${runId}/events`);

export const fetchArtifacts = (runId: string) => request<Artifact[]>(`/api/v1/runs/${runId}/artifacts`);

export const cancelRun = (runId: string, reason?: string) =>
  request<RunProjection>(`/api/v1/runs/${runId}/cancel`, {
    method: "POST",
    body: JSON.stringify({ reason: reason ?? "cancelled from Harness workspace" }),
  });

export const retryRun = (runId: string) =>
  request<RetryResult>(`/api/v1/runs/${runId}/retry`, { method: "POST" });

export const respondHumanTask = (taskId: string, response: HumanTaskResponse | string) =>
  request(`/api/v1/human-tasks/${taskId}/respond`, {
    method: "POST",
    body: JSON.stringify({
      response: typeof response === "string"
        ? { evidence_text: response }
        : { ...response, evidence_text: response.evidence_text ?? response.excerpt },
    }),
  });

export const replayRun = (runId: string) => request<ReplayResult>(`/api/v1/runs/${runId}/replay`, { method: "POST" });
