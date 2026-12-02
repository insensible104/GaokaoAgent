export type RunStatus =
  | "pending"
  | "running"
  | "paused"
  | "waiting_human"
  | "completed"
  | "blocked"
  | "failed"
  | "cancelled";

export interface HarnessEvent {
  event_id: string;
  run_id: string;
  sequence: number;
  event_type: string;
  payload: Record<string, unknown>;
  artifact_refs: string[];
  actor: string;
  timestamp: string;
  idempotency_key: string;
}

export interface HumanTask {
  task_id: string;
  run_id: string;
  kind: string;
  prompt: string;
  required_fields: string[];
  status: "open" | "resolved" | "cancelled" | string;
  response?: Record<string, unknown> | null;
  created_at: string;
  resolved_at?: string | null;
}

export interface HumanTaskResponse {
  source_title?: string;
  source_url?: string;
  excerpt?: string;
  captured_at?: string;
  review_action?: string;
  task_id?: string;
  claim?: string;
  evidence_text?: string;
}

export interface ReviewedEvidenceCardInput {
  task_id: string;
  claim: string;
  source_title: string;
  source_url: string;
  excerpt: string;
  captured_at: string;
  review_action: string;
  source_type?: string;
  confidence?: string;
}

export interface EvidenceFlowArtifactContent {
  outcome?: string;
  warnings?: string[];
  blocked_reasons?: string[];
  missing_p0_task_ids?: string[];
  claim_boundary?: string;
  [key: string]: unknown;
}

export interface Evidence {
  evidence_id: string;
  source_id: string;
  source_version: string;
  content: string;
  status: string;
  provenance: string;
}

export interface Claim {
  claim_id: string;
  text: string;
  evidence_refs: string[];
  confidence_boundary: string;
  status: string;
}

export interface Artifact {
  artifact_id: string;
  run_id: string;
  kind: string;
  content: Record<string, unknown>;
  created_at: string;
}

export interface Gate {
  gate_id: string;
  status: "pass" | "revise" | "blocked" | "human_review";
  reason: string;
  criteria_version: string;
}

export interface RunProjection {
  run_id: string;
  case_id: string;
  scenario_id: string;
  status: RunStatus;
  current_stage?: string | null;
  artifacts: Artifact[];
  evidence: Evidence[];
  claims: Claim[];
  decision?: Record<string, unknown> | null;
  gate?: Gate | null;
  human_tasks: HumanTask[];
}

export interface ReplayResult {
  run_id: string;
  matches: boolean;
  persisted_fingerprint: string;
  replayed_fingerprint: string;
}

export interface RetryResult {
  source_run_id: string;
  run: {
    run_id: string;
    case_id: string;
    scenario_id: string;
    status: RunStatus;
  };
}

export type StreamState = "idle" | "connecting" | "connected" | "reconnecting" | "closed" | "error";
