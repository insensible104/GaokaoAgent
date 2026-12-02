# PathFinder 减重版 Agent Harness 版本规划

日期：2026-08-03  
目的：把前面偏重的 Agent Harness 蓝图压缩成可以逐版本交付、逐步验证、明年继续使用的产品路线。

> **执行口径修正**：这里的 `v0.1-v1.0` 是建设闸门，不是把产品能力故意推迟到以后。当前决定是现在就按 v1 的完整边界实施；更详细的目标、契约、迁移和验收以 [PathFinder Agent Harness 1.0 实施规划](2026-08-03-pathfinder-v1-implementation-plan.md) 为准。

## 结论：之前的蓝图是目标架构，不是第一个版本

前面的规划把 Runtime、Event Sourcing、Multi-Agent、MCP、Durable Execution、Replay、Eval、Promotion、RL、前端工作台和新项目边界一次性都放进来了。方向没有错，但作为第一阶段确实过重。

新的原则是：

> 先交付一个能回放的证据工作流，再增加推荐，再验证 Multi-Agent，最后才做策略学习和长期运行。

我们不应该同时构建“Claude Code、LangGraph 替代品、招生推荐器、RL 实验平台和产品后台”。这些是不同阶段的能力。

## 一、进一步学习后的修正

### 1. Harness 的核心比我们之前想的更小

[learn-claude-code](https://github.com/shareAI-lab/learn-claude-code) 的教学主线反复保持一个核心 Loop：模型选择工具，Harness 执行工具，结果回到模型，直到模型停止。Permission、Hooks、Context Compact、Task、Memory、Teams 和 MCP 都是围绕这个 Loop 逐层增加的机制，而不是一开始就需要完整的平台。

[12-factor-agents](https://github.com/humanlayer/12-factor-agents) 也没有要求先搭建一个庞大的 Agent Mesh。它强调的是自己拥有 Context、Control Flow、状态、暂停恢复、人工介入、错误恢复和 Agent 边界。

因此，PathFinder v0 的内核只需要四个概念：

```text
Run       一次可恢复的任务执行
Event     一次事实变化或外部输入
Tool      一个有 Schema、权限和结果的动作
Gate      一个阻止错误结果继续传播的判断点
```

`Reducer`、`Checkpoint`、`Trace` 和 `Replay` 都可以围绕这四个概念实现，不必先设计完整平台。

### 2. 真正的前沿性不是功能数量，而是 Agent 可读性和反馈闭环

OpenAI 关于 Harness Engineering 的公开总结强调了几个对我们更有用的点：给 Agent 一个小而稳定的入口，使用渐进式披露；把仓库内版本化文档作为知识系统；通过结构化边界、静态检查和结构测试维护架构；把人类品味转成可执行规则，而不是堆在一个巨大的说明文件里。[OpenAI Harness Engineering](https://openai.com/index/harness-engineering/)

这对 PathFinder 的启发是：我们不需要先做“最强 Agent”，而要先让项目对下一个模型、工程师和产品经理都可读：

- `AGENTS.md` 只做目录和入口，不做百科全书。
- `docs/`、Schema、Scenario Registry 和执行计划成为真实来源。
- 每个 Flow 有固定输入、输出、失败状态和验收条件。
- 用结构测试限制依赖方向、文件大小、工具边界和交付门。
- 人类审核意见可以沉淀成 Criteria、Eval Case 或 Lint，而不是只存在聊天记录中。

### 3. 外层调度以后可以独立演化

OpenAI 的 Symphony 把任务板作为 Coding Agent 的控制平面，说明“任务、状态和人工注意力管理”可以独立于 Agent Loop 演化。[OpenAI Symphony](https://openai.com/index/open-source-codex-orchestration-symphony/)

PathFinder 以后也可以有 `Case/Scenario Registry` 作为控制平面，但这不是 v0 的工作。v0 先让一个 Run 可运行、可暂停、可回放；v1 再考虑多 Case、多 Run 和后台调度。

## 二、减重后的目标架构

### 只保留五层

```text
Product Surface
  Case Intake | Run Timeline | Evidence Review | Delivery Preview
        ↓
Flow
  Evidence Flow | Recommendation Flow | Replay Flow
        ↓
Harness Runtime
  Run | Event | Tool | Gate | Checkpoint | Context | Retry
        ↓
Domain Core
  Profile | Candidate | Criteria | Evidence | Claim | Decision
        ↓
Adapters
  Model Provider | Legacy LangGraph | Search | Official Data | MCP later
```

暂时不单独建设：

- Agent Mesh 平台。
- 通用 Skill Marketplace。
- 自组织 Agent Team。
- Cron 和 Heartbeat。
- 通用 Worktree Runtime。
- 在线 RL 服务。
- 多租户、插件市场和复杂权限中心。

它们可以作为以后版本的 Adapter 或实验模块，但不进入第一个可用版本。

### 一个最小的真实执行形态

```text
Case
  -> Evidence Flow
  -> deterministic tool: validate / quantify
  -> one Research Agent: fill explicit evidence gap
  -> one Review step: check source and claim binding
  -> Human Gate if needed
  -> Evidence Case artifact
```

第一版甚至不需要 Planner。流程已经知道下一阶段是什么，模型只在阶段内部决定如何完成有限任务。

## 三、版本路线

版本采用“能力版本”，不是把所有代码一次性切到 1.0。

### Legacy：当前项目，冻结而不是继续膨胀

**定位**：产品原型、量化资产、研究归档和历史实现。

保留：

- 量化计算、候选生成、Tradeoff Policy、Decision Trace。
- Evidence Autopilot 的任务、来源、证据卡和交付审核。
- 现有 Multi-Agent 协议和 Supervisor Policy，作为迁移参考。
- 现有 Demo 和报告，用于展示历史能力和建立回放案例。

冻结：

- 继续扩大 LangGraph 主图。
- 继续增加 Agent 角色。
- 让旧 RL/GRPO 训练代码进入产品主链。
- 同时开发多模态、搜索、MCP、Cron 和自治团队。

这不是删除代码，而是把它们标为 Legacy/Research，并阻止新功能继续依赖宽状态。

### v0.1：Harness Kernel / 可回放内核

**目标**：证明运行时，不证明推荐效果。

最小组件：

```text
RunRecord
RunEvent
ToolSpec / ToolResult
GateResult
Checkpoint
Replay
```

实现一个 Fake Tool 和一个 Scripted Model，不需要真实 LLM。完成：

1. 创建 Run。
2. 执行一个 Tool 并写入 Event。
3. Tool 失败后最多重试两次。
4. Gate 阻止不合格结果继续传播。
5. 产生 HumanTask 后暂停。
6. 注入 HumanResponse 后恢复同一个 Run。
7. 从 Event 重建状态并 Replay。

**验收门**：10 个固定测试通过；暂停恢复不会重复执行已完成的 Tool；同一输入和 Scripted Model 得到一致的状态投影。

**不做**：真实模型、前端、MCP、Multi-Agent、RL、数据库迁移。

### v0.2：Evidence Flow / 第一个真实 Harness 产品切片

**目标**：让一个真实证据任务从输入走到可审查产物。

组件：

- 一个 Model Adapter。
- 一个 Research Agent。
- 两个确定性工具：来源获取、Evidence Card 校验。
- 一个 Evidence Reviewer。
- 一个 Human Gate。
- JSON/Markdown 产物，不先做完整工作台。

流程：

```text
输入 Case
  -> 识别明确 Evidence Gap
  -> Research Agent 提议检索动作
  -> Tool 获取来源
  -> Evidence Card 结构化
  -> Reviewer 检查 Claim/Evidence 绑定
  -> 通过、补充、人工审核或 blocked
```

**验收门**：至少 10 个固定 Case；每个 Case 都有完整事件链；没有来源的内容不能进入 `admitted_evidence`；人工驳回后不能自动变成通过。

**产品形态**：内部 CLI/API + 一页 Run Timeline，不追求漂亮 UI。

### v0.3：Recommendation Slice / 接入判断核心

**目标**：把已有量化资产接入新 Harness，形成一个可解释、可审查的推荐流程。

只接入：

- Profile Normalizer。
- Quant Feature Engine。
- `tradeoff_policy` 的 Criteria/Weights。
- `decision_trace` 的解释和风险因素。
- 一个 Risk Reviewer。
- 一个 Synthesizer。

推荐流程：

```text
Profile
  -> hard constraints
  -> quant features
  -> candidate/risk/opportunity evidence
  -> Risk Reviewer
  -> Decision Draft
  -> Evidence/Policy Gate
```

**重要限制**：模型不能改写硬约束；模型不能凭空生成录取概率；真实结果不在这个版本中冒充效果验证。

**验收门**：20 个冻结案例；与 `probability_only`、`safe_first`、`no_tradeoff` 等 baseline 对比；至少能解释“为什么进入、为什么排除、哪里证据不足”。

### v0.4：Bounded Multi-Agent / 只在有证据时加协作

**目标**：验证 Multi-Agent 是否真的改善 Evidence 和 Decision，而不是展示 Agent 数量。

最多保留四个角色：

```text
Research Worker
Quant Worker
Risk Guardian
Synthesizer
```

所有 Agent 必须遵循：

- 输入和输出有 Schema。
- 每个 Stage 有动作上限和时间预算。
- Agent 只能访问被授权的 Tools。
- 结果通过 StageResult 返回，不能互相写共享大状态。
- 冲突进入 Reviewer 或 Human Gate。

**验收门**：做单 Agent、Workflow-only、Bounded Multi-Agent 三组消融；只有在证据完整性、风险发现、决策质量或人工成本上有可重复改善，才保留并发角色。

### v0.5：Replay + Trajectory / 让系统开始学习

**目标**：把真实运行转成可审计的轨迹数据，不马上做在线 RL。

轨迹至少记录：

```text
observation
allowed_actions
selected_action
tool_result
evidence_delta
gate_result
human_intervention
cost / latency
final_status
```

学习顺序：

1. 统计各 Stage 的失败和重复动作。
2. Behavior Policy 和 baseline 对比。
3. 训练有限动作的 action ranker。
4. 做 offline policy comparison。
5. 再评估 contextual bandit 或 black-box search。

**验收门**：所有候选策略都能在冻结案例上 Replay；策略变化不会绕过硬 Gate；没有真实行为证据时，不宣称 RL 提升录取结果。

### v0.6：Product Workspace / 交给产品经理使用

**目标**：让产品经理不需要读后端源码也能建立、运行和审查 Case。

只做四个工作面：

1. `Scenario Registry`：案例、目标、输入、预期证据和状态。
2. `Run Timeline`：每一步发生了什么、用了什么 Tool、为什么暂停。
3. `Evidence Review`：Claim、Evidence、来源、缺口、人工处理。
4. `Delivery Preview`：允许交付、内部草稿、blocked 和缺失项。

产品经理第一项工作不是改 Prompt，而是维护 20 个高价值 Scenario 和对应验收条件。

### v1.0：Stable Evidence-Native Harness

达到以下条件才叫 v1.0：

- Evidence Flow 和 Recommendation Flow 有清晰版本边界。
- Run 可以暂停、恢复、失败、重试和 Replay。
- Model、Prompt、Tool、Criteria、Scenario 都可追踪版本。
- 有完整的工具权限、来源审计和交付 Gate。
- 有固定案例、回归测试、消融结果和成本/延迟统计。
- 新模型接入只需要 Model Adapter，不需要重写业务流程。
- 新 Flow 可以复用 Runtime，但不能偷偷依赖旧的 `SupervisorState`。

MCP、Cron、长期后台任务、更多垂直领域和在线策略学习都属于 v1.0 之后的扩展，不是 v1.0 的准入条件。

## 四、每个版本的代码边界

为了避免重新变重，v0.1-v0.3 只允许五个包：

```text
pathfinder_harness/
  runtime/       # Run, Event, Checkpoint, Replay
  tools/         # ToolSpec, registry, permission, adapters
  flows/         # Evidence Flow, Recommendation Flow
  domain/        # Criteria, Evidence, Claim, Decision
  adapters/      # Model provider, Legacy LangGraph, data source
```

以下目录只能在有真实需求后再加入：

```text
agents/         # v0.2 后才允许出现，并且先只有一个 Research Agent
evaluation/     # v0.1 的 Replay 先在 runtime，v0.5 再独立
skills/         # v0.2 先用普通版本化 Markdown，不做市场
memory/         # v0.2 只保存 Evidence/Run 摘要，不做通用长期记忆
rl/             # v0.5 才接入，不进入 v0.1-v0.3 runtime
```

### 推荐的最小接口

```python
class Flow:
    def start(self, case_id: str) -> RunId: ...
    def resume(self, run_id: str, event: RunEvent) -> RunProjection: ...

class Tool:
    spec: ToolSpec
    def execute(self, call: ToolCall) -> ToolResult: ...

class Gate:
    def evaluate(self, projection: RunProjection) -> GateResult: ...

class ModelAdapter:
    def decide(self, context: ContextProjection) -> ModelDecision: ...
```

第一版不需要抽象出十几个 Base Class。接口只有在有两个真实实现时才抽象，避免提前做平台设计。

## 五、从当前仓库到版本路线的迁移

### 阶段 A：现在到 v0.1

- 当前仓库继续作为 Legacy + Archive。
- 新代码先放在 `backend/src/pathfinder_harness/`，不立即新建第二个 Git 仓库。
- 用 Fake Tool/Fake Model 证明 Runtime。
- 把一个 Evidence Autopilot Case 写成 Golden Scenario。

### 阶段 B：v0.2 到 v0.3

- 先接 Evidence Autopilot，不先接完整推荐大图。
- 再把量化服务作为 Tool/Domain Service 接入。
- 旧 LangGraph 只通过 Adapter 调用。
- 每接一个旧模块，必须有输入、输出、失败和验收测试。

### 阶段 C：v0.4 以后

- 只有单 Agent 版本跑通后才做 Multi-Agent 消融。
- 只有轨迹稳定后才做策略学习。
- 只有产品经理能够维护 Scenario 和审查 Run 后，才增加更多 UI 和长期运行能力。
- 只有新 Harness 覆盖旧主链且回放结果稳定后，才考虑拆成独立 `pathfinder-harness` 仓库。

## 六、减重后的成功标准

明年真正能用，不是“功能最多”，而是满足下面这组最小标准：

```text
一个人能在半天内理解项目入口
一个 Case 能在 10 分钟内完成或明确 blocked
每个 Claim 都能追到 Evidence 和来源
每次运行都能看到事件、工具、Gate 和失败原因
人工介入后可以继续，不需要重新跑全流程
模型替换不改变硬规则和交付边界
策略更新可以回放，不靠感觉判断是否变好
```

这就是我们需要的第一个 Agent Harness。它比“完整 Coding Agent 平台 + 全量招生决策系统”小得多，但足够承载后续模型进化、轨迹学习和产品化。

## 参考资料

- [Agent-Learning-Hub](https://github.com/datawhalechina/Agent-Learning-Hub)
- [learn-claude-code](https://github.com/shareAI-lab/learn-claude-code)
- [12-factor-agents](https://github.com/humanlayer/12-factor-agents)
- [OpenAI: Harness engineering](https://openai.com/index/harness-engineering/)
- [OpenAI: Symphony orchestration](https://openai.com/index/open-source-codex-orchestration-symphony/)
- [OpenAI: Unrolling the Codex agent loop](https://openai.com/index/unrolling-the-codex-agent-loop/)
- [OpenAI: The next evolution of the Agents SDK](https://openai.com/index/the-next-evolution-of-the-agents-sdk/)
