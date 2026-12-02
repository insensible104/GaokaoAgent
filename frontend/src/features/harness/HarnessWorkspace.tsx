import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ClipboardCheck,
  FileText,
  GitBranch,
  LoaderCircle,
  RefreshCw,
  RotateCcw,
  Send,
  SquareActivity,
  Wifi,
  XCircle,
} from "lucide-react";

import {
  cancelRun,
  createCase,
  createRun,
  fetchArtifacts,
  fetchEvents,
  fetchProjection,
  replayRun,
  respondHumanTask,
  retryRun,
} from "./api";
import type {
  Artifact,
  EvidenceFlowArtifactContent,
  HarnessEvent,
  HumanTaskResponse,
  ReplayResult,
  ReviewedEvidenceCardInput,
  RunProjection,
  StreamState,
} from "./types";
import "./harness.css";

type Scenario = "real_case_v0" | "evidence_flow_v1" | "blocked_evidence_v0";

const scenarioLabels: Record<Scenario, string> = {
  real_case_v0: "真实案例演练",
  evidence_flow_v1: "证据流审核",
  blocked_evidence_v0: "人工补证恢复",
};

const scenarioDescriptions: Record<Scenario, string> = {
  real_case_v0: "载入广东高校机会案例，自动跑完整链路。",
  evidence_flow_v1: "按既有证据审核流程检查来源和主张。",
  blocked_evidence_v0: "模拟缺证场景，系统会在需要时请你补充一条来源。",
};

const scenarioActionLabels: Record<Scenario, string> = {
  real_case_v0: "开始案例演练",
  evidence_flow_v1: "开始证据审核",
  blocked_evidence_v0: "开始人工恢复演练",
};

const statusLabels: Record<string, string> = {
  ready: "等待开始",
  pending: "排队中",
  running: "执行中",
  paused: "已暂停",
  waiting_human: "等待人工",
  completed: "已完成",
  blocked: "已阻断",
  failed: "执行失败",
  cancelled: "已取消",
};

const streamLabels: Record<string, string> = {
  idle: "未连接",
  connecting: "连接中",
  connected: "实时同步",
  reconnecting: "重新连接",
  closed: "已关闭",
  error: "连接异常",
};

const eventLabels: Record<string, string> = {
  run_created: "创建运行",
  run_claimed: "Worker 接管",
  stage_started: "阶段开始",
  model_decision: "模型决策",
  tool_called: "调用工具",
  tool_succeeded: "工具完成",
  tool_failed: "工具失败",
  artifact_created: "生成产物",
  evidence_admitted: "证据纳入",
  claim_created: "形成主张",
  decision_created: "形成决策",
  gate_decided: "门禁判定",
  human_requested: "请求人工审核",
  human_responded: "人工已响应",
  run_paused: "运行暂停",
  run_resumed: "运行恢复",
  run_completed: "运行完成",
  run_failed: "运行失败",
  run_cancelled: "运行取消",
};

const actorLabels: Record<string, string> = {
  api: "控制台",
  worker: "Worker",
  workflow: "工作流",
  evidence_flow: "证据流",
  human: "人工审核",
  model: "模型",
};

const fieldLabels: Record<string, string> = {
  task_id: "任务编号",
  claim: "待支持主张",
  source_title: "来源标题",
  source_url: "来源链接",
  excerpt: "证据摘录",
  captured_at: "采集日期",
  review_action: "审核动作",
  evidence_text: "证据文本",
};

const evidenceStatusLabels: Record<string, string> = {
  admitted: "已纳入",
  draft: "待审核",
  candidate: "候选",
};

const artifactLabels: Record<string, string> = {
  evidence_bundle: "证据包",
  evidence_flow: "证据流报告",
  model_call_trace: "模型调用记录",
};

const boundaryLabels: Record<string, string> = {
  construction_process: "构建过程证据",
  fixture_only: "固定样例证据",
};

const outcomeLabels: Record<string, string> = {
  pass: "通过",
  human_required: "需要人工审核",
  blocked: "已阻断",
  revise: "需要修改",
};

const stageLabels: Record<string, string> = {
  evidence: "证据整理",
  evidence_flow: "证据流审核",
  decision: "决策整理",
  gate: "门禁判定",
  human_review: "人工审核",
};

const labelFor = (labels: Record<string, string>, value: string | null | undefined, fallback = "未标注") =>
  value ? labels[value] ?? value : fallback;

const emptyReviewedEvidence: ReviewedEvidenceCardInput = {
  task_id: "",
  claim: "",
  source_title: "",
  source_url: "",
  excerpt: "",
  captured_at: "",
  review_action: "",
};

const emptyHumanResponse: HumanTaskResponse = {
  source_title: "",
  source_url: "",
  excerpt: "",
  captured_at: "",
  review_action: "",
  task_id: "",
  claim: "",
};

const isEvidenceFlowContent = (value: Record<string, unknown>): value is EvidenceFlowArtifactContent =>
  value.outcome !== undefined || value.warnings !== undefined || value.blocked_reasons !== undefined;

export function HarnessWorkspace() {
  const [scenario, setScenario] = useState<Scenario>("real_case_v0");
  const [sourceText, setSourceText] = useState("官方来源样例");
  const [province, setProvince] = useState("广东");
  const [schoolName, setSchoolName] = useState("华南理工大学");
  const [majorName, setMajorName] = useState("智能制造与数据工程机会路径");
  const [targetYear, setTargetYear] = useState("2026");
  const [reviewedEvidence, setReviewedEvidence] = useState<ReviewedEvidenceCardInput>(emptyReviewedEvidence);
  const [caseId, setCaseId] = useState<string>();
  const [runId, setRunId] = useState<string>();
  const [projection, setProjection] = useState<RunProjection>();
  const [events, setEvents] = useState<HarnessEvent[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [humanResponse, setHumanResponse] = useState<HumanTaskResponse>(emptyHumanResponse);
  const [replay, setReplay] = useState<ReplayResult>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [streamState, setStreamState] = useState<StreamState>("idle");

  const refresh = useCallback(async (activeRunId: string) => {
    const [nextProjection, nextEvents, nextArtifacts] = await Promise.all([
      fetchProjection(activeRunId),
      fetchEvents(activeRunId),
      fetchArtifacts(activeRunId),
    ]);
    setProjection(nextProjection);
    setEvents(nextEvents);
    setArtifacts(nextArtifacts);
  }, []);

  useEffect(() => {
    if (!runId) return;
    let disposed = false;
    const eventNames = [
      "run_created",
      "run_claimed",
      "stage_started",
      "model_decision",
      "tool_called",
      "tool_succeeded",
      "tool_failed",
      "artifact_created",
      "evidence_admitted",
      "claim_created",
      "decision_created",
      "gate_decided",
      "human_requested",
      "human_responded",
      "run_paused",
      "run_resumed",
      "run_completed",
      "run_failed",
      "run_cancelled",
    ];

    void refresh(runId).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason)));
    setStreamState("connecting");
    const stream = new EventSource(`/api/v1/runs/${runId}/events/stream`);
    const onEvent = () => {
      void refresh(runId).catch((reason: unknown) => {
        if (!disposed) setError(reason instanceof Error ? reason.message : String(reason));
      });
    };
    const onOpen = () => {
      if (!disposed) setStreamState("connected");
    };
    const onError = () => {
      if (!disposed) setStreamState(stream.readyState === EventSource.CONNECTING ? "reconnecting" : "error");
    };
    const onStreamEnd = () => {
      if (!disposed) setStreamState("closed");
      stream.close();
      onEvent();
    };
    stream.onopen = onOpen;
    stream.onerror = onError;
    stream.addEventListener("stream_end", onStreamEnd);
    eventNames.forEach((eventName) => {
      stream.addEventListener(eventName, onEvent);
    });
    return () => {
      disposed = true;
      stream.close();
    };
  }, [refresh, runId]);

  const openTask = useMemo(
    () => projection?.human_tasks.find((task) => task.status === "open"),
    [projection],
  );

  const evidenceFlowArtifact = useMemo(
    () => artifacts.find((artifact) => artifact.kind === "evidence_flow" && isEvidenceFlowContent(artifact.content)),
    [artifacts],
  );

  const evidenceFlowContent = evidenceFlowArtifact?.content as EvidenceFlowArtifactContent | undefined;

  const updateReviewedEvidence = (field: keyof ReviewedEvidenceCardInput, value: string) => {
    setReviewedEvidence((current) => ({ ...current, [field]: value }));
  };

  const updateHumanResponse = (field: keyof HumanTaskResponse, value: string) => {
    setHumanResponse((current) => ({ ...current, [field]: value }));
  };

  const startRun = async () => {
    setBusy(true);
    setError(undefined);
    setReplay(undefined);
    try {
      const nextCaseId = `case_${scenario}_${Date.now()}`;
      const hasReviewedEvidence = Object.values(reviewedEvidence).some((value) => value.trim());
      if (scenario === "evidence_flow_v1") {
        if (!province.trim() || !schoolName.trim() || !majorName.trim() || !targetYear.trim()) {
          throw new Error("请填写省份、学校、专业和目标年份。");
        }
        if (hasReviewedEvidence && (!reviewedEvidence.task_id.trim() || !reviewedEvidence.claim.trim())) {
          throw new Error("提交审核证据时，任务编号和待支持主张不能为空。");
        }
      }
      const inputs = scenario === "real_case_v0"
        ? { source_text: sourceText }
        : scenario === "evidence_flow_v1"
          ? {
              flow: "evidence",
              province: province.trim(),
              school_name: schoolName.trim(),
              major_name: majorName.trim(),
              target_year: Number(targetYear),
              ...(hasReviewedEvidence ? { reviewed_evidence_cards: [reviewedEvidence] } : {}),
            }
          : {};
      await createCase({
        case_id: nextCaseId,
        scenario_id: scenario,
        inputs,
      });
      const createdRun = await createRun(nextCaseId);
      setCaseId(nextCaseId);
      setRunId(createdRun.run_id);
      setProjection(undefined);
      setEvents([]);
      setArtifacts([]);
      setHumanResponse(emptyHumanResponse);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const cancelCurrentRun = async () => {
    if (!runId) return;
    setBusy(true);
    setError(undefined);
    try {
      setProjection(await cancelRun(runId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const retryCurrentRun = async () => {
    if (!runId) return;
    setBusy(true);
    setError(undefined);
    try {
      const retried = await retryRun(runId);
      setRunId(retried.run.run_id);
      setProjection(undefined);
      setEvents([]);
      setArtifacts([]);
      setReplay(undefined);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const respond = async () => {
    if (!openTask) return;
    const response = {
      ...humanResponse,
      task_id: humanResponse.task_id?.trim() || openTask.task_id,
      evidence_text: humanResponse.evidence_text?.trim() || humanResponse.excerpt?.trim() || "",
    };
    if (!response.evidence_text) return;
    setBusy(true);
    try {
      await respondHumanTask(openTask.task_id, response);
      setHumanResponse(emptyHumanResponse);
      if (runId) await refresh(runId);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const replayCurrentRun = async () => {
    if (!runId) return;
    setBusy(true);
    try {
      setReplay(await replayRun(runId));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      setBusy(false);
    }
  };

  const status = projection?.status;
  const terminal = status === "completed" || status === "failed" || status === "blocked" || status === "cancelled";
  const canCancel = Boolean(runId && status && ["pending", "running", "waiting_human", "paused"].includes(status));
  const canRetry = Boolean(runId && status && ["failed", "blocked", "cancelled"].includes(status));
  const statusIcon = status === "completed" ? <CheckCircle2 size={16} /> : status === "failed" || status === "blocked" ? <XCircle size={16} /> : <SquareActivity size={16} />;

  return (
    <main className="harness-shell">
      <header className="harness-header">
        <div>
          <p className="harness-kicker">PathFinder · 智能运行台 1.0</p>
          <h1>运行工作台</h1>
          <p className="harness-boundary">让每一步证据、决策和人工审核都可追踪、可恢复、可复盘。</p>
        </div>
        <div className="harness-header-meta">
          <span className="harness-version">本地控制平面</span>
          <div className={`harness-status status-${status ?? "ready"}`}>{statusIcon} {labelFor(statusLabels, status, "等待开始")}</div>
        </div>
      </header>

      <section className="harness-grid">
        <form className="harness-panel harness-launch" onSubmit={(event) => { event.preventDefault(); void startRun(); }}>
          <div className="panel-title"><GitBranch size={17} /><span><small>第一步</small>启动一条演练流程</span></div>
          <p className="panel-intro">选择一个可重复的场景，观察从输入到复盘的完整链路。当前：<strong>{scenarioLabels[scenario]}</strong></p>
          <label>
            演练场景
            <select value={scenario} onChange={(event) => setScenario(event.target.value as Scenario)}>
              <option value="real_case_v0">真实案例演练 · 自动完成</option>
              <option value="evidence_flow_v1">证据流审核 · 需要来源</option>
              <option value="blocked_evidence_v0">人工补证恢复 · 暂停后继续</option>
            </select>
          </label>
          <div className="preset-card">
            <div className="preset-card-topline"><span className="preset-dot" />已准备好的流程</div>
            <strong>{scenarioLabels[scenario]}</strong>
            <p>{scenarioDescriptions[scenario]}</p>
          </div>
          {scenario === "real_case_v0" && (
            <label className="advanced-field-hidden">
              样例输入
              <textarea aria-label="样例输入" value={sourceText} onChange={(event) => setSourceText(event.target.value)} rows={3} />
            </label>
          )}
          {scenario === "evidence_flow_v1" && (
            <details className="advanced-inputs">
              <summary>高级设置：编辑证据流输入</summary>
              <p className="advanced-inputs-note">默认已载入上一版流程的案例资料。只有需要替换学校、专业或审核来源时才需要展开。</p>
              <>
              <div className="field-grid">
                <label>
                  省份
                  <input value={province} onChange={(event) => setProvince(event.target.value)} required />
                </label>
                <label>
                  目标年份
                  <input type="number" min="2020" max="2100" value={targetYear} onChange={(event) => setTargetYear(event.target.value)} required />
                </label>
              </div>
              <label>
                学校
                <input value={schoolName} onChange={(event) => setSchoolName(event.target.value)} placeholder="例如：中山大学" required />
              </label>
              <label>
                专业
                <input value={majorName} onChange={(event) => setMajorName(event.target.value)} placeholder="例如：智能制造工程" required />
              </label>
              <fieldset className="structured-fields">
                <legend>已审核证据（可选）</legend>
                <div className="field-grid">
                  <label>
                    任务编号
                    <input value={reviewedEvidence.task_id} onChange={(event) => updateReviewedEvidence("task_id", event.target.value)} placeholder="例如：官方招生计划" />
                  </label>
                  <label>
                    待支持主张
                    <input value={reviewedEvidence.claim} onChange={(event) => updateReviewedEvidence("claim", event.target.value)} placeholder="例如：官方录取规则" />
                  </label>
                </div>
                <label>
                  source_title
                  <input aria-label="来源标题" value={reviewedEvidence.source_title} onChange={(event) => updateReviewedEvidence("source_title", event.target.value)} placeholder="来源标题" />
                </label>
                <label>
                  source_url
                  <input aria-label="来源链接" type="url" value={reviewedEvidence.source_url} onChange={(event) => updateReviewedEvidence("source_url", event.target.value)} placeholder="https://..." />
                </label>
                <label>
                  excerpt
                  <textarea aria-label="证据摘录" value={reviewedEvidence.excerpt} onChange={(event) => updateReviewedEvidence("excerpt", event.target.value)} placeholder="粘贴可核验的原文摘录" rows={3} />
                </label>
                <div className="field-grid">
                  <label>
                    captured_at
                    <input aria-label="采集日期" value={reviewedEvidence.captured_at} onChange={(event) => updateReviewedEvidence("captured_at", event.target.value)} placeholder="2026-08-03" />
                  </label>
                  <label>
                    review_action
                    <input aria-label="审核动作" value={reviewedEvidence.review_action} onChange={(event) => updateReviewedEvidence("review_action", event.target.value)} placeholder="已审核" />
                  </label>
                </div>
              </fieldset>
              </>
            </details>
          )}
          <button className="primary-button" disabled={busy} type="submit"><Send size={16} /> {scenarioActionLabels[scenario]}</button>
          {caseId && <code>{caseId}</code>}
          {runId && <code>{runId}</code>}
        </form>

        <section className="harness-panel">
          <div className="panel-title"><ClipboardCheck size={17} /><span><small>第二步</small>查看运行投影</span></div>
          <p className="panel-intro">这里是当前运行的单一事实视图，数据来自事件流重建。</p>
          <div className="projection-row"><span>运行状态</span><strong>{labelFor(statusLabels, projection?.status, "尚未开始")}</strong></div>
          <div className="projection-row"><span>当前阶段</span><strong>{labelFor(stageLabels, projection?.current_stage, "尚未分配")}</strong></div>
          <div className="projection-row"><span>已纳入证据</span><strong>{projection?.evidence.length ?? 0} 条</strong></div>
          <div className="projection-row"><span>形成主张</span><strong>{projection?.claims.length ?? 0} 条</strong></div>
          <div className="projection-row"><span>门禁结果</span><strong>{labelFor(outcomeLabels, projection?.gate?.status, "尚未判定")}</strong></div>
          <div className="projection-row"><span>事件数量</span><strong>{events.length} 条</strong></div>
          <div className="projection-row"><span>实时连接</span><strong className={`stream-${streamState}`}>{labelFor(streamLabels, streamState)}</strong></div>
          <div className="action-row">
            <button className="secondary-button" disabled={!runId || busy} onClick={() => runId && void refresh(runId)} type="button"><RefreshCw size={16} /> 刷新</button>
            <button className="secondary-button" disabled={!runId || busy} onClick={() => void replayCurrentRun()} type="button"><GitBranch size={16} /> 复盘</button>
            <button className="secondary-button" disabled={!canCancel || busy} onClick={() => void cancelCurrentRun()} type="button"><XCircle size={16} /> 取消</button>
            <button className="secondary-button" disabled={!canRetry || busy} onClick={() => void retryCurrentRun()} type="button"><RotateCcw size={16} /> 重试</button>
          </div>
          {replay && <p className={replay.matches ? "replay-pass" : "replay-fail"}>{replay.matches ? "复盘结果与当前投影一致" : "复盘结果与当前投影不一致"}</p>}
        </section>
      </section>

      {openTask && (
        <section className="harness-panel human-task">
          <div className="panel-title"><ClipboardCheck size={17} /><span><small>需要人工介入</small>补充一条可核验来源</span></div>
          <p>{openTask.prompt}</p>
          <p className="harness-note">必填信息：{openTask.required_fields.map((field) => fieldLabels[field] ?? field).join("、") || "证据文本"}</p>
          <div className="field-grid human-task-fields">
            <label>任务编号<input aria-label="任务编号" value={humanResponse.task_id} onChange={(event) => updateHumanResponse("task_id", event.target.value)} placeholder={openTask.task_id} /></label>
            <label>待支持主张<input aria-label="待支持主张" value={humanResponse.claim} onChange={(event) => updateHumanResponse("claim", event.target.value)} placeholder="这条来源支持什么结论" /></label>
            <label>来源标题<input aria-label="来源标题" value={humanResponse.source_title} onChange={(event) => updateHumanResponse("source_title", event.target.value)} /></label>
            <label>来源链接<input aria-label="来源链接" type="url" value={humanResponse.source_url} onChange={(event) => updateHumanResponse("source_url", event.target.value)} /></label>
            <label>采集日期<input aria-label="采集日期" value={humanResponse.captured_at} onChange={(event) => updateHumanResponse("captured_at", event.target.value)} /></label>
            <label>审核动作<input aria-label="审核动作" value={humanResponse.review_action} onChange={(event) => updateHumanResponse("review_action", event.target.value)} placeholder="已审核" /></label>
          </div>
          <label className="wide-field">证据摘录<textarea aria-label="证据摘录" value={humanResponse.excerpt} onChange={(event) => updateHumanResponse("excerpt", event.target.value)} placeholder="粘贴来源中的关键原文，便于后续复核" rows={4} /></label>
          <button className="primary-button" disabled={busy || !humanResponse.excerpt?.trim()} onClick={() => void respond()} type="button"><CheckCircle2 size={16} /> 提交并恢复运行</button>
        </section>
      )}

      {(projection?.evidence.length || artifacts.length) ? (
        <section className="harness-grid review-grid">
          <section className="harness-panel evidence-review">
            <div className="panel-title"><ClipboardCheck size={17} /><span><small>证据层</small>已纳入证据</span></div>
            {projection?.evidence.map((evidence) => (
              <article className="evidence-item" key={evidence.evidence_id}>
                <div><strong>{evidence.source_id}</strong><span className={`evidence-badge evidence-${evidence.status}`}>{labelFor(evidenceStatusLabels, evidence.status)}</span></div>
                <p>{evidence.content}</p>
                <small>{labelFor(boundaryLabels, evidence.provenance, "来源信息")} · {evidence.source_version}</small>
              </article>
            ))}
            {!projection?.evidence.length && <p className="empty-state">当前还没有被纳入的证据。</p>}
          </section>
          <section className="harness-panel artifact-review">
            <div className="panel-title"><FileText size={17} /><span><small>产物层</small>运行产物</span></div>
            {evidenceFlowContent && (
              <div className="flow-summary">
                <strong>证据流结果：{labelFor(outcomeLabels, evidenceFlowContent.outcome, "未判定")}</strong>
                {evidenceFlowContent.claim_boundary && <small>声明边界：{labelFor(boundaryLabels, evidenceFlowContent.claim_boundary, "构建过程证据")}</small>}
                {!!evidenceFlowContent.warnings?.length && <div><span className="flow-label">注意事项</span><ul>{evidenceFlowContent.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></div>}
                {!!evidenceFlowContent.blocked_reasons?.length && <div><span className="flow-label">阻断原因</span><ul>{evidenceFlowContent.blocked_reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul></div>}
              </div>
            )}
            {artifacts.map((artifact) => (
              <article className="artifact-item" key={artifact.artifact_id}>
                <strong>{labelFor(artifactLabels, artifact.kind, "运行产物")}</strong>
                <code>{artifact.artifact_id}</code>
                <pre>{JSON.stringify(artifact.content, null, 2)}</pre>
              </article>
            ))}
            {!artifacts.length && <p className="empty-state">当前还没有生成运行产物。</p>}
          </section>
        </section>
      ) : null}

      <section className="harness-panel timeline-panel">
        <div className="panel-title"><SquareActivity size={17} /><span><small>事件层</small>运行时间线</span></div>
        {events.length === 0 && <p className="empty-state">运行后，事件会按时间顺序出现在这里。</p>}
        <ol className="timeline-list">
          {events.map((event) => <li key={event.event_id}><span>{String(event.sequence).padStart(2, "0")}</span><strong>{labelFor(eventLabels, event.event_type)}</strong><small>{labelFor(actorLabels, event.actor)}</small></li>)}
        </ol>
      </section>
      {error && <p className="harness-error"><AlertCircle size={16} /> {error}</p>}
      {streamState === "reconnecting" && !terminal && <p className="harness-stream-note"><Wifi size={16} /> 正在重新连接实时事件流……</p>}
      {streamState === "error" && <p className="harness-error"><AlertCircle size={16} /> 实时事件流暂时不可用，请点击“刷新”重试。</p>}
      {streamState === "closed" && terminal && <p className="harness-stream-note"><LoaderCircle size={16} /> 已收到终态事件，实时连接已关闭。</p>}
    </main>
  );
}
