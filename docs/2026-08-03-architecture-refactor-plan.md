# PathFinder 架构现状与 Agent Harness 重构方案

日期：2026-08-03  
用途：明确当前系统的真实结构、重构边界，以及明年自建 Agent Harness 的迁移顺序。  
当前状态：设计与架构审计文档；本轮不改业务代码。

## 一、结论先行

PathFinder 现在不是“做坏了的 LangGraph 项目”，而是一个已经长出多个产品方向、但还没有完成边界收敛的研究型原型。当前有三条线同时存在：

```text
旧主线：高考志愿量化推荐 + LangGraph 多智能体调度
新主线：Evidence Autopilot + Opportunity Radar + 内部审核交付
研究线：回测、RL、偏好数据、机会发现脚本和各种实验产物
```

真正需要重构的不是某个节点，而是**系统的中心对象**：

- 现在的中心对象是 `SupervisorState` 和 LangGraph；
- 明年应该把中心对象换成 `Case + Run + Evidence + Claim + Gate`；
- 模型、Agent、LangGraph 都降级为可替换执行组件。

目标架构不是“更多 Agent”，而是一个**以案例为单位、以证据为边界、以运行记录为记忆、以评测晋级为进化机制**的 Agent Harness。

## 二、当前架构到底是什么

### 2.1 实际运行链路

当前默认的高考分析链路是：

```text
React/Vite
  -> FastAPI /api/analyze
     -> QueryRequest / explicit profile
        -> SupervisorState
           -> LangGraph Supervisor
              -> Router
              -> Profiling
              -> Game / quantitative recommendation
              -> Risk / Opportunity / Evidence advisors
              -> Deliberation coordinator
              -> Report
              -> Critic
              -> retry / reroute / stop
```

主入口在 [`backend/src/main.py`](../backend/src/main.py)。图在 [`backend/src/graph/dual_loop_supervisor.py`](../backend/src/graph/dual_loop_supervisor.py)。状态在 [`backend/src/models/state.py`](../backend/src/models/state.py)。

### 2.2 当前代码分层

| 层 | 当前目录 | 作用 | 判断 |
| --- | --- | --- | --- |
| API | `backend/src/main.py`、`evidence_autopilot_api.py` | 请求校验、图调用、交付预检、统计和响应序列化 | 功能完整，但入口过重 |
| 编排 | `backend/src/graph/`、`backend/src/agents/` | Router、Supervisor、任务 Agent、并行评审和回退 | 可运行，但和领域逻辑耦合 |
| 状态/协议 | `backend/src/models/`、`utils/agent_bus.py` | 共享状态、Agent 消息、记忆和审计信息 | 有类型意识，但状态过宽 |
| 量化推荐 | `backend/src/engines/`、`recommendation/` | 录取数据、概率、策略标签、组合和机会信号 | 资产最深，但边界分散 |
| 证据交付 | `backend/src/evidence_autopilot_api.py`、`evaluation/delivery_*` | 证据任务、审查、附件、脱敏、交付门 | 当前最有产品价值的主线 |
| 评测/RL | `backend/src/evaluation/`、`rl/`、`scripts/` | 回测、轨迹、偏好、奖励模型、GRPO | 入口很多，真实收益尚未闭合 |
| 前端 | `frontend/src/App.tsx`、`components/`、`lib/` | Demo、分析结果、证据工作台、内部交付预览 | 展示能力强，但页面边界重叠 |
| 数据/文档 | `data/`、`backend/data/`、`docs/`、`logs/` | 快照、fixture、实验和项目历史 | 价值高，但当前 source of truth 不够单一 |

### 2.3 当前最重要的资产

这些不应该在重构中丢掉：

1. 量化推荐不是让 LLM 凭空生成学校名单，而是有历史录取数据、位次、招生计划、概率和组合风险。
2. Agent 之间已经有 typed message、vote、critique、summary 和 protocol violation，而不是纯 Prompt 串联。
3. Evidence Autopilot 已经有任务、证据卡、来源、摘录、捕获时间、审核动作和覆盖门。
4. Real Case v0 已经把公开证据、人工捕获、审查、内部报告和客户交付阻断串起来。
5. 交付包、counselor decision、attachment/redaction gate 和 portfolio audit 已经形成了真实的治理资产。
6. 现有 smoke tests 很多，说明项目有不错的行为契约基础。

## 三、当前架构的主要问题

### 3.1 两个中心同时存在

旧系统的中心是 `SupervisorState -> LangGraph -> report`；新系统的中心是 `Evidence Autopilot -> reviewed evidence -> counselor decision -> delivery gate`。两者都能称为“主线”，但它们的状态、入口、产物和边界没有统一成一个案例协议。

结果是：

- 新成员不知道先看推荐系统还是 Evidence Autopilot；
- 前端既像公开 Demo，又像内部审查控制台；
- 文档有多份“当前架构”，但没有唯一的当前入口；
- 一部分结果仍然以 `report` 为中心，另一部分已经以 `evidence/gate` 为中心。

### 3.2 `SupervisorState` 过宽

[`backend/src/models/state.py`](../backend/src/models/state.py) 同时承载：

- 用户画像和量化矩阵；
- 搜索查询、网页结果和研究卡；
- PDF、多模态和健康限制；
- Agent 消息、私有记忆和 deliberation；
- retry、next action、奖励和 RL trace；
- 人工审批、调试日志和循环计数。

这让每一个节点都容易“顺手”读写别的领域。状态虽然 typed，但并没有真正形成 bounded context。未来的 `CaseState` 应只保存案例事实和当前运行引用；运行控制、事件、评测和交付状态应该分开。

### 3.3 `game_agent.py` 已经是 God Object

[`backend/src/agents/game_agent.py`](../backend/src/agents/game_agent.py) 当前超过 1000 行，并直接组合加载器、量化引擎、Monte Carlo、概率校准、策略覆盖、专业选择、套利信号、计划变化、研究证据和审计。它已经不是一个 Agent，而是一个**推荐应用服务 + 多个领域算法 + Agent 节点**的混合体。

重构时不能把它简单改名为 `recommendation_agent`。应该拆成：

```text
ProfileNormalizer
CandidateRetriever
AdmissionProbabilityModel
ConstraintChecker
PortfolioBuilder
OpportunityScorer
RecommendationAudit
```

LLM Agent 只负责调用这些能力、解释结果和提出补充问题。

### 3.4 API 入口过重

[`backend/src/main.py`](../backend/src/main.py) 目前同时负责 Pydantic 请求模型、CORS、安全头、限流、状态初始化、图执行、交付 bundle、portfolio audit、静态前端挂载和统计接口。这样做适合快速原型，但不适合下一位产品经理或工程师快速理解。

目标是把它缩成薄适配层：

```text
api route -> application service -> domain flow -> adapter
```

API 不应该知道 SupervisorState 的所有字段，也不应该知道具体 LangGraph 节点。

### 3.5 前端是多个工作台拼在一个入口

`App.tsx` 同时承载首页、公开演示、分析表单、进度状态、报告、交付预检、案例 Demo 和内部交付审查。`PathFinderReportTemplate.tsx`、`InternalDeliveryReview.tsx`、`GameMatrixView.tsx` 等文件很大，说明前端已经超过单页组件的舒适边界。

目标不是马上重写 UI，而是把用户工作流拆成四个明确表面：

1. **Case Intake**：创建或载入案例；
2. **Run Workspace**：查看运行状态、工具调用、证据缺口和失败原因；
3. **Review Workspace**：审核证据、冲突、反证和决策；
4. **Delivery Preview**：只展示允许当前角色看到的产物。

### 3.6 RL 代码和产品主线距离太近

项目里已有 rollout、pairwise、reward model、ranker、LLM supervisor 和 GRPO 入口，但 README 和状态文档也承认当前多为小样本 sanity check。它们应被视为“可插拔策略实验”，不能成为默认运行时的隐式依赖。

今后的规则：

- 默认策略必须是 deterministic/heuristic baseline；
- learned policy 只能作为 candidate 或 reranker；
- 所有 learned policy 必须经过固定案例回放和 promotion gate；
- 训练产物不进入源代码和默认配置；
- 不把训练管线跑通写成线上收益。

### 3.7 文档、数据和代码的身份混在一起

当前同时存在架构指南、状态总览、治理状态、项目收尾、handoff、superpowers spec、实验报告和竞品调研。它们各自有价值，但没有明确：

- 哪个是当前产品定义；
- 哪个是历史记录；
- 哪个是未完成设计；
- 哪个是研究 run；
- 哪个是可交付能力。

重构前先做信息架构，比先搬目录更重要。

## 四、目标架构：Case-Centric Agent Harness

### 4.1 目标图

```text
                    ┌────────────────────┐
                    │ Product Surfaces   │
                    │ intake / run /     │
                    │ review / delivery  │
                    └─────────┬──────────┘
                              │
                    ┌─────────▼──────────┐
                    │ Application Flows  │
                    │ opportunity audit  │
                    │ recommendation     │
                    │ replay / evaluation│
                    └─────────┬──────────┘
                              │
        ┌─────────────────────▼─────────────────────┐
        │ Self-built Runtime                         │
        │ bounded loop / state / events / pause      │
        │ retry / timeout / permissions / resume     │
        └───────┬───────────────┬────────────────────┘
                │               │
     ┌──────────▼──────┐  ┌─────▼──────────────────┐
     │ Model Adapter    │  │ Tool Registry          │
     │ Qwen/local/API   │  │ schema/source/scope    │
     └──────────┬──────┘  │ cost/quality/version    │
                │         └─────┬──────────────────┘
                └───────────────┼──────────────────┐
                                │                  │
                    ┌───────────▼─────┐  ┌────────▼─────────┐
                    │ Domain Services │  │ Evidence Ledger  │
                    │ quant/rules     │  │ cards/claims     │
                    │ candidates      │  │ provenance/gates │
                    └───────────┬─────┘  └────────┬─────────┘
                                │                  │
                    ┌───────────▼──────────────────▼──────┐
                    │ Evaluation and Promotion            │
                    │ replay / rubric / regression / gate │
                    └─────────────────────────────────────┘
```

### 4.2 建议的代码边界

采用 strangler migration，不做一次性目录大搬家。先新增一个稳定命名空间，逐步把旧代码包进去：

```text
backend/src/pathfinder/
  domain/
    case.py              # CaseManifest, profile, constraints
    evidence.py          # EvidenceCard, Claim, SourceRef
    decision.py          # Candidate, Plan, GateDecision
    run.py               # RunManifest, RunEvent, RunStatus
  runtime/
    engine.py            # bounded execution loop
    state_store.py       # checkpoint/resume
    event_log.py         # append-only trace
    policies.py          # retry/stop/pause/permission
  tools/
    protocol.py          # ToolSpec, ToolResult
    registry.py
    adapters/
  flows/
    evidence_case.py     # first migrated flow
    recommendation.py
    replay.py
  evaluation/
    deterministic.py
    rubric.py
    promotion.py
  adapters/
    legacy_langgraph.py
    llm.py
    official_sources.py
  api/
    routes.py
    schemas.py
```

旧目录先保留。`legacy_langgraph.py` 把当前 `supervisor_graph.invoke()` 包装成一个 `Executor`，让新 Runtime 可以先调用旧图，再把证据流迁移出来。

### 4.3 五个核心协议

明年不先设计 Agent 数量，而先冻结这五个协议：

1. **CaseManifest**：谁的案例、目标任务、输入字段、数据范围和隐私等级。
2. **ToolSpec/ToolResult**：工具能做什么、适用什么条件、返回什么、来源和版本是什么。
3. **EvidenceCard**：一条证据支持什么 claim，来自哪里，何时捕获，是否有反证。
4. **RunEvent**：模型调用、工具调用、检查、人工暂停、错误和恢复都变成事件。
5. **GateDecision/PromotionDecision**：为什么允许、阻断、退回或晋级。

如果这五个协议稳定，未来换模型、换编排实现、换前端都不会再次重写整个项目。

## 五、重构迁移顺序

### Phase 0：冻结与交接（现在）

- 冻结当前默认 LangGraph 行为和现有 demo；
- 把当前主线写成唯一 `CURRENT_STATE`；
- 标记 legacy、research、product、fixture、generated 五类文件；
- 不再增加新的 Agent 节点和顶层脚本；
- 保留 `client_delivery.allowed=false` 的当前边界。

### Phase 1：先抽协议，不动执行

先在旧系统旁边新增 domain schemas 和运行产物，不改变推荐逻辑。将一次已有运行包装成：

```text
manifest.json
trace.jsonl
evidence.json
evaluation.json
promotion.json
```

这一阶段的成功标准是：同一 fixture 可以在旧图上重复运行，并产生结构一致的 bundle。

### Phase 2：迁移 Evidence Autopilot

这是第一条迁移线，因为它已经有最清晰的证据和交付边界：

```text
case intake
 -> evidence tasks
 -> reviewed evidence ledger
 -> counter-evidence
 -> counselor decision
 -> internal delivery preview
```

把现有 `backend/src/evidence_autopilot_api.py`、`reviewed_evidence_store.py`、`evaluation/delivery_bundle.py` 的能力接到新协议上。不要再建第二套 evidence ledger。

### Phase 3：拆推荐核心

从 `game_agent.py` 抽出纯函数或 application services，按以下顺序迁移：

1. data vintage / profile normalization；
2. candidate retrieval；
3. probability and calibration；
4. hard constraints；
5. portfolio construction；
6. opportunity signals；
7. explanation and report adapter。

每迁移一层，就用现有 smoke tests 和冻结 fixture 做差分，不允许一边迁移一边改业务含义。

### Phase 4：把旧图变成适配器

当 Evidence Autopilot 和一个推荐回放流都能在新 Runtime 运行后，LangGraph 图不再是系统入口，而变成：

```text
LegacyGraphExecutor : Executor
```

它可以继续工作，但不再定义 domain state、evidence state 或 promotion state。

### Phase 5：前后端工作台收敛

前端按照 case/run/review/delivery 四个 surface 拆分路由；后端 API 只提供：

```text
case creation / run start / run events / evidence review
gate decision / artifact download / replay comparison
```

原有公开 Demo 保留为只读入口，不与内部交付工作台混在同一个默认页面。

## 六、明确暂时不做的事

- 不一次性删除 LangGraph；
- 不重新发明一套多 Agent 消息总线；
- 不把所有 `backend/src/` 移到新目录；
- 不为了“干净”删除历史实验和旧文档；
- 不先做全新 UI；
- 不先训练新的 supervisor；
- 不把高考志愿推荐扩展到全国实时产品；
- 不在没有真实 outcome 数据时追求“更准”的产品叙述。

## 七、最终架构判定标准

重构完成的标志不是目录看起来漂亮，而是以下问题能在 5 分钟内回答：

1. 当前运行的案例是什么？
2. 当前使用了哪个模型、哪个工具和哪个数据版本？
3. 每个重要结论引用了哪些证据？
4. 哪个检查器允许或阻断了它？
5. 当前结果是 candidate、reviewable 还是 delivery allowed？
6. 下一版为什么比上一版更好？对应哪组 replay/eval 证据？

这六个问题能被稳定回答时，PathFinder 才真正从“有很多 Agent 的研究原型”变成“能跟随模型进化的 Agent Harness”。
