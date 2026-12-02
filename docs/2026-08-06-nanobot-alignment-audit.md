# PathFinder Harness 与 Nanobot 对齐审计

日期：2026-08-06

本审计不是把 Nanobot 代码拷贝进 PathFinder，而是以 Nanobot 当前公开的运行时边界为参照，补齐 PathFinder Agent Harness 的通用 Agent 能力，同时保留 PathFinder 的领域控制平面、证据链和可重放约束。

参考基线（2026-08-07 复核）：

- [Nanobot README](https://github.com/HKUDS/nanobot)
- [Nanobot Concepts](https://raw.githubusercontent.com/HKUDS/nanobot/main/docs/concepts.md)
- [Nanobot Architecture](https://raw.githubusercontent.com/HKUDS/nanobot/main/docs/architecture.md)
- [Nanobot Configuration and Security](https://github.com/HKUDS/nanobot/blob/main/docs/configuration.md)

本次复核还确认 Nanobot 当前主线已经把能力边界推进到 HTTP streaming、fallback models、长期 goal、持久 cron、Dream memory、chat-native pairing、SSRF 防护和 bwrap sandbox；因此本审计不再把这些能力视为“未来可选项”。

## 1. 对齐原则

Nanobot 面向个人通用 Agent，强调 Channel -> MessageBus -> AgentLoop -> AgentRunner -> Provider/Tools -> outbound 的小核心循环。PathFinder 面向可审计的升学规划工作流，必须继续保持 Case -> Run -> Event -> Artifact -> Projection -> Replay 的事实来源，并让 Evidence、Claim、Decision、Gate、HumanTask 成为领域边界。

因此采用以下原则：

1. **对齐运行时表面，不复制产品语义。** 引入 Session、MessageBus、AgentLoop/AgentRunner、Provider Registry、Workspace Scope、Streaming 和 Automation 等通用能力。
2. **领域状态优先。** Agent 消息不能替代 RunEvent；每次有业务影响的动作仍需进入 Run/Event/Artifact/Projection，并能被 Replay 重建。
3. **Legacy Adapter 不接管新控制平面。** 旧 LangGraph 继续作为可注入适配器，不能绕过权限、预算、证据准入和 Gate。
4. **通用 Agent 能力不等于录取效果。** 本阶段只能报告构建、Provider smoke、Fixture、Replay 和评测证据，不能把通过率表述成真实录取提升。

## 2. 能力差距矩阵

| Nanobot 能力 | PathFinder 当前状态 | 1.0 对齐目标 | 优先级 |
|---|---|---|---|
| MessageBus、Inbound/Outbound 消息 | 缺少独立 bus/channel 契约；SSE 只服务 Run 事件 | typed bus，消息可持久化、重放、投递确认 | P0 |
| AgentLoop 与 AgentRunner 分层 | 有受预算约束的同步 AgentLoop，但模型、工具、会话边界未分开 | Loop 管理 session/context/delivery；Runner 管理 model/tool/stream/iteration | P0 |
| Persistent Session、JSONL history | SQLite 有 Harness 领域存储；没有通用会话历史和 session key | 每个 session 独立 JSONL、可恢复、可审计，敏感信息不落盘 | P0 |
| Provider/model presets、fallback | 有 DeepSeek/Qwen adapter，但没有统一 preset/fallback 解析器 | explicit provider/model、preset、fallback、请求 trace | P1 |
| Streaming | SSE Run event 已有；没有模型 token/delta 流 | 将 model delta 映射为 typed runtime events，并保持最终消息幂等 | P1 |
| Gateway/OpenAI-compatible API | 有 Case/Run REST API；不是通用 agent chat gateway | 单独 `/v1/chat/completions` 或等价 gateway，不绕过 Run 控制平面 | P1 |
| WebUI 工作台 | 当前 UI 是 Harness 控制面，尚未达到 Nanobot WebUI 的会话/工具活动体验 | 在既有中文产品流程上增加 session、活动、artifact、审批视图，不先做装饰性 Dashboard | P2 |
| Workspace scope、AGENTS/SOUL/USER/profile | 有 context/security 基础；无 agent workspace 与 project workspace 分层 | agent-owned workspace、project read-only roots、profile/skill 装载规则 | P1 |
| Tool discovery、MCP | 静态 Tool Registry 与 MCP typed adapter 已有 | 内置工具、MCP 和插件入口统一注册，enabledTools 过滤 | P1 |
| Files/shell/web/image tools | 当前主要是领域工具和 deterministic tools | 明确工具包、权限、超时、输出截断、sandbox；不直接开放任意宿主机能力 | P1 |
| Sandbox、SSRF、channel access | 有路径策略和 prompt injection 检查；没有进程级 sandbox、SSRF guard、pairing | workspace 限制、bwrap/容器策略、网络白名单、channel allow-list/pairing | P1 |
| Cron、heartbeat、trigger、at-least-once | 缺少独立 automation/trigger runner | 持久 job、重试/去重、投递状态、人工停止和审计 | P2 |
| Goal/subgoal 与长期任务 | Run/Stage/Gate 存在；没有通用 goal runner | goal 状态、checkpoint、resume、子任务所有权和取消 | P2 |
| Memory + Dream consolidation | 有结构化 memory store/retrieval；无工作区 MEMORY.md/history JSONL 与 consolidation | session memory、procedural/failure memory、周期压缩，保留来源和版本 | P2 |
| Channels | 没有独立 Channel Manager | API、WebUI、CLI 等入口归一到 bus；领域事件仍由 Run event log 负责 | P2 |

## 3. 实施顺序

### P0：运行时骨架

- 新增 `session` 包：SessionKey、SessionRecord、JSONL append/replay、恢复和并发追加。
- 新增 `bus` 包：InboundMessage、OutboundMessage、DeliveryReceipt、MessageBusPort。
- 将现有 AgentLoop 的职责拆成 Loop facade 与 Runner core，但先保留兼容入口。
- 为 session/bus 增加独立测试；不得把聊天消息伪装成 RunEvent。

### P1：可用的通用 Agent Runtime

- Provider preset、显式 provider/model、fallback 链和错误分类。
- 模型 delta/工具活动的 typed streaming event。
- agent workspace 与 project workspace 的 scope contract。
- 通用 chat gateway；每次需要领域决策时创建或关联 Case/Run。
- 文件、shell、web 工具按显式权限逐项接入，并增加 sandbox/SSRF/输出边界。

### P2：长时运行和入口

- Cron、heartbeat、trigger、goal runner 和 at-least-once delivery。
- Channel Manager、allow-list/pairing、WebUI 会话工作台。
- Dream/consolidation 与可审计的 memory promotion。

### P3：领域迁移与发布

- 把 Profile、Quant、Research、Risk、Synthesizer 迁移为 Runner 可调度的角色任务。
- 全链路走 `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`。
- 只有在真实证据、基线、公平性和范围审计完成后，才讨论产品效果；不能以 Harness 测试通过代替录取验证。

## 4. 当前结论

PathFinder 现有 Kernel 1.0 已覆盖领域控制平面、工具治理、HumanTask、Replay、Acceptance 和 DeepSeek provider smoke/full run，但还不是 Nanobot 级别的完整通用 Agent Runtime。当前最关键的缺口不是 UI，而是持久 Session、MessageBus、AgentLoop/AgentRunner 分层、Provider fallback、Workspace scope、Streaming gateway 和长时任务调度。

本轮先实现 P0 与 Provider P1 的可测试骨架，再把 gateway、workspace、安全和 automation 拆成后续可验收垂直切片。任何未完成项都保留在差距矩阵，不以“接口存在”宣称已完成。

## 5. 本轮已落地证据

- `session/`：SessionWorkspaceScope、JSONL history、重放、线程安全追加、敏感字段脱敏、幂等指纹。
- `bus/`：InboundMessage、OutboundMessage、DeliveryReceipt、ack/retry/去重的进程内 MessageBus。
- `workspace/`：agent/project/read-only roots、路径归一化、`..` 与 symlink 越界拒绝。
- `providers/`：DeepSeek/Qwen preset、显式 provider/model、alias、fallback route 和错误分类。
- `runner.py`：将 provider/tool round 与 session/delivery/domain 状态分离，并通过 typed runner events 暴露安全元数据。
- `adapters.model_adapter.chat()` 与 `/v1/chat/completions`：非流式通用聊天入口，接入 Session、MessageBus 和 provider trace；重复 idempotency key 会从持久历史 replay，不重复调用模型。
- 验证：Nanobot 对齐新增与相关 Harness 测试 `47 passed`；Harness/backend tests `245 passed, 2 warnings`；独立 import-boundary smoke `5 passed`；`compileall` 与 Ruff E/F 通过。

## 6. 第二批对齐实施顺序

1. **Streaming first：** provider SSE chunks -> typed runtime delta -> Gateway SSE，保留最终消息幂等与错误 trace。
2. **Durable delivery：** 将进程内 MessageBus 升级为 SQLite WAL + visibility lease + retry/dead-letter，允许 API 与多个 Worker 共享。
3. **Long-running work：** 持久 Automation/Cron/Trigger/Goal，采用 at-least-once、去重和可取消 checkpoint。
4. **Security gate：** SSRF/IP 分类、sandbox decision、channel allow-list/pairing，所有策略输出 secret-free。
5. **Integration：** 只在这些独立契约稳定后接入 Worker/API；领域 Run/Event 仍是业务事实来源。

## 7. 仍未完成的硬缺口

这不是 Nanobot 完整 parity。当前明确未完成：WebSocket/channel manager、AgentLoop/AgentRunner 的完整异步拆分、Provider Router 对生产 chat adapter 的统一构造接入、heartbeat、Dream memory consolidation，以及 Nanobot 级 WebUI 工作台。本轮正在实现 streaming、durable bus、automation 和 security runtime，完成并验证前不提前宣称 parity。

上一批版本的 `/v1/chat/completions` 曾明确拒绝 `stream=true` 并返回 `501`；本轮已改为真实 SSE，但仍需要组合验收和真实 provider stream evidence。

## 8. 第二批实现证据（2026-08-07）

- `model_adapter.chat_stream()`：provider SSE、typed delta、`[DONE]`、timeout/disconnect/rate-limit 分类和 secret-free trace。
- `ChatGateway.stream()` 与 `/v1/chat/completions?stream=true`：真实 `text/event-stream`，流结束后才持久化 assistant turn；错误帧不泄漏 provider 原文。
- `bus/durable.py`：SQLite WAL、跨实例 claim、visibility lease、ack/retry/dead-letter、幂等和敏感信息脱敏。
- `automation/`：持久 interval job、trigger matcher、lease/retry/backoff/cancel、Goal checkpoint/resume、执行审计。
- `security_runtime/`：SSRF guard、bwrap sandbox decision、allowFrom/pairing/revoke/expiry、审计脱敏。
- `channels/` 与 Worker message entrypoint：ChannelManager、Inbound/Outbound 适配和独立 Worker durable message claim/ack。

本轮测试使用 MockTransport 和确定性 clock，没有再次调用真实 DeepSeek API，也没有把这些构建测试解释成真实录取效果。

当前还剩：WebSocket 传输、Heartbeat、Dream consolidation、完整 AgentLoop 异步状态机、provider router 统一接入、前端 Nanobot 工作台，以及 Docker/API/Worker/Replay 的组合验收。
