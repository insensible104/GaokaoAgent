# PathFinder Agent Harness 1.0 完整实现计划

> Current checkpoint: `1.0` (contract-frozen vertical slice plus durable
> runtime, independent Worker, provider adapters, Evidence Flow, health/readiness,
> deployment assets, and desktop/mobile frontend E2E). Docker images and a
> three-service Compose runtime have now been verified on this host using
> configurable host ports. No admission-outcome claim is made.

## 0.1 Implemented In This Checkpoint

- The Runtime now explicitly invokes an injected `EvidenceFlow` for
  `evidence_flow_v1`, persists its artifact, admitted evidence, claims,
  decision, gate, HumanTask, terminal status, and replayable events.
- API and independent Worker share a configuration-only builder. Providers are
  opt-in: `PATHFINDER_HARNESS_MODEL_PROVIDER=deepseek` and
  `PATHFINDER_HARNESS_EVIDENCE_FLOW=legacy`.
- The frontend exposes deterministic scenarios plus structured Evidence Flow
  input and HumanTask response fields. The legacy UI remains the default.
- The independent Worker has a real subprocess test covering stale lease
  recovery, retry, checkpointing, cancellation, and duplicate suppression.
- `LegacyFlowAdapter` is exported as a versioned, JSON-only injection boundary;
  it does not import LangGraph or place the legacy graph in the new control plane.
- Current verification: 56 focused Harness tests passed, Python compile passed,
  frontend build passed, Playwright desktop/mobile E2E passed, frontend lint
  passed with three pre-existing warnings, deployment static checks passed,
  Compose configuration passed, and `git diff --check` passed with the existing
  `main.tsx` CRLF warning.
- Real DeepSeek smoke passed with one request; the trace and claim boundary are
  recorded in `docs/research_runs/2026-08-03-harness-deepseek-live-smoke.md`.

## 0.2 Explicitly Still Open

- Actual invocation of the old LangGraph runner through `LegacyFlowAdapter` is
  intentionally not enabled by default and remains an injected integration task.
- Complete high-stakes Agent migration is not part of Harness 1.0.
- Real admission outcome labels and expert-reviewed effectiveness evidence.

状态：实施计划，尚未声称完成。

## 0. 目标校准

当前已存在的是 `1.0-alpha.1` 最小垂直切片：契约、SQLite、deterministic
Worker、FastAPI、SSE、最小 UI 和 fixture 测试。它不是完整 Harness 1.0。

完整 1.0 的验收对象是：

```text
Case -> Run -> API Command -> durable Worker -> Model/Tool Adapter
     -> RunEvent -> Artifact Bundle -> Projection -> SSE -> UI
     -> HumanTask -> Resume -> Replay -> Evaluation -> Handoff
```

真实 DeepSeek 调用只证明 Provider/Adapter/Flow 的运行和审计能力，不证明
真实 2026 录取结果，也不替代官方数据、专家审核或真实结果验证。

## 1. 固定边界

### 必须保留

- React + TypeScript + Vite
- FastAPI API
- 独立 Python Worker
- SQLite 本地实现和 Repository 抽象
- REST commands + SSE events
- `domain` 不依赖 FastAPI、React、LangGraph、LLM
- Legacy LangGraph 只位于 Adapter/Legacy Flow 边界
- 现有 Evidence Autopilot ledger、附件脱敏和 delivery gate 语义

### 当前不做

- 不用 RL/GRPO 作为 Runtime 控制面
- 不先引入 Celery、Temporal、Redis 或 MCP 平台
- 不迁移全部高考 Agent 节点
- 不把模型文本直接写入 Evidence、Gate 或最终 Decision
- 不把 DeepSeek smoke 结果包装成录取效果

## 2. 依赖图与并行边界

```text
Contract + Scenario Registry
          |
          +--> Runtime / Store / Worker
          |          |
          |          +--> Model Adapter / Tool Registry
          |          |          |
          |          +----------+--> Evidence Flow
          |
          +--> API / OpenAPI / SSE
          |          |
          |          +--> Frontend Projection / HumanTask UI
          |
          +--> Evaluation / Replay / Audit

Legacy LangGraph --> LegacyFlowAdapter --> Flow/Runtime
Existing Evidence Autopilot --> EvidenceFlowAdapter --> Flow/Runtime
```

契约、状态机和 Evidence Admission 规则由一个集成负责人串行维护。Runtime、
API/Worker、Frontend、Evaluation 可以在契约冻结后并行，但不得各自定义
`RunStatus`、`RunEvent` 或 Gate。

## 3. 阶段计划

### Phase 0：基线审计与施工准备

目标：把当前状态和真实缺口变成可执行清单。

工作：

- 记录 branch、HEAD、dirty files，不覆盖用户改动。
- 审计 `utils/llm_factory.py`、旧 `main.py`、Evidence Autopilot、reviewed
  evidence store、附件 store、delivery gate 和已有 smoke tests。
- 明确 DeepSeek 的本地 `.env` 入口、模型、base URL、超时和成本记录方式。
- 建立 Scenario Registry 和 `Definition of Done`。

出口：

- 现有测试基线可重复。
- 旧入口、旧数据和新控制面边界有文件级清单。
- 没有凭空声称 DeepSeek 或真实证据已经接入。

### Phase 1：正式契约与 Repository

目标：让所有后续实现只依赖一份契约。

交付：

- `Case`, `Run`, `RunEvent`, `Artifact`, `Evidence`, `Claim`, `Decision`,
  `Gate`, `HumanTask`, `ToolSpec`, `ModelCall`, `Checkpoint`, `Projection`。
- 版本化 Schema 和 JSON Schema/OpenAPI 导出。
- 完整 Run 状态迁移表、Event payload 约束、幂等键规则。
- `ScenarioSpec`：输入 fixture、期望事件、期望 Gate、Replay 断言和 claim
  boundary。
- SQLite Repository 接口和实现；禁止 Runtime 直接写 SQL。

测试：contract round-trip、非法 transition、非法 Evidence admission、
unknown event、幂等 append、schema compatibility。

### Phase 2：Durable Runtime 与常驻 Worker

目标：从 demo worker 变成可恢复执行系统。

交付：

- Reducer 从 Event 重建 Projection。
- Checkpoint 保存 stage、attempt、context ref 和已完成 action。
- Worker lease：claim token、heartbeat、lease expiry、stale run recovery。
- retry policy：recoverable / policy / human-required / fatal 分类。
- timeout、step budget、cost budget、cancel 和 graceful shutdown。
- Artifact Bundle：manifest、trace、evidence、claims、gate、evaluation。
- `--once` 保留用于测试，默认 Worker 支持持续 polling 和退出信号。

测试：进程中断恢复、lease 过期、重复 claim、重复 tool 不执行、retry 上限、
cancel、budget 超限、checkpoint resume、SQLite 并发。

### Phase 3：真实 Model Adapter 与 DeepSeek 验证

目标：使用已有 DeepSeek 能力，但将它置于可审计 Adapter 中。

交付：

- 从现有 `llm_factory.py` 抽出 `ModelAdapter` 接口，不让 Runtime 依赖
  LangChain 类型。
- DeepSeek OpenAI-compatible adapter：model snapshot、prompt bundle、
  request id、timeout、retry/backoff、token usage、latency、错误分类、
  redaction 和 raw response artifact policy。
- `FakeModelAdapter`：固定 JSON 输出，用于所有确定性测试。
- Structured output 校验失败时只能进入 retry/revise/human gate，不能直接
  形成 Claim/Evidence。
- DeepSeek smoke 只使用脱敏、低成本 fixture；API key 只从本机 `.env` 读取，
  不在聊天中传递。

验证分层：

1. adapter unit：mock HTTP，不产生费用；
2. provider contract：真实 DeepSeek API，单请求、固定 prompt、保存 trace；
3. flow smoke：真实 DeepSeek 只生成候选/计划，Evidence 仍需来源或人工审核；
4. failure smoke：超时、429、无效 JSON、空响应、API 错误；
5. audit：检查 trace、model version、prompt version、token、成本和 claim
   boundary。

### Phase 4：Evidence Flow 生产化

目标：把现有最成熟的 Evidence Autopilot 接入新 Runtime，而不是重写第二套。

交付：

- `EvidenceFlowAdapter` 对接现有 task generation、official source provider、
  reviewed evidence ledger、attachment/redaction 和 delivery gate。
- Research Worker 只能提交 `EvidenceCandidate`，不能直接 admission。
- Evidence Guardian 验证来源、版本、时间、适用性、附件脱敏和 reviewer。
- Claim 必须绑定 Evidence refs；无 refs 的结论只能是 hypothesis/blocked。
- blocked evidence 场景产生 HumanTask，人工响应后只重跑受影响 stage。
- `real_case_v0` 使用现有脱敏 fixture；新增一个经过审计的 live provider
  smoke，但不把 provider 成功等同于 admission outcome。

测试：官方来源 provider、ledger round-trip、attachment redaction、P0 gap、
counter-evidence、invalid capture、claim binding、delivery gate bypass。

### Phase 5：API、SSE 与 Frontend Workspace

目标：让 PM/审核者真正能操作 Run，而不是只看 build 通过。

交付：

- OpenAPI schema 与 typed frontend client 自动或半自动同步。
- Case/Run commands、projection queries、events、artifacts、human tasks、
  replay、cancel、retry。
- SSE 支持新事件、keep-alive、断线重连、`Last-Event-ID` 和 terminal close。
- UI 展示后端 Projection，不自行推断 Gate/Run 状态。
- Run Timeline、Evidence Review、Claim binding、Gate decision、HumanTask
  response、Replay result、error/retry/budget 状态。
- Legacy UI 默认保持可用，Harness surface 明确切换；最终再决定产品入口。

测试：API contract、SSE reconnect、projection consistency、human response、
mobile layout、Playwright desktop/mobile E2E。

### Phase 6：Evaluation 与 Replay

目标：让“运行了”与“效果更好”彻底分开。

交付：

- Scenario Registry：正常、blocked、provider failure、resume、replay、
  legacy comparison。
- Replay engine：同一 frozen Case、tool result、model policy 和 version
  下重建相同结构结果。
- Evaluation report：event completeness、evidence binding、gate bypass、
  human recovery、replay consistency、latency、cost、failure class。
- baseline：Fake deterministic policy、旧 Legacy Adapter、DeepSeek candidate
  policy，分别标注证据等级。
- Experiment audit：禁止 fake ground truth、模型自生成 reference、phantom
  result 和超范围 claim。

出口不是“通过率高”，而是每个结果都能追溯到真实 fixture、来源、trace 和
评测脚本；没有真实录取标签时，只报告 Harness/process 指标。

### Phase 7：Legacy Adapter 与推荐切片

目标：逐步接入高考判断核心，不让旧 SupervisorState 重新成为共享大状态。

顺序：

1. Legacy State Translator：旧 state <-> typed StageInput/StageOutput；
2. Quant Service Adapter：recall、ranking、portfolio、probability/calibration；
3. Criteria/Tradeoff Adapter：版本化硬约束和软偏好；
4. Decision Trace / Delivery Adapter；
5. Legacy LangGraph Adapter 作为可比较 Flow，而不是新 API 控制平面；
6. Recommendation Flow 只在 Evidence Flow 和 Gate contract 稳定后接入。

每个 Adapter 都必须有输入、输出、失败、版本、Replay 和 claim boundary 测试。

### Phase 8：部署、验收与 HANDOFF

交付：

- Docker Compose：web、harness-api、worker、SQLite local profile；
- local/prod config、health/readiness、structured logs、artifact path；
- migration/runbook、backup/restore、operator guide；
- 全量验收报告和未完成项清单；
- 新旧入口、已迁移能力、未迁移能力、真实 API smoke 结果和证据等级；
- 不提交 secrets，不把内部 fixture、模拟结果或 provider smoke 写成产品效果。

## 4. 串行验收闸门

```text
G0 baseline reproducible
 -> G1 contract frozen
 -> G2 durable runtime recoverable
 -> G3 DeepSeek adapter auditable
 -> G4 real Evidence Flow admitted only after review
 -> G5 API/SSE/UI human loop works
 -> G6 replay/evaluation trustworthy
 -> G7 legacy recommendation adapter bounded
 -> G8 deployment and 1.0 handoff
```

任何闸门失败都不能通过增加 Agent 数量或修改文案绕过；先修复边界或降级
claim。

## 5. 每个阶段的统一执行纪律

```text
PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF
```

首轮和每个新 Provider/Flow 都先用 Fake/fixture 完成 MINI_RUN。真实 DeepSeek
调用必须单独记录配置、模型、prompt、seed（如适用）、请求数、token、成本、
错误和原始 trace 引用。没有 audit artifact，不宣称结果完成。

## 6. 完整 1.0 Definition of Done

- 新 API 不直接调用 LangGraph 或模型。
- 独立 Worker 可以从 SQLite checkpoint 恢复并避免重复执行已完成动作。
- DeepSeek、Fake、Legacy 三类 Provider 都经由 Model/Flow Adapter。
- Evidence、Claim、Decision、Gate、HumanTask 全部可追溯到 Event/Artifact。
- SSE 断线后可以从 `Last-Event-ID` 继续。
- 正常、blocked、provider failure、human resume、replay 场景有固定测试。
- 前端只消费 Projection，并通过浏览器 E2E 验证关键路径。
- Replay、Evaluation 和 Audit 报告能够区分 construction/process evidence、
  model behavior evidence 和真实 outcome evidence。
- 旧产品入口仍可运行，迁移能力有清单，未迁移部分不伪装成已完成。
