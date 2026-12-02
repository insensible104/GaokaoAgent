# PathFinder Agent Harness 重建总规划

日期：2026-08-03  
定位：当前项目全量盘点、下一代项目边界、Workflow 与 Multi-Agent 混合架构、前沿能力和迁移路线。  
本规划不是一次性重写计划，而是一个可以交给工程师、产品经理和后续模型共同执行的系统蓝图。

> **减重修正（2026-08-03）**：本文件描述目标架构，不是第一个交付版本。实际执行以 [减重版 Agent Harness 版本规划](2026-08-03-lean-harness-version-roadmap.md) 为准：先做可回放的 Evidence Flow 和 Harness Kernel，再接 Recommendation、Bounded Multi-Agent 和轨迹学习；MCP、自治团队、在线 RL、长期调度等能力后置。

## 一、我们到底在重建什么

我们不是重新做一个“高考志愿聊天机器人”，也不是把现有 LangGraph 换成另一套框架。

我们要重建的是：

> 一个让模型、工具、工作流和人工专家共同完成高风险任务，并且能够被观察、暂停、回放、评测、审计和逐版本晋级的 Agent Harness。

高考志愿是第一个垂直场景。它提供真实的长链路、多约束、低容错问题，但 Harness 的核心资产应该可以迁移到其他研究、咨询和决策任务。

```text
旧问题：如何让更多 Agent 生成更好的答案？
新问题：如何让一个可替换的模型在明确边界内完成任务，并证明这次运行值得被采用？
```

## 二、当前项目全量盘点

### 2.1 产品与研究资产地图

| 资产线 | 当前内容 | 当前价值 | 新项目处理 |
| --- | --- | --- | --- |
| 高考量化核心 | 位次、历史录取、招生计划、概率、Monte Carlo、冲稳保、组合风险 | 最深的领域计算资产 | 抽成 Domain Services |
| LangGraph 主链 | Router、Profiling、Game、Deep Research、Report、Critic、Supervisor | 已证明长流程可以运行 | 保留为 Legacy Executor |
| Multi-Agent 协议 | proposal、vote、critique、summary、memory、protocol violation | 已有真正的协作契约雏形 | 迁移成 Stage/Message 协议 |
| Evidence Autopilot | 证据任务、证据卡、来源、摘录、捕获、审核、覆盖门 | 当前最强产品主线 | 第一条原生 Harness Flow |
| Opportunity Radar | 计划变化、机会卡、反证、研究缺口、顾问审核 | 体现 PathFinder 差异化 | 作为 Evidence Flow 的领域插件 |
| Internal Delivery | reviewer handoff、附件/脱敏、counselor decision、delivery bundle | 高风险交付治理资产 | 作为 Human Gate 和 Artifact Policy |
| 前端 Demo | 量化矩阵、报告、机会流、深度机会卡、交付预览 | 可展示、可解释 | 拆成四个产品工作台 |
| Evaluation | smoke tests、backtest、plan audit、claim readiness、delivery audit | 有行为契约基础 | 统一为 Harness Eval |
| RL/Alignment | rollout、pairwise、ranker、reward model、GRPO | 未来可研究进化 | 降级为 Strategy Lab，不进默认核心 |
| 数据和研究 run | `data/`、`backend/data/`、`logs/`、研究脚本、历史文档 | 有历史积累但身份混杂 | 清点、冻结、做版本化输入 |

### 2.2 当前成熟度判断

```text
成熟：领域量化资产、证据治理思想、人工审核边界、行为测试
可用但过重：LangGraph 主图、共享 SupervisorState、前端单页工作台
研究原型：RL supervisor、奖励模型、GRPO、自动机会发现大批量脚本
尚未完成：统一 Case/Run 协议、durable runtime、统一 trace、promotion gate
```

当前项目不是失败项目，而是“产品原型、研究平台和实验仓库混成一个仓库”。新建 Harness 的第一目标是把身份分开。

## 三、下一代系统的核心理解

### 3.1 Workflow 是控制平面，Agent 是执行平面

我们保留 Workflow 和 Multi-Agent，但职责必须重新分配：

```text
Workflow / Runtime 控制：
状态、顺序、依赖、重试、超时、权限、暂停、恢复、交付门

Agent / Model 执行：
理解、规划、检索、解释、提出候选、批评、总结、生成下一步行动
```

一句话：**Workflow 决定 Agent 什么时候能做什么；Agent 决定在允许的动作中如何完成任务。**

这样既不退回传统静态流水线，也不把系统交给一个完全自由的 Agent。

### 3.2 Multi-Agent 不是平行聊天，而是角色化的受限协作

下一代 Multi-Agent 只保留真正有不同输入、不同权限或不同评价标准的角色：

| 角色 | 能做什么 | 不能做什么 |
| --- | --- | --- |
| Planner | 拆任务、选 Stage、提出工具计划 | 不能直接改领域事实 |
| Profile Agent | 补齐和归一化用户输入 | 不能自行改变硬约束 |
| Domain Worker | 调用量化/规则/检索工具 | 不能凭空生成证据 |
| Research Agent | 针对 evidence gap 检索和整理来源 | 不能把搜索结果直接变成结论 |
| Risk Guardian | 找风险、缺口、反例和越界 | 不能单独决定交付 |
| Opportunity Agent | 发现候选机会和替代方案 | 不能把机会假设写成事实 |
| Evidence Guardian | 检查 claim 与证据的绑定 | 不能补造来源 |
| Synthesizer | 汇总结构化结果并解释权衡 | 不能绕过 Gate |
| Human Reviewer | 判断证据是否足够、是否允许下一步 | 不是模型的装饰性确认 |

Agent 只有在职责、工具权限、输出 schema 和评测标准不同的时候才值得独立存在。否则合并成一个 worker，减少上下文、延迟和调试成本。

## 四、目标架构：Hybrid Agent Harness

### 4.1 总体图

```text
┌──────────────────────────────────────────────────────┐
│ Product Surfaces                                      │
│ Case Intake | Run Workspace | Review | Delivery      │
└──────────────────────┬───────────────────────────────┘
                       │
┌──────────────────────▼───────────────────────────────┐
│ Application Flows                                     │
│ Evidence Case | Recommendation | Research | Replay    │
└──────────────────────┬───────────────────────────────┘
                       │
┌──────────────────────▼───────────────────────────────┐
│ Harness Runtime / Control Plane                       │
│ typed state | event log | checkpoint | pause/resume   │
│ retry | timeout | permission | budget | human gate   │
└─────────────┬───────────────────────┬─────────────────┘
              │                       │
┌─────────────▼────────────┐ ┌────────▼────────────────┐
│ Agent Mesh                │ │ Tool / Data Plane       │
│ planner / workers /       │ │ registry / schemas /    │
│ critics / synthesizer     │ │ official sources / MCP  │
└─────────────┬────────────┘ └────────┬────────────────┘
              │                       │
┌─────────────▼───────────────────────▼─────────────────┐
│ Domain + Evidence Core                                │
│ profile | candidates | claims | evidence | decisions  │
│ rules | provenance | conflicts | delivery policy      │
└──────────────────────┬────────────────────────────────┘
                       │
┌──────────────────────▼───────────────────────────────┐
│ Trace / Eval / Promotion Plane                         │
│ replay | deterministic checks | expert rubric |       │
│ safety tests | cost/latency | candidate -> promoted  │
└──────────────────────────────────────────────────────┘
```

### 4.2 Workflow 与 Multi-Agent 的混合模式

#### 模式 A：确定性 Workflow

适合高风险、强依赖、可计算步骤：

```text
validate input
 -> load data version
 -> calculate rank
 -> retrieve candidates
 -> apply hard constraints
 -> build portfolio
 -> run audit
```

#### 模式 B：受限 Agent Stage

适合需要理解、搜索、解释和权衡的步骤：

```text
evidence gap detected
 -> Research Agent chooses among approved tools
 -> Evidence Guardian checks source and claim binding
 -> Synthesizer updates the case brief
```

#### 模式 C：并行 Multi-Agent Deliberation

只在存在真实视角冲突时启动：

```text
candidate slate
 -> Risk Guardian
 -> Opportunity Agent
 -> Evidence Guardian
 -> Coordinator
 -> Workflow decides report / research / block
```

#### 模式 D：事件驱动人工暂停

```text
missing evidence / sensitive attachment / conflict
 -> pause run
 -> human task
 -> reviewer decision
 -> resume from checkpoint
```

#### 模式 E：Replay / Evaluation Workflow

```text
frozen case + run manifest
 -> execute candidate strategy
 -> deterministic checks
 -> expert rubric
 -> compare baseline
 -> promotion or rejection
```

## 五、Agent Harness 的前沿能力应该体现在哪里

### 5.1 Trace-native，而不是日志补丁

每次运行都必须天然产生层级 trace：`run -> stage -> model_call/tool_call/check/human_event`。OpenTelemetry 的 GenAI 语义约定已经把 Agent 调用、模型调用、工具调用、token、延迟等作为可观察对象，说明前沿 Agent 系统的基本单位正在从“最终文本”转向“完整轨迹”。

PathFinder 应在内部事件协议里至少记录：

```json
{
  "event_id": "...",
  "run_id": "...",
  "parent_event_id": "...",
  "stage": "evidence_review",
  "actor": "evidence_guardian",
  "kind": "tool_call",
  "tool": "official_source_lookup",
  "input_ref": "...",
  "output_ref": "...",
  "model": "...",
  "status": "completed",
  "latency_ms": 842,
  "cost": 0.0,
  "evidence_refs": [],
  "timestamp": "..."
}
```

### 5.2 Durable execution

真正的 Agent Harness 不能只支持一次 `invoke()`。它应支持：

- 中途暂停；
- 等待人工审核；
- 工具失败后的可控重试；
- 从 checkpoint 恢复；
- 继续使用原始 run 的数据版本和权限；
- 取消和超时；
- 预算和最大步数限制。

这正是 PathFinder 的 Evidence Autopilot 已经在产品语义上需要的能力，下一步只是把它从若干 helper 提升为 Runtime 原语。

### 5.3 Tool-native 与 MCP-compatible

工具需要成为一等公民：具备 input schema、output schema、权限、适用范围、来源、版本、成本和质量历史。MCP 的公开规范把 tools、resources、prompts、权限、进度、取消和错误报告分开，适合作为外部工具连接的兼容层，但不应成为 PathFinder 内部 domain 协议的替代品。

建议：

```text
PathFinder ToolSpec = 内部稳定协议
MCP Adapter = 外部工具接入方式
```

这样未来可以接 MCP server，也可以接本地函数、SQL、官方数据服务或人工任务，不把系统绑死在某个生态上。

### 5.4 Context engineering 与分层记忆

不要把完整对话、所有工具返回和所有 Agent 私有记忆反复塞给模型。Runtime 应生成不同的 context view：

```text
case context      = 稳定事实、约束、权限
stage context     = 当前任务需要的证据和工具
agent context     = 该角色允许看到的输入
review context    = claim、证据、反证、检查结果
replay context    = 固定输入、固定工具返回、版本信息
```

记忆也要分层：

- episodic memory：某次 run 发生了什么；
- semantic memory：经过审核的领域事实；
- procedural memory：成功的任务拆解、工具选择和失败修复模式；
- user memory：经用户确认的长期偏好。

研究工作已显示，程序性记忆可以帮助多 Agent 工作流复用过去的任务轨迹；但 PathFinder 必须把它放在审核和版本控制之后，不能让失败轨迹未经筛选直接成为模型记忆。[LEGOMem](https://arxiv.org/abs/2510.04851)

### 5.5 Evidence-native reasoning

模型输出不再是最终真相，而是生成：

```text
claim -> evidence_refs -> reasoning_summary -> uncertainty -> next_action
```

任何没有 evidence ref 的事实性结论都应该降级为：

```text
hypothesis / needs verification / blocked
```

这正是 PathFinder 相比普通 Agent 产品最值得保留和放大的方向。

### 5.6 安全边界与不可信工具结果

外部网页、PDF、用户附件和第三方工具返回都应被视为不可信输入。AgentDojo 的研究表明，Agent 在使用外部工具时会受到 prompt injection 和恶意工具结果影响，因此 Harness 不能只做内容审核，还要做工具权限和数据边界控制。[AgentDojo](https://arxiv.org/abs/2406.13352)

PathFinder 至少需要：

- tool allowlist；
- source trust class；
- attachment redaction gate；
- user consent；
- tool result 与 instruction 分离；
- 禁止工具返回内容直接修改 system policy；
- 敏感动作必须人工确认。

### 5.7 Harness-level Evaluation

评测对象从“模型答得对不对”升级成：

```text
模型能力
+ 工具选择
+ 参数正确性
+ 状态跟踪
+ 证据绑定
+ 工作流依赖
+ 安全边界
+ 成本/时延
+ 人工接管质量
```

AgentBench 说明 Agent 常见失败来自长链路推理、决策和指令跟随；因此我们的 frozen cases 必须包含多步依赖和失败恢复，而不只是单轮问答。[AgentBench](https://arxiv.org/abs/2308.03688)

## 六、目标项目建议：在验证后从旧仓库旁边重建

### 6.1 v0.1-v0.3 不急着拆新仓库

前面的目标架构适合作为最终边界，但减重版路线要求先在当前仓库增加一个隔离的 `pathfinder_harness/` 包，完成 v0.1-v0.3 的 Kernel、Evidence Flow 和 Recommendation Slice。这样可以直接复用数据、量化服务和 Evidence Autopilot，也避免两个仓库同时漂移。

当前仓库最终适合作为：

```text
PathFinder Legacy + Research Archive
```

完成 v0.3 并证明迁移边界后，再单独建立：

```text
pathfinder-harness/
```

旧仓库只向新仓库提供经过选择的资产，不复制整个目录。目标结构如下，v0.1-v0.3 不要求一次性建完。

### 6.2 新项目目录

```text
pathfinder-harness/
  apps/
    api/
    web/
    worker/
  packages/
    domain/              # Case, Claim, Evidence, Decision, Gate
    runtime/             # execution loop, events, checkpoints
    tools/               # registry, adapters, permissions
    agents/              # planner, workers, critics, synthesizer
    flows/               # workflow definitions
    evaluation/          # replay, rubric, regression, promotion
    adapters/             # LLM, legacy LangGraph, MCP, providers
  scenarios/
    real_case_v0/
    blocked_evidence_v0/
    historical_replay_v0/
  runs/
    README.md
  docs/
    CURRENT_STATE.md
    PRODUCT_CONTRACT.md
    ARCHITECTURE.md
    EVALUATION.md
    PM_ONBOARDING.md
  tests/
    contract/
    scenario/
    runtime/
    integration/
  infra/
  pyproject.toml
  package.json
```

### 6.3 从旧仓库只迁移这些东西

**优先迁移：**

- `EvidenceCard` 和 reviewed evidence 语义；
- Real Case v0 fixture 和 source log；
- 量化推荐中的纯计算服务；
- 现有 delivery gate 和 counselor decision 语义；
- 最可靠的一批 smoke/contract tests；
- 竞品调研、架构和 claim boundary 文档。

**先不迁移：**

- 整个 `SupervisorState`；
- 整个 `game_agent.py`；
- 所有 RL/GRPO 训练脚本；
- 所有前端大组件；
- 研究批量输出和一次性脚本；
- 任何未经 manifest 的 generated artifacts。

## 七、新项目的核心对象和产物

### 7.1 Case

```json
{
  "case_id": "real_case_v0",
  "scenario_id": "opportunity_audit",
  "subject": {"province": "广东", "year": 2025},
  "inputs": {},
  "constraints": [],
  "privacy_class": "internal",
  "claim_boundary": "candidate_opportunity_only"
}
```

### 7.2 Run

```json
{
  "run_id": "...",
  "case_id": "real_case_v0",
  "runtime_version": "harness-v0",
  "model_policy": "candidate-policy-01",
  "tool_manifest": "tools-2026-08-03",
  "data_versions": {},
  "status": "paused_for_review"
}
```

### 7.3 运行包

每次运行固定生成：

```text
manifest.json      # 输入、版本、权限、预算
trace.jsonl        # 全部事件
evidence.json      # 证据卡和来源
claims.json        # claim 与证据绑定
evaluation.json    # 规则、rubric、回归结果
gate_decision.json # 当前允许/阻断状态
promotion.json     # 是否晋级默认策略
```

## 八、项目路线图

### Stage 0：项目重新命名和冻结

产物：`CURRENT_STATE.md`、旧仓库资产清单、新项目 README、claim boundary。  
退出条件：新成员知道哪些是产品、研究、历史和生成物。

### Stage 1：Harness Kernel v0

实现：Case、Run、Event、ToolSpec、Checkpoint、Pause/Resume、Artifact Bundle。  
退出条件：不依赖 LangGraph 也能运行一个最小的 deterministic workflow。

### Stage 2：Hybrid Agent Flow v0

实现：一个固定 Workflow，内部包含 Planner、Research Worker、Risk Guardian、Evidence Guardian 和 Synthesizer。  
退出条件：Agent 不能越权，所有输出结构化，失败可暂停和回放。

### Stage 3：Evidence Case v0

实现：把现有 Evidence Autopilot 迁移进新 Runtime。  
退出条件：Real Case v0 和 blocked evidence case 都能稳定通过/阻断。

### Stage 4：Recommendation Replay v0

实现：把量化推荐服务接入新 Tool Registry，以旧图和新 Runtime 做差分回放。  
退出条件：新 Runtime 至少不破坏旧的确定性结果，并能额外记录证据和运行轨迹。

### Stage 5：Model/Harness Co-evolution

实现：失败 trace -> 新 frozen case -> candidate strategy -> eval -> promotion。  
退出条件：模型、Prompt、工具排序和规则都通过同一晋级流程更新。

### Stage 6：产品化试点

只有当 Stage 3-5 稳定后，才讨论更广泛用户、更多省份、实时数据和新的 UI。之前不把 Demo 变成家庭端交付。

## 九、我们如何定义“前沿”

PathFinder 的前沿性不应该写成“用了多少 Agent、支持多少工具、能否自主思考”。更可信的表述是：

```text
1. Workflow control plane + Multi-Agent execution plane
2. Durable, resumable, human-in-the-loop execution
3. Trace-native and evidence-native reasoning
4. Typed tool registry with permissions and provenance
5. Replayable harness evaluation and strategy promotion
6. Procedural memory with failure mining and versioning
7. Model-agnostic, MCP-compatible external capability layer
8. High-risk decision delivery gates
```

这套理解与近期 Agent 工具、记忆、评测和可观测性研究的发展方向一致，但我们不需要追逐每个新框架。前沿不等于依赖最多，而是能把模型能力变成可控系统能力。

## 十、最终成功标准

新项目完成第一阶段后，任何人都可以用五分钟回答：

1. 这次运行处理的是哪个 Case？
2. 它执行了哪个 Workflow？
3. 哪些步骤由 Workflow 控制，哪些步骤由 Agent 决定？
4. 使用了哪个模型、工具和数据版本？
5. 每个 claim 的证据在哪里？
6. 哪个 Gate 允许、阻断或要求人工介入？
7. 这次运行如何被 replay 和评测？
8. 下一版凭什么晋级？

如果这些问题不能稳定回答，系统再多 Agent 也只是复杂的 Demo；如果能够回答，PathFinder 才真正成为一个能够随模型、工具和经验共同进化的 Agent Harness。
