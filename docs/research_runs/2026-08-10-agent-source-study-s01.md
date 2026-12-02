# Agent Source Study S01: Clone Inventory and Harness Core

日期：2026-08-10

## 本轮目标

把岗位要求对应的开源 Agent 项目固定到本地，只做浅克隆和静态代码学习，不把第三方源代码并入 PathFinder 运行时。第一轮先验证学习入口、代码可读性和与现有 Harness 的映射。

## 本地源码集

统一目录：`external/agent-study/`

完整清单和 clone 版本记录见：`external/agent-study/README.md`。

本轮固定了 10 个来源：

| 目录 | 学习定位 |
|---|---|
| `agent-learning-hub` | Agent 能力路线和概念地图 |
| `learn-claude-code` | 从最小 Loop 到 Harness 机制的 20 课代码教材 |
| `12-factor-agents` | Context、Control Flow、状态和恢复的架构原则 |
| `nanobot` | 长时运行、Gateway、Channel、Memory、Cron、MCP 的运行时骨架 |
| `claude-code-official` | 官方 Claude Code 的公开插件、Skills、Hooks 和扩展边界 |
| `claude-code-reconstructed` | 非官方 source-map 重构版本，仅用于理解内部命名和机制线索 |
| `opencode` | 已归档的 OpenCode 历史代码快照，保留用于架构对照 |
| `gemini-cli` | TypeScript/Node.js 生产级 CLI、Policy、Hooks、Checkpoint、MCP、评测 |
| `cline-cli` | VS Code Agent、Checkpoint、Diff、Hooks、MCP、SDK 和可观测性 |
| `gemini-langgraph-legacy` | Legacy Adapter，不作为新学习基线 |

## 已完成的校验

- 10 个仓库均已 `git clone --depth 1` 成功。
- 每个源码仓库当前工作区均为 clean；仓库只放在 `external/agent-study`，未引入 PathFinder 的 Python import path。
- `learn-claude-code` 的 `s01`、`s02`、`s03` 通过 Python 语法编译检查。
- 对 `learn-claude-code` 的 `s01-s20` 做了批量语法检查：除 `s10_system_prompt/code.py` 外均通过；`s10` 在当前 Python 解释器下因嵌套双引号导致 `f-string: unmatched '('`，这属于上游教学快照的可运行性问题，本轮不直接修改外部 clone。
- Nanobot 的 `nanobot/` Python 源码通过批量语法编译检查。
- `learn-claude-code/tests` 通过：24 个测试、30 个子测试通过；这些是本地 fixture/逻辑测试，不是 Provider 或真实部署效果。
- 外部源码目录已加入 `.gitignore`，只保留清单，不把嵌套 Git 仓库提交进 PathFinder。
- 没有调用真实 LLM Provider，没有把 fixture/replay/静态检查误报成线上 Agent 效果。

## 第一课：`learn-claude-code` s01-s03

### s01：最小 Agent Loop

入口：`external/agent-study/learn-claude-code/s01_agent_loop/code.py`

核心结构是：

```text
用户输入
  -> LLM(messages, tools)
  -> assistant response
  -> tool_use ? 执行工具并追加 tool_result : 结束
  -> 回到 LLM
```

代码中最重要的不是 Anthropic SDK，而是消息状态机：

1. 把 assistant 响应追加到历史。
2. 用 `stop_reason` 判断是否继续。
3. 对每个 `tool_use` 执行工具。
4. 用同一个 `tool_use_id` 生成 `tool_result`。
5. 把结果再次放回消息上下文。

这给 PathFinder 的直接结论是：`Run` 不能只存最终 recommendation。每一轮模型选择、权限判断、工具执行、工具结果、阻塞和恢复，都必须成为可重放的事件或可定位的 execution record。

### s02：Tool Registry 和 Workspace Boundary

入口：`external/agent-study/learn-claude-code/s02_tool_use/code.py`

这一课把硬编码的 `run_bash` 拆成：

- `TOOLS`：模型可见的工具 Schema。
- `TOOL_HANDLERS`：工具名到执行函数的 dispatch map。
- `safe_path`：把路径解析到工作区，并拒绝 workspace 外路径。
- `read_file`、`write_file`、`edit_file`、`glob`：更窄、更可审计的原子工具。

关键工程边界：工具 Schema 是模型接口，Handler 是执行接口，不能让模型直接获得任意 Python 函数或任意全局路径。PathFinder 已有 `pathfinder_harness/tools/registry.py`、`executor.py`、`permissions.py` 和 `workspace/scope.py`，学习重点是把这几个边界继续收敛成同一个可追踪 Tool Call contract。

### s03：Permission Pipeline

入口：`external/agent-study/learn-claude-code/s03_permission/code.py`

工具真正执行前有三道门：

1. Hard deny：明显危险命令直接拒绝。
2. Rule matching：依据工具、路径和 destructive 行为匹配规则。
3. Human approval：需要确认时暂停，得到允许后才执行。

这与高考 Agent 的对应不是“让模型自己小心”，而是：

- 读取公开招生证据可以自动执行；
- 写入 Case、提交 Evidence、改变 Claim readiness、生成 family-facing Decision 必须有不同级别的 Gate；
- Gate 必须发生在 tool selection 和 tool invocation 之间；
- 拒绝、等待、过期、批准和批准后的执行都要可审计。

## 第三课：`learn-claude-code` s04-s08

这一批把“工具调用循环”变成“可治理的执行循环”。

### s04：Hooks

入口：`external/agent-study/learn-claude-code/s04_hooks/code.py`

Hooks 是工具执行周围的扩展点，不把权限、日志、审计、指标和领域规则硬塞进每个 Handler。最低限度需要区分：

- `PreToolUse`：执行前检查、阻断、修改或要求批准；
- `PostToolUse`：执行后记录结果、触发审计和派生状态；
- 错误路径：工具失败也要留下结构化事件，不能只打印字符串。

PathFinder 的对应物是 `tools/hooks.py` 和 `observability.py`。下一步要核对 Hook 是否能看到 `case_id`、`run_id`、`tool_call_id`、actor、domain Gate 和 checkpoint，而不是只有裸工具名。

### s05：TodoWrite

入口：`external/agent-study/learn-claude-code/s05_todo_write/code.py`

Todo 不是 UI 装饰，它是给模型和用户看的可执行计划。最小数据包含 `content` 和 `status`，状态通常是 `pending`、`in_progress`、`completed`。它解决的是长任务中“当前目标”和“剩余目标”丢失的问题，但不能代替真正的 Durable Task Store：Todo 是意图/进度视图，Task、Run 和事件才是恢复事实。

高考 Agent 中应把 Todo 映射成：收集哪些 Evidence、验证哪些 Claim、计算哪些 Factor、等待哪些 Gate、生成哪一版 Decision。每次状态变化要能追溯到一个 Run event。

### s06：Subagent

入口：`external/agent-study/learn-claude-code/s06_subagent/code.py`

Subagent 的关键不是“多调用一个模型”，而是用新的 `messages=[]` 建立上下文隔离，只把最终结论返回主 Agent。这样可以让研究、检索、验证等子任务拥有窄目标，避免把中间噪声全部污染主上下文。

PathFinder 的领域拆分应优先是窄职责：Evidence Retrieval、Evidence Validation、Factor Calculation、Decision Critique。子 Agent 不能直接修改 family-facing Decision；它只能返回带来源和置信边界的结构化结果，由主 Run 和 Gate 汇合。

### s07：Skill Loading

入口：`external/agent-study/learn-claude-code/s07_skill_loading/code.py`

Skill 采用“两阶段上下文”：启动时只把名称和一句描述注入 system prompt，模型真正需要时才通过 `load_skill` 取得完整内容。这是按需加载，而不是把所有规则、知识和工具说明一次性塞满 Context。

高考 Agent 的 Skill 示例：省份录取规则、专业限制核验、就业证据检索、风险解释、家庭沟通模板。Skill 必须是版本化、可审计的输入；它不能绕过权限和 Gate，也不能把未经审核的知识直接变成 Claim。

### s08：Context Compact

入口：`external/agent-study/learn-claude-code/s08_context_compact/code.py`

这一课给出四层压缩加一次应急恢复：

1. `tool_result_budget`：先把过大的工具结果落盘或替换为引用；
2. `snip_compact`：保留头部和尾部，剪掉中间冗余消息；
3. `micro_compact`：旧工具结果替换为可重跑占位符；
4. `compact_history`：必要时调用一次 LLM，把历史压成任务摘要；
5. `reactive_compact`：收到 prompt-too-long 后再进行一次受控压缩和重试。

顺序很重要：先处理大结果，再减少消息，再做摘要，避免压缩过程中把当前 tool-use/tool-result 对拆开。PathFinder 不能只在 ContextProjection 中简单截断文本；Evidence、Claim、Gate、Decision 的关键事实需要保留，原始证据内容可以落盘为 Evidence artifact 引用。

## 第一批机制对照结论

`learn-claude-code` 的教学路径说明了一个容易被忽略的边界：

```text
Loop != Harness
Tool Registry + Permission + Hook + Task + Context + Recovery = Harness
Domain Policy + Evidence + Claim + Decision + Gate = PathFinder domain layer
```

因此，通用 Harness 要负责“如何运行”，高考领域层要负责“什么可以被接受、什么可以被声明、什么时候可以交付”。二者通过 typed tool call、typed event、checkpoint 和 context projection 连接，而不是通过 prompt 中的一段模糊规则连接。

## 第四课：四个生产级实现的第一遍

### Nanobot：把长时运行拆成可恢复的 Turn

重点文件：

- `external/agent-study/nanobot/nanobot/agent/loop.py`
- `external/agent-study/nanobot/nanobot/agent/runner.py`
- `external/agent-study/nanobot/nanobot/agent/context.py`
- `external/agent-study/nanobot/nanobot/bus/queue.py`

Nanobot 没有把所有东西堆进一个巨大 `Agent` 类，而是把长时运行拆成几层：

1. `MessageBus` 接收和发送消息；
2. `AgentLoop` 负责 session、turn、channel、runtime、pending message 和生命周期；
3. `ContextBuilder` 负责 identity、bootstrap、memory、skills、recent history 和 runtime context；
4. `AgentRunner` 只负责通用的 LLM/tool loop；
5. tool registry、subagent、exec session、MCP、cron 和 hooks 作为可替换能力接入。

`TurnContext` 中同时保存 `history`、`provider_state`、`session`、`pending_queue`、`hooks`、`tools`、streaming callback 和 timing 字段。`AgentRunSpec` 则把 `max_iterations`、并发工具开关、重试、checkpoint callback、injection callback、provider state 等单独作为一次运行的配置。

对 PathFinder 最值得吸收的不是 Nanobot 的 channel 数量，而是这条边界：通用 Runner 不知道高考推荐；它只知道如何产生 `AgentRunResult`、tool events、usage、stop reason 和 checkpoint。高考业务应通过 `RunSpec`、tool registry、context provider 和 domain hooks 注入。

Nanobot 还明确处理三类长时问题：

- 工具调用期间新消息通过 pending queue 注入，不必重启整个 turn；
- checkpoint 记录当前阶段、iteration、assistant message、pending tool calls 和 provider state；
- cancel 会同时处理当前 task、subagent 和 exec session，避免只取消前台协程而留下后台副作用。

这正对应岗位要求的“可中断、可恢复”和“后台任务”，也是 PathFinder 目前要继续压实的通用 Harness 能力。

### Gemini CLI：Typed Event Trajectory + Policy Engine

重点文件：

- `external/agent-study/gemini-cli/packages/core/src/agent/types.ts`
- `external/agent-study/gemini-cli/packages/core/src/agent/agent-session.ts`
- `external/agent-study/gemini-cli/packages/core/src/policy/policy-engine.ts`
- `external/agent-study/gemini-cli/packages/core/src/utils/checkpointUtils.ts`

Gemini CLI 的公开 Agent 协议把 `send`、`subscribe`、`abort` 和只读 `events` 放在一个协议层。事件有稳定 `id`、`streamId`、`timestamp`、`type` 和 metadata，并区分 `agent_start`、`tool_request`、`tool_update`、`tool_response`、`elicitation`、`usage`、`error`、`agent_end`。这比“把日志字符串写到 stdout”更适合 PathFinder 的 Replay、评测和 UI。

`AgentSession.stream()` 会先订阅，再回放历史，最后消费实时事件，避免在恢复或订阅建立期间丢事件。它可以按 `eventId` 或 `streamId` 恢复，并用 `agent_start -> agent_end` 界定一次 Agent activity。PathFinder 的 `Run`/`Replay` 需要采用同样的 cursor 和 stream 语义，而不是只按最后一条消息猜状态。

`PolicyEngine` 的规则匹配还覆盖 MCP server、subagent、tool annotation、参数正则、interactive/non-interactive、approval mode 和 shell parser。重要的工程启示是：安全策略不是单个 `is_dangerous(command)`，而是可排序、可解释、可按工具和来源匹配的规则集。

`checkpointUtils` 在可恢复工具调用前创建 Git snapshot，把 history、client history、tool call、commit hash 和 message id 写入 JSON。它把“模型上下文恢复”和“工作区文件恢复”绑定在同一个 checkpoint 记录中。高考 Agent 不一定用 Git，但必须有同等强度的 Evidence/Decision artifact snapshot 和版本指针。

### Cline：面向 IDE 的 Checkpoint、Diff 和 MCP Hub

重点文件：

- `external/agent-study/cline-cli/apps/vscode/src/core/controller/checkpoints/checkpointRestore.ts`
- `external/agent-study/cline-cli/apps/vscode/src/core/controller/checkpoints/checkpointViewLatestChanges.ts`
- `external/agent-study/cline-cli/apps/vscode/src/sdk/sdk-checkpoints.ts`
- `external/agent-study/cline-cli/apps/vscode/src/services/mcp/McpHub.ts`

Cline 的 checkpoint 面向用户可见的 run 和 working-tree diff：用户消息启动一个 run，系统记录从该 run 开始的变化，用户可以查看最新 changes 或按 run 恢复。`sdk-checkpoints.ts` 通过可见用户消息、反馈消息和 `checkpoint_created` 事件计算 run count，说明恢复定位必须有稳定的用户/运行边界，不能只依赖数组下标。

`McpHub` 的第一遍代码也很有价值：每个 server 独立连接、能力列表独立缓存，`tools/list`、resources 和 prompts 的刷新可以并行；`list_changed` 通知经过 debounce、最大等待、generation 防陈旧结果覆盖和有限重试；设置文件通过稳定 fingerprint 和原子写避免 watcher/reconnect 自激循环。

这对 PathFinder 的 MCP 设计意味着：MCP 不是“把外部工具全部塞进工具列表”就结束，还要处理 server identity、tool-list version、连接状态、认证、通知、超时、重连、陈旧结果和审计。

### Claude Code、重构版本、OpenCode 和 Legacy Adapter 的证据等级

- `claude-code-official`：用于研究公开的扩展、Plugins、Skills、Hooks 和文档边界；不能因为仓库名称就推断未公开内部实现。
- `claude-code-reconstructed`：用户指定的 `pengchengneo/Claude-Code` 是非官方 source-map 重构项目。它适合定位 `QueryEngine`、`Task`、`Tool`、`context`、Coordinator 等机制线索，但不能作为 Anthropic 官方实现的事实证据。
- `opencode`：本地 clone 的 README 表明该快照已归档并迁移到 Crush，因此把它作为历史架构对照；当前行为需以当前官方文档和新仓库为准。
- `gemini-langgraph-legacy`：只保留作为适配器对照，不回到 LangGraph 作为新的通用运行时基线。
- `agent-learning-hub`：主要是路线和知识地图，具体实现以各生产级源码为准。

## 第五课：`learn-claude-code` s09-s20 的深入拆解

### s09：Memory 不是“把聊天记录永久塞回 Prompt”

入口：`external/agent-study/learn-claude-code/s09_memory/code.py`

它采用两层存储：`MEMORY.md` 是低成本目录，具体记忆放在带 frontmatter 的独立 Markdown 文件中。每轮只把目录放进 system prompt，再根据当前对话选择少量相关记忆；一轮结束后抽取新记忆，周期性 consolidation/dream 合并和清理。

调用链是：

```text
MEMORY.md index
  -> select_relevant_memories(messages)
  -> load_memories()
  -> inject into current user turn
  -> turn finished
  -> extract_memories()
  -> consolidate_memories()
```

关键边界：Memory 是上下文输入，不是事实裁判。对 PathFinder 来说，用户偏好可以进 Memory；招生规则、学校数据、就业结论不能因为被记住就升级成 Evidence 或 Claim。领域事实必须仍然经过来源、时间、审查动作和 Gate。

### s10：System Prompt 是运行时投影，不是常量字符串

入口：`external/agent-study/learn-claude-code/s10_system_prompt/code.py`

`PROMPT_SECTIONS` 把身份、工具、workspace、memory 等内容拆成 section；`assemble_system_prompt(context)` 根据真实状态选择 section；`get_system_prompt(context)` 使用稳定序列化的 context 做缓存键。这个设计避免每次请求都重新拼同一份 Prompt，也避免根据“猜测关键词”加载规则。

当前 checkout 的 `s10` 有一个嵌套双引号的 f-string 语法错误，已经记录为上游教学快照问题，没有修改外部源码。这个问题本身也提醒我们：Prompt 组装必须有独立的单元测试、稳定快照和最小运行验证。

### s11：错误恢复要按错误类型分流

入口：`external/agent-study/learn-claude-code/s11_error_recovery/code.py`

它不是一个笼统的 `except Exception: retry`，而是三条路径：

1. `max_tokens`：先提升输出预算，第一次不把截断响应写入历史，再用 continuation prompt 继续；
2. `prompt_too_long`：触发一次 reactive compact，再重试，避免无限压缩循环；
3. `429/529`：指数退避和 jitter，连续过载时切换 fallback model。

`RecoveryState` 记录是否已经 compact、过载次数、当前 model 和 escalation，保证每一种恢复有上限。PathFinder 需要把 recovery 作为 Run 的可观察状态：`retrying`、`waiting_provider`、`context_compacting`、`fallback_model`、`failed`，而不是让用户只看到“Agent 没反应”。

### s12：Task Graph 才是可恢复的任务意图

入口：`external/agent-study/learn-claude-code/s12_task_system/code.py`

Task 结构包含 `id`、`subject`、`description`、`status`、`owner` 和 `blockedBy`。`claim_task` 只有在依赖全部 completed 时才能从 `pending` 变成 `in_progress`；`complete_task` 完成当前任务并报告被解除阻塞的下游任务。

教学版本用单个 JSON 文件保存一个 Task，适合学习但没有完整并发锁和幂等语义。PathFinder 已有 Durable Store、lease 和 MessageBus，应该吸收“依赖图和状态转换”，不要直接复制文件写入。

### s13-s14：后台任务和 Cron 都必须经过队列

入口：

- `external/agent-study/learn-claude-code/s13_background_tasks/code.py`
- `external/agent-study/learn-claude-code/s14_cron_scheduler/code.py`

s13 使用后台线程、任务状态表、结果表和锁。后台工具立即返回 `bg_id`，完成后通过独立的 `task_notification` 注入，而不是伪装成原始 tool result。这个区分很重要：工具调用已经结束，后台任务是后续事件。

s14 把 scheduler 和 Agent loop 解耦：scheduler 线程检查时间并写入 cron queue，queue processor 在 Agent 空闲时消费，持久化任务写入 `.scheduled_tasks.json`，每个 job 自己捕获异常，不能让一个坏 job 杀掉整个 scheduler。

PathFinder 的高考场景可以使用相同结构处理“等待官方数据更新”“定期复查证据新鲜度”“提醒人工补证据”，但不应让 cron 直接生成可交付 Decision；它只能创建 Run 或 Evidence review task，仍需经过 domain Gate。

### s15-s17：多 Agent 是任务所有权和协议，不是多线程数量

入口：

- `external/agent-study/learn-claude-code/s15_agent_teams/code.py`
- `external/agent-study/learn-claude-code/s16_team_protocols/code.py`
- `external/agent-study/learn-claude-code/s17_autonomous_agents/code.py`

s15 提供 MessageBus、teammate inbox 和 lead/worker 关系；s16 加入 `request_id`、协议类型、pending request 状态以及 shutdown/plan/review 的 request-response；s17 让空闲 Agent 扫描未领取任务并 claim，形成基于任务板的自治协作。

真正值得吸收的协议约束是：

- 每个任务有 owner，避免两个 Agent 同时写同一个事实；
- 每个请求有 `request_id`，响应必须匹配请求类型和来源；
- shutdown、plan approval、task completion 都是显式协议；
- Agent 空闲不等于任务完成，必须回到 task board 查找下一项合法工作。

高考 Agent 可以让多个只读研究 worker 并行，但 Evidence 写入、Claim readiness 更新和 Decision 生成必须由串行的 domain coordinator 汇合。这正是“只读并行、写入串行”的落地点。

### s18：Worktree 是写入隔离，不只是路径切换

入口：`external/agent-study/learn-claude-code/s18_worktree_isolation/code.py`

创建 worktree 前先校验名称，再执行 `git worktree add`，并把 worktree name 绑定到 Task。文件工具根据 task 的 worktree context 改变 cwd；删除前统计未提交文件和分支提交，默认不应静默丢弃变更。

PathFinder 不需要为每个 Evidence 创建 Git branch，但对于生成报告、批量数据修订或候选方案实验，可以把 `Run` 绑定到隔离目录或 snapshot。领域状态仍要落在主 Store，不能只存在 worktree 文件里。

### s19：MCP 连接变化会改变 Tool Schema

入口：`external/agent-study/learn-claude-code/s19_mcp_plugin/code.py`

MCP 学习版本的核心是动态工具池：连接 server，发现工具，把名字规范化为 `mcp__{server}__{tool}`，将 builtin tools 与 MCP tools 合并，再把 `readOnly`、`destructive` 等 annotation 带入权限层。连接新的 server 后需要重新组装工具池和 Prompt；这也是它明确关闭 Prompt cache 的原因。

PathFinder 的 MCP contract 至少应包含 `server_id`、`tool_id`、`schema_version`、annotations、connection status、timeout、auth status 和 tool-list fingerprint。MCP tool 不能绕开现有 Permission、Hook、Evidence provenance 和 domain Gate。

### s20：综合版本暴露了真正的架构边界

入口：`external/agent-study/learn-claude-code/s20_comprehensive/code.py`

s20 把前十九课全部放入一个文件，用于教学验证“这些机制能围绕同一个 loop 组合”。它不是生产架构模板。真正的生产结构应该把：

- Tool execution；
- Hook/Permission；
- Context/Compaction；
- Task/Background/Cron；
- Team protocol；
- Worktree；
- MCP registry；
- Recovery/Observability

拆成独立边界，并由一个 typed `RunEvent` 或 `AgentEvent` 连接。PathFinder 当前已有这些模块，下一步不是新增一个 `comprehensive_agent.py`，而是补齐跨模块 contract 和 replay 测试。

## 第六课：`pengchengneo/Claude-Code` 重构源码的深读

来源：[`pengchengneo/Claude-Code`](https://github.com/pengchengneo/Claude-Code)。这是非官方的 source-map 重构版本，不等于 Anthropic 官方实现；本节只把它当作机制线索和 TypeScript 设计样本。

### QueryEngine：一个 Conversation 对应一个长生命周期状态机

入口：`external/agent-study/claude-code-reconstructed/src/QueryEngine.ts`

`QueryEngine` 的注释和字段直接说明了它的边界：一个 QueryEngine 对应一个 conversation，连续的 `submitMessage()` 是不同 turn，但 `mutableMessages`、文件读取缓存、usage、permission denials 和 abort controller 跨 turn 保留。

`submitMessage()` 的关键调用链是：

```text
submitMessage(prompt)
  -> clear turn-scoped discovery state
  -> fetch system/user context
  -> wrap canUseTool to record denials
  -> processUserInput (slash commands / attachments / allowed tools)
  -> persist user message before API call
  -> load skills and plugin cache
  -> yield system init event
  -> query({ messages, tools, canUseTool, fallbackModel, maxTurns, taskBudget })
  -> record assistant/user/compact-boundary/progress messages
  -> yield normalized SDK messages
  -> enforce budget / structured-output retry limit
  -> yield terminal result with usage, cost, denials and stop reason
```

这里有几个很容易被忽略的生产细节：

1. 用户消息在进入 API loop 前就写入 transcript，即使进程在第一次响应前被杀死，也能从“已接受用户输入”的位置恢复；
2. assistant 流式消息可以 fire-and-forget 写入，但 user/system 消息需要按顺序持久化；
3. compact boundary 会裁剪旧消息并释放内存，避免长 SDK session 的 history 只增不减；
4. budget、max turns、structured output retries 都是明确的终止原因；
5. permission denials 被收集进最终 SDK result，而不是只显示在交互 UI 中；
6. slash command 处理后会重建 context，以反映新模型、消息和允许工具。

PathFinder 的对应改造不是复制 QueryEngine，而是把这些状态明确投影到 `Run`：

```text
Run accepted
  -> user input persisted
  -> context assembled
  -> tool selected
  -> permission/domain gate
  -> checkpoint
  -> tool result / error
  -> context projection
  -> next turn or waiting state
  -> terminal result with usage, gates, evidence and claims
```

### Tool contract：工具本身声明调度和安全属性

入口：`external/agent-study/claude-code-reconstructed/src/Tool.ts`

这个 `Tool` 类型远比“name + call”丰富。它包含：

- `inputSchema` / `outputSchema`；
- `isConcurrencySafe(input)`：是否允许并行；
- `isReadOnly(input)` / `isDestructive(input)`：读写和破坏性分类；
- `interruptBehavior()`：新用户消息到来时 `cancel` 或 `block`；
- `maxResultSizeChars`：结果过大时落盘并只返回 preview；
- `shouldDefer` / `alwaysLoad`：工具是否延迟进入模型上下文；
- `isMcp`、`mcpInfo`：MCP server/tool 身份；
- `validateInput()`：参数和运行前置条件；
- `checkPermissions()`：通过验证后的权限判断；
- `preparePermissionMatcher()`：为 Hook pattern 预解析参数；
- `backfillObservableInput()`：为日志、transcript、Hook 和 SDK 输出补齐可观察字段，但不污染真正发给模型的原始 input。

工具返回值还可以携带 `newMessages`、`contextModifier` 和 MCP structured metadata。由此可以看出，调度器不应该靠工具名称猜测“能不能并行”或“是否危险”；这些属性应该进入 PathFinder 的 typed `ToolDescriptor`。

### ToolUseContext：一次调用需要完整运行上下文

`ToolUseContext` 不只保存当前参数，还带有：

- 当前 tools 和 MCP clients；
- `AbortController`；
- `getAppState` / `setAppState`；
- root-level task state 更新入口；
- file state、memory attachment、dynamic skill discovery；
- 当前 `toolUseId`、agentId、agentType；
- 已有 tool decisions；
- content replacement state；
- frozen rendered system prompt；
- compact progress、SDK status、file history 和 attribution callbacks。

这说明“工具调用”是一个带生命周期和父子关系的执行单元。PathFinder 的 `ToolCallContext` 至少需要包括 `case_id`、`run_id`、`actor_id`、`parent_run_id`、`workspace_scope`、`permission_context`、`domain_gate_context`、`checkpoint_id` 和 `abort_signal`。

### Task：后台任务是有类型、状态、输出游标和清理动作的对象

入口：`external/agent-study/claude-code-reconstructed/src/Task.ts`

Task 类型区分 `local_bash`、`local_agent`、`remote_agent`、`in_process_teammate`、`local_workflow`、`monitor_mcp`、`dream`。状态是 `pending`、`running`、`completed`、`failed`、`killed`，并有明确 terminal state 判断。

`TaskStateBase` 还包含 `startTime`、`endTime`、`totalPausedMs`、`outputFile`、`outputOffset` 和 `notified`。这比“后台线程是否 alive”强得多：输出可以落盘、增量读取、重复通知可去重、暂停时间可统计、kill 后不会被当成完成。

高考 Agent 可以把它映射为：

```text
EvidenceRetrievalTask
EvidenceValidationTask
FactorCalculationTask
CounterEvidenceReviewTask
```

每一个任务都要明确谁可以 kill、输出在哪里、是否已经通知、是否允许恢复，以及失败是否能重试。

### Context：缓存的是可重算投影，不是永久事实

入口：`external/agent-study/claude-code-reconstructed/src/context.ts`

`getGitStatus()` 并行读取 branch、default branch、status、recent commits 和 git user，再把 status 限制在 2,000 字符；`getSystemContext()` 和 `getUserContext()` 通过 memoize 缓存，并在 system prompt injection 变化时显式清空 cache。用户上下文还会读取 CLAUDE.md、memory files 和当前日期。

PathFinder 的 ContextProjection 也应该区分：

- 可缓存：Case 摘要、当前 Run 摘要、工具目录、领域规则版本；
- 必须刷新：Evidence freshness、Gate 状态、权限、provider health；
- 不能直接进入模型：密钥、内部审计字段、未授权个人信息。

### Coordinator：并行研究，串行综合，写入必须有所有权

入口：`external/agent-study/claude-code-reconstructed/src/coordinator/coordinatorMode.ts`

Coordinator 模式的 system prompt 明确规定：coordinator 负责分解、综合和对用户沟通；workers 负责研究、实现、验证。研究任务可以并行，写入同一组文件要串行，验证最好使用独立上下文。Worker 结果通过带 `task-id`、status、summary、result、usage 的 `task-notification` 返回。

它还规定了 continue worker 和 spawn fresh worker 的选择：如果后续任务高度复用已有上下文就继续，否则新建干净 worker，避免把探索噪声带入实现。

这与 PathFinder 的正确映射是：

- 只读 Evidence retrieval / source comparison：可以并行；
- Evidence ledger、Claim readiness、Decision artifact：按 Case/Run 串行写入；
- counselor review：作为显式 human Gate，不伪装成 worker 完成；
- verification：应该有独立的审计上下文，避免实现 Agent 自己给自己背书。

## 这一项目对 PathFinder 的最终学习结论

`pengchengneo/Claude-Code` 最值得带走的不是某个内部函数，而是四个 contract 设计：

1. `ToolDescriptor` 同时声明 schema、读写、破坏性、并发、可中断、结果预算和权限入口；
2. `ToolUseContext` 把一次调用需要的运行上下文显式传入；
3. `TaskState` 让后台任务有状态、输出游标、暂停时间、通知和 kill 语义；
4. `QueryEngine` 用持久化消息、compact boundary、预算、权限 denials 和 terminal result 闭合一次长会话。

这些正好可以成为 PathFinder Harness 2.0 的通用接口，而 `Evidence`、`Claim`、`Decision`、`Gate` 继续留在高考领域层。

## 第二课：`12-factor-agents` 的四条原则

本轮静态阅读了：

- `factor-03-own-your-context-window.md`
- `factor-05-unify-execution-state.md`
- `factor-06-launch-pause-resume.md`
- `factor-08-own-your-control-flow.md`

得到的 PathFinder 约束：

| 原则 | PathFinder 落地 |
|---|---|
| 自己管理 Context | `ContextProjection` 不等同于完整聊天历史；按 Case、Run、Evidence、Claim、Decision、Gate 选择性组装 |
| 统一执行状态和业务状态 | Run event、tool result、gate decision、checkpoint 共同构成可序列化事实源，避免另造一套隐藏状态 |
| Launch/Pause/Resume | 在工具选择后、工具执行前可以暂停；人审、Provider 回调、长任务完成后可以从 checkpoint 恢复 |
| 自己管理 Control Flow | 只读查询可继续 loop；写入、提交、家庭侧输出、证据不足应转为等待或阻断，而不是无条件 continue |

## 对当前 PathFinder 的第一轮判断

当前不是从零开始：`pathfinder_harness` 已有 Agent Loop、Tool Registry、Permissions、Hooks、MessageBus、Durable Store、Memory、MCP、Gaokao Pipeline、Evidence/Recommendation Flow 和测试矩阵。因此本轮不复制外部项目，而是建立“外部机制 -> PathFinder 合同 -> 测试证据”的映射。

优先缺口不是再增加一个 Agent 类，而是把以下合同在一个垂直切片中闭合：

```text
LLM tool call
  -> typed ToolCall
  -> read/write classification
  -> permission + domain Gate
  -> checkpoint before invocation
  -> execution event
  -> structured result/error
  -> ContextProjection
  -> resumable Run
  -> Evidence/Claim/Decision audit trail
```

## 后续学习顺序

1. `learn-claude-code`：s04-s08，Hooks、Todo、Subagent、Skills、Context Compaction。
2. `learn-claude-code`：s09-s14，Memory、Prompt Assembly、Error Recovery、Task、Background、Cron。
3. `learn-claude-code`：s15-s20，Teams、Protocols、Autonomous Agent、Worktree、MCP、综合 Loop。
4. `nanobot`：先读 `agent/loop.py`、`runner.py`、`context.py`、`memory.py`、`bus/`、`gateway/`，再读 Channel、Cron、Subagent、MCP。
5. `gemini-cli`：先读 `packages/core/src/agent/agent-session.ts`、`policy/`、`hooks/`、`utils/checkpointUtils.ts`、`mcp/` 和 evals。
6. `cline-cli`：先读 `apps/vscode/src/core/controller/task/`、`controller/checkpoints/`、`services/mcp/`、`core/hooks/`、`sdk/`。
7. `claude-code-official` 和 `claude-code-reconstructed`：对照公开扩展边界和非官方重构线索，明确证据等级，不能把重构源码当官方实现。
8. `agent-learning-hub`：作为每周路线和概念查漏，不作为运行时实现依据。
9. `gemini-langgraph-legacy`：只验证 Adapter 边界和迁移理由，不扩展为新基线。

## 证据边界

本文件记录的是源码静态阅读和 Python 语法检查。它证明“源码已获取、入口可读、第一批教学代码可编译”，不证明：

- 外部项目在本机完成依赖安装或完整测试；
- 真实 Provider 调用质量；
- PathFinder 的高考推荐效果或 2026 真实录取结果；
- 任何第三方项目的线上稳定性。

## 第七课：从源码调用链继续下钻

这一轮不再停留在“项目有什么功能”，而是沿着一次真实的工具调用，追踪：

```text
model stream
  -> typed tool call
  -> input normalization
  -> hook mutation / stop
  -> permission or policy decision
  -> scheduler batch
  -> tool execution
  -> bounded result
  -> durable event / checkpoint
  -> next model turn or resumable wait
```

### 7.1 Nanobot：长时运行时的三个关键边界

源码入口：

- `external/agent-study/nanobot/nanobot/agent/runner.py`
- `external/agent-study/nanobot/nanobot/agent/loop.py`
- `external/agent-study/nanobot/nanobot/agent/context.py`

#### A. Runner 不是简单的 while 循环

`AgentRunner.run()` 先执行 `before_run`，再进入 `_run_core`，最后统一进入
`on_error`、`after_run` 和 `finally`。这使得取消、异常、正常完成都会经过同一套
收尾边界。`AgentRunSpec` 还把 `max_iterations`、工具结果上限、超时、取消、注入、
checkpoint、provider state 和 `fail_on_tool_error` 作为显式输入，而不是藏在全局变量里。

对 PathFinder 的直接启发：

- `Run` 必须有 `stop_reason`，不能只用 `completed: bool`。
- provider 私有恢复状态不能混入公开 Evidence 或 Claim。
- `checkpoint_callback` 和 `injection_callback` 是两个不同方向：前者保存可恢复状态，
  后者把外部消息安全地带入当前 turn。

#### B. 工具并行是“连续安全批次”，不是 `gather(all)`

`_partition_tool_batches()` 的规则是：

1. `concurrent_tools=false` 时，每个 tool call 单独执行。
2. 开启并行时，只把连续出现且 `concurrency_safe=true` 的 tool call 放进同一批。
3. 任意非并发安全工具都会切断批次边界。

这比“读工具全部并行、写工具全部串行”更精确：工具自身的声明才是调度事实，
而不是调用方凭名字猜测。PathFinder 后续的 `ToolDescriptor` 至少应有
`read_only`、`destructive`、`concurrency_safe`、`interrupt_behavior` 和
`result_limit`。

#### C. Checkpoint 保存的是继续运行所需的最小状态

Nanobot 的最终响应 checkpoint 会保存 phase、iteration、model、assistant message、
pending/completed tool calls 和 provider state。`AgentLoop` 还把 pending inbound message
通过 injection cycle 注入当前会话；取消时会同时取消当前 run、subagent 和 exec session。

因此 PathFinder 的 checkpoint 不能只保存最后一句文本，至少要能回答：

- 当前正在等待什么：permission、human、subagent、budget 还是 provider retry？
- 已经完成了哪些 tool call，如何防止恢复后重复执行？
- 当前 ContextProjection 是什么版本，哪些 Evidence 已经被引用？
- 外部注入消息属于哪个 `case_id`、`run_id` 和顺序号？

### 7.2 Gemini CLI：最清楚的调度器和策略分层

源码入口：

- `external/agent-study/gemini-cli/packages/core/src/scheduler/scheduler.ts`
- `external/agent-study/gemini-cli/packages/core/src/scheduler/state-manager.ts`
- `external/agent-study/gemini-cli/packages/core/src/scheduler/policy.ts`
- `external/agent-study/gemini-cli/packages/core/src/scheduler/tool-executor.ts`

Gemini 的 scheduler 可以拆成三个阶段：

#### A. Ingest / validate：先建立 typed call

`schedule()` 把请求放入队列。`_startBatch()` 会先处理 registry lookup、参数校验和
`ToolCall` 构造，写入 `callId`、`parentCallId`、`checkpoint`、`traceId`、
`prompt_id` 和 `schedulerId`。这说明“模型输出了一个 tool call”不等于“工具已执行”。

#### B. Policy / approval：Hook 可以修改，Policy 决定，用户可以覆盖

每个 call 在执行前先经过 before-tool hook。Hook 可以修改 input、报错或要求停止；
随后 PolicyEngine 根据工具 annotations、MCP server、workspace/user scope 决定
ALLOW、DENY 或 ASK_USER。非交互模式不能无限等待用户，ASK_USER 会转成明确失败。

PathFinder 要把这层映射到两道 Gate：

- 通用 Harness Gate：权限、工具安全等级、workspace scope、人工确认。
- Gaokao Domain Gate：Evidence admissibility、factor freshness、policy constraint、
  counselor review。

通用 Gate 允许“能不能执行”，领域 Gate 决定“执行结果能不能成为决策依据”。两者不能合并。

#### C. Execute / finalize：状态机保证可观测和可取消

Gemini 的状态不是一个布尔值，而是：

```text
validating -> scheduled -> executing -> success
                         \-> error
                         \-> cancelled
scheduled -> awaiting_approval -> scheduled | error | cancelled
```

`StateManager` 用 `activeCalls`、队列和 `completedBatch` 管理转换，并校验每种终态的
辅助字段。scheduler 在执行前会：

- 把 `UPDATE_TOPIC` 和编辑类工具强制串行。
- 把连续的可并行工具组成一个 batch。
- 只有所有 batch call 都已 scheduled/terminal 才进入执行。
- `cancelAll()` 同时拒绝排队请求、取消 active call，并通知 MessageBus。
- 对大输出做 distill，或保存到文件后只返回 preview，避免污染下一轮 Context。
- 每次调用写 trace span、tool name、call id、duration、error type 和 cancellation。

这就是我们岗位要求中“只读并行、写入串行、可中断、效果可观测”的可执行版本，
不是一句架构口号。

### 7.3 Cline：Checkpoint 是工作区版本控制，不只是对话快照

源码入口：

- `external/agent-study/cline-cli/sdk/packages/agents/src/agent-runtime.ts`
- `external/agent-study/cline-cli/sdk/packages/core/src/hooks/checkpoint-hooks.ts`
- `external/agent-study/cline-cli/sdk/packages/core/src/session/checkpoint-restore.ts`
- `external/agent-study/cline-cli/sdk/packages/core/src/session/session-versioning-service.ts`
- `external/agent-study/cline-cli/sdk/packages/core/src/session/services/session-service.ts`

#### A. AgentRuntime 的运行顺序

Cline 的 `AgentRuntime` 顺序是：

1. `beforeRun`。
2. 构造 provider request，并执行 `prepareTurn` / context overflow recovery。
3. `beforeModel` 可修改 messages、tools 和 options。
4. 流式拼接 text、reasoning 和 tool-call。
5. `prepareToolExecution`：标准化 input、执行 beforeTool、合并 policy override、
   approval。
6. `executePreparedTool`：发出 tool-started，执行工具，发出 tool-updated 和 tool-finished，
   再执行 afterTool。
7. 追加 tool messages，进入下一次 model turn，或返回 completed / failed / aborted。

`toolExecution="parallel"` 时使用 `Promise.all`，但结果消息仍按模型原始 tool-call 顺序
写回。这是“物理完成顺序”和“对话逻辑顺序”分离的关键细节。

#### B. Cline 的 Hook 是可修改的控制面

`beforeTool` 不只是日志：它可以修改 input、覆盖 policy、skip 工具或 stop run。
`afterTool` 可以修改结果。`beforeModel` 可以修改 messages、tools、options。
所以 Hook 的 contract 必须区分：

- observation：只记录；
- mutation：修改即将执行的 input 或即将发送的 context；
- control：stop、skip、pause；
- policy：allow、deny、ask。

PathFinder 目前已有 Hook Manager，但后续要避免把这四类结果压成一个 `dict`，否则
审计无法回答“是谁改了哪个 input，改变发生在执行前还是结果后”。

#### C. Checkpoint 的真正实现

Cline 在每个 root user run 第一次 model turn 前记录工作区 checkpoint：

- 有 git 时优先创建不暴露给用户的 private ref。
- tracked changes 使用 stash-compatible snapshot。
- untracked files 使用 third parent 保存，恢复时先 `reset --hard`、`git clean -fd`，
  再 apply snapshot；ignored files 不清理。
- 失败时回退到 HEAD checkpoint，不能假装已经保存了完整工作区。
- checkpoint history 按 `runCount` 持久化，进程重启后仍能防止重复覆盖原始快照。

恢复是事务：先验证 ref 和消息边界，必要时启动新 session；workspace restore 失败或
新 session 启动失败时回滚，并聚合 cleanup/rollback error。恢复对话消息和恢复工作区
是两个可选维度，但二者都必须有明确输入，不能隐式恢复一半。

#### D. Context overflow recovery 是有限重试，不是无限自救

Cline 对 context-window overflow 最多自动 compact/retry 一次；没有可压缩历史、没有
compaction pipeline 或第二次仍溢出时，返回明确 terminal error。这个上限很重要：
恢复机制必须有尝试次数、原始错误分类和最终可解释结果，不能让 Agent 在 provider 失败时
无限循环。

### 第八课：把外部源码压缩成 PathFinder 的通用合同

外部项目的共同点可以归纳成六个通用接口，而不是六套 Agent：

```text
ToolDescriptor
ToolCallContext
ExecutionDecision
RunEvent
RunCheckpoint
ContextProjection
```

#### 8.1 ToolDescriptor

建议字段：

```text
name, input_schema, output_schema
read_only, destructive, concurrency_safe
interrupt_behavior, result_limit
permission_scope, domain_scope
source_kind, mcp_server, mcp_tool
```

其中 `domain_scope` 只声明工具属于哪个领域，不允许工具自己决定 Evidence 是否 admissible。

#### 8.2 ToolCallContext

每一次执行都要显式携带：

```text
case_id, run_id, task_id, actor_id, parent_run_id
workspace_scope, permission_context, domain_gate_context
checkpoint_id, abort_signal, trace_id
```

这会把 Nanobot 的 injection/checkpoint、Claude-Code 的 ToolUseContext、Gemini 的
trace/parent call、Cline 的 session/agent context 合成一个可测试的 PathFinder 边界。

#### 8.3 ExecutionDecision

执行决策必须能区分：

```text
allow | deny | ask_human | pause_budget | pause_domain_gate
```

`deny` 表示不能执行；`ask_human` 表示等待外部回答；`pause_domain_gate` 表示工具可能
已经执行，但结果不能进入正式 Decision，必须先补 Evidence 或人工复核。

#### 8.4 RunEvent / RunCheckpoint

事件保存 metadata、状态和引用，不保存未经筛选的原始 provider/tool output。Checkpoint
保存恢复所需的最小状态，并指向 event sequence、ContextProjection version、pending
tool call、completed call fingerprints、open HumanTask 和 provider recovery state。

#### 8.5 ContextProjection

Context 不是消息历史的别名。它应该按当前 stage 选择：Case 摘要、Run 摘要、相关 Evidence
引用、Claim readiness、当前 Gate、工具说明、记忆引用和未完成 HumanTask。密钥、内部审计
字段、未授权个人信息和大段原始工具输出不能直接进入模型请求。

## 现阶段执行结论

目前 PathFinder 已经有 AgentLoop、Tool Registry、Permission、Hooks、MessageBus、
Durable Store、Memory、MCP、Task、Evidence/Recommendation Flow 和 Gaokao quant contracts。
本轮源码学习发现的真正缺口不是再增加一个 Agent 类，而是让现有模块共享同一组 typed
execution contracts：

1. Tool Registry 要补齐 read/write/concurrency/interrupt/result-limit 元数据。
2. Tool Executor 要统一发出 validating、approval、scheduled、executing、success/error/
   cancelled 事件。
3. Scheduler 要把连续安全批次并行化，把写入和同资源冲突任务串行化。
4. AgentLoop/AgentSession 要把 pending tool、human wait、budget wait、subagent wait
   统一映射到同一个 checkpoint schema。
5. ContextProjection 要记录版本和来源引用；compact 只能生成新投影，不能覆盖原始事件。
6. Gaokao quant policy、Evidence admissibility 和 counselor review 继续留在领域层，
   不被通用 Harness 或模型输出越权替代。

下一次实现顺序应是：先在现有 `pathfinder_harness` 上补 contract 和状态迁移测试，再做
一个 Gaokao 单 stage vertical slice，最后才接真实 provider。这样学习项目真正转化为了
PathFinder 的可验证能力，而不是把外部代码复制进仓库。

## 第九课：OpenCode 与 Claude Code 官方仓库的证据定位

### 9.1 OpenCode：简单、清晰，但调度能力不能直接类比高级 Harness

本地快照入口：

- `external/agent-study/opencode/internal/llm/agent/agent.go`
- `external/agent-study/opencode/internal/llm/agent/agent-tool.go`
- `external/agent-study/opencode/internal/llm/agent/mcp-tools.go`
- `external/agent-study/opencode/internal/session/session.go`
- `external/agent-study/opencode/internal/permission/permission.go`

这个仓库已经 archived，并在 README 中说明后续项目转移到 Crush。因此它适合作为
历史实现样本，不适合作为当前 OpenCode 线上架构的唯一依据。

源码调用链很直白：

```text
Run(session_id, content)
  -> load persisted messages
  -> create and persist user message
  -> provider.StreamResponse
  -> persist assistant deltas
  -> execute tool calls in source order
  -> persist tool result message
  -> repeat when finish reason is tool_use
```

它的关键取舍：

- 每个 session 同时只能有一个 active request，重复请求返回 `ErrSessionBusy`。
- `context.WithCancel` 保存到 `activeRequests`，`Cancel(sessionID)` 能中断正常请求和
  summarization 请求。
- 工具在 `streamAndHandleEvents` 中按 `toolCalls` 顺序执行，没有像 Gemini scheduler
  那样的 read-only parallel batch；这让状态顺序简单，但吞吐和调度表达能力较弱。
- permission denial 会生成 tool error，并取消同一 assistant message 中后续 tool calls。
- 每个 stream event 都更新持久化 assistant message，故用户中断后不会只剩内存中的半条响应。
- auto compact 不是原地删除历史，而是调用 summarize provider，创建 summary message，
  更新 session 的 `SummaryMessageID`，下一轮从 summary 开始读取。
- MCP tool 仍经过 session/message context，并在工具层独立发起 permission request，说明
  MCP 连接管理和工具执行权限不能视为同一层。

对 PathFinder 的结论不是复制 OpenCode 的顺序 loop，而是吸收三个边界：

1. session busy 是合法状态，不能靠第二个线程覆盖当前 Run。
2. 流式中间结果、tool result 和 finish reason 都要可持久化。
3. compact 后必须保留“摘要从哪些历史生成”的可追溯关系，不能只替换一段字符串。

### 9.2 Claude Code 官方仓库：强证据在扩展面，不在运行时内核

本地快照入口：

- `external/agent-study/claude-code-official/README.md`
- `external/agent-study/claude-code-official/plugins/README.md`
- `external/agent-study/claude-code-official/plugins/plugin-dev/skills/`
- `external/agent-study/claude-code-official/examples/hooks/`

该仓库公开的是插件、skills、commands、agents、hooks、settings、MCP integration 文档和
示例，不是完整的 Claude Code runtime。它可以可靠证明：

- 扩展必须有结构化目录和 manifest/配置边界；
- hooks 是可执行的生命周期扩展点，而不是只写在 system prompt 里的约定；
- skills、commands、agents 和 MCP 是不同的扩展类型；
- 安全指导、权限和敏感操作需要在工具执行前有明确的控制点。

它不能直接证明 QueryEngine、并行调度、内部 checkpoint 或 context compaction 的具体
实现。`claude-code-reconstructed` 只能作为独立的非官方源码线索，必须在文档中单独标注
证据等级，不能合并为“官方源码分析”。

## 这轮学习后的岗位能力对照

| 岗位要求 | 本轮源码证据 | PathFinder 落点 |
|---|---|---|
| 多轮工具调用编排 | OpenCode agent loop、Cline AgentRuntime、Nanobot Runner | `AgentLoop` + `AgentSession` |
| 只读并行、写入串行 | Gemini Scheduler、Nanobot concurrency-safe batch、Claude-Code Tool metadata | `ToolSpec` + Scheduler contract |
| 可中断 | Go context、Cline abort controller、Nanobot cancellation cascade | `CancellationToken` + Run status |
| 可恢复 | Cline checkpoint transaction、Nanobot checkpoint/provider state | SQLite checkpoint + Replay |
| Context Engineering | Cline prepareTurn、Claude context memoization、OpenCode summary session | `ContextProjection` + compact version |
| MCP | Gemini policy annotations、Cline MCP Hub、OpenCode MCP tool permission | allowlist MCP adapter |
| 可观测性 | Gemini trace spans/state messages、Cline lifecycle events、Nanobot tool events | typed `RunEvent` |
| 效果评测 | 12-factor boundaries + PathFinder evaluation/promotion gate | replay、holdout、promotion gate |

## 源码学习的下一步，而不是继续堆项目

剩余工作按优先级已经收敛为三个垂直切片：

1. `ToolContractSlice`：给现有 ToolSpec 增加并发、读写、可中断、结果上限和资源键，
   先写 schema 与事件迁移测试。
2. `SchedulerSlice`：实现连续安全批次并行、同资源写入串行、取消传播和结果顺序保持，
   使用 fake tools，不接真实 provider。
3. `GaokaoStageSlice`：把一个 Evidence retrieval -> factor observation -> quant policy
   evaluation stage 接入同一套 scheduler/checkpoint/event/replay；领域 policy 仍是
   唯一决策 authority。

这三个切片完成后，才有资格说“分析过并且会实现”；单纯 clone、读 README 或跑 fixture
不能替代实现证据。外部项目继续保留为只读教材，PathFinder 只吸收经过合同、测试和证据
边界校准后的机制。

## 本轮已经落地的第一步

为了让学习结果进入代码，而不是停在笔记里，本轮先完成了 `ToolContractSlice` 的最小
可验证边界：

- `ToolSpec` 新增 `read_only`、`destructive`、`concurrency_safe`、`interrupt_behavior`、
  `max_result_size_chars` 和 `resource_keys`。
- 默认值是保守策略：工具必须显式声明可并行，不能根据工具名称猜测安全性。
- 新增 `partition_tool_calls()`：只把连续、显式声明 safe 的只读 tool call 放在同一批；
  写入、破坏性工具和 unsafe read 都形成串行边界；调用顺序保持不变。
- 默认的确定性 quant score tool 已声明为 read-only/concurrency-safe；MCP 和其他外部
  工具仍保持保守默认，必须完成独立审计后才能放开并行。

本轮又完成了两项接入：

- `execute_tool_batches()` 真正并行执行 safe read batch，并按模型顺序返回结果；
- `ToolExecutor.execute(..., parallel_safe=True)` 只在调用方已经通过 descriptor 调度后
  开放并行，内存中的 idempotency、budget 和 fingerprint 状态仍通过锁保护；
- scheduler 将外部取消事件传入每个 batch 的 ToolExecutor；取消中的 batch 仍返回完整、有序的 typed
  `cancelled` 结果，便于 Runtime 持久化完整轨迹；
- `AgentLoop` 在执行工具前先把 pending proposal 写入 checkpoint，崩溃恢复时可以知道
  哪个副作用意图尚未确认完成。

这里仍然没有把所有工具默认改成并行：approval wait、domain Gate、写工具 resource
冲突和 output truncation 还要在下一阶段接入，避免把“线程能同时运行”误认为“业务上可以
同时运行”。

Fresh verification:

- targeted scheduler/contract/runtime tests: `44 passed`;
- focused scheduler/runtime tests after cancellation propagation: `7 passed`;
- full backend suite after this second slice: `558 passed, 8 warnings`;
- no real provider call was made; warnings remain the existing dependency/test warnings.
