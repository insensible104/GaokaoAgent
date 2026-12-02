import { createCase, createRun, fetchProjection } from "./api";
import type { RunProjection, RunStatus } from "./types";

export interface UserAnalysisInput {
  message: string;
  score?: number;
  rank?: number;
  subject_group?: string;
  scores?: Record<string, number>;
  delivery_profile?: unknown;
}

export interface UserHarnessRun {
  caseId: string;
  runId: string;
}

export type UserHarnessStatus = RunStatus | "starting" | "unavailable";

const createUserId = (prefix: string) => {
  const suffix = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID().replace(/-/g, "").slice(0, 12)
    : `${Date.now()}${Math.random().toString(16).slice(2, 10)}`;
  return `${prefix}_${suffix}`;
};

function buildBackgroundModelPrompt(input: UserAnalysisInput): string {
  const profile = {
    message: input.message,
    score: input.score,
    rank: input.rank,
    subject_group: input.subject_group,
    subject_scores: input.scores,
    delivery_profile: input.delivery_profile,
  };
  return [
    "你是 PathFinder 的后台候选草稿助手。",
    "请基于用户资料生成一个候选建议草稿，不得声称真实录取结果，也不得把草稿当作已核验事实。",
    "只输出严格 JSON，字段必须是 candidate 和 rationale，两个字段都使用简体中文。",
    `用户资料：${JSON.stringify(profile)}`,
  ].join("\n");
}

export async function startUserHarnessRun(input: UserAnalysisInput): Promise<UserHarnessRun> {
  const caseId = createUserId("case_user");
  await createCase({
    case_id: caseId,
    scenario_id: "real_case_v0",
    inputs: {
      source_text: input.message,
      product_flow: "gaokao_admission_planning",
      score: input.score,
      rank: input.rank,
      subject_group: input.subject_group,
      subject_scores: input.scores,
      delivery_profile: input.delivery_profile,
      model_prompt: buildBackgroundModelPrompt(input),
      prompt_version: "pathfinder-user-background:v1",
      max_tokens: 256,
    },
  });
  const run = await createRun(caseId);
  return { caseId, runId: run.run_id };
}

export async function readUserHarnessRun(runId: string): Promise<RunProjection> {
  return fetchProjection(runId);
}
