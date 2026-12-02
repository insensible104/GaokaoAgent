# PathFinder Harness 重建启动交接

日期：2026-08-03  
用途：交给新的 Codex 对话，直接开始实现 PathFinder Agent Harness 1.0。  
仓库：`C:\PathFinder`  
当前分支：`codex/evidence-attachment-audit`  
当前 HEAD：`31a8f76 docs: anchor closeout to july 5 timing`

## 0. 给新对话的第一句话

> 我们现在不是继续讨论是否重构，而是正式开始实现 PathFinder Harness 1.0。请先读取本交接文档和它列出的权威规划，检查当前仓库与工作区，不要重置或覆盖已有改动。第一轮只完成契约冻结和一条可验证的垂直链路：`Case -> Run -> Worker -> Event -> SSE -> UI -> HumanTask -> Resume -> Replay`。先建立可运行的 Harness Kernel，再迁移旧的高考领域能力。

## 1. 当前阶段判断

准备阶段已经完成，方向不再开放式讨论。现在的任务是**目标边界完整、分阶段验收的 Harness 1.0 实现**。

这里的“减重”不是把项目降级成一个小 Demo，而是清理 Google Gemini Fullstack LangGraph Quickstart 魔改后形成的耦合：

- 减少旧 LangGraph 主图对所有业务的控制；
- 不再让一个巨大的 `SupervisorState` 成为所有模块的共享数据库；
- 把领域计算、Runtime、Flow、前后端、评测和 RL 研究拆成清晰边界；
- 不以 Agent 数量作为能力证明；
- 先实现可观察、可暂停、可恢复、可回放的一条完整链路，再迁移复杂能力。

目标不是“再做一个高考聊天机器人”，而是：

> 一个让模型、工具、工作流和人工专家共同完成高风险任务，并且能够被观察、暂停、恢复、回放、评测、审计和逐版本晋级的 Evidence-Native Agent Harness。

高考志愿是第一个垂直场景，Harness 的通用资产是 Case、Run、Event、Tool、Evidence、Claim、Decision、Gate、Replay 和 Evaluation。

## 2. 仓库与改动边界

### 2.1 上游和当前架构来源

当前仓库来自：

```text
https://github.com/google-gemini/gemini-fullstack-langgraph-quickstart
```

当前历史实现大致是：

```text
React/Vite
  -> FastAPI /api/analyze
  -> SupervisorState
  -> LangGraph Supervisor
  -> Router
  -> Profiling
  -> Game / Quant
  -> Risk / Opportunity / Evidence Advisors
  -> Coordinator
  -> Report
  -> Critic
  -> END / Retry / Reroute / Deep Research
```

这条链路证明了复杂研究型流程可以跑通，但不适合作为下一代 Harness 的唯一控制平面。它必须保留为 `Legacy LangGraph Adapter/Executor`，不能被新 API 直接依赖。

### 2.2 当前工作区必须保留

当前工作区存在文档改动和新增研究材料。新对话开始时必须先检查 `git status`、分支和 diff，不得执行：

- `git reset --hard`；
- `git checkout --`；
- 未确认范围的批量删除、移动或重命名；
- 覆盖已有文档或旧实现。

当前已形成的主要新增文档都是本次重建的设计资产，不是临时草稿：

```text
docs/2026-08-03-agent-harness-rebuild-master-plan.md
docs/2026-08-03-architecture-refactor-plan.md
docs/2026-08-03-coding-agent-harness-study.md
docs/2026-08-03-harness-frontend-backend-choice.md
docs/2026-08-03-judgment-core-and-blackbox-rl-plan.md
docs/2026-08-03-lean-harness-version-roadmap.md
docs/2026-08-03-multi-agent-development-governance.md
docs/2026-08-03-pathfinder-v1-implementation-plan.md
docs/2026-08-03-product-manager-handoff.md
docs/2026-08-03-interview-prep-gaokaoagent-pm.md
docs/2026-08-03-harness-rebuild-handoff.md
docs/research_runs/2026-08-03-qianwen-yuanbao-gaokao-agent-audit.md
```

## 3. 权威文档阅读顺序

新对话不要把所有历史报告都当作同等有效。按以下顺序读取：

1. 本文件：启动边界、第一条实现链路和工作区约束。
2. `docs/2026-08-03-pathfinder-v1-implementation-plan.md`：v1 的正式实现规划和数据契约。
3. `docs/2026-08-03-multi-agent-development-governance.md`：多 Agent 开发协作、文件所有权和合并顺序。
4. `docs/2026-08-03-harness-frontend-backend-choice.md`：React/Vite、FastAPI、Worker、SQLite/Postgres、REST/SSE 的决定。
5. `docs/2026-08-03-agent-harness-rebuild-master-plan.md`：整体架构、Workflow 与 Multi-Agent 混合方式和长期边界。
6. `docs/2026-08-03-lean-harness-version-roadmap.md`：alpha/beta/RC 闸门；注意它们是 v1 的实施闸门，不是把 v1 延后。
7. `docs/2026-08-03-architecture-refactor-plan.md`：旧架构盘点和迁移边界。
8. `docs/2026-08-03-judgment-core-and-blackbox-rl-plan.md`：量化判断核心、轨迹和黑盒 RL 的后置接入方式。
9. `docs/2026-08-03-coding-agent-harness-study.md`：Agent-Learning-Hub、learn-claude-code、12-factor-agents 的工程启发。
10. `docs/research_runs/2026-08-03-qianwen-yuanbao-gaokao-agent-audit.md`：市场和竞品调研，不作为内部架构事实来源。

如果历史报告和以上规划冲突，以本交接文档和 `pathfinder-v1-implementation-plan.md` 为准；如果涉及产品证据、真实招生效果和交付边界，以已有的证据治理原则为准。

## 4. 已经确定的架构决策

### 4.1 Workflow 和 Multi-Agent 的职责

```text
Workflow / Runtime 控制：
状态、顺序、依赖、重试、超时、权限、暂停、恢复、预算、Gate、交付

Agent / Model 执行：
理解、规划、检索、解释、提出候选、批评、总结、选择下一步行动
```

核心原则：

> Workflow 决定 Agent 什么时候能做什么；Agent 决定在允许的动作中如何完成任务。

Multi-Agent 只在角色拥有不同输入、工具权限或评价标准时成立。第一版保留少数角色：Profile Worker、Research Worker、Risk Guardian、Evidence Guardian、Synthesizer；不要为了展示“多 Agent”而复制大量相似角色。

### 4.2 目标依赖方向

```text
domain <- runtime <- flows <- api/ui
domain <- agents -> tools -> adapters
evaluation -> flows/runtime/domain
legacy LangGraph -> adapters only
rl/research -> exported traces and evaluation only
```

硬性边界：

- `domain` 不依赖 LangGraph、LLM、FastAPI 或 React；
- `runtime` 不知道“高考专业组”是什么，只知道 Run、Tool、Gate、Event；
- `flows` 负责业务顺序，不把模型自由文本当作状态；
- `agents` 只能通过 Typed Tool Registry 和结构化 Schema 访问外部能力；
- `api` 只能调用 Flow 和 Repository，不直接编排旧 Agent；
- `rl` 不能修改 Domain Gate 和招生硬规则，只能作为待评估的 Policy Adapter。

### 4.3 前后端选择

```text
Frontend: React + TypeScript + Vite，保留现有前端资产
Backend API: FastAPI，只负责命令、查询和 SSE
Runtime: 独立 Python package
Worker: 独立 Python 进程，执行长任务
Local Store: SQLite + 本地 Artifact Bundle
Shared Store: PostgreSQL + Artifact Store
Transport: REST commands + SSE events
Deployment: Docker Compose 的 web/api/worker/db
```

第一版不引入 Next.js、WebSocket、Temporal、Celery、Redis 或微服务拆分，除非实际瓶颈和证据证明确实需要。

## 5. v1 的核心对象：先冻结契约

第一轮实现必须先冻结以下对象的 Schema、状态机、事件表和测试：

### 5.1 Case

Case 是业务对象，不是一次模型调用，也不应被某个 Run 静默修改。

```yaml
case_id: case_2027_gd_0001
case_type: recommendation | evidence_review | retrospective
subject_profile: {...}
user_goal: string
hard_constraints: [...]
soft_preferences: [...]
source_snapshot: source_bundle_id
scenario_id: scenario_recommendation_v1
created_at: timestamp
```

### 5.2 Run

Run 是一个 Case 的一次执行尝试，可以暂停、恢复、失败、复制和回放。

```yaml
run_id: run_xxx
case_id: case_xxx
flow_id: recommendation_v1
flow_version: 1.0.0
status: pending | running | waiting_human | completed | blocked | failed | cancelled
model_snapshot: provider/model/version
prompt_bundle: prompt_id/version
tool_bundle: tool_registry_version
criteria_version: criteria_spec_version
current_stage: evidence_review
budget: {...}
```

### 5.3 RunEvent

Event 是事实变化，不是字符串日志。必须有序、可幂等、可追踪。

```yaml
event_id: evt_xxx
run_id: run_xxx
sequence: 17
event_type: stage_started | model_decision | tool_called |
            tool_succeeded | tool_failed | evidence_admitted |
            claim_created | gate_decided | human_requested |
            human_responded | run_paused | run_resumed | run_completed
payload: structured_json
artifact_refs: [...]
actor: workflow | model | tool | human | system
timestamp: timestamp
```

### 5.4 Evidence、Claim、Decision、Gate

```text
Evidence
  -> supports / contradicts / contextualizes
Claim
  -> has evidence_refs and confidence_boundary
DecisionDraft
  -> has claim_refs, risk_refs, criteria_version
GateResult
  -> pass | revise | blocked | human_review
```

模型生成的文本默认是 `draft`，不能直接成为 `admitted_evidence` 或最终 Decision。

## 6. 第一条必须实现的垂直链路

不要第一轮就迁移全部高考 Agent，也不要先做漂亮的 Dashboard。第一条验收链路是：

```text
Create Case
  -> Create Run
  -> Worker claims pending Run
  -> StageRunner executes one deterministic stage
  -> append RunEvents
  -> persist Artifact
  -> API exposes Run Projection
  -> SSE streams new events
  -> Frontend shows Case / Run Timeline
  -> Runtime emits HumanTask
  -> user responds
  -> Run resumes from checkpoint
  -> Replay runs the same frozen scenario
```

推荐先用两个 Golden Scenario，不依赖真实外部搜索：

### Scenario A：正常 Evidence Case

输入一个固定 Case 和本地 fixture source bundle。流程能够：

1. 读取 Case；
2. 检查缺失字段；
3. 从 fixture 中生成 Evidence Card；
4. 创建 Claim 并绑定 Evidence；
5. 通过 Gate；
6. 生成 Artifact；
7. 完成 Run；
8. Replay 得到一致的结构化结果。

### Scenario B：blocked Evidence Case

输入缺少关键来源或来源不满足适用范围的 Case。流程必须：

1. 生成 `evidence_needed` 或 `blocked` 状态；
2. 创建 HumanTask；
3. 前端显示阻断原因和需要补充的内容；
4. 人工补充后恢复 Run；
5. 重新执行受影响 Stage，而不是从头盲跑；
6. 记录人工响应和最终 Gate；
7. Replay 能重现阻断前后的状态变化。

第一条链路通过后，才接入高考领域的量化服务和旧 LangGraph Adapter。

## 7. v1 实施闸门

这些是同一个 v1 的 alpha/beta/RC，不是三个互相独立的产品版本。

### Alpha：Harness Kernel 可运行

- Case/Run/Event/Artifact/Gate Schema 已冻结；
- Event Store、Reducer、Projection、Checkpoint 可用；
- Worker 能执行并持久化 Run；
- 至少一个正常 Case 和一个 blocked Case 通过测试；
- API 可创建、查询、暂停、恢复 Run；
- SSE 能正确推送事件；
- 前端能查看 Timeline；
- Replay 能在冻结输入下得到一致结果。

### Beta：Evidence Flow 原生接入

- Evidence、Claim、Source、Evidence Gate 进入正式 Flow；
- Tool Registry 有 schema、权限、超时、重试和预算；
- Research Worker 只能处理 Evidence Gap；
- Human Review 能驳回、补充和恢复；
- 证据来源、版本、时间和适用性可以审计；
- Evaluation 可以运行 Golden Scenarios 和回放差异。

### RC：Recommendation Flow 和受限 Multi-Agent

- 接入 Profile、Candidate、Criteria、Quant 和 Risk Policy；
- 冲稳保方案由确定性 Domain Service 生成，不由 LLM 凭空生成；
- Risk Guardian、Opportunity Agent、Evidence Guardian 使用结构化输入输出；
- Synthesizer 不能绕过 Gate；
- 方案可以比较、重排、解释和人工确认；
- 旧 LangGraph 只作为可替换 Adapter，并与新 Runtime 结果可比较。

## 8. 旧资产如何迁移

| 旧资产 | 处理方式 | 当前阶段 |
|---|---|---|
| 位次、历史录取、招生计划、Monte Carlo | 抽成 Domain Service，先保留原实现，补统一接口 | RC 前准备 |
| Router/Profile/Game/Report/Critic | 封装为 Legacy Executor 或逐步迁移为 Stage | Alpha 后 |
| AgentMessage、DeliberationSummary | 映射为结构化 ModelDecision/StageOutput | 契约冻结时处理 |
| Evidence Autopilot | 作为第一条原生 Evidence Flow 的领域来源 | Beta 主线 |
| Opportunity Radar | 作为 Evidence Flow 的插件或 Recommendation Advisor | Beta/RC |
| counselor decision / delivery bundle | 迁移为 Human Gate、Artifact Policy、Delivery Preview | Beta 后 |
| RL/GRPO/reward model | 只读取 trace 和 eval 输出，不能进入默认控制链 | 后置 Strategy Lab |
| 旧前端 Demo | 放入 `legacy-demo` 路由，不能继续作为新状态来源 | Alpha 后兼容 |

迁移原则是“先建立新边界，再逐项接入旧能力”，不是把旧目录整体搬到新目录。

## 9. 多 Agent 开发规则

### 9.1 第一轮角色

首轮最多五个并行开发 Agent：

1. Architect/Contract：Schema、状态机、事件类型、目录和 ADR。
2. Runtime：Event Store、Reducer、Checkpoint、Replay、Gate、Retry。
3. API/Worker：FastAPI、Repository、Worker dispatcher、SSE。
4. Frontend：Case Intake、Run Timeline、HumanTask、Replay 视图。
5. Evaluation：Golden Scenarios、Contract Test、Replay Test、Integration Test。

Domain Migration 不要在契约还没冻结时并行开始，等 Kernel 完成后再接入。

### 9.2 并行和串行边界

```text
串行：Contract -> Test Fixture -> Integration Skeleton
并行：Runtime / API-Worker / Frontend / Evaluation 模块实现
串行：Integration -> End-to-End Verification -> Migration
```

禁止多人同时修改：

- Case/Run/Event/Gate Schema；
- `main.py` 入口；
- 统一数据库迁移；
- `SupervisorState`；
- 新旧 Runtime 的适配边界；
- 硬性 Gate 语义。

每个 Agent 开工前必须写清：目标、输入契约、输出契约、允许修改的目录、禁止修改的目录、测试命令和完成标准。

### 9.3 分支与合并

当前不要直接覆盖现有分支。正式实现时建议新建：

```text
codex/harness-v1-bootstrap
```

每个专业 Agent 使用独立 worktree 或明确分支；集成 Agent 负责按契约合并和执行完整验证。不要让多个 Agent 在同一个工作目录中同时写文件。

## 10. 第一轮具体执行顺序

新对话启动后按这个顺序执行，不要跳到 RL 或复杂前端：

### Step 1：仓库体检

```powershell
git status --short
git branch --show-current
git log -1 --oneline
rg --files backend frontend docs | Select-Object -First 200
```

确认现有 FastAPI、React、测试入口、依赖文件和数据库/数据目录。只读检查，不做清理。

### Step 2：建立契约目录

建议目标结构：

```text
backend/src/pathfinder_harness/
  domain/
  runtime/
  flows/
  agents/
  tools/
  adapters/
  repositories/
  evaluation/
backend/tests/harness/
frontend/src/features/harness/
docs/adr/
docs/scenarios/
```

实际目录名可以遵循仓库现有风格，但依赖方向不能改变。

### Step 3：先写 Schema 和状态机测试

先实现或补齐：

- Case、Run、RunEvent、Artifact、Evidence、Claim、Decision、Gate、HumanTask；
- Run 状态迁移表；
- Event 类型和幂等规则；
- 两个 Golden Scenario 的 fixture；
- API 命令和查询的最小契约。

### Step 4：实现最小 Kernel

优先实现：

- append event；
- reduce events to projection；
- checkpoint；
- worker claim；
- retry/timeout/budget；
- human pause/resume；
- replay。

### Step 5：接入 API、SSE 和最小前端

先完成能操作的工作台：

```text
Create Case -> Start Run -> Timeline -> HumanTask -> Resume -> Replay
```

不要先做报告视觉、复杂图表或公开家庭端首页。

### Step 6：跑完整垂直链路并写交接

验收必须包含：

- 测试命令和真实输出；
- 事件顺序；
- 状态迁移；
- Artifact 文件；
- SSE 断线/重连行为；
- HumanTask 恢复行为；
- Replay 一致性；
- 已知失败和未完成范围。

## 11. 验收标准

### 11.1 功能验收

- 可以创建 Case 和 Run；
- Worker 不依赖 HTTP 请求生命周期执行长任务；
- Run 的每一步都有结构化 Event；
- Projection 可以从 Event 重建；
- 同一幂等事件不会重复执行 Tool；
- HumanTask 可以暂停和恢复；
- SSE 能传递事件并支持断线后继续；
- Replay 使用冻结输入、工具、模型和 Criteria 版本；
- 前端不自行推断 Gate、完成状态或下一步动作。

### 11.2 质量验收

- 领域硬约束不由模型决定；
- 模型输出必须通过 Schema 校验；
- Tool 必须有权限、超时、重试和调用预算；
- Evidence 必须有来源、版本、时间和适用范围；
- `blocked`、`human_review` 和 `evidence_needed` 是正式状态；
- 新旧实现可以在同一 Scenario 上比较，而不是只看最终自然语言。

### 11.3 研究证据验收

当前可以证明：

- Harness Kernel 能够持久化和恢复；
- Workflow/Multi-Agent 行为符合契约；
- Evidence/Claim/Gate 能够审计；
- Golden Scenario 可以回放和回归；
- 运行轨迹可以导出给后续策略学习。

当前不能直接证明：

- 真实录取率提升；
- 面向所有省份、年份和专业组可靠；
- 线上用户满意度或商业转化；
- RL 已经提升了实际推荐质量。

所有实验继续遵守：

```text
PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF
```

## 12. RL、轨迹学习和量化核心的正确位置

我们之前的判断核心、量化准则、黑盒 RL、轨迹学习都保留，但不应该阻塞 Kernel 实现，也不能反过来改变招生事实规则。

正确顺序是：

```text
先把 Run/Event/Artifact/Decision Trace 记录稳定
  -> 用 Golden Case 和专家 rubric 定义质量
  -> 导出成功、失败、阻断、人工修改轨迹
  -> 训练/评估 supervisor policy 或 prompt policy
  -> 离线 compare baseline
  -> 通过 Promotion Gate 后作为可选 Policy Adapter
```

RL 学习的是：何时检索、何时深挖、何时交叉校验、何时停止、何时交给人工；不是学习修改硬性招生规则，也不是直接把模型生成内容当成事实。

量化核心负责：位次定位、候选过滤、录取概率、计划稳定性、组合风险、冲稳保结构。Agent 负责理解偏好、组织证据、发现缺口、解释权衡和提出下一步行动。两者必须通过结构化契约交互。

## 13. 新对话的推荐启动 Prompt

下面内容可以直接复制到新对话：

```text
你现在进入 C:\PathFinder，任务是正式实现 PathFinder Agent Harness 1.0，不是继续做架构讨论。

请先阅读：
1. docs/2026-08-03-harness-rebuild-handoff.md
2. docs/2026-08-03-pathfinder-v1-implementation-plan.md
3. docs/2026-08-03-multi-agent-development-governance.md
4. docs/2026-08-03-harness-frontend-backend-choice.md
5. docs/2026-08-03-agent-harness-rebuild-master-plan.md

然后执行只读体检：git status --short、当前分支、HEAD、backend/frontend 文件树、测试入口和依赖。
不要 git reset、git checkout、批量删除或覆盖已有改动。当前项目来自 Google Gemini Fullstack LangGraph Quickstart；旧 LangGraph 主链保留为 Legacy Adapter，不作为新 API 的控制平面。

已确定架构：React/TypeScript/Vite + FastAPI API + 独立 Python Worker + SQLite 本地存储 + REST commands + SSE events；Runtime 独立于 FastAPI 和 React；domain 不依赖 LangGraph/LLM。

第一轮只做契约和最小垂直链路：
Case -> Run -> Worker -> Event -> Artifact -> Projection -> SSE -> UI -> HumanTask -> Resume -> Replay。

先冻结 Case、Run、RunEvent、Artifact、Evidence、Claim、Decision、Gate、HumanTask Schema、Run 状态机、Event 类型、两个 Golden Scenario 和测试命令，再并行实现 Runtime/API-Worker/Frontend/Evaluation。首轮不要迁移全部高考 Agent，不要先做 RL、GRPO、MCP、复杂队列或漂亮 Dashboard。

所有修改必须使用 apply_patch；先写测试和契约；完成后运行针对性测试、git diff --check，并写明真实通过项、失败项和未完成项。实现过程遵守 PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF，不把模拟通过率说成真实录取效果。
```

## 14. 启动完成的定义

只有满足以下条件，才算“正式构建已经启动”：

1. 新对话读取本交接文档并复核仓库状态；
2. 新分支或 worktree 边界明确；
3. Contract、状态机、Golden Scenario 和 Definition of Done 已冻结；
4. 最小 Kernel 至少有事件写入、Projection、Checkpoint、HumanTask 和 Replay 的测试；
5. API/Worker/前端不再把长任务塞在 `/api/analyze` 的请求生命周期里；
6. 第一条垂直链路有真实命令、测试输出和失败记录；
7. 下一次交接能够从 Run/Event/Artifact 和测试结果继续，而不是重新解释设计。

这份文档之后，讨论的重点应该从“我们要不要这样做”切换为“这个契约是否满足验收、这条链路哪里失败、下一步怎样用最小改动修复”。
