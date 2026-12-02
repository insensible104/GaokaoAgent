# Agent 项目源码基准与岗位能力映射

日期：2026-08-10

目的：把岗位要求中的主流 Agent 项目，转化为可读源码、可运行实验、PathFinder 改造和面试证据。

## 结论先行

PathFinder 不能只证明“自己写过一个 Agent”。需要证明四件事：

1. 能从源码解释 LLM tool-calling loop，而不只是调用 LangChain/LangGraph。
2. 能解释 Harness 如何处理权限、调度、中断、恢复、上下文、Checkpoint、MCP 和可观测性。
3. 能用 TypeScript/Node.js 读懂并实现一个 coding-agent runtime slice。
4. 能把这些通用机制约束到 GaokaoAgent 的 Case、Run、Evidence、Claim、Decision、Gate 和 Replay。

当前学习基准分为三层：

| 层 | 项目 | 学习目标 |
| --- | --- | --- |
| 源码教材 | pengchengneo/Claude-Code | 最适合拆 QueryEngine、Tool、Context、Session、Coordinator 的 TypeScript/Bun 实现 |
| 生产级开源 Agent | Gemini CLI、OpenCode、Cline CLI | 对比权限、Checkpoint、Session、MCP、Headless、Scheduler、Worktree 和 observability |
| 原则与运行时基线 | Nanobot、learn-claude-code、12-factor-agents、Agent-Learning-Hub | 抽象通用 Harness 责任，不复制某个产品的 UI 或隐藏实现 |

`CLIPi Agent` 目前没有查到明确的官方项目名称。本轮先按岗位语境将其解释为 `Cline CLI`；若指另一个仓库，需要替换这一项。

## 项目一：pengchengneo/Claude-Code

### 证据边界

这个仓库自称是从 `@anthropic-ai/claude-code` npm 包的 source map 还原的非官方版本，包含约 1,987 个 TypeScript/TSX 文件，但只有一个 Git commit。它适合作为源码教材和架构观察样本，不应被当作 Anthropic 的官方源码，也不应直接复制到 PathFinder。

### 必读模块

| 模块 | 要回答的问题 | PathFinder 对应物 |
| --- | --- | --- |
| `src/QueryEngine.ts` | 一轮消息如何进入模型、处理 tool call、记录结果、结束或继续？ | `agent_loop.py`、`agent_session.py`、`runtime.py` |
| `src/Tool.ts` | ToolUseContext 如何携带 session、permission、messages、abort、budget 和 subagent 信息？ | `tools/registry.py`、`tools/executor.py`、`agent_protocol.py` |
| `src/context.ts` | system context、user context、Git 状态、项目规则和记忆如何拼装并缓存？ | `context.py`、`memory/`、`skills/` |
| `src/hooks/` | 工具前后、权限请求、停止和失败如何插入控制逻辑？ | `tools/hooks.py`、`security_runtime/` |
| `src/services/mcp/` | MCP client 如何发现 server、工具和资源？ | `mcp/adapter.py` |
| `src/coordinator/` | Coordinator、Worker、任务文件和消息通信如何分离？ | `subagent.py`、`tasks.py`、`bus/` |
| `src/services/compact/` | 长对话如何压缩，同时保留可恢复的 session transcript？ | `context.py`、`agent_session.py`、checkpoint |
| `src/utils/fileHistory.ts` | 文件改变前后如何做快照和回滚？ | 当前 PathFinder 缺少 workspace snapshot 层 |

### 关键机制

`QueryEngine` 是最值得学习的核心：它以“一次 conversation 一个 engine”的方式持有消息、AbortController、权限拒绝记录、usage 和 file state；每次 `submitMessage()` 是同一会话中的新 turn。模型循环通过异步生成器向外暴露消息、progress、compact boundary 和 result，而不是只返回最终字符串。

它还在真正调用模型之前持久化用户消息，并在工具执行前后维护 transcript、文件状态和预算。这正是“可中断、可恢复”区别于普通 Chatbot 的地方。

Coordinator 模式则把主 Agent 缩成调度者，只保留派发、通信、停止等控制工具；Worker 在独立进程中执行具体工作。这个模式可以映射到 PathFinder 的 `Run -> Task -> Worker -> Event`，但领域决策仍必须由 Evidence/Gate 控制，不能让 Worker 直接提交最终录取结论。

### 我们不能照搬的部分

- source-map 还原代码的法律和版本稳定性边界不适合产品依赖。
- 隐藏 feature gate、远程开关和内部用户分层是产品运营机制，不是 PathFinder 的领域架构。
- Buddy、Proactive、隐藏命令等功能不属于今晚的岗位能力主线。

## 项目二：Gemini CLI

Gemini CLI 是最适合学习 TypeScript monorepo、无 UI Core、Policy Engine、MCP、Session、Checkpoint、Worktree 和 Telemetry 的公开项目。

重点阅读顺序：

1. `packages/core/GEMINI.md`：先理解 Core 的边界。它明确把 API orchestration、prompt construction、tool execution、agent lifecycle、confirmation bus、policy、MCP、scheduler、telemetry 和 tools 分开。
2. `packages/core/src/agent/` 与 `src/agents/`：Agent lifecycle、sub-agent 和 loop。
3. `src/confirmation-bus/`、`src/policy/`、`src/tools/`：工具调用不直接执行，而是经过确认和策略层。
4. `src/mcp/`、`src/hooks/`、`src/scheduler/`、`src/telemetry/`：扩展、后台执行和可观测性。
5. Checkpointing 和 Session Management：学习 project-scoped history、自动保存、恢复、worktree 并行。

最值得迁移到 PathFinder 的机制是“Policy 是独立决策层”：规则可以按 tool、参数、approval mode、MCP server 和优先级匹配，输出 allow、deny 或 ask_user。PathFinder 当前有 permission policy，但还需要把它升级成每个 tool call 都可审计的 `PolicyDecision`。

Gemini CLI 的 Checkpoint 不是只有数据库状态：它同时保存 shadow Git snapshot、conversation history 和即将执行的 tool call。PathFinder 当前的 Run checkpoint 主要保存运行状态和产物，下一步需要增加 workspace snapshot 与 tool proposal 的关联。

## 项目三：OpenCode

OpenCode 重点学习 Session/SQLite、TUI 与 Runtime 分离、tool/custom tool、LSP、permission pattern、subagent 和 context compaction。

重点机制：

- Session 是持久对象，而不是一次 HTTP 请求。
- tool permission 可以按 read/edit/bash/task/MCP/subagent 细粒度配置。
- deny 不能被 saved allow 覆盖，避免用户一次误授权永久扩大权限。
- custom tool 可以拿到 `sessionID`、`messageID`、`directory`、`worktree` 和当前 agent。
- compaction 生成结构化 checkpoint 与近期 context tail，但不删除早期 durable session messages。
- non-interactive mode 对 permission request 有明确默认行为，不能无限等待用户。

PathFinder 需要学习 OpenCode 的两个边界：`workspace`、`session`、`agent` 和 `tool` 必须是显式 scope；Context Compaction 必须是可追踪的事实，而不是简单截断字符串。

## 项目四：Cline CLI

本项目暂按岗位描述中的 `CLIPi Agent` 解释为 Cline CLI。

Cline CLI 对岗位要求的覆盖很直接：Plan/Act、headless、NDJSON、MCP、Checkpoint、subagent、team、cron、hub daemon 和 connectors。

重点阅读：

- CLI 的 interactive、one-shot、JSON 和 background hub 入口。
- Plan/Act 如何把只读规划和写入执行分开。
- checkpoint 如何使用独立 shadow Git，而不污染用户主仓库。
- Restore Files、Restore Task Only、Restore Files & Task 三种恢复语义。
- `--json`/NDJSON 如何作为外部调度器和 CI 的可观测接口。
- team/subagent 如何表达并行任务，哪些操作仍需串行化。

对 PathFinder 最有价值的是恢复语义：恢复文件、恢复对话、恢复二者不是同一个动作。PathFinder 的 `Replay` 目前偏向“重放运行事实”，还需要明确“恢复 Run 状态”“恢复领域决策”“恢复工作区文件”三种不同操作。

## 横向机制矩阵

| 岗位要求 | 源码基准 | 我们必须掌握的实现点 | PathFinder 当前状态 |
| --- | --- | --- | --- |
| 多轮工具调用编排 | Claude-Code QueryEngine、Gemini Core | assistant tool call -> permission -> execute -> tool result -> next model turn | 已有 AgentLoop/ToolExecutor，需补完整 trace |
| 只读并行、写入串行 | Cline Plan/Act、Gemini approval、OpenCode permissions | read tools 可并行；write tools 按 workspace lock/依赖串行 | 目前没有统一 scheduler/lock contract |
| 可中断 | Claude-Code AbortController、Cline stop、Gemini cancellation | abort signal 必须传入模型、tool、worker、subagent | 有 cooperative cancel，但存在状态竞态 |
| 可恢复 | Claude-Code transcript、Gemini session、Cline task history | 从 durable session/checkpoint 恢复，不从内存猜状态 | 有 SQLite checkpoint，workspace snapshot 不完整 |
| Context Engineering | Claude-Code context.ts、GEMINI.md、OpenCode compaction | context layers、selection、budget、compaction、provenance | 有 Context/Memory/Skills，需统一 ContextPack |
| Checkpoint | Gemini shadow Git、Cline shadow Git | 文件快照 + transcript + tool proposal + Run state | 只有 Run/Artifact checkpoint，未闭合文件回滚 |
| MCP | 三个项目均支持 | discovery、server/tool scope、auth、timeout、policy、audit | 有 MCP adapter，需接入统一 permission/event |
| 可观测性 | Gemini stream-json、Cline NDJSON、Claude usage/cost | 每个 turn/tool/permission/compaction 都可查询 | 有 RunEvent，缺少 tool-level span 和 cost attribution |
| 效果评测 | 项目测试、replay、stream output | task success 之外评估 tool efficiency、recovery、safety、cost | 有 acceptance/evaluation/promotion，需增加 Harness benchmark |
| TypeScript/Node.js | Claude-Code、Gemini CLI、Cline | async generator、discriminated union、event stream、Zod/schema | 前端 TS 已有，Runtime 仍以 Python 为主 |

## PathFinder 必须新增的通用能力

### 1. AgentTrace

为每个模型 turn 和 tool call 建立统一记录：

```text
Run
  -> TurnStarted
  -> ModelRequested
  -> ModelResponded
  -> ToolProposed
  -> PolicyDecided
  -> ToolStarted
  -> ToolFinished
  -> ContextCompacted
  -> TurnCompleted
```

### 2. ReadWriteScheduler

至少实现以下规则：

- read-only tools 可以并行。
- 同一 workspace 的 write tools 必须串行。
- 不同 workspace 的 write tools 可以并行，但必须有显式 lock key。
- 同一 Run 的 Decision、Gate、Artifact promotion 必须串行。
- permission、budget、cancel 是执行前后的控制点，不是普通 tool result。

### 3. WorkspaceCheckpoint

每次写入前保存：

- Run/Task 状态。
- conversation transcript。
- tool proposal 和 permission decision。
- workspace 文件快照或 shadow Git commit。
- 可恢复的 tool input。

### 4. ContextPack

把上下文分成可审计层：

```text
SystemPolicy
ProjectRules
CaseContext
RunState
EvidenceContext
DecisionContext
RecentTranscript
ToolResults
CompactionSummary
```

每层记录来源、版本、token 估计、是否可丢弃和是否允许模型修改。

### 5. TypeScript vertical slice

为了满足岗位的 TypeScript/Node.js 证据，不能只阅读项目。需要在 PathFinder 内新增一个独立的 `typescript-agent-lab/`：

```text
Node.js/TypeScript
  -> ModelAdapter
  -> ToolRegistry
  -> PermissionPolicy
  -> ReadWriteScheduler
  -> AbortSignal
  -> CheckpointStore
  -> NDJSON Trace
```

它不替代 Python Harness，而是作为通用 Agent Loop 的可运行学习实现，并通过 JSON/HTTP 与 PathFinder Runtime 对接。

## 学习与执行顺序

### 第一阶段：源码教材

先完成 `pengchengneo/Claude-Code` 的 QueryEngine、Tool、Context、Session、Coordinator 阅读，并写出每个模块的调用图。

### 第二阶段：机制对照

用 Gemini CLI 学 Policy/Checkpoint/Session，用 OpenCode 学 Permission/Compaction/Custom Tool，用 Cline 学 Plan/Act/Shadow Git/Headless/Team。

### 第三阶段：PathFinder 通用内核补齐

先修 Auth、Run 并发一致性、AgentTrace、ReadWriteScheduler、WorkspaceCheckpoint，再扩展 MCP 和多 Agent。

### 第四阶段：量化领域接入

把 FactorObservation、QuantDecision、Decision、Gate、Evidence 连接成同一条可重放链路。通用 Harness 负责调度和证据边界，GaokaoAgent 领域层负责因子、约束、风险和决策。

### 第五阶段：作品化评测

至少准备以下可现场演示案例：

1. 只读并行搜索三个数据源，写入汇总文件时自动串行。
2. 工具调用中途被拒绝，Run 进入 `WAITING_PERMISSION`，批准后继续。
3. 工具执行中断，重启 Worker 后从 checkpoint 恢复。
4. Context 超限，生成 compact checkpoint 后继续，而不是丢失任务状态。
5. MCP 工具被 policy deny，事件中保留完整审计原因。
6. 两个 subagent 并行研究，最终 Decision 只能由主 Run 汇总并经过 Gate。
7. GaokaoAgent 量化因子缺失或数据 vintage 不一致时，系统阻止预测性结论。

## 面试表达

不要说“我看过 Claude Code、Gemini CLI 和 OpenCode”。应该说：

> 我把 coding agent 拆成 Model、Tool、Policy、Scheduler、Context、Checkpoint、Worker 和 Trace 八个边界。通过阅读 Claude-Code 的 QueryEngine、Gemini CLI 的 Policy/Checkpoint/Core、OpenCode 的 Permission/Compaction、Cline CLI 的 shadow Git/Headless/Team，我在 PathFinder 中实现了 Case/Run/Worker/Event/Replay，并把量化决策放在 Evidence/Claim/Decision/Gate 之下。模型负责提出行动，Harness 决定是否执行、如何恢复以及什么结果可以进入下一阶段。

这比“使用过某某框架”更接近岗位真正考察的能力。

## 资料

- https://github.com/pengchengneo/Claude-Code
- https://github.com/anthropics/claude-code
- https://github.com/google-gemini/gemini-cli
- https://github.com/opencode-ai/opencode
- https://github.com/cline/cline
- https://geminicli.com/docs/cli/checkpointing/
- https://geminicli.com/docs/cli/session-management/
- https://opencode.ai/v2/docs/compaction
- https://opencode.ai/v2/docs/permissions
- https://docs.cline.bot/core-workflows/checkpoints
- https://docs.cline.bot/core-workflows/task-management
