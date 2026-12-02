# PathFinder 1.0 多 Agent 开发治理方案

日期：2026-08-03  
目的：在不让多个开发 Agent 互相覆盖、重复设计或破坏核心契约的前提下，并行实现 Harness 1.0。

## 1. 先区分两种 Multi-Agent

我们要同时面对两种完全不同的 Multi-Agent：

```text
开发 Multi-Agent：多个编码 Agent 协作构建 PathFinder
产品 Multi-Agent：PathFinder 运行时内部的 Research/Risk/Synthesizer 等角色
```

开发 Agent 的协作规则不能由产品 Agent 的 Prompt 决定；产品 Agent 的行为也不能反过来决定代码仓库的架构。两套系统必须分开治理。

开发阶段真正需要的是：**一个人类产品/架构所有者 + 一个集成 Agent + 若干文件边界明确的专业 Agent**，而不是让很多 Agent 同时自由修改仓库。

## 2. 开发团队结构

### 2.1 角色

| 角色 | 主要职责 | 不负责 |
| --- | --- | --- |
| Human Owner | 决定产品边界、证据边界、优先级和最终接受 | 不需要亲自写每个模块 |
| Architect / Contract Agent | Case/Run/Event/Tool/Gate Schema、依赖方向、ADR | 不负责大规模 UI 或领域迁移 |
| Runtime Agent | Event Store、Reducer、Checkpoint、Replay、Permission、Retry | 不修改推荐规则和前端 |
| API/Worker Agent | FastAPI routes、Worker dispatcher、Repository、SSE | 不把业务逻辑塞进 routes |
| Domain Migration Agent | Evidence、量化、Criteria、Decision Trace Adapter | 不修改 Runtime 契约 |
| Frontend Agent | Case、Run Timeline、Evidence Review、Delivery 工作面 | 不在前端推断 Gate 或 Run 状态 |
| Evaluation Agent | Golden Scenarios、Replay、Contract/Regression/Security tests | 不为了过测试修改事实边界 |
| Integration / Review Agent | 合并、跑全套验证、检查依赖和范围 | 不在合并阶段顺便大重构 |

### 2.2 谁拥有最终决定权

```text
产品边界 / Claim Boundary / 交付策略       Human Owner
Domain Schema / Runtime Contract           Architect + Human Owner
模块实现                                    专业 Agent
跨模块取舍                                  Integration Agent 提议，Human Owner 批准
模型/Prompt/策略晋级                        Evaluation + Human Gate
```

Agent 可以提出方案，但不能自行改变 Case、Evidence、Claim、Gate 的语义。

## 3. 先建立单一真相，再并行

多 Agent 开发最容易失败的原因是大家同时设计不同版本的对象。第一轮必须串行完成：

1. `Case`、`Run`、`RunEvent`、`Artifact`、`Evidence`、`Claim`、`Gate` 的 Schema。
2. Run 状态机和事件类型表。
3. API 命令/查询边界。
4. 目录结构和依赖方向。
5. 两个 Golden Scenario：正常 Evidence Case、blocked Evidence Case。
6. Definition of Done 和最小测试命令。

这些契约完成并冻结后，Runtime、API/Worker、Frontend Shell、Scenario/Eval 文档才适合并行。

## 4. 文件所有权矩阵

### 4.1 可以并行的边界

```text
Agent A: backend/src/pathfinder_harness/runtime/
Agent B: backend/src/pathfinder_api/ + backend/src/pathfinder_worker/
Agent C: frontend/src/features/runs/ + frontend/src/features/evidence-review/
Agent D: scenarios/ + backend/tests/harness_*
Agent E: docs/architecture/ + docs/runbooks/
```

### 4.2 暂时禁止并行修改

- `backend/src/models/state.py`。
- `backend/src/main.py`。
- `backend/src/agents/game_agent.py`。
- `frontend/src/App.tsx`。
- `backend/pyproject.toml`、`frontend/package.json`。
- 数据库迁移文件。
- 任何核心 Contract 文件。

这些文件是冲突中心。需要修改时由 Integration Agent 建立小型串行任务，不让多个 Agent 同时编辑。

### 4.3 Legacy 的处理

旧代码默认只读。新 Agent 不应直接在旧 LangGraph 节点里添加功能。需要复用旧能力时：

```text
旧模块
  -> 明确 Adapter
  -> 新 Tool/Domain Service 接口
  -> Contract Test
  -> 新 Flow 使用
```

## 5. 分阶段并行策略

### Phase 0：基线和契约，串行

负责人：Human Owner + Architect Agent + Integration Agent。

交付：

- `docs/architecture/` 入口。
- Schema 和状态机。
- 依赖规则。
- Scenario Registry 初版。
- 分支/Worktree 规则。

退出条件：所有 Agent 读同一份 Contract，不能再各自发明 `RunState`。

### Phase 1：四路并行实现

契约冻结后可以并行：

```text
Runtime Kernel       API/Worker       Frontend Shell       Eval/Scenarios
```

每个 Agent 只能在自己的目录和测试范围内工作。它们先用 Fake Store、Fake Worker、Fake Event 和静态 Fixture，不等待彼此的完整实现。

### Phase 2：Evidence Flow 集成，串行

由 Integration Agent 负责把四路结果接成一条垂直链路：

```text
Case -> Run -> Worker -> Event -> SSE -> UI -> HumanTask -> Resume
```

这一步不能继续并行添加新 Feature。先证明第一条链路完整。

### Phase 3：Domain Migration 并行，集成串行

可以分成：

- Evidence Autopilot Adapter。
- Quant/Criteria Adapter。
- Decision Trace/Claim Adapter。
- Legacy LangGraph Adapter。

每个 Adapter 独立实现和测试，最后由 Integration Agent 按顺序接入 Evidence Flow 和 Recommendation Flow。

### Phase 4：Multi-Agent Runtime 和评测

先由 Evaluation Agent 建立单 Agent baseline，再由 Runtime/Agent Agent 实现 bounded roles。没有 baseline，不接受“Multi-Agent 更好”的判断。

## 6. 每个开发 Agent 的任务模板

每个任务必须包含以下信息：

```markdown
# Task

## Goal
一句话说明要交付什么。

## Read first
列出必须阅读的 README、Contract、Scenario 和相关代码。

## Owned paths
允许修改的目录和文件。

## Forbidden paths
禁止修改的核心边界。

## Contract
输入、输出、状态变化和错误类型。

## Tests
必须新增或运行哪些测试。

## Non-goals
明确不做的重构、依赖升级和功能扩展。

## Return
变更摘要、测试结果、未解决问题、下一步建议。
```

### Agent Prompt 的硬约束

- 先读 Contract，再读实现。
- 不得因为“顺手”修改其他模块。
- 不得改变现有事实边界来让测试通过。
- 不得把 TODO 变成新的抽象层。
- 不得引入未经批准的新框架。
- 发现 Contract 不够时，先提交问题和候选方案，不自行重定义。

## 7. 分支、Worktree 和合并规则

### 7.1 分支

每个 Agent 一个分支：

```text
codex/v1-contracts
codex/v1-runtime
codex/v1-api-worker
codex/v1-frontend-workspace
codex/v1-evaluation
codex/v1-domain-evidence
```

不允许多个 Agent 直接写同一个工作目录。开始编码前，应为每个 Agent 建立隔离 Worktree；当前仓库已有未提交规划文档，不能通过 reset、checkout 或清理命令处理。

### 7.2 Commit

每个 Agent 的提交保持小而单一：

```text
feat(runtime): add run event reducer
feat(api): add run command endpoints
test(harness): add blocked evidence scenario
feat(web): add run timeline projection
docs(architecture): record event contract
```

不要在一个 commit 里同时做：依赖升级、格式化、目录搬迁和业务逻辑。

### 7.3 合并顺序

```text
contracts
  -> runtime kernel
  -> api/worker adapters
  -> frontend projection
  -> evidence flow integration
  -> domain migration
  -> bounded multi-agent
```

任何合并都必须通过：

1. Contract tests。
2. Backend tests。
3. Frontend typecheck/build。
4. Golden Scenario Replay。
5. `git diff --check`。
6. Integration Agent review。

## 8. 多 Agent 开发的评审清单

### Contract

- 是否使用了现有 Case/Run/Event Schema？
- 是否新增了重复的状态对象？
- 是否把模型文本错误地当成事实状态？

### Runtime

- Tool 是否有 Schema、权限、超时、重试和 Artifact 引用？
- Pause/Resume 是否幂等？
- Event 是否可以 Replay？
- 是否把长任务放进 API 请求线程？

### Domain

- 量化结果是否来自确定性服务？
- Evidence 是否绑定来源和版本？
- Gate 是否可以被 Prompt 绕过？
- 是否把产品证据说成真实录取效果？

### Frontend

- UI 是否只展示 Projection，而不是自己推断状态？
- HumanTask 是否明确展示上下文、选项和后果？
- blocked、internal-only 和 allowed 是否有清晰差异？
- 页面是否能从 Run Timeline 解释“发生了什么”？

### Scope

- 是否引入了新框架？
- 是否顺手重写了旧页面或旧 Agent？
- 是否修改了不属于本任务的文件？
- 是否新增了没有 Scenario 和验收条件的能力？

## 9. 推荐的首轮 Agent 编排

首轮不要同时启动十几个 Agent。建议五个：

```text
1. Architect Agent
   输出 Contract、状态机、目录和 ADR，不先写业务实现。

2. Runtime Agent
   实现 Event/Reducer/Checkpoint/Replay/Fake Tool。

3. API-Worker Agent
   实现 Case/Run API、Worker dispatcher、Repository、SSE。

4. Frontend Agent
   实现 Run Timeline、HumanTask、Evidence Review 的投影界面。

5. Evaluation Agent
   实现 Golden Scenarios、Contract tests、Replay assertions。
```

Domain Migration Agent 在 Runtime Contract 稳定后再加入；产品内的 Research/Risk/Synthesizer Agent 最后加入。

## 10. 什么时候不应该并行

以下任务必须由一个 Agent 或一个小组串行完成：

- 修改 Core Contract。
- 修改 Event 状态机。
- 修改数据库迁移。
- 修改 `SupervisorState` 到新 Projection 的映射。
- 修改 Hard Constraint、Evidence Admission 或 Delivery Gate。
- 解决跨模块 Replay 不一致。
- 任何需要判断产品事实边界的任务。

并行的目标是减少等待，不是把需要统一判断的问题拆碎。

## 11. 第一条开发垂直切片

第一轮开发 Agent 最终要共同完成这一条，而不是各自交付孤立模块：

```text
POST /api/v1/cases
  -> POST /api/v1/runs
  -> Worker claim Run
  -> Fake/Research Stage
  -> append RunEvent
  -> GET /api/v1/runs/{id}/events/stream
  -> Frontend Run Timeline
  -> HumanTask
  -> POST /resume
  -> Evidence Review Projection
  -> Replay assertion
```

完成这条链路后，才说明我们的开发 Multi-Agent 协作方式是有效的；否则只是同时产生了几组代码。

## 12. 最终原则

```text
并行开发，串行定义契约
并行实现，串行集成主链
Agent 提议，人类批准边界
分支隔离，提交单一职责
先 Fake/Fixture，后真实模型/数据
先 Golden Scenario，后功能扩张
先 Replay 验证，后策略晋级
```

开发 Multi-Agent 的价值是提高实现吞吐，不是替代架构判断。PathFinder 的核心判断标准、证据边界和交付准则仍然由人类和版本化文档拥有。

