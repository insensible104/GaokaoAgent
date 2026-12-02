# PathFinder Agent Harness 1.0 实施规划

日期：2026-08-03  
状态：实施前基线  
范围：从 Google Gemini Fullstack LangGraph Quickstart 派生的当前 PathFinder，重构为可运行、可回放、可审计、可演化的 Evidence-Native Agent Harness。

## 0. 先纠正一个理解

前一版“减重路线”把 v0.1、v0.2、v0.3 写得像要先做一个很小的产品，再慢慢决定是否做 v1。这不是我们的目标。

我们的真实目标是：**现在就按 v1 的完整边界开始实现，使用 alpha/beta/RC 作为实施闸门，而不是把 v1 延后。**

“减重”只针对当前从 Google Demo 魔改后形成的耦合和重复，不是削弱 Harness 的最终能力。我们要减少的是：

- 借来的 LangGraph 主链对全部业务的控制。
- `SupervisorState` 对所有模块的共享耦合。
- 把量化、证据、前端、RL 和实验脚本全部视为同一个产品。
- 没有明确输入输出和验收标准的 Agent 数量。
- 先实现复杂平台、再寻找真实工作流的顺序。

我们不是做一个“能跑的 v0”，而是做一个**目标边界完整、分阶段可验证的 v1**。

前后端的具体选择、API、Worker、SSE、存储和产品工作台边界见 [Harness 1.0 前后端配套选择](2026-08-03-harness-frontend-backend-choice.md)。

如果采用多个编码 Agent，分支、文件所有权、契约冻结和合并顺序以 [1.0 多 Agent 开发治理方案](2026-08-03-multi-agent-development-governance.md) 为准。

## 1. 当前项目为什么会显得过重

当前仓库的 `upstream` 是：

```text
https://github.com/google-gemini/gemini-fullstack-langgraph-quickstart
```

原始项目的中心是一个比较清晰的研究 Agent：

```text
用户问题
  -> 生成搜索词
  -> Google Search
  -> 反思知识缺口
  -> 追加搜索
  -> 带引用回答
```

当前 PathFinder 在这个骨架上增加了高考领域数据、量化引擎、推荐、Multi-Agent、Evidence Autopilot、前端工作台、交付审核、回测、Reward、GRPO 和多个实验入口。和上游比较，当前 HEAD 涉及约 583 个文件、约 249,466 行新增内容。这个数字不代表所有代码都没有价值，但说明“Demo 主链 + 领域产品 + 研究实验室”已经被放在了同一层。

因此问题不是“功能太多”，而是**系统的身份和边界没有随功能增长而升级**：

```text
Google Demo 的研究图
        ↓ 魔改
高考推荐产品
        ↓ 继续叠加
Multi-Agent 协作
        ↓ 继续叠加
RL / 评测 / 交付 / 前端 / 研究脚本
```

v1 的工作不是删除这些资产，而是让它们分别进入 Domain、Runtime、Flow、Adapter 或 Research Lab。

## 2. v1 的产品定义

### 2.1 一句话

> PathFinder 1.0 是一个面向高风险招生决策的 Evidence-Native Agent Harness：用确定性领域服务保证计算和边界，用受限 Workflow 控制任务，用小型 Multi-Agent 处理研究、风险和解释，并让每次运行都可追踪、暂停、恢复、回放和审计。

### 2.2 v1 必须具备

1. Case 和 Run 的稳定身份。
2. 版本化输入、数据、模型、Prompt、Tool 和 Criteria。
3. 可持久化的 Run Event 和 Artifact。
4. Workflow 外层控制与受限 Agent Loop。
5. Typed Tool Registry、权限和失败恢复。
6. Evidence、Claim、Decision 和 Gate 的绑定。
7. 人工补充、驳回、确认和恢复。
8. Evidence Flow 和 Recommendation Flow。
9. Replay、Golden Scenario、回归测试和策略晋级。
10. 产品经理可理解的 Case、Run、Review、Delivery 工作面。

### 2.3 v1 明确不承诺

以下不属于 v1.0 的必要准入条件：

- 真实录取结果提升。
- 全省份、全年份、全专业的生产覆盖。
- 完全自治的 Agent Team。
- 在线 RL 自动改变硬性招生规则。
- 把 MCP 接入数量当作能力证明。
- 面向家庭用户的最终填报交付。

这不是降低标准，而是把“系统能力证明”和“真实招生效果证明”分开。当前项目仍然要遵守已有的产品证据、校准证据、交付证据和真实结果证据边界。

## 3. v1 总体架构

### 3.1 逻辑结构

```text
┌──────────────────────────────────────────────────────┐
│ Product Surfaces                                     │
│ Case Intake | Run Timeline | Evidence Review        │
│ Recommendation Review | Delivery Preview            │
└──────────────────────────────┬───────────────────────┘
                               │
┌──────────────────────────────▼───────────────────────┐
│ Application Flows                                     │
│ Evidence Flow | Recommendation Flow | Replay Flow    │
└──────────────────────────────┬───────────────────────┘
                               │
┌──────────────────────────────▼───────────────────────┐
│ Harness Runtime                                      │
│ Run | Event Log | Reducer | Checkpoint | Context     │
│ Tool Registry | Permission | Retry | Budget | Gate   │
└───────────────┬──────────────────────┬───────────────┘
                │                      │
┌───────────────▼──────────────┐ ┌─────▼────────────────┐
│ Domain Core                  │ │ Agent / Model Layer  │
│ Profile | Criteria           │ │ Profile Worker       │
│ Candidate | Evidence         │ │ Research Worker      │
│ Claim | Decision | Policy    │ │ Risk Guardian        │
└───────────────┬──────────────┘ │ Synthesizer          │
                │                └─────┬────────────────┘
                │                      │
┌───────────────▼──────────────────────▼────────────────┐
│ Adapters                                              │
│ Legacy LangGraph | LLM Providers | Search | Data      │
│ Official Sources | MCP (optional capability adapter) │
└────────────────────────────────────────────────────────┘
```

### 3.2 依赖方向

```text
domain <- runtime <- flows <- api/ui
domain <- agents -> tools -> adapters
evaluation -> flows/runtime/domain
legacy LangGraph -> adapters only
rl/research -> exported traces and evaluation only
```

硬性约束：

- `domain` 不依赖 LangGraph、LLM、FastAPI 或 React。
- `runtime` 不知道“高考专业组”是什么，只知道 Run、Tool、Gate 和 Event。
- `flows` 负责业务顺序，但不把模型内部文本当作状态。
- `agents` 只能通过 Tool Registry 和结构化 Schema 访问外部能力。
- `api` 只能调用 Flow，不直接操作旧 Agent 或 `SupervisorState`。
- `rl` 不能反向修改 Domain Gate；只能作为 Policy Adapter 被评估和启用。

## 4. v1 核心对象和数据契约

### 4.1 Case

Case 是业务对象，不是一次模型调用。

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

Case 在创建后不应被任意 Run 隐式修改。补充信息产生新的 Case Revision 或新的 Event。

### 4.2 Run

Run 是一个 Case 的一次执行尝试，可以暂停、恢复、失败、复制和回放。

```yaml
run_id: run_xxx
case_id: case_xxx
flow_id: recommendation_v1
flow_version: 1.0.0
status: running | waiting_human | completed | blocked | failed
model_snapshot: provider/model/version
prompt_bundle: prompt_id/version
tool_bundle: tool_registry_version
criteria_version: criteria_spec_version
current_stage: evidence_review
budget: {...}
projection_version: 1
```

### 4.3 RunEvent

Event 是事实变化，不是日志字符串。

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

Event 写入必须具备顺序、幂等键和错误可追踪性。同一个外部事件重复投递不能重复执行已经完成的 Tool。

### 4.4 Evidence、Claim、Decision 和 Gate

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

模型生成的文本默认是 `draft`，不能直接进入 `admitted_evidence` 或最终 `Decision`。只有经过来源、时效、绑定和规则检查的证据才能进入下一阶段。

## 5. Harness Runtime 设计

### 5.1 StageRunner

每个 Stage 由确定性运行时启动，模型只能在当前 Stage 的允许动作中选择。

```text
load Run Projection
  -> build ContextProjection
  -> ask ModelAdapter for structured ModelDecision
  -> validate action against StagePolicy
  -> run Permission and Gate
  -> execute Tool or child Stage
  -> append events and artifacts
  -> reduce projection
  -> continue / wait / revise / blocked / complete
```

### 5.2 StagePolicy

每个 Stage 必须声明：

```yaml
stage_id: research_gap_resolution
allowed_actions:
  - search_source
  - inspect_source
  - create_evidence_card
  - request_human_input
  - stop_blocked
max_steps: 8
timeout_seconds: 180
max_tool_calls: 12
required_outputs:
  - evidence_cards
  - unresolved_gaps
stop_conditions:
  - evidence_gap_resolved
  - no_admissible_source
  - human_review_required
```

这比让一个 Supervisor 在全局动作空间里自由路由更可靠，也比把每个细节写成一张巨型图更可演化。

### 5.3 ContextProjection

不把完整 `SupervisorState` 传给模型。每个 Stage 只看到：

- 当前 Case 目标和约束。
- 当前 Stage 任务和允许动作。
- 已验证 Evidence 和未解决 Gap。
- 相关 Tool Schema。
- 最近失败的压缩摘要。
- 必须遵守的 Criteria 和 Gate。
- 当前预算、已尝试动作和停止条件。

完整历史留在 Event Log，模型只获得上下文投影。这样既符合 12-factor 的 Context 原则，也避免旧状态继续膨胀。

### 5.4 错误、重试和暂停

错误分为四类：

| 类型 | 例子 | 默认行为 |
| --- | --- | --- |
| transient | 网络超时、429、临时服务错误 | 有上限的退避重试 |
| recoverable | 参数错误、空结果、Schema 错误 | 追加 ErrorEvent，允许模型修正一次 |
| policy | 工具越权、数据不合法、证据不够 | 不重试，进入 Gate/blocked |
| human_required | 需要补充资料、确认交付、冲突裁决 | 保存 Run，产生 HumanTask |

连续错误不允许无限循环。每个 Tool 和 Stage 都有独立计数器；超过上限必须 `blocked` 或 `human_review`。

## 6. v1 的 Workflow 和 Multi-Agent

### 6.1 Evidence Flow：v1 的主验证流程

```text
Case Intake
  -> Profile Normalize
  -> Evidence Gap Detection
  -> Research Worker
  -> Source / Evidence Validation
  -> Evidence Guardian
  -> Human Gate if needed
  -> Evidence Case Artifact
```

它先验证 Harness 最重要的能力：工具、证据、暂停、人工介入、可回放和审计。

### 6.2 Recommendation Flow：接入已有判断核心

```text
Case Intake
  -> Profile Normalizer
  -> Hard Constraint Check
  -> Quant Feature Engine
  -> Candidate Recall
  -> Tradeoff Criteria / Portfolio Rank
  -> Risk Guardian
  -> Opportunity Review
  -> Claim / Decision Draft
  -> Evidence and Delivery Gates
```

量化计算、概率校准、Monte Carlo、候选生成和组合优化由 Domain Service/Tool 执行；模型负责解释、发现缺口、提出研究动作和比较候选，不负责凭空生成数值。

### 6.3 v1 Agent 角色

| 角色 | 允许做什么 | 禁止做什么 |
| --- | --- | --- |
| Profile Worker | 归一化用户输入，标注缺失和冲突 | 修改硬性约束、猜测关键分数 |
| Research Worker | 针对 Gap 选择检索和来源核查动作 | 把搜索摘要直接当结论 |
| Risk Guardian | 检查冲突、越界、tail risk、证据不足 | 修改数据或绕过 Gate |
| Opportunity Worker | 从已允许数据中发现候选机会 | 把假设写成事实 |
| Synthesizer | 生成 Claim/Decision Draft 和解释 | 跳过 Evidence/Delivery Gate |

`Quant Worker` 在 v1 中优先实现为确定性服务，不为了形式上的 Multi-Agent 把计算包进 LLM。

默认不启用自由 Planner。固定主线由 Workflow 控制；开放式研究只允许 Planner 在 StagePolicy 的范围内提出下一阶段。

## 7. 当前代码到 v1 的迁移表

| 当前代码/资产 | v1 位置 | 处理方式 |
| --- | --- | --- |
| `backend/src/main.py` | `api/legacy_routes` + Flow API | 拆出 API、Run 管理和旧路由，不让 API 继续编排所有逻辑 |
| `models/state.py` | `adapters/legacy_state` | 只做旧状态翻译，不进入新 Domain |
| LangGraph Supervisor | `adapters/legacy_langgraph.py` | 作为旧 Flow Executor，保留差分回放能力 |
| `models/orchestration.py` | `runtime/stage_policy.py` | 把有限动作和观察转换为 StageAction/Observation |
| `agents/game_agent.py` | `domain/recommendation` + tools | 先抽 recall、ranking、portfolio 三个可测试服务，再保留旧编排壳 |
| `recommendation/tradeoff_policy.py` | `domain/criteria` | 变成版本化 CriteriaSpec 和 Policy Adapter |
| `recommendation/decision_trace.py` | `domain/evidence_trace` | 每条解释绑定输入特征、规则、Evidence 和版本 |
| `evidence_autopilot_api.py` | `flows/evidence_flow` | 第一条原生 Flow，优先迁移 |
| `evaluation/*` | `evaluation/scenarios` + adapters | 先挑 Replay、Baseline、Claim、Delivery 相关模块，不整体搬迁 |
| `rl/*` | `research/rl_lab` | 只消费 RunEvent/Trajectory，不进入 runtime 主依赖 |
| `frontend/src/App.tsx` | `apps/web/surfaces` | 先保留旧 Demo，再新增 Run Timeline 和 Evidence Review |

## 8. v1 实施闸门和版本号

这些版本号是同一个 v1 项目的建设里程碑，不是把 v1 推迟到未来。

### 1.0-alpha.1：Contracts and Kernel

交付：

- `Case`、`Run`、`RunEvent`、`Artifact`、`ToolSpec`、`Gate` Schema。
- SQLite Run/Event Store 或等价的本地持久化实现。
- Reducer、Checkpoint、Replay。
- Fake Model、Fake Tool、错误和 HumanTask 测试。
- Legacy State Translator 的空壳和边界测试。

退出条件：

- 不依赖 LangGraph 能跑完整 deterministic Flow。
- Pause/Resume 不重复执行已完成 Tool。
- Event Replay 能重建相同 Projection。
- 每个 Event 有 actor、版本和 Artifact 引用。

### 1.0-alpha.2：Evidence Flow

交付：

- ModelAdapter 和结构化 ModelDecision。
- Research Worker、Evidence Guardian、来源 Tool。
- Evidence Gap、Evidence Card、Claim Binding。
- 人工补充和审查接口。
- `real_case_v0`、`blocked_evidence_v0` 两类 Golden Scenario。

退出条件：

- 无来源内容不能进入 admitted Evidence。
- Human reject 不能被模型覆盖。
- 至少 10 个场景可以成功、补充或明确 blocked。
- 每次运行可以导出完整审计包。

### 1.0-beta.1：Recommendation Flow

交付：

- Profile Normalizer。
- Hard Constraint Service。
- Quant Feature Engine Adapter。
- Candidate Recall、Tradeoff Criteria、Risk Review。
- Recommendation Decision Draft 和现有 LangGraph 差分回放。

退出条件：

- 新 Runtime 不破坏旧量化结果和硬约束。
- 20 个冻结 Case 可以得到确定的状态、风险和证据缺口。
- 与既有 baseline 完成差分，不把差分结果误写成真实录取效果。

### 1.0-beta.2：Bounded Multi-Agent and Evaluation

交付：

- Profile/Research/Risk/Opportunity/Synthesizer 的 StageResult 协议。
- 有限并行、消息边界、预算和冲突处理。
- Single Agent、Workflow-only、Bounded Multi-Agent 消融。
- Scenario Registry、Golden Trace 和 Eval Report。

退出条件：

- Multi-Agent 在至少一个明确指标上稳定优于单 Agent，或有明确的成本/质量折中。
- Agent 不能互相写共享大状态。
- 所有失败、重复调用、冲突和人工升级都可追踪。

### 1.0-rc.1：Product and Delivery Workspace

交付：

- Case Intake。
- Run Timeline。
- Evidence Review。
- Recommendation Review。
- Delivery Preview。
- 产品经理上手文档和 Scenario 维护流程。

退出条件：

- 产品经理不需要读后端源码即可创建、运行、审查和标记 Case。
- 每个 Delivery Preview 明确 `allowed / internal_only / blocked`。
- UI 展示的是 Run Projection 和 Evidence，不直接拼接隐藏 Agent 状态。

### 1.0：Stable Harness

发布条件：

- Evidence Flow 和 Recommendation Flow 均通过回放、权限、失败恢复和交付审计。
- Model、Prompt、Tool、Data、Criteria、Flow 和 Scenario 均可版本追踪。
- 新模型可以通过 Adapter 接入，不修改 Domain Gate。
- 新 Flow 可以复用 Runtime，不依赖旧 `SupervisorState`。
- 有完整 `README`、架构图、Scenario Registry、运行手册和故障手册。
- 关键指标达到目标：事件完整率、Evidence 绑定率、不可绕过 Gate、Replay 一致性、人工升级可恢复率。

## 9. 数据库、存储和依赖策略

### 9.1 v1 初始选择

- 后端继续使用现有 FastAPI/Python。
- Pydantic Schema 作为边界契约。
- SQLite 保存本地 Case、Run、Event、Gate 和 HumanTask，保留迁移到 Postgres 的 Repository 接口。
- Artifact 以版本化 JSON/Markdown 文件保存，数据库只保存引用和摘要。
- 现有 LLM Factory 改造成 ModelAdapter，统一不同 Provider 的结构化输出。
- 不引入新的 Agent Orchestration Framework；新 Runtime 自己掌控 Stage、Tool 和 Gate。
- LangGraph 依赖暂时保留，但只能在 Legacy Adapter 中使用。

### 9.2 为什么不是一开始上 Postgres、MCP 和通用事件平台

v1 需要 durable 和可回放，但不需要一开始做分布式平台。SQLite + Artifact Bundle 足以验证事件语义、幂等、恢复和审计；等多个 Worker、多个部署实例和后台调度成为真实需求，再添加 Postgres/队列/MCP Adapter。

关键是 Repository 接口和 Event Schema 先稳定，而不是基础设施先变复杂。

## 10. 评测和验证计划

### 10.1 四类测试

1. **Domain tests**：量化、硬约束、Criteria、Evidence Admit、Claim Binding。
2. **Runtime tests**：Tool 调用、权限、重试、暂停、恢复、幂等、Replay。
3. **Flow tests**：Golden Scenario、blocked case、人工介入和差分回放。
4. **Product tests**：Run Timeline、Evidence Review、Delivery Policy 和 PM 操作。

### 10.2 v1 指标

```text
trace_completeness
replay_consistency
tool_schema_validity
gate_bypass_rate
evidence_claim_binding_rate
blocked_case_precision
human_resume_success_rate
duplicate_tool_execution_rate
cost_per_run
latency_per_stage
multi_agent_ablation_delta
```

这些是 Harness 和产品流程指标，不是 2027 真实录取结果指标。真实效果需要独立、合适的数据和时间窗口验证。

### 10.3 运行和审计纪律

涉及模型策略或训练的实验仍遵守：

```text
PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF
```

v1 之前的第一批工作不启动长训练，只用 Fake Model、固定模型调用和 Replay 完成 Runtime 验证。RL 在 `1.0-beta.2` 之后作为离线 Policy Adapter 进入，不能反向成为 Kernel 的依赖。

## 11. 产品经理的 v1 接入点

产品经理不应该先学习 LangGraph、Prompt 或 RL。她的入口是：

```text
Scenario Registry
  -> Case
  -> Run Timeline
  -> Evidence Review
  -> Decision Review
  -> Delivery Preview
```

她需要维护的是：

- 用户目标和 Case 类型。
- 每类 Case 的必备输入。
- 哪些 Claim 必须有来源。
- 哪些情况必须人工审核。
- 什么叫通过、补充、blocked 和 internal-only。
- 哪些输出可以进入下一版本的 Golden Scenario。

她不需要负责：

- 直接改 Agent 数量。
- 直接修改硬性量化规则。
- 直接批准模型生成的概率。
- 通过 Prompt 绕过 Gate。

## 12. 立即执行的前四个工作包

### WP-1：边界和契约

- 建立 `backend/src/pathfinder_harness/`。
- 写 Case/Run/Event/Tool/Gate Schema。
- 建立 `docs/architecture/` 和 Scenario Registry。
- 选定两个 Golden Scenario。
- 为旧 LangGraph 建立 Adapter 接口，不迁移节点。

### WP-2：Runtime Kernel

- 实现 Event Store、Reducer、Checkpoint、Replay。
- 实现 Tool Registry、Schema 校验、权限和错误分类。
- 实现 HumanTask、Pause/Resume 和幂等。
- 先用 Fake Model/Fake Tool 完成测试。

### WP-3：Evidence Flow

- 迁移 Evidence Autopilot 的领域对象和审计规则。
- 接入一个真实 ModelAdapter。
- 完成 Research Worker、Evidence Guardian 和 Human Gate。
- 生成第一个完整 Run Artifact Bundle。

### WP-4：Recommendation Flow

- 先接 Quant Feature Engine 和 Hard Constraint。
- 再接 Tradeoff Policy、Decision Trace 和 Risk Review。
- 对旧 LangGraph 和新 Runtime 做差分回放。
- 不在这一步接入 RL 和自由 Planner。

## 13. 最终成功标准

PathFinder 1.0 成功，不是因为它看起来像 Claude Code，而是因为：

```text
一个模型可以被替换
一个 Tool 可以被审计
一个 Run 可以被恢复
一个 Claim 可以追溯到 Evidence
一个 Gate 不能被 Prompt 绕过
一个失败可以进入 blocked 或 human review
一个策略变化可以 Replay
一个产品经理可以理解和维护 Scenario
```

这就是从 Google Fullstack LangGraph Demo 走向真正 Agent Harness 的核心升级：不是继续给旧图加节点，而是让模型、Workflow、工具、领域规则和人工判断各自拥有清晰边界，并通过 Run/Event/Eval 重新连接起来。

## 参考资料

- [Google Gemini Fullstack LangGraph Quickstart](https://github.com/google-gemini/gemini-fullstack-langgraph-quickstart)
- [Agent-Learning-Hub](https://github.com/datawhalechina/Agent-Learning-Hub)
- [learn-claude-code](https://github.com/shareAI-lab/learn-claude-code)
- [12-factor-agents](https://github.com/humanlayer/12-factor-agents)
- [OpenAI: Harness engineering](https://openai.com/index/harness-engineering/)
- [OpenAI: Symphony orchestration](https://openai.com/index/open-source-codex-orchestration-symphony/)
- [OpenAI: Unrolling the Codex agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
