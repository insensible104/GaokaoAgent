# PathFinder Harness 外部参考项目证据图谱

- 初稿: 2026-08-30；当前生态与本地代码定向复核: 2026-09-26
- 问题: PathFinder / Harness 实际参考过哪些通用 Harness / Agent 项目，分别参考到什么深度
- 口径: 只认当前工作区里的研究记录、锁定的浅克隆源码、PathFinder 落地代码和测试；不把“听说过”或依赖列表算作深度参考

**阅读范围更新：** 第 1—10 节保留 8 月的参考史，文中的“当前”仅指当时，不能代表上游最新版本。第 11 节起是 9 月 26 日对官方现行文档与本地关键代码的补充。官方文档能力、锁定源码实现、本地测试结果分开记录。本次不安装新框架、不替换执行路径、不修改产品宪法。

## 1. 结论先行

PathFinder 不是只参考了 LangGraph，也不是照着某一个 Claude Code 复刻。现有证据显示，参考集分成四层:

1. **源码机制深读并部分落地**: `learn-claude-code`、Nanobot、Gemini CLI、Cline、OpenCode，以及证据等级较低的非官方 Claude Code source-map 重构版。
2. **官方扩展边界参考**: Anthropic 官方 `claude-code` 公开仓库；它只能支持 Plugins、Skills、Hooks、MCP 等公开扩展面的判断，不能支持内部 Runtime 结论。
3. **原则和横向品味校准**: `12-factor-agents`、Agent-Learning-Hub，以及 OpenAI Harness Engineering / Symphony / Codex loop / Agents SDK 的公开文章。
4. **生态兼容或 Legacy 对照**: LangGraph / LangChain、MCP、`gemini-fullstack-langgraph-quickstart`。它们是依赖、协议或旧架构对照，不是新 Harness 内核的源码基线。

最实质的借鉴发生在两个方向:

- `learn-claude-code + Nanobot`: 把普通 model/tool loop 扩成显式的 permission、human wait、task、memory、checkpoint、bus、channel、automation 和 cancellation 边界。
- `Gemini CLI + Cline`: 把工具执行拆成 typed call、policy/approval、scheduler、hook、checkpoint 和有序事件轨迹。

但当前参考集有明显偏科: 它很强地覆盖了**本地 coding agent runtime**，却没有对多租户认证、数据库 lease fencing、transactional outbox、真正 event-sourced replay 等生产分布式系统做同等级的源码研究。2026-08-30 审计发现的问题，正集中在这块空白里。

## 2. 证据等级

| 等级 | 判定标准 | 可以怎么说 |
|---|---|---|
| A: 源码追踪 + 落地 | 有锁定源码、具体调用路径、PathFinder 对应代码或测试 | “研究并吸收了该机制”，但仍需单独验证实现正确性 |
| B: 源码追踪 | 有锁定源码和调用路径，落地有限或没有 | “做过源码机制对照”，不能说实现了同等能力 |
| C: 原则/benchmark | README、规范或官方文章用于路线和边界判断 | “用于设计校准”，不能作为运行时行为证据 |
| D: 生态/Legacy | 项目依赖、协议适配或旧实现 | “兼容/包裹/对照”，不能说新内核源于它 |

通过测试只能证明当前 PathFinder 实现满足测试假设，不能证明它与参考项目等价，更不能证明生产可靠性或真实录取效果。

## 3. 锁定的源码清单

`external/agent-study/README.md` 记录了 2026-08-10 创建的 10 个 `--depth 1` 浅克隆。下表是本次重新读取各仓库 `origin` 和 `HEAD` 的结果:

| 本地目录 | 上游 | 锁定 HEAD | 本次证据定位 |
|---|---|---:|---|
| `learn-claude-code` | `shareAI-lab/learn-claude-code` | `7b564c3` | A，渐进式 Harness 教材 |
| `nanobot` | `HKUDS/nanobot` | `71a99b0` | A，长时运行 runtime 主参考 |
| `gemini-cli` | `google-gemini/gemini-cli` | `cf22ac7` | A，scheduler / policy / typed event 主参考 |
| `cline-cli` | `cline/cline` | `149abb0` | A/B，AgentRuntime / hook / checkpoint 主参考 |
| `opencode` | `opencode-ai/opencode` | `73ee493` | B，已归档历史实现对照 |
| `claude-code-reconstructed` | `pengchengneo/Claude-Code` | `b78dd22` | B，非官方重构，低证据等级 |
| `claude-code-official` | `anthropics/claude-code` | `2bb6069` | B/C，只研究公开扩展面 |
| `12-factor-agents` | `humanlayer/12-factor-agents` | `d20c728` | C，生产 Agent 原则 |
| `agent-learning-hub` | `datawhalechina/Agent-Learning-Hub` | `dddf777` | C，能力地图与学习顺序 |
| `gemini-langgraph-legacy` | `google-gemini/gemini-fullstack-langgraph-quickstart` | `e34e569` | D，Legacy Adapter 对照 |

这些版本没有在本次审计中刷新。因此本文件回答的是“项目当时实际读了什么”，不是“截至 2026-08-30 各上游最新实现是什么”。嵌套 clone 被 `.gitignore` 排除，manifest 和研究记录目前也仍是 untracked；干净 clone 尚不能复现这套研究证据。

## 4. 深度源码机制研究

### 4.1 learn-claude-code: 从最小 Loop 到可治理 Harness

**读到的源码**

- `s01_agent_loop/code.py`: assistant tool call -> handler -> tool result -> next model turn。
- `s02_tool_use/code.py`: tool schema、dispatch map 和 workspace path boundary。
- `s03_permission/code.py`: hard deny、rule match、human approval。
- `s04-s08`: hooks、todo/task view、subagent isolation、skill loading、context compaction。
- `s09-s20`: memory、system prompt projection、错误分类恢复、durable task、background/cron、team protocol、worktree、MCP 和综合 loop。

**PathFinder 吸收的东西**

- `AgentLoop`、`DurableAgentSession`、`ToolRegistry`、`PermissionPolicy`、Hook、Task、Memory、Skill、MCP adapter 都被做成显式模块，而不只写在 prompt 中。
- pending tool、HumanTask、permission wait 和 checkpoint 有独立状态，见 `backend/src/pathfinder_harness/agent_loop.py` 和 `agent_session.py`。
- Tool schema 与 handler 分离，外部 MCP 工具必须精确 allowlist，不能自报高权限。

**没有照搬或尚未闭环**

- 上游本身是教学实现，不是生产安全基线；它简化了完整 event bus、session fork/resume、worktree 生命周期和 MCP runtime。
- 2026-08-30 审计已复现 PathFinder 的 durable permission cache 会阻止批准后的执行，因此“形态已落地”不等于恢复语义正确。

证据: `docs/2026-08-03-coding-agent-harness-study.md`、`docs/research_runs/2026-08-10-agent-source-study-s01.md:41-159,234-440`。

### 4.2 Nanobot: 长时运行、消息和自动化运行时

**读到的源码**

- `nanobot/agent/runner.py`: 独立 `AgentRunner`、`AgentRunSpec`、tool batch、checkpoint callback 和 stop reason。
- `nanobot/agent/loop.py`: session/turn 生命周期、pending inbound injection、provider state、取消 subagent/exec session、checkpoint restore。
- `nanobot/bus/queue.py`: agent loop 与 channel 之间的消息边界。
- 还读了 provider、session、channel、memory、automation、heartbeat、MCP 和 runtime security 路径。

**PathFinder 吸收并实现的东西**

- 通用 runner 与 Gaokao domain 分离；模型运行层不能决定 Evidence admissibility 或录取结论。
- 只有连续、显式 `read_only && concurrency_safe && !destructive` 的工具可以同批并行；返回顺序保持模型提出顺序。
- `ToolSpec` 增加 `read_only`、`destructive`、`concurrency_safe`、`interrupt_behavior`、`max_result_size_chars`、`resource_keys`。
- 新增/扩展 durable bus、session、channel、automation、heartbeat、Dream memory、provider streaming、SSRF/sandbox/pairing 等模块；相关 2026-08-07 对齐实验跑过 provider-free 测试和一次 Docker API/worker smoke。

**没有达到的东西**

- 不是 Nanobot parity，也没有证明真实 provider 或多进程生产可靠性。
- 当前 cancel 仍依赖进程内 signal，公共 API 没有 durable cancel command。
- durable bus 的 lease-expiry redelivery 会绕过 `max_attempts`；这说明对齐了模块形态，但没有完整继承上游的故障语义。

证据: `docs/research_runs/2026-08-07-nanobot-alignment-full-run.md`、`docs/research_runs/2026-08-07-nanobot-alignment-closeout-full-run.md`、`docs/research_runs/2026-08-10-agent-source-study-s01.md:165-192,576-616`。

### 4.3 Gemini CLI: typed scheduler 与 policy 分层

**读到的源码**

- `packages/core/src/agent/types.ts`、`agent-session.ts`: 有 id、stream、timestamp 和类型的 Agent event，以及历史回放/实时订阅边界。
- `packages/core/src/policy/policy-engine.ts`: 按 tool、参数、MCP server、scope、交互模式和优先级返回 `ALLOW / DENY / ASK_USER`。
- `packages/core/src/scheduler/scheduler.ts`、`state-manager.ts`、`tool-executor.ts`: validating、scheduled、awaiting approval、executing、success/error/cancelled 状态机，批处理、取消和 bounded output。
- `checkpointUtils.ts`: conversation/tool proposal 与 workspace snapshot 的关联。

**PathFinder 吸收并实现的东西**

- typed `RunEvent`，工具先验证/授权再执行的分层。
- 保守的 Tool metadata 和连续 safe-read batching。
- cancel token 传播、typed result、result-size limit 和有序持久化的设计方向。

**没有实现到 Gemini CLI 等级的东西**

- 没有完整的规则优先级 PolicyEngine、MCP/server 参数级匹配和非交互策略矩阵。
- 没有 tool-level trace span/cost attribution，也没有 Git/workspace snapshot 与 tool proposal 绑定。
- event sequence 当前仍是 `len(events)+1` 后另事务插入，不具备 Gemini 式单一调度状态事实源。

证据: `docs/research_runs/2026-08-10-agent-source-study-s01.md:194-209,618-671`、`docs/2026-08-10-agent-project-benchmark.md:59-73`。

### 4.4 Cline: Hook、工作区 Checkpoint 和恢复事务

**读到的源码**

- `sdk/packages/agents/src/agent-runtime.ts`: before/after model、before/after tool、approval、parallel execution 和 ordered message write-back。
- `sdk/packages/core/src/hooks/checkpoint-hooks.ts`: private Git refs、tracked/untracked snapshot 和 durable run-count history。
- `sdk/packages/core/src/session/checkpoint-restore.ts`: message restore 与 workspace restore 的独立选择、恢复校验和错误处理。
- 早期还读了 VS Code checkpoint/diff 和 `McpHub` 的 server identity、list refresh、debounce、generation 与 retry。

**PathFinder 吸收的东西**

- Hook 被视为可观察、可修改和可控制的执行边界，而不是日志回调。
- 并行完成顺序与写回模型上下文的逻辑顺序分离。
- 文档明确区分 projection replay、Run 恢复和 workspace 文件恢复。

**尚未落地**

- PathFinder 没有 Cline 的 shadow Git/private ref、tracked+untracked 文件快照、事务式 workspace restore。
- Hook 结果还没有完整拆成 observation / mutation / control / policy 四种 typed contract。

证据: `docs/research_runs/2026-08-10-agent-source-study-s01.md:211-224,673-733`、`docs/2026-08-10-agent-project-benchmark.md:90-107`。

### 4.5 OpenCode: 简单持久 Session 的历史对照

**读到的源码**

- `internal/llm/agent/agent.go`: 每 session 单 active request、Go context cancel、持久消息、tool result 和 summary boundary。
- `agent-tool.go`、`session/session.go`、`permission/permission.go`: tool permission、session summary 和用户批准。

**借鉴价值**

- `session busy` 是合法状态，不能由第二次请求覆盖当前 Run。
- 流式中间结果、tool result 和 finish reason 应持久化。
- compaction 应保留“摘要来自哪些历史”的 lineage；MCP connection 与 tool permission 是两层。

**落地状态**

- 主要作为较简单的架构反例/对照，没有证据表明 PathFinder 逐项实现了 OpenCode 语义。
- 本地快照已经 archived 并指向后续项目，因此不能当作当前 OpenCode 行为基线。

证据: `docs/research_runs/2026-08-10-agent-source-study-s01.md:820-866`、`docs/2026-08-10-agent-project-benchmark.md:75-88`。

### 4.6 Claude Code: 官方扩展面与非官方内部线索必须分开

**非官方重构版** `pengchengneo/Claude-Code`

- 深读入口包括 `QueryEngine.ts`、`Tool.ts`、`context.ts`、hooks、MCP、coordinator、compact 和 file history。
- 它帮助形成 Model / Tool / Policy / Scheduler / Context / Checkpoint / Worker / Trace 的边界词汇。
- 该仓库来自 source map 重构，不能作为 Anthropic 官方实现证据，也没有代码被复制进 PathFinder。

**Anthropic 官方公开仓库**

- 可靠覆盖 README、Plugins、Skills、Commands、Agents、Hooks、settings、MCP integration 和示例。
- 它不能证明内部 QueryEngine、调度器、checkpoint 或 compaction 的具体实现。

**PathFinder 吸收的东西**

- Skills、Tools、Agents、Hooks 和 MCP 被当成不同扩展类型；工具执行控制点不能只靠 prompt。
- 尚未实现 Claude/Cline 级的 workspace file history 和完整扩展生命周期。

证据: `docs/research_runs/2026-08-10-agent-source-study-s01.md:226-232,868-887`、`docs/2026-08-10-agent-project-benchmark.md:26-57`。

## 5. 原则和横向 benchmark，而非运行时源码基线

### 5.1 12-factor-agents

用于校准 `Own Your Context`、`Own Your Control Flow`、stateless reducer、small focused agents、human-as-tool-call 和 compact errors。PathFinder 由此把 Case、Run、Event Log、Projection 和 Domain Gate 分开。

但它是工程原则集合，不提供 lease fencing、数据库事务、auth/RBAC 或 production replay 的完整参考实现。当前 replay 审计失败也说明“采用原则”不能代替 reducer 完整性测试。

### 5.2 Agent-Learning-Hub

用于学习顺序和能力地图: 先区分 workflow/agent，再做最小 loop、tools/RAG/memory，之后才做 Harness、Skills、Multi-Agent、eval 和 deployment。它没有被作为运行时依赖，也没有提供 PathFinder 的生产实现。

### 5.3 OpenAI 公开文章

`docs/2026-08-03-lean-harness-version-roadmap.md` 引用了:

- Harness Engineering: 小而稳定的入口、渐进披露、版本化仓库知识和结构测试。
- Symphony: task/control plane 可以与 agent loop 分开演化。
- Unrolling the Codex agent loop、Agents SDK evolution: 用于 loop 和生态方向校准。

现有仓库证据只支持“路线图参考过这些文章”。没有 OpenAI Agents SDK 或 Symphony 源码 clone、调用路径笔记或 PathFinder 对照实验，因此不能列为深度实现基线。

## 6. 生态、协议与 Legacy 对照

### 6.1 LangGraph / LangChain

- 它们是旧推荐主链和前后端依赖，证明 PathFinder 曾使用图编排和 LangGraph SDK。
- 新 Harness 的明确方向是把 LangGraph 包进 `LegacyExecutor` adapter，不让它继续同时承担 domain state、pause/resume 和 control plane。
- 因此不能回答成“新 Harness 主要参考 LangGraph”；更准确的是“新内核为摆脱旧 LangGraph 宽状态耦合而设计，同时保留兼容 adapter”。

### 6.2 MCP

- MCP 被参考为 tool/resource/prompt 接入协议和外部 capability adapter。
- PathFinder 实现了 exact allowlist、版本/schema 检查和 untrusted provenance。
- MCP 从未被视为权限、安全、evidence admissibility 或 domain Gate 本身。

### 6.3 gemini-fullstack-langgraph-quickstart

只用作 Legacy adapter comparison。没有把它作为新的通用 runtime 基线。

## 7. 已经真正落地的交叉项目合同

外部项目没有被整仓复制，而是被压缩成 PathFinder 自有合同:

| PathFinder 合同/模块 | 主要参考来源 | 当前代码证据 | 当前限制 |
|---|---|---|---|
| `ToolSpec` 安全与调度元数据 | Nanobot、Gemini、Claude/Cline tool context | `contracts.py:105-125` | tool 声明仍需逐项审计 |
| 连续 safe-read batching | Nanobot runner、Gemini scheduler | `tools/scheduler.py:18-69` | 没有分布式 resource lock/fencing |
| `AgentLoop` + durable session | learn-claude-code、Nanobot | `agent_loop.py:49-460`、`agent_session.py:22-430` | permission recovery 仍有 durable cache bug |
| typed `RunEvent` / checkpoint | 12-factor、Gemini、Nanobot | `runtime.py`、`store.py` | event sequence 非原子；replay 不是真 reducer replay |
| durable bus / session / channels / automation | Nanobot | `bus/`、`session/`、`channels/`、`automation/` | crash redelivery 可越过 max attempts |
| Hook / permission / MCP adapter | learn-claude-code、Gemini、Cline、Claude official | `tools/hooks.py`、`permissions.py`、`mcp/adapter.py` | 无完整 principal/RBAC/ownership |
| bounded context / memory refs | 12-factor、learn-claude-code、Nanobot、OpenCode | `context.py`、`memory/` | 不是独立可验证的 event-sourced projection |
| LangGraph legacy adapter | 原项目 + gemini-langgraph legacy | `adapters/legacy*.py` | 默认产品路径仍未完全迁移 |

这个表只能支持“机制受到这些项目启发，并在 PathFinder 形成了自己的合同”。它不能支持“达到 Gemini/Cline/Nanobot 生产成熟度”。

## 8. 没有做过同等级参考的项目与盲区

在当前 docs、Harness 源码和 clone manifest 中，没有找到以下项目的源码级研究证据:

- Temporal、AWS Step Functions、Prefect、Dagster 等 durable workflow/runtime；Temporal 只在早期选型表中被一句话后置。
- OpenAI Agents SDK 的源码和可运行对照；目前只有文章链接。
- AutoGen、CrewAI、Semantic Kernel、PydanticAI/Agno 等 multi-agent framework 的锁定源码与调用路径研究。
- 面向多租户产品的 OIDC/OAuth、OPA/Cedar 类授权系统和对象所有权参考实现。

这不是说必须把它们全部引入。真正需要补的是当前审计问题对应的三组 primary-source baseline:

1. **Durable execution**: lease renewal、fencing、idempotency、outbox、dead-letter 和 crash matrix。
2. **Event sourcing/replay**: immutable event log、projection reducer、snapshot/version、tamper/incomplete-log detection。
3. **Multi-tenant security**: principal、tenant/object ownership、REST/SSE/WebSocket 统一授权和审计。

在这三组基线补齐之前，不应再用更多 coding-agent 项目扩大功能面。现阶段缺的不是第十一个 Agent loop，而是分布式正确性和交付安全的参考系。

## 9. 可复核入口

- 版本 manifest: `external/agent-study/README.md`
- 最完整源码学习流水账: `docs/research_runs/2026-08-10-agent-source-study-s01.md`
- 横向项目矩阵: `docs/2026-08-10-agent-project-benchmark.md`
- 第一轮三项目调研: `docs/2026-08-03-coding-agent-harness-study.md`
- Nanobot 对齐实验: `docs/research_runs/2026-08-07-nanobot-alignment-full-run.md`
- 当前 runtime 映射: `docs/2026-08-10-harness-runtime-refactor-2.md`
- 当前风险校验: `docs/2026-08-30-complete-project-audit.md`

## 10. 最诚实的回答模板

> 我们先用 learn-claude-code 和 12-factor-agents确定最小 Harness 边界，再深读 Nanobot 的长时 runtime、Gemini CLI 的 scheduler/policy/event、Cline 的 hook/checkpoint，以及历史 OpenCode 的 session/permission/compaction。Claude Code 分成两类证据: 官方仓库只参考公开扩展面，非官方 source-map 重构只作机制线索。PathFinder 没有复制这些项目，而是落成自己的 ToolSpec、safe-read scheduler、AgentLoop/Session、typed RunEvent、durable bus 和 Gaokao domain Gate。现在的不足也很明确: 这套参考偏 coding agent，对 durable distributed workflow、真正 event-sourced replay 和多租户安全参考不够，因此这些正是下一轮应补的基线。

## 11. 2026-09-26：先明确研究的两种 Harness 问题

“Harness”没有在所有项目里指同一层东西。此次按两个具体瓶颈选择参考，避免继续扩大框架目录：

- **研究执行问题：** 怎样让模型围绕一个问题调用工具、管理上下文、隔离子任务、返回可核对产物。比较 OpenAI Codex/Agents API、Anthropic Agent SDK/Managed Agents、LangChain Deep Agents 三条产品线。
- **业务恢复问题：** 人工等待、进程崩溃和工具重试后，如何继续正确版本且不重复写入。定向研究 LangGraph，并用 Temporal 校准工作流恢复和副作用语义。

本次分析采用四层区分：模型给出下一步建议；Agent runtime 管模型和工具循环；业务工作流管状态、等待和版本；评估系统检验产物与失败行为。SDK、MCP、Skills、Trace 各覆盖其中一部分。一个项目被称为 Harness，不意味着它同时提供所有层的保证。

对 GaokaoAgent 而言，研究工具的授权、招生证据的准入、最终方案的交付是三个不同决策。例如，允许访问某网站只说明工具可调用；拿到网页并不说明它属于当前省份与年份；即使证据有效，也不意味着家庭接受专业尾部风险。

## 12. 当前代表项目怎样做

### 12.1 OpenAI：本地交互协议与托管 Harness 已分成不同接入方式

Codex 的公开设计用 `Thread → Turn → Item` 表达长期会话、一次工作和具体消息/工具/审批事件。App Server 将核心循环暴露给不同客户端，客户端无需各自重写工具循环与流式状态。这个模式适合借鉴到“一份 Case 在多个界面有同一个事实来源”。来源：[App Server 工程说明，2026-02-04](https://openai.com/index/unlocking-the-codex-harness/)。

当前 App Server 文档提供 resume、fork、steer、interrupt、typed events 和审批协议，也明确实验接口及 WebSocket 接入的限制。不能因为官方产品使用同源组件，就宣称任意第三方部署已经通过生产验收。来源：[现行 App Server 文档](https://learn.chatgpt.com/docs/app-server)。

需要纠正一个旧教程入口：`codex mcp-server` 已于 2026-09-05 移除；这不等于 Codex 不能连接外部 MCP。2 月文章中列出的该入口只能作为历史描述。来源：[官方变更记录](https://learn.chatgpt.com/docs/changelog)。

另一项新变化是 **Agents API 于 2026-09-10 发布 public beta**。官方接管会话编排、上下文压缩和恢复，应用提供工具与环境；应与运行在应用进程中的 Agents SDK 分开理解。来源：[API 变更记录](https://developers.openai.com/api/docs/changelog)。

Agents API 又把 Harness、执行环境、应用服务器分开：环境可以不提供，也可以使用托管或自有环境。自有环境中的 `codex exec-server` 是执行器，不意味着模型与 Harness 全部变成本地运行。官方仍要求应用负责自有环境的生命周期及必要的文件保存。来源：[架构](https://developers.openai.com/api/docs/guides/agents-api/architecture)、[自有沙箱](https://developers.openai.com/api/docs/guides/agents-api/environments/self-hosted)。

**本地结论：** 可以复用成熟的研究执行器；`Case`、招生数据版本、证据准入、人工签署和交付清单仍由领域服务持有。托管能力是可选后端，不能替代领域合同。本次只核验公开能力，不代表已验证账号可用性、延迟、费用或 Gaokao 任务效果。

### 12.2 Anthropic：复用工具循环，同时把权限与环境边界显式化

Claude Agent SDK 暴露 Claude Code 所用的工具循环和会话能力，应用可使用内置工具、会话恢复、子 Agent、Hooks 和权限控制。其价值在于复用成熟执行机制，而非由业务应用重新开发全部 coding-agent 内核。来源：[Agent SDK 概览](https://code.claude.com/docs/en/agent-sdk/overview)。

同时，Anthropic 的 Managed Agents 已将会话记录、执行循环和沙箱解耦，官方 2026-04-08 文章说明其用稳定接口承载可演化的 Harness，当前产品文档标记为 beta。这里也形成了“嵌入式 SDK”和“托管执行服务”两种选择。来源：[Managed Agents 工程说明](https://www.anthropic.com/engineering/managed-agents)、[产品概览](https://platform.claude.com/docs/en/managed-agents/overview)。

权限机制要看真实调用顺序。`canUseTool` 并不是每一次调用必经的硬拦截器：规则或权限模式已作出决定时，可能无需该回调。领域硬约束需要在执行前控制点及工具后端验证，不能只依赖一个回调或 Prompt。来源：[SDK 权限](https://code.claude.com/docs/en/agent-sdk/permissions)。

现行 Hooks 还描述了 `PreToolUse` 的 `defer`：保存待审调用后退出，再通过恢复继续。但官方限定了单工具调用场景，多工具批次不能照搬这种语义。它是特定执行能力，不能直接当作完整的 counselor 审核状态机。来源：[defer 工具调用](https://code.claude.com/docs/en/hooks#defer-a-tool-call-for-later)。

另一个重要限制是 SessionStore 的镜像写入采用 best-effort：最终失败可发出 `mirror_error`、丢弃批次并继续执行。不能将这种会话存储直接当作不可丢失的签署与交付账本。来源：[外部会话存储保证](https://code.claude.com/docs/en/agent-sdk/session-storage#mirror-writes-are-best-effort)。

**本地结论：** 研究 Agent 可以拥有“提议采集 / 提议修改”的权限，确定性工具层决定是否写入候选证据；最终签署和交付不进入通用工具授权的裁决范围。子 Agent 的输出必须携带来源和适用条件，而不是只有一段总结。

### 12.3 Deep Agents / LangGraph：把长研究所需机制组合成可配置执行栈

Deep Agents 将上下文管理、文件工具、子 Agent、Skills 和后端组合为可配置 Harness。现行文档中，**v0.7 起规划工具为 opt-in**，不能继续将旧版“默认带 write_todos”当作当前事实。来源：[Deep Agents 概览](https://docs.langchain.com/oss/python/deepagents/overview)。

对 GaokaoAgent 最相关的设计，是把大体量检索内容留在可检索产物中，只向主上下文返回与问题有关的结果；并把独立研究任务隔离，减少整段会话互相污染。这里的文件能力不自动等于持久存储、证据库或访问隔离，要检查所选 Backend 的实际语义。来源：[Deep Agents 后端](https://docs.langchain.com/oss/python/deepagents/backends)、[子 Agent](https://docs.langchain.com/oss/python/deepagents/subagents)。

LangGraph 则用 checkpointer、thread 和 interrupt/resume 表达执行状态。恢复时节点可能从头执行，所以中断前代码和外部写入必须仔细切分；需要持久存储才能跨进程保留状态。来源：[持久执行](https://docs.langchain.com/oss/python/langgraph/durable-execution)、[中断](https://docs.langchain.com/oss/python/langgraph/interrupts)。

其 time-travel 是从已有 checkpoint 继续执行后续步骤，LLM 和 API 可能再次运行并产生不同结果。它适合方案分支实验，但不是“准确还原当时已经签署的报告”。来源：[Time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)。

**本地结论：** 旧 LangGraph 主链存在耦合问题，不能据此推断 LangGraph 机制本身无价值。应比较同一个人工恢复验收案例的成本和正确性，再决定复用还是替换。

### 12.4 Temporal：校准业务工作流语义

Temporal 将可重放的 Workflow 与执行外部工作的 Activity 分开，利用事件历史恢复工作流。重放需要确定性；已记录的 Activity 结果与再次执行 Activity 是不同情况。Activity 重试仍可能再次产生外部副作用，因此需要幂等设计。来源：[Workflow execution](https://docs.temporal.io/workflow-execution)、[Activity definition](https://docs.temporal.io/activity-definition)。

在 GaokaoAgent 中，可把网页抓取、模型研究、量化计算和报告生成看成被业务流程调用的工作单元；人工等待由业务状态管理，不能依赖某个进程一直存活。本次只借用这些合同，不建议为了一个离线案例立刻部署 Temporal 集群。

## 13. 四种“恢复”必须分别验收

| 语义 | 恢复了什么 | 单独不能保证什么 | Gaokao 验收例子 |
|---|---|---|---|
| 会话恢复 | 消息、摘要、工具上下文 | 工具是否已执行、业务状态是否正确 | 重启研究器后仍知道当前需要核实哪个组与年份 |
| 控制流恢复 | 停在哪一步、等待什么输入 | 外部写入不重复、旧 Worker 不覆盖新结果 | 规划师补充预算后，从正确阶段重新计算 |
| 副作用去重与接管控制 | 同一逻辑动作重复提交时结果可对账 | 外部系统本身具备事务或 exactly-once | 写入成功但确认丢失，重试不能重复准入证据或重复交付 |
| 历史结果重建 | 使用原始事件、版本和产物重建当时结果 | 新策略效果更好、原始数据正确 | 派生投影损坏时恢复同一签署版本；来源缺失时明确失败 |

这是本次对官方机制的综合分类，并非各框架共享的统一标准。尤其要区分：查看旧聊天、从 checkpoint 重跑、读取历史结果、从不可变记录重建结果。若评估新版模型，应另建带 parent lineage 的实验运行，不应覆盖历史已签署结果。

真正容易遗漏的失败窗口是：“外部动作成功了，但 Worker 没来得及记录成功”。框架重试不能消除这个窗口。需要逻辑动作 ID、幂等键、效果记录以及不确定结果的对账策略。取消也不等于撤销已完成的外部副作用。

## 14. 借鉴机制、拒绝点与本地验收

以下均是候选验收要求，不代表本次已经实现或通过。

| 参照 | 采用一个机制 | 不照搬什么 | 本地验收测试 |
|---|---|---|---|
| Codex / Agents API | 一个后端工作对象，对外提供结构化生命周期事件；执行环境可替换 | 把会话或沙箱当作招生领域状态的唯一事实源 | 两个界面发起/恢复同一业务请求，应定位同一 Case/Run；重连不另起推荐 |
| Claude Agent SDK | 工具前权限控制与会话恢复 | 将 canUseTool、defer 或自动审批当作所有业务动作的安全保证 | 即使工具获得通用授权，越过省份/年份或已过期版本的领域写入仍被后端拒绝 |
| Deep Agents | 大结果留在产物中，主上下文接收问题相关结果；独立子任务隔离 | 将摘要当作原始证据，将共享文件系统当作强隔离 | 强制压缩和恢复后，每个候选 claim 仍可定位原文、时间、hash与scope |
| LangGraph | 持久 checkpoint + 显式 interrupt/resume | 在 interrupt 前执行未保护写操作；把 time-travel 标成审计回放 | 人审等待时杀进程，恢复后回答进入新版画像；已执行动作不重复提交 |
| Temporal | Workflow/Activity 边界与历史驱动的恢复 | 假设 Activity 自动 exactly-once；为小规模研究提前部署重型平台 | 工具成功后、确认前杀 Worker，接管后只保留一个逻辑效果；旧 Worker 写回被拒绝 |

## 15. 应自建的边界与应复用的边界

GaokaoAgent 应持有不可外包的领域资产：group-year 与 lineage、as_of 与数据版本、组线预测与校准、条件专业风险、家庭约束、完整排序、证据准入、最新修订签署和交付 manifest。

模型循环、上下文压缩、通用工具协议、子任务执行、流式传输和通用 checkpoint 可以复用。选择本地 SDK、托管 Harness 或框架，首先比较对同一份研究任务合同的支持，再比较迁移成本；不要通过增加兼容层数量来证明架构完整。

建议的逻辑结构是：

```text
画像、官方数据、规则与版本
          ↓
确定性量化与组合决策 ──→ 带问题清单的志愿草稿
          ↑                         ↓
受控数据/画像修订 ←─ 准入校验 ←─ 研究执行器
          ↓                         │
重新计算与失效传播 ←──────────────────┘
          ↓
规划师修订 → 版本清单签署 → 交付投影

业务状态与产物存储贯穿全程；研究执行器可替换。
```

该结构没有要求每一步都是 Agent。量化计算是代码，证据准入是规则和审核，研究可以是 Agent，报告可由模板与模型共同完成。是否需要长流程引擎取决于真实等待、恢复与并发要求。

对继续自研 Harness 的判断：保留领域合同与已经有用的执行接口；先用一个故障验收场景验证复用代价。若现有 SQLite 方案只需小修且能通过，则不迁移。若要不断自行补齐租约、接管、幂等、恢复和版本迁移，应认真比较成熟工作流后端。当前证据不足以宣布“全面自研”或“立即换框架”胜出。

## 16. 验收应围绕产品失败，而非框架功能数量

| 领域 | 需要分开报告的结果 | 证据与失败例子 |
|---|---|---|
| 数据与预测 | cutoff-rank误差、区间覆盖与宽度、校准、关键切片 | 多年时序留出；组拆分/合并、计划变化、数据缺失单列 |
| 专业与组合 | 条件专业尾部、未知专业比例、硬约束违规、首个命中与整表风险 | 官方专业结果或显式proxy；相关情景下完整志愿表 |
| 证据研究 | 决策关键缺口是否关闭、反证是否保留、引用是否支持对应claim | 同年同省同组核验；错误来源、过期材料、相互矛盾证据 |
| 人工与交付 | 回复是否生效、签署是否绑定全版本、更新是否使旧签署失效 | 数据、画像、证据、策略任一变化后的拒绝交付测试 |
| 运行时 | 恢复正确性、重复效果、取消延迟、历史重建一致性 | 中断点矩阵、旧Worker迟到、重复答复、结果落库前后崩溃 |
| 成本与效用 | 每个有效决策缺口的研究成本、耗时、人工复核负担 | 同任务预算下比较，不以网页数或Agent数量充当收益 |

单个案例足以发现流程失效，不足以证明预测校准。模型研究质量与工作流可靠性需分开验收；框架 benchmark、沙箱成功或全部单测通过，均不能替代真实招生结果证据。

## 17. 2026-09-26 本地代码：已有机制与仍未闭合的语义

本节依据当日少量核心源码与两份现有聚焦测试。源码路径用符号和行号定位，行号会随后续修改变化。未启动真实部署、未做外部框架性能比较，也没有动态复现全部失败路径。

| 产品问题 | 当日源码所见 | 后果与证据定位 |
|---|---|---|
| 一次用户提交是哪条决策运行 | 默认 `/api/analyze` 仍走 Legacy；前端另外启动背景 `real_case_v0`；服务端启用 Harness 时另建 `recommendation_v1`，正式 QueryResponse 未回传内部 run_id | 界面方案与运行记录不能自然视为同一因果链。[main.py](/C:/PathFinder/backend/src/main.py:619)、[App.tsx](/C:/PathFinder/frontend/src/App.tsx:307)、[userFlow.ts](/C:/PathFinder/frontend/src/features/harness/userFlow.ts:44) |
| 人工补充是否生效 | 回答落库并重新排队；两个推荐输入构造器仍读取原始 case.inputs，没有消费该回答 | 状态可以“恢复”，画像却未更新。[respond_human_task](/C:/PathFinder/backend/src/pathfinder_harness/runtime.py:1542)、[输入构造](/C:/PathFinder/backend/src/pathfinder_harness/runtime.py:756) |
| 旧 Worker 是否可能写回 | 有事务抢占和租约，但 update_run 只按 run_id 更新，无 owner/attempt CAS；公共 cancel 绕过 runtime cancel | 接管与取消后缺少统一写入保护，本次未做双进程复现。[store.py](/C:/PathFinder/backend/src/pathfinder_harness/store.py:279)、[api.py](/C:/PathFinder/backend/src/pathfinder_harness/api.py:492) |
| Replay 是否独立 | 当前与 replay 投影共用同一可变 Run；_project 未使用 replay 参数，状态和阶段直接取 Run | matches=true 不证明事件能独立重建运行。[replay](/C:/PathFinder/backend/src/pathfinder_harness/runtime.py:1571)、[投影](/C:/PathFinder/backend/src/pathfinder_harness/runtime.py:1972) |
| 签署是否覆盖所有依赖 | 最新 revision 未签署会阻止家庭投影，已有实效；signoff 仅显式绑定 revision_fact_id 和 plan_version | 上游数据/预测/策略/证据变化若未产生新 revision，当前检查无法自动识别，缺完整 manifest 绑定。[plan_facts.py](/C:/PathFinder/backend/src/pathfinder_harness/domains/gaokao/plan_facts.py:21) |
| Research 是否已有深度研究能力 | 当前被审阅的 native Research 路径只允许 FINISH、max_steps=1、拒绝工具调用；Quant 与 proposal 分权存在 | 证明接入与权限边界，尚不能证明官方资料检索和反证闭环；不能以此否定其他 legacy evidence 资产。[runtime.py](/C:/PathFinder/backend/src/pathfinder_harness/runtime.py:901)、[pipeline](/C:/PathFinder/backend/src/pathfinder_harness/gaokao_pipeline.py:135) |

新鲜聚焦验证，在 `backend/.venv` 与正确 `PYTHONPATH` 下运行：

```text
tests/harness_gaokao_case_facts_test.py
tests/harness_gaokao_pipeline_test.py
11 passed, 1 warning in 3.17s
```

warning 为 UserProfile 的 Pydantic Config 弃用提示。覆盖最新 revision 签署与失效、五角色流程及若干输入/证据阻断；没有覆盖上表全部缺口。完整定向核对在本机[源码笔记](../tmp/research_ledger/local_harness_current_read.md)。

这次代码结论会修正“之前已经有了什么”的叙述：有名为 replay 的 API，不代表独立回放；有 HumanTask，不代表答案被推荐消费；有 signoff，不代表完整交付依赖已被签署。它们都有可继续利用的实现，但必须沿真实数据流说明边界。

## 18. 两条推进线与一个最小 Harness 切片

**产品优先线**仍是宪法规定的数据正确性、预测、条件专业结果和有序组合。使用可追溯的历史切片做基线和时间留出，与研究 Harness 的选型不互为前提。

**若下一步继续 Harness 集成**，已有具体阻塞可通过 Drift Gate：家庭/规划师补充的信息没有进入恢复后的推荐。最小切片应使合规的人审回答成为版本化输入，原 Run 恢复时读到该版本。沿用已有 CaseFact 和输入投影即可先验证，不需同时更换 SDK、数据库或 UI。

建议先记录失败再实现，并只验收：

1. 缺关键字段进入 waiting_human；回答带 human_request_id 和 expected input revision。
2. 只允许补充规定的画像字段，拒绝概率、策略权重、证据已准入和交付状态等越权字段。
3. 回答形成不可变输入 revision，并关联原始问题与审核者；重复相同提交不会产生重复修订。
4. 新 Worker 读取同一存储可恢复，推荐产物明确引用新输入 revision。
5. 与旧输入绑定的 checkpoint 不能直接回放为新输入结果；按依赖失效重算。

这证明人审回答与计算之间的工程因果关系，不证明新方案更好、真实预测校准或全量交付安全。完整 manifest 签署、独立审计回放、单一请求身份和跨进程接管各自保留为后续最小切片，不能一次性糅合为“重写 Harness”。

## 19. 不要混淆“开发这个产品的 Harness”和“产品运行时的 Harness”

OpenAI 的 Harness Engineering 文章还强调另一个层次：让代码库、工具、文档、约束和反馈回路便于 Agent 工作。它讨论的是软件研发环境，并不等于要求每个业务产品自行实现一个 Agent 平台。来源：[Harness Engineering，2026-02-11](https://openai.com/index/harness-engineering/)。

对本仓库的推论是：开发侧可以用 Codex、Skills、聚焦测试和清晰的文档索引提高推进效率；产品侧只实现志愿决策真正需要的状态、证据、人工与版本合同。AGENTS.md 中的硬规则若需要运行时成立，应落实到 schema、数据校验、状态转换和测试；多写一段提示不会自动提供这些保证。

软件任务有编译、测试、diff 等较及时的反馈。招生任务每年一次，结果迟到，而且实际结果依赖考生取舍和其他竞争者行为。因此不能直接把 coding-agent 的任务通过率、自治运行时长或模型自评，换算成志愿质量。对更强模型的适配，也应通过冻结研究任务与领域验收验证，再决定是否减少某项旧 Harness 补丁；稳定的领域不变量不随模型升级放松。

## 20. 来源与复核范围

- 访问日期统一为 2026-09-26，动态文档无发布日期者只标访问日期。正文中的发布日来自对应官方文章或 changelog。
- OpenAI 主要核验官方现行文档和变更记录；读取过公开 main README，但获取固定 commit 的网络请求失败，因此不把本次标为 Codex 源码版本审计。
- Anthropic 核验官方文档、工程文章与 Python wrapper 的具体文件/符号；未锁 main SHA，不声称已读闭源 binary 内部实现。
- Deep Agents 读取固定标签 `deepagents==0.7.19` 的 [graph.py/create_deep_agent](https://github.com/langchain-ai/deepagents/blob/deepagents==0.7.19/libs/deepagents/deepagents/graph.py)，核对装配后调用 create_agent；LangGraph 读取 `1.2.12` 的 [types.py/Command/interrupt](https://github.com/langchain-ai/langgraph/blob/1.2.12/libs/langgraph/langgraph/types.py)。仅限入口阅读，未做全源码审计。
- Temporal 用官方语义文档校准，没有安装运行或源码审计。
- 本次没有给这些外部项目做统一 benchmark，也没有升级、部署或迁移它们。
- 本机研究底稿：[Claude](../tmp/research_ledger/claude_harness_current_research.md)、[Deep Agents/LangGraph/Temporal](../tmp/research_ledger/durable_harness_current_research.md)、[当前本地代码](../tmp/research_ledger/local_harness_current_read.md)。它们是临时证据附件，不保证随 Git 分发；综合结论以本文与产品史的分析章节为入口，稳定规则仍只在 AGENTS.md。
