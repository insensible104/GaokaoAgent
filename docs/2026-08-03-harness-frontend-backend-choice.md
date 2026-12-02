# PathFinder Harness 1.0 前后端配套选择

日期：2026-08-03  
结论：保留 React + TypeScript + Vite 前端和 Python + FastAPI 后端，但把当前“单 API 直接运行整条 Agent 图”的结构改成 `Web/API/Worker/Store` 四个清晰职责。

## 1. Harness 要不要配套前后端

要，但要区分三件事：

```text
Harness Core       运行时、事件、工具、Gate、暂停恢复、回放
Backend            对外 API、持久化、Worker、模型和数据 Adapter
Frontend           Case、Run、Evidence、Review、Delivery 的操作界面
```

Harness Core 不应依赖前端，也不应依赖 FastAPI；但一个真正可交给产品经理使用的 Harness，必须有后端和工作台，否则它只能是一个开发者实验库。

前后端的价值不是“做一个聊天 UI”，而是让人能够：

- 创建和查看 Case。
- 启动、暂停、恢复和取消 Run。
- 查看每一步 Event、Tool、Evidence 和 Gate。
- 补充信息、驳回证据、确认交付。
- 回放不同模型、Prompt、Criteria 和 Tool 版本。
- 维护 Scenario Registry 和验收条件。

## 2. 推荐技术选择

### 2.1 总体决定

| 部分 | v1 选择 | 不选择 |
| --- | --- | --- |
| Web | React 19 + TypeScript + Vite | 不迁移 Next.js/SSR |
| 路由 | 保留 React Router | 不引入新的页面框架 |
| API | Python FastAPI | 不让 LangGraph API 成为业务 API |
| Runtime | 独立 Python 包 | 不放在 FastAPI 路由函数中 |
| Worker | 独立 Python Worker 进程 | 不依赖 FastAPI `BackgroundTasks` 承担长任务 |
| 状态 | Case/Run/Event/Artifact Repository | 不把状态藏在内存或 LangGraph Thread 中 |
| 开发存储 | SQLite + 本地 Artifact Bundle | 不为本地开发先搭完整分布式平台 |
| 共享部署 | PostgreSQL + Artifact Store | 通过同一 Repository 接口迁移 |
| 实时更新 | HTTP REST + SSE | v1 不先上 WebSocket/Redis |
| API 契约 | FastAPI OpenAPI -> TypeScript 类型 | 不在前端手写一套重复 Schema |
| 部署 | Docker Compose：web/api/worker/db | 不先拆成多个微服务 |

### 2.2 为什么保留 React/Vite

当前前端已经是 React + TypeScript + Vite，已有大量产品资产、组件、路由和行为测试。Vite 的定位就是现代 Web 的开发服务器和生产构建工具，生产构建可以输出适合静态部署的资源。[Vite 官方文档](https://vite.dev/guide/)

PathFinder 的主要用户不是搜索引擎访客，而是产品经理、研究员、审查员和内部运营人员。它需要的是高密度工作台、Run Timeline 和 Evidence Review，不需要 SSR、SEO 或把后端领域逻辑搬到 Node.js。

因此不迁移 Next.js。迁移只会增加：

- Python/Node 双后端边界。
- 两套鉴权和环境变量。
- Server Component 与 Python Runtime 的重复状态处理。
- 前端框架迁移成本，而不是 Harness 能力。

### 2.3 为什么保留 FastAPI

当前领域计算、量化引擎、数据处理和 Agent Runtime 都是 Python。FastAPI 已经是现有入口，Pydantic Schema 可以直接成为 Case/Run/Event 的边界契约，并且可以自动生成 OpenAPI。

但要改变 FastAPI 的职责：

```text
现在：HTTP 请求 -> main.py -> 直接编排 Agent/量化/报告

v1：HTTP 请求 -> API Service -> Run Repository / Queue
                         ↓
                    Worker Runtime
                         ↓
                    Event / Artifact
```

FastAPI 只负责接收命令、查询投影、返回状态和发出事件流；它不应该在请求生命周期内执行完整研究或推荐链。

## 3. 后端 v1 形态：API + Worker + Store

### 3.1 四个进程/职责

```text
Web Browser
   │ REST commands / SSE events
   ▼
API Service (FastAPI)
   │ create run / resume / query / stream
   ▼
Run Store (SQLite local, PostgreSQL shared)
   ▲
   │ claim pending run / append events / save artifacts
Worker Service (same Python runtime package)
   │
   ├─ Flow Engine
   ├─ Model Adapter
   ├─ Tool Registry
   ├─ Domain Services
   └─ Legacy LangGraph Adapter
```

API 和 Worker 必须共享 `pathfinder_harness` Python 包，但不能共享进程内状态。

### 3.2 为什么不能只用 FastAPI BackgroundTasks

FastAPI 官方文档指出，`BackgroundTasks` 适合小型后台任务；重计算或需要多进程/多服务器的任务应使用独立的任务队列或 Worker。[FastAPI Background Tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)

PathFinder 的研究、搜索、量化和人工等待都可能超过一个 HTTP 请求的生命周期，所以 v1 必须把 Worker 作为明确边界。第一版不需要 Celery、Temporal 或复杂队列，但必须有独立 Worker 和可恢复 Run。

### 3.3 数据存储选择

#### 开发和单机模式

```text
SQLite
  cases
  runs
  run_events
  human_tasks
  artifacts
  scenario_registry
```

适合本地开发、Golden Scenario、Replay 和产品经理单机使用。数据库负责结构化元数据和事件，完整报告、Evidence Bundle 和快照放到 `runs/<run_id>/artifacts/`。

#### 共享 v1 部署

切换到 PostgreSQL，但不改变 Runtime API。只替换 Repository 实现，并增加：

- Worker claim 的并发锁。
- Event sequence 唯一约束。
- Run 状态迁移约束。
- 事件和 Artifact 的备份策略。

不建议一开始引入 Redis。事件流可以从数据库读取，Worker 也可以通过轮询 pending Run 工作。只有当运行数量和并发确实超过数据库轮询能力时，才加队列。

## 4. API 设计

API 应围绕 Case、Run、Event 和 Gate，而不是围绕当前 `/api/analyze` 设计。

### 4.1 v1 API

```text
POST /api/v1/cases
GET  /api/v1/cases/{case_id}
PATCH /api/v1/cases/{case_id}

POST /api/v1/runs
GET  /api/v1/runs/{run_id}
POST /api/v1/runs/{run_id}/cancel
POST /api/v1/runs/{run_id}/resume

GET  /api/v1/runs/{run_id}/events
GET  /api/v1/runs/{run_id}/events/stream
GET  /api/v1/runs/{run_id}/artifacts

GET  /api/v1/runs/{run_id}/human-tasks
POST /api/v1/runs/{run_id}/human-tasks/{task_id}/respond

GET  /api/v1/scenarios
POST /api/v1/scenarios/{scenario_id}/replay
GET  /api/v1/health
```

### 4.2 命令与查询分开

```text
Command：创建 Run、暂停、恢复、补充信息、批准、驳回、取消
Query：Case、Run Projection、Event、Evidence、Artifact、Eval Report
```

前端不直接修改 Projection。所有改变都变成命令，后端校验当前状态后追加 Event，再由 Reducer 生成新的 Projection。

### 4.3 SSE 而不是 WebSocket

Run 的主要实时需求是服务器把新 Event 推给浏览器，交互命令仍然通过普通 POST。SSE 原生支持浏览器 `EventSource`，FastAPI 当前也提供事件流、`Last-Event-ID` 恢复和 keep-alive 支持。[FastAPI SSE 文档](https://fastapi.tiangolo.com/tutorial/server-sent-events/)

因此：

```text
POST /resume              -> 改变 Run
GET  /events/stream       -> 接收新 Event
Last-Event-ID             -> 断线后继续读取
```

只有未来出现多人实时协同编辑、双向终端控制或高频交互时，才考虑 WebSocket。

## 5. 前端 v1 形态：不是聊天页，而是 Run Workspace

### 5.1 四个核心工作面

```text
Case Intake
  输入用户资料、目标、约束和数据版本

Run Workspace
  当前阶段、事件时间线、工具调用、错误、预算、暂停状态

Evidence / Decision Review
  Claim、Evidence、来源、风险、冲突、人工动作

Delivery Preview
  allowed / internal_only / blocked、缺失项、审核人和版本
```

旧的公开 Demo 和报告预览继续保留，但放在 `legacy-demo` 路由下，不能继续作为新 Harness 的状态来源。

### 5.2 前端状态边界

```text
Server State：Case、Run Projection、Event、Evidence、Artifact
             从 API/SSE 获取

UI State：当前 Tab、筛选器、展开项、草稿、确认弹窗
          只保留在浏览器
```

前端不能自行推断：

- Run 是否完成。
- Evidence 是否准入。
- 是否允许交付。
- 下一步应该执行什么。

这些都由后端 Projection 和 GateResult 决定。

### 5.3 前端建议目录

```text
frontend/src/
  app/
    router.tsx
    providers.tsx
  api/
    generated.ts
    client.ts
    events.ts
  features/
    cases/
    runs/
    evidence-review/
    recommendation-review/
    delivery/
    scenarios/
  components/
    RunTimeline/
    EvidenceCard/
    GateBadge/
    HumanTaskPanel/
    ArtifactViewer/
  legacy/
    demos/
  types/
```

当前 `App.tsx`、`PathFinderReportTemplate.tsx` 和多个大型面板不要求一次性删除；先把新工作面放进 `features/`，逐步把旧页面改成消费 v1 API。

## 6. API 与前端契约如何维护

推荐流程：

```text
Pydantic Schema
  -> FastAPI OpenAPI
  -> generated TypeScript types
  -> typed API client
  -> React features
```

前端显示的 `RunStatus`、`GateStatus`、`EvidenceStatus`、`ArtifactType` 必须由后端 Schema 生成或校验，不允许两边各写一份字符串枚举。

每次 Schema 变化必须：

1. 更新 Backend contract test。
2. 重新生成 TypeScript 类型。
3. 跑 Frontend typecheck/build。
4. 跑一个 Golden Scenario 到 Run Timeline。

## 7. 部署形态

### 本地开发

```text
npm run dev              # Vite
uv run pathfinder-api    # FastAPI
uv run pathfinder-worker # Worker
SQLite                   # local state
```

### 内部 v1 部署

```text
Docker Compose
  web       Vite production assets / static server
  api       FastAPI
  worker    Python Runtime Worker
  postgres  Case/Run/Event/Task store
  artifacts local volume or object storage
```

如果需要同源部署，也可以让 FastAPI 直接托管 Vite build 产物，但这只是部署方式，不应让 UI 和 Runtime 重新耦合。

### 不做的部署复杂度

- 不先做 Kubernetes。
- 不先做微服务拆分。
- 不先接消息总线。
- 不让浏览器直接连接 LLM Provider。
- 不把 API Key 放到前端。
- 不把 Worker 运行状态只放在内存。

## 8. 技术选择的最终答案

### 推荐方案

```text
Frontend：React 19 + TypeScript + Vite + React Router
           OpenAPI generated types + SSE + feature modules

Backend： Python 3.11+ + FastAPI + Pydantic
          API Service + Worker Service

Runtime： 自建 pathfinder_harness Python package
         Run/Event/Reducer/Tool/Gate/Checkpoint/Replay

Store：   SQLite local / PostgreSQL shared deployment
         Artifact Bundle on filesystem/object storage

LLM：     existing provider factory -> ModelAdapter

Legacy：  LangGraph only behind LegacyFlowAdapter
```

### 暂不选择

| 方案 | 现在不选的原因 |
| --- | --- |
| Next.js 全栈 | 会新增 Node 后端和双状态边界，不能解决 Runtime 问题 |
| LangGraph Server 作为核心 | 会继续把 Harness 的状态和控制权交给原框架 |
| Temporal | 能力强，但 v1 首先要验证我们自己的事件和 Stage 语义；后续可加 Adapter |
| Celery/Redis | 当前并发规模和后台任务需求还不足以证明这套运维复杂度 |
| WebSocket | v1 主要是单向 Event 推送，SSE 更直接、可恢复 |
| GraphQL | 当前资源边界清晰，REST + OpenAPI 更容易让 PM 和新模型理解 |
| OpenAI/Anthropic Agent SDK 直接做 Runtime | 可作为 Model/Tool Adapter，但不能替代我们的 Case、Evidence 和 Gate |

## 9. 实施顺序

### 后端先行，但不是只做后端

推荐每个垂直切片都同时完成：

```text
Schema -> API -> Worker -> Event -> Projection -> Frontend Review -> Test
```

第一条切片：

```text
创建 Case
  -> 创建 Run
  -> Worker 执行 Fake/Research Stage
  -> 追加 Event
  -> SSE 推送 Timeline
  -> 产生 HumanTask
  -> 前端响应
  -> Worker Resume
  -> Evidence Review
```

这样从第一周开始验证的是完整 Harness，而不是先写一个未来还要重做的后端平台。

### 第一批文件边界

```text
backend/src/pathfinder_harness/
  contracts.py
  events.py
  store.py
  reducer.py
  runtime.py
  tools.py
  gates.py
  flows/evidence.py
  adapters/legacy_langgraph.py

backend/src/pathfinder_api/
  routes/cases.py
  routes/runs.py
  routes/events.py
  routes/human_tasks.py

backend/src/pathfinder_worker/
  main.py
  dispatcher.py

frontend/src/features/
  cases/
  runs/
  evidence-review/
```

## 10. 最终判断

PathFinder 需要前后端，但不需要为了 Harness 重新选择一整套新技术栈。

真正需要重构的是边界：

```text
React/Vite 负责观察和操作
FastAPI 负责命令和查询
Worker 负责执行
Store 负责事实和恢复
Harness Runtime 负责控制
Domain Core 负责判断和证据
```

这个选择既保留当前项目已经投入的前后端资产，也把 Google Demo 遗留下来的“请求直接驱动整张图”改成真正适合 v1 的 Agent Harness 运行方式。

