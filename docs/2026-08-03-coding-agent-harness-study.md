# Coding Agent 与 Harness 调研：Agent-Learning-Hub、learn-claude-code、12-factor-agents

日期：2026-08-03  
定位：把两个 GitHub 项目和一个相关的可运行教学项目，转译成 PathFinder 下一代 Agent Harness 的工程决策。

## 结论先行

这三个项目不是同一种东西，不能直接拿来比较：

1. [Agent-Learning-Hub](https://github.com/datawhalechina/Agent-Learning-Hub) 是学习路线和能力地图，告诉我们应该按什么顺序理解 Agent，而不是一个可以直接依赖的运行时。
2. [learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) 是从零实现 Harness 的渐进式教学项目，给出了最小 Agent Loop，再逐步加入权限、Hooks、任务、记忆、上下文压缩、后台任务、团队、工作树和 MCP。
3. [12-factor-agents](https://github.com/humanlayer/12-factor-agents) 是生产工程原则集合，重点是让 Agent 变成可控、可恢复、可观测、可嵌入的普通软件，而不是把业务全部交给一个框架。

对 PathFinder 的判断是：**学习三者的工程骨架，但不复制 Claude Code 的产品形态。** 我们应当构建自己的 Harness Kernel，保留 Workflow + Multi-Agent 混合：

```text
Workflow / Runtime：决定何时做什么、能不能做、何时暂停、何时交付
        ↓
小型 Agent：在一个明确阶段内理解、检索、分析、批评或总结
        ↓
Tools / Domain Services：执行结构化计算、检索、证据采集和数据访问
        ↓
Evidence / Claim / Gate：决定结果能否进入下一阶段，不能由模型绕过
```

这不是把 LangGraph 换成另一个框架，而是把系统的控制权从“共享大状态 + 图节点”迁移到“事件、运行时、领域对象和 Gate”。LangGraph 可以先作为 Legacy Executor 被包起来，等新 Harness 的证据充分后再决定是否移除。

## 一、三个项目各自教什么

### 1. Agent-Learning-Hub：先建立判断力，再搭 Agent

Hub 的价值不在代码，而在于它明确了学习顺序：

| 阶段 | Hub 的重点 | 对 PathFinder 的含义 |
| --- | --- | --- |
| Stage 0 | 区分 Chatbot、Workflow、Agent、Multi-Agent，并知道什么时候不该用 Agent | 高风险招生决策不能默认交给自由 Agent；确定性计算优先 |
| Stage 1 | `observe -> think -> act -> observe`，结构化输出、工具解析、步数和超时 | 需要一个最小可替换 Loop，而不是先堆很多角色 |
| Stage 2 | RAG、工具、分层记忆、失败工具、空结果、重复调用、引用 | Evidence 必须成为一等对象，检索结果不能直接等于结论 |
| Stage 3 | 研究一个现代 Harness：工具、上下文、权限、状态、日志、子任务、反馈 | 先实现运行时能力，再增加 Agent 数量 |
| Stage 4 | Planner、Executor、Reviewer、Critic、Router 等 Multi-Agent 模式 | 只保留有不同输入、权限或评价标准的角色 |
| Stage 5 | Skills 与 Tools、Prompts、MCP 的边界，版本化过程知识 | 把研究流程和产品规则做成可加载、可测试的 Skill |
| Stage 7-8 | 固定测试、轨迹、成功率、工具数、成本、延迟、安全、部署 | 每次模型或 Prompt 变化都要经过 Replay、Eval 和 Promotion |

Hub 还把“先做最小 Loop，再做研究 Agent、PDF QA、Coding Review、浏览器、Nano Claude Code、Gateway、Skills、Multi-Agent”作为项目梯度。这一点很重要：**不是先定义十几个 Agent，而是先让一个最小执行闭环可观察、可测试、可扩展。**

### 2. learn-claude-code：一个可拆开的 Harness 课程

这个项目明确把 Agent 产品理解为 `Model + Harness`，并把核心 Loop 保持不变：模型产生工具调用，Harness 执行工具、追加结果，再回到模型；模型停止时返回文本。它的价值是把复杂能力拆成二十个可读、可运行的章节，而不是把功能藏进框架。

| 章节族 | 具体机制 | PathFinder 应该借鉴什么 |
| --- | --- | --- |
| s01-s02 | Agent Loop、工具注册和 dispatch map | `ToolSpec -> ToolCall -> ToolResult` 的统一接口 |
| s03-s04 | 三层 Permission、Pre/Post Hooks、Stop Hooks | 工具执行前必须经过策略和人工 Gate；日志、审计、指标走 Hooks |
| s05-s06 | TodoWrite、Subagent | 大任务先变成持久化 Stage；子 Agent 只能返回结构化 StageResult |
| s07-s10 | Skill Loading、Context Compact、Memory、System Prompt | Skill 按需加载；上下文是工程资产；记忆必须分层和可追溯 |
| s11 | Error Recovery、重试、退避、换模型或换路径 | 失败不是盲目重试；需要错误分类、次数上限和升级策略 |
| s12-s14 | 持久任务、后台任务、Cron | 长时间研究和人工等待不能占着 HTTP 请求；Run 必须可恢复 |
| s15-s18 | Agent Teams、协议、自主认领、Worktree 隔离 | Multi-Agent 要有协议、所有权和隔离，不是并行聊天 |
| s19 | MCP Plugin 和工具池装配 | MCP 作为 Adapter/Tool Provider，不直接成为业务核心 |
| s20 | 将所有机制重新放回一个 Loop | 最终可以组合，但每个机制仍应独立、可替换、可测试 |

它的仓库 README 明确说明：这是 0-to-1 的教学实现，完整事件总线、完整权限治理、Session resume/fork、Worktree 生命周期和完整 MCP Runtime 都被简化或省略。因此它适合学习“机制如何落地”，不能被当成 Claude Code 官方内部实现或生产级安全方案。

### 3. 12-factor-agents：把 Agent 当成普通软件

12 个因素可以压缩为 PathFinder 最需要的六组：

| 原则组 | 原则 | 我们的解释 |
| --- | --- | --- |
| 模型接口 | Natural Language to Tool Calls、Tools are Structured Outputs | 模型只负责提出结构化意图；工具负责真实执行和校验 |
| 上下文 | Own Your Prompts、Own Your Context Window | Prompt、证据、历史、错误、记忆和输出 Schema 都由我们组装 |
| 状态 | Unify Execution State and Business State、Stateless Reducer | 一个可序列化事件日志作为事实源，状态由 reducer/projection 重建 |
| 控制 | Launch/Pause/Resume、Own Your Control Flow | Agent 是程序，不应被框架的默认循环、重试和路由绑架 |
| 人与失败 | Contact Humans with Tool Calls、Compact Errors | 人工确认、补充资料、证据驳回和失败升级都是结构化事件 |
| 规模与入口 | Small Focused Agents、Trigger From Anywhere | Agent 小而专；CLI、API、后台任务、Webhook、Replay 都能触发同一 Run |

其中四条对我们尤其关键：

1. **Own Your Context Window**：不要把整个 `SupervisorState` 或全部消息原样塞给模型。按阶段生成 `ContextProjection`，只提供当前任务、相关证据、已验证结论、失败摘要和允许动作。
2. **Own Your Control Flow**：同步工具可以继续循环；长耗时研究、人工补充、证据不足和高风险交付必须暂停，保存 Run 后等待事件恢复。
3. **Small, Focused Agents**：角色控制在一个阶段、3-10 个主要动作附近。复杂度放在确定性 Workflow 和 Domain Service，而不是塞进一个“大而全 Agent”。
4. **Compact Errors into Context**：把错误转成结构化的 `ErrorEvent`，包含类别、可恢复性、已尝试动作和下一步建议；同一错误最多重试有限次数，随后转人工或进入 blocked。

12-factor 的“统一执行状态和业务状态”不意味着把所有东西重新揉成一个大对象。对 PathFinder，正确的适配是：**Case 是业务身份，Run 是一次执行，Event Log 是两者之间唯一可重放的事实源，Projection 才是给 UI、Agent 和审计使用的视图。** 这比当前共享一个超宽 `SupervisorState` 更清楚。

## 二、和我们当前架构的对比

### 现状

当前系统已经有不少 Harness 素材，但它们还没有成为统一运行时：

```text
React/Vite
  -> FastAPI /api/analyze
  -> SupervisorState
  -> LangGraph Supervisor
  -> Router / Profiling / Game / Quant / Research
  -> Risk / Opportunity / Evidence Advisors
  -> Coordinator / Report / Critic / Retry
```

现有资产包括：量化指标、蒙特卡洛和组合风险、`tradeoff_policy`、`decision_trace`、Evidence Autopilot、Opportunity Radar、Multi-Agent proposal/vote/critique、Supervisor Policy、backtest/baseline 和内部交付审核。

但关键问题是：

- `SupervisorState` 同时承载消息、用户画像、量化矩阵、研究、报告、审计、奖励、Agent 记忆和调试信息。
- `main.py`、`game_agent.py`、前端单页工作台都承担过多职责。
- LangGraph 既像流程定义，又像状态存储、暂停恢复和 Agent 编排入口。
- 量化领域逻辑和 RL/Prompt 实验代码靠近产品主线，难以知道哪些结果可以交付。
- Multi-Agent 有协作痕迹，但尚缺统一 Stage 协议、结构化工具边界和可重放的 Run 记录。

### 借鉴后的目标架构

```text
Product Surfaces
  Case Intake | Run Workspace | Evidence Review | Delivery
          ↓
Application Flows
  Evidence Case | Recommendation | Research | Replay
          ↓
Harness Kernel
  Run | Event Log | Reducer | Checkpoint | Context | Retry | Budget | Gate
          ↓
Agent Mesh                 Tool / Data Plane
  Planner / Workers /       Tool Registry / Schema / Permission
  Critics / Synthesizer     Official Data / Search / MCP Adapters
          ↓
Domain + Evidence Core
  Profile | Candidate | Claim | Evidence | Decision | Provenance | Policy
          ↓
Trace / Eval / Promotion
  Replay | Deterministic Checks | Expert Rubric | Safety | Cost | Promotion
```

### 当前组件到目标组件的映射

| 当前资产 | 新边界 | 迁移策略 |
| --- | --- | --- |
| `SupervisorState` | `Case`、`Run`、`EvidenceState`、`DecisionState` 等 Projection | 不直接搬运；先定义事件和最小读模型 |
| LangGraph Supervisor | `LegacyExecutor` Adapter | 新 Flow 通过接口调用，暂不重写所有节点 |
| `SupervisorAction` | `StageAction` / `ToolCall` | 保留有限动作集合，加入 schema、预算和 Gate |
| Profiling/Game/Quant | Domain Services + Tools | 纯计算尽量变成确定性服务，模型只解释或选择下一步 |
| Risk/Opportunity/Evidence Advisor | 小型 Stage Agent | 每个 Agent 只输出结构化候选、风险、证据缺口或审查意见 |
| `tradeoff_policy` | `CriteriaSpec` + `QuantFeatureEngine` + 可插拔 Policy | 硬约束永远由代码执行，软权重可被回测和策略学习更新 |
| `decision_trace` | `Claim/Evidence/Decision Trace` | 每个结论绑定输入、规则版本、证据来源和置信边界 |
| Evidence Autopilot | 第一条原生 Harness Flow | 先做 pause/resume、evidence task、human gate 和 delivery policy |
| RL / GRPO / reward model | Strategy Lab / Policy Adapter | 只学习有限动作选择，不直接改硬约束和证据准入 |
| 前端 Demo/Report | Case、Run、Review、Delivery 四个工作面 | 先保留展示能力，逐步去掉逻辑耦合 |

## 三、PathFinder 应该采用的混合模式

### 外层是 Workflow，内层是受限 Agent Loop

```text
Case intake
  -> validate / normalize
  -> deterministic profile and hard constraints
  -> run quant feature services
  -> research only for explicit evidence gaps
  -> risk/opportunity/evidence agents in bounded stages
  -> synthesize claims and decision options
  -> evidence / policy / human gates
  -> report and delivery audit
```

每个 Stage 内可以使用类似 Claude Code 的 Loop：

```text
ContextProjection
  -> model chooses one allowed action
  -> Permission/Gate
  -> Tool or sub-agent execution
  -> typed result + trace event
  -> reducer updates Run
  -> continue / pause / escalate / stop
```

因此我们既保留 Workflow 的确定性、可审计和高风险边界，也保留 Multi-Agent 在研究、反例、解释、方案比较中的弹性。**不是一个 Agent 统治全局，也不是一张巨大的图把每个行为都写死。**

### Multi-Agent 只保留真正不同的角色

第一版建议保留：

- `ResearchWorker`：只处理明确的 evidence gap，返回带来源的 Evidence Card。
- `QuantWorker`：调用确定性量化服务，返回特征、区间、敏感性和失败原因。
- `RiskGuardian`：查找冲突、越界、证据不足和 tail risk，不负责最终交付。
- `OpportunityWorker`：在已允许的数据范围内提出候选机会，不把假设写成事实。
- `Synthesizer`：把已准入的 Evidence 和候选转成 Claim/Decision Draft。
- `HumanGate`：处理证据不足、交付权限和高风险结论，不伪装成模型角色。

`Planner` 不是必须常驻的 Agent。对于固定的推荐主线，先由 Workflow 编排；只有遇到开放式研究任务时，才允许 Planner 提议 Stage，且必须通过 schema 和预算校验。

## 四、Harness Kernel v0 应该做什么

第一步不要重写整个项目，也不要再增加 Agent。先做一个可以独立验证的内核：

```text
backend/src/pathfinder_harness/
  domain.py       # Case, Evidence, Claim, Gate, Decision
  events.py       # RunEvent, ToolCall, ToolResult, HumanTask
  reducer.py      # event -> RunProjection
  context.py      # ContextProjection and compaction
  tools.py        # ToolSpec, registry, permission, execution
  runtime.py      # bounded loop, retry, pause, resume, checkpoint
  flows.py        # Flow/Stage interface
  evals.py        # replay, assertions, regression cases
```

建议先使用 `ScriptedModel` 和 Fake Tools 做无模型测试，证明内核的行为；之后再接一个真实模型 Adapter。第一条 Runnable Slice 只需覆盖：

1. 创建 Case 和 Run。
2. 执行一个确定性量化 Tool。
3. 让 ResearchWorker 返回一个带来源的 Evidence Card。
4. 遇到证据不足时产生 `HumanTask`，Run 暂停。
5. 通过 resume event 恢复同一个 Run，而不是重新开始。
6. 记录每一步 Event，并可以 Replay 得到相同的状态投影。
7. 让失败 Tool 经过有限重试后进入 `blocked`，不能由 Synthesizer 绕过。

这一步成功后，才把现有 LangGraph Recommendation/Evidence 流程接成 Adapter。这样我们验证的是 Harness 能力，而不是又做一次“看起来完成、实际上没有行为证据”的大重构。

## 五、对判断核心、轨迹学习和黑盒 RL 的影响

这两个项目让之前的 RL 方向更清楚了：**RL 学的是 Harness 中的策略，不是替代 Domain Core。**

### 可以学习的对象

```text
observation = 当前 Stage + 已验证证据 + 缺口 + 风险 + 预算 + 可用动作
action      = research / quant / critique / ask_human / repair_evidence /
              rerank / continue / stop
reward      = 证据有效性、决策质量、风险降低、成本、延迟、人工负担
```

### 不允许黑盒学习直接决定的对象

- 硬性资格和数据合法性。
- 证据来源是否真实、是否过期、是否覆盖 Claim。
- 不能为了更高 reward 放宽交付门槛。
- 不能把模型生成的概率当成真实录取结果。
- 不能让 Agent 通过工具调用修改自己的评价标准。

建议路径仍然是：`trajectory logging -> behavior cloning / action ranker -> offline policy comparison -> contextual bandit -> 更晚的 offline RL 或 black-box search`。所有候选策略先经过 Replay、固定场景、专家 Rubric 和 Delivery Audit，再 Promotion。这样未来模型更换时，Harness 可以学习“下一步做什么更划算”，而不是重新发明 PathFinder 的事实标准。

## 六、哪些东西不要照搬

1. 不要把 `while True` 直接放到高风险推荐主线上。它适合教学和开放式 Coding Agent，不代表招生决策可以无限自主。
2. 不要把 s20 的“所有能力放到一个大文件”当成生产架构。它是教学终点，生产版应拆成独立可替换组件。
3. 不要只用 message history 保存全部上下文。我们需要 Event Log、Artifact Store、Evidence/Claim Projection 和按阶段 Context Builder。
4. 不要把 MCP 当成安全边界。MCP 只是接入协议，真正的权限、来源、速率、数据脱敏和人工确认仍由 Harness 负责。
5. 不要把 Multi-Agent 数量当成先进性。若两个 Agent 没有不同工具、输入、权限或评价标准，就合并。
6. 不要把“有 trace、能 pause、能跑 demo”说成真实升学效果提升。PathFinder 的产品证据、流程证据、校准证据和真实结果证据必须继续分层。

## 七、执行顺序

### P0：冻结边界

- 把当前项目标为 Legacy Product Prototype + Research Archive。
- 冻结现有量化规则、Evidence Card、Claim Boundary 和 Delivery Gate 的版本。
- 记录现有 LangGraph 主链的输入、输出、失败和审计点。

### P1：内核最小闭环

- 实现 `RunEvent`、Reducer、Checkpoint、ToolSpec、Permission、HumanTask、Replay。
- 以 Evidence Autopilot 的一个 Case 作为首个 Flow。
- 用 ScriptedModel/FakeTool 完成行为测试，再接真实模型。

### P2：领域服务和流程适配

- 抽出量化服务、Tradeoff Criteria、Decision Trace 和 Evidence Policy。
- 通过 `LegacyExecutor` 调用旧 LangGraph，避免一次性迁移。
- 把现有 Agent 输出统一成 StageResult，不再互相读写宽状态。

### P3：Multi-Agent 协议化

- 固化 Research、Risk、Opportunity、Synthesizer 的输入输出 Schema。
- 增加并发预算、消息协议、结果合并、冲突处理和停止条件。
- 只有需要时才启用 Planner；默认由 Workflow 控制。

### P4：Replay、Eval、Promotion

- 建立固定 Case Registry 和 Golden Traces。
- 每次模型、Prompt、Tool、Criteria 或 Policy 变化都做 Replay。
- 分开评估事实/证据、决策质量、风险、成本、延迟和人工负担。
- 通过后才允许进入 Demo、Internal Delivery 或真实试运行。

## 最终判断

PathFinder 应该做的是 **Evidence-Native Hybrid Agent Harness**：外层像可靠的工作流系统，内层像小型 Coding Agent，核心像有版本控制的决策和证据系统。

我们不需要复制 Claude Code 的 Shell、文件编辑和自由探索；我们需要复制它背后的工程原则：自己拥有 Context、Tools、Control Flow、Permission、Pause/Resume、Error Recovery、Trace 和 Eval。这样未来换模型、增加 Skill、引入 MCP、训练策略或把项目交给产品经理时，变化都落在可理解的边界内，而不是重新读一遍一个巨大的 Supervisor。

## 参考资料

- [Agent-Learning-Hub README](https://github.com/datawhalechina/Agent-Learning-Hub)
- [12-factor-agents README](https://github.com/humanlayer/12-factor-agents)
- [12-factor-agents: Own Your Context Window](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-03-own-your-context-window.md)
- [12-factor-agents: Own Your Control Flow](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-08-own-your-control-flow.md)
- [12-factor-agents: Small, Focused Agents](https://github.com/humanlayer/12-factor-agents/blob/main/content/factor-10-small-focused-agents.md)
- [learn-claude-code README](https://github.com/shareAI-lab/learn-claude-code)
- [learn-claude-code s03 Permission](https://github.com/shareAI-lab/learn-claude-code/blob/main/s03_permission/code.py)
- [learn-claude-code s08 Context Compact](https://github.com/shareAI-lab/learn-claude-code/blob/main/s08_context_compact/code.py)
- [learn-claude-code s20 Comprehensive Agent](https://github.com/shareAI-lab/learn-claude-code/blob/main/s20_comprehensive/code.py)

