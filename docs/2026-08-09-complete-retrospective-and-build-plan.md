# GaokaoAgent / PathFinder 完整复盘与完整构建方案

日期：2026-08-09

## 0. 总判断

我们现在不是从零开始，也不是已经完成了一个可以直接交付家庭使用的高考产品。准确判断是：

```text
已有成熟的领域量化资产
+ 已有 Evidence Autopilot 和人工审核边界
+ 已有 Legacy 多 Agent / LangGraph 主链
+ 已有 test-green 的 Harness 控制面
---------------------------------------
尚未完成：把这些资产接成一个统一、可版本化、可回放、可评估、可提升的系统
```

因此完整构建的目标不是“再增加 Agent”，而是把已有能力重新组织成：

```text
GaokaoAgent 产品层
  -> 高考领域应用流
  -> 量化决策与因子层
  -> Evidence / Claim / Review 层
  -> 通用 Harness Kernel
  -> Provider / MCP / Skills / Legacy Adapter
```

产品名仍然是 `GaokaoAgent`，`PathFinder` 是仓库和内部项目名，`Agent Harness` 是实现方向，不是第二个产品。

## 1. 不可改变的问题锚点

### 1.1 真正要解决的问题

在高考这种高风险、长周期、多约束、证据不完整的任务中，系统需要帮助人完成：

```text
输入约束和目标
  -> 生成候选
  -> 计算录取与专业分配风险
  -> 发现相对价值和市场错配机会
  -> 补齐外部证据和反证
  -> 形成可审查的 Decision
  -> 在必要时暂停并请求人工
  -> 让新版本能够与旧版本 Replay 比较
```

最终产品价值不是“模型回答得更像专家”，而是：

- 哪个候选为什么进入组合；
- 哪个候选为什么被排除；
- 结论依赖什么数据、因子和证据；
- 哪些风险仍然没有被解决；
- 人工下一步需要审核什么；
- 新版策略是否真的比旧版更好。

### 1.2 明确非目标

- 当前不宣称家庭可以直接使用；
- 不宣称已经提高 2026 年真实录取结果；
- 不把 fixture、Mock、Replay、UI 或 provider smoke 当成招生效果证据；
- 不让 LLM 绕过规则、Evidence 或人工 Gate；
- 不用一个总分掩盖录取概率、组内专业分配和家庭偏好之间的冲突；
- 不先训练黑盒 RL，再反过来寻找它学到了什么。

### 1.3 证据等级

| 等级 | 证明内容 | 当前状态 |
| --- | --- | --- |
| L0 | 代码、合同、单元测试 | 已有，backend 全量最近为 `525 passed` |
| L1 | Runtime、Worker、事件、暂停恢复、Replay | 已有 Harness 垂直闭环 |
| L2 | 结构化历史数据上的 backtest、calibration、ablation | 已有，但样本和覆盖仍需扩大 |
| L3 | 当前官方数据、专家审核、真实案例闭环 | 部分具备，尚未完成 |
| L4 | 真实家庭使用安全性 | 未证明 |
| L5 | 真实录取或就业结果提升 | 未证明 |

## 2. 历史资产复盘

### 2.1 原始高考推荐与量化主链

旧主链已经包含：

```text
Router
  -> Profiling
  -> Game / Recommendation
  -> Risk Guardian + Opportunity Advocate + Evidence Guardian
  -> Coordinator
  -> Research / Report
  -> Critic
  -> Retry / Reroute / Stop
```

它的核心价值不在 LangGraph，而在其中已经沉淀的领域逻辑：

- 历史招生数据和招生计划；
- 分数到位次转换；
- 录取概率和 Monte Carlo；
- 冲、稳、保与组合构造；
- 专业效用、学校价值、城市偏好和成本约束；
- 黑名单、尾部调剂、滑档和浪费分数风险；
- Opportunity Radar 和相对价值发现；
- Research、Critic 和人工审核边界。

LangGraph 应继续作为 `LegacyGraphExecutor`，不能继续作为领域事实和证据状态的唯一承载物。

### 2.2 量化决策与因子资产

现有量化层可以分成六组。

#### A. 录取可行性因子

- `admission_prob`
- `rank_buffer`
- `rank_buffer_score`
- `history_stability_score`
- `trend_score`
- `quota_stability_score`
- `data_confidence_score`
- `uncertainty_width`
- `deterministic_risk_band`

#### B. 组内专业分配因子

- `front_major_quota_share`
- `front_major_hit_prob`
- `major_utility_mean`
- `major_utility_min`
- `major_utility_dispersion`
- `tail_assignment_risk`
- `worst_case_major`
- `is_blacklist_risk`

#### C. 个性化价值与牺牲因子

- 学校层次和品牌；
- 专业质量和就业效用；
- 城市和地域偏好；
- 学费、校园、培养路径；
- 调剂容忍度；
- 就业不确定性容忍度；
- 后悔敏感度和家庭硬约束。

#### D. 市场错配与 Opportunity Radar 因子

- 冷门专业折价；
- 学费过滤；
- 校区或异地折价；
- 专业组重组；
- 历史高线锚定误导；
- 独立专业锚定折价；
- 配额扩张；
- 低关注度；
- 舆情冲击；
- 反弹风险；
- Evidence strength。

#### E. 组合与策略因子

- safe anchor 数量；
- 冲、稳、保覆盖；
- first-hit index；
- prefix 风险；
- portfolio probability；
- tail regret；
- Pareto 支配关系；
- candidate pool 和 opportunity pool。

#### F. 证据与数据质量因子

- 数据年份和 `data_vintage`；
- 来源类型；
- 截止日期；
- 数据覆盖率；
- 证据置信度；
- 预测可用性；
- 反证是否检查；
- 缺失字段和冲突字段。

### 2.3 之前量化实验告诉我们的事情

已有 2025 frozen backtest 和 73-case opportunity run 提供了重要的负面与正面证据：

- 只用 admission probability 会增加尾部调剂风险；
- 只用 arbitrage score 会找到机会，但容易牺牲组内专业安全；
- `front_major_boost` 在现有 73-case 结果中保持 `64.4%` group success，同时将 preferred-major hit 从 `13.7%` 提高到 `28.8%`；
- 这说明下一步不是继续最大化一个总分，而是优化组内理想专业命中，并对滑档、尾部调剂和家庭牺牲设置硬约束；
- 旧的 23-case 结果中，`no_tradeoff_policy` 在 preferred major 和 utility 上表现更高，这说明当前 tradeoff policy 可能过度惩罚偏好型候选，必须继续做切片分析，不能自动 Promotion。

这些结果支持研究方向，但不支持“真实录取效果已经提升”的产品结论。

### 2.4 Evidence Autopilot 与 Opportunity Radar

Evidence Autopilot 是当前产品资产中最接近真实价值的一条线：

```text
Opportunity Candidate
  -> Evidence Task
  -> Source / Capture / Review
  -> Counter-evidence
  -> Claim
  -> Counselor Decision
  -> Internal Delivery Review
```

Opportunity Radar 不能只输出“推荐机会”，还必须回答：

- 机会机制是什么；
- 为什么市场可能低估；
- 学生为什么能承受这个折损；
- 可能错在哪里；
- 哪个证据仍然缺失；
- 是否可以进入组合；
- 是否允许对外交付。

当前 `client_delivery.allowed=false`，内部研究和审核可以继续，但不能把内部草稿当成家庭交付。

### 2.5 已构建的 Harness

当前 `backend/src/pathfinder_harness/` 已有：

- Case / Run / RunEvent / Artifact / Evidence / Claim / Decision / Gate；
- SQLite persistence、WAL、MessageBus；
- Worker、lease、attempt、heartbeat、checkpoint、retry、cancel；
- REST、SSE、WebSocket channel；
- Agent Loop、Provider Router、MCP、Skills；
- Permission、Hooks、Sandbox、SSRF、Memory、Automation；
- HumanTask、Pause/Resume、Projection、Replay；
- Legacy LangGraph Adapter；
- Gaokao Pipeline 和 Recommendation Flow。

最近的 Flow Registry 切片已经让 Runtime 的 flow 选择和 checkpoint 恢复可注入，但这只是控制路径解耦，不等于 kernel/domain 已完全拆开。

## 3. 当前真实状态矩阵

| 能力 | 当前状态 | 主要问题 |
| --- | --- | --- |
| 量化核心 | 已有大量代码 | 套在旧主链，尚未完全成为 Harness 原生合同 |
| QuantScorecard | 已接入新 RecommendationFlow | 更丰富的 Arbitrage / Market Evidence 尚未完整接入 |
| Opportunity Radar | 已有模型、证据卡和回测 | 外部舆情、就业、官方质量证据仍不充分 |
| Evidence Autopilot | 已有任务、附件、审核和交付边界 | 需要与 QuantDecision 和 Run Replay 统一 |
| Legacy Multi-Agent | 可运行、可作为 Adapter | 领域状态仍有 SupervisorState 耦合 |
| Harness Kernel | backend test-green | frontend workbench 与多进程升级验收未闭合 |
| Agent Loop | 已有 Nanobot-style 能力 | 需要更多真实 session/tool/artifact workflow 验收 |
| RL / Alignment | 有 rollout、ranker、reward、GRPO 入口 | 缺真实分布、统一 benchmark 和稳定收益证明 |
| 数据 | 2021-2024 历史、2025 计划和部分实际标签 | 2026 当前数据、来源版本和专家标签不足 |
| 产品交付 | 内部研究、回顾和审核可做 | 家庭交付和真实录取效果未开放 |

## 4. 目标架构

```mermaid
flowchart TB
    UI["GaokaoAgent 产品表面"] --> FLOW["Application Flows"]

    subgraph SURFACES["Product Surfaces"]
        INTAKE["Case Intake"]
        QUANTLAB["Quant / Factor Lab"]
        EVIDENCEUI["Evidence Autopilot"]
        REVIEWUI["Review / Delivery"]
        REPLAYUI["Replay / Compare"]
    end

    subgraph FLOWS["Application Flows"]
        CASEFLOW["Case Intake Flow"]
        QUANTFLOW["Quant Recommendation Flow"]
        RESEARCHFLOW["Research / Evidence Flow"]
        AUDITFLOW["Retrospective Audit Flow"]
        REPLAYFLOW["Replay / Evaluation Flow"]
    end

    subgraph DOMAIN["Gaokao Domain Intelligence"]
        DATA["Data Vintage / Rules"]
        FACTORS["Factor Registry / Observations"]
        ADMISSION["Group Admission Model"]
        ASSIGNMENT["Major Assignment Model"]
        OPPORTUNITY["Arbitrage / Opportunity Radar"]
        POLICY["Decision Policy / Portfolio"]
    end

    subgraph EVIDENCE["Evidence and Review"]
        SOURCE["Source / Capture"]
        CARD["EvidenceCard"]
        CLAIM["Claim / Counter-evidence"]
        HUMAN["Human Review / Delivery Gate"]
    end

    subgraph KERNEL["Generic Harness Kernel"]
        RUN["Case / Run / State"]
        EVENTS["Event Log / Projection / Replay"]
        WORKER["Worker / Lease / Retry / Checkpoint"]
        AGENT["Agent Loop / Task / Context"]
        TOOLS["Tools / Permission / Hooks / MCP / Skills"]
        MEMORY["Memory / Automation / Channels"]
    end

    subgraph ADAPTERS["Adapters"]
        LEGACY["Legacy LangGraph Executor"]
        PROVIDER["Model / Provider Adapter"]
        EXT["Official / Search / Data Provider"]
    end

    SURFACES --> FLOWS
    FLOWS --> DOMAIN
    FLOWS --> EVIDENCE
    FLOWS --> KERNEL
    DOMAIN --> EVIDENCE
    DOMAIN --> KERNEL
    EVIDENCE --> KERNEL
    KERNEL --> ADAPTERS
    LEGACY -. transitional .-> FLOWS
    EXT --> SOURCE
    PROVIDER --> AGENT
```

### 4.1 通用 Kernel 的边界

Kernel 负责：

- 运行状态、顺序、重试、超时、预算、权限和人工暂停；
- Agent action、Tool call、Task、Context、Memory；
- 事件事实、投影、Replay 和基础 Evaluation；
- Provider、MCP、Skills、Channel、Sandbox 等适配器。

Kernel 不负责：

- 高考分数线解释；
- 专业组推荐；
- arbitrage score 的业务含义；
- 哪个城市或专业更适合某个家庭；
- 是否允许最终家庭交付。

### 4.2 高考领域层的边界

领域层负责：

- admissions data、招生计划、政策版本和规则；
- FactorDefinition、FactorObservation 和 QuantScorecard；
- group admission、major assignment、arbitrage 和 portfolio；
- EvidenceCard、Claim、Decision、Gate 的高考语义；
- counselor review 和 delivery boundary。

## 5. 目标数据与合同

### 5.1 FactorDefinition

每个因子必须记录：

```text
factor_id
factor_version
name
family
direction
formula_or_rule
input_fields
normalization
missing_policy
data_vintage
as_of
source_refs
prediction_eligible
```

### 5.2 FactorObservation

```text
case_id
candidate_id
factor_id
value
raw_value
confidence
coverage
evidence_refs
computed_at
```

### 5.3 QuantDecision

```text
candidate_id
group_admission_prob
front_major_hit_prob
quant_score
arbitrage_score
relative_lift
sacrifice_cost
tail_assignment_risk
rebound_risk
factor_contributions
uncertainty
strategy_role
policy_version
```

### 5.4 PortfolioDecision

```text
selected_candidates
safe_anchor_count
strategy_mix
constraints_checked
rejected_candidates
decision_trace_refs
gate_status
human_review_required
```

### 5.5 EvidenceCard

必须有：

- source type、source id、source version；
- capture date、cutoff date、effective date；
- claim、value、confidence；
- usable_for_prediction；
- supporting and counter-evidence；
- reviewer status。

LLM 生成的文字只能先成为候选 EvidenceCard，不能直接成为 admitted Evidence。

## 6. 完整构建工作包

### WP0：基线冻结与资产清点

目标：消除旧主链、新 Harness、量化实验和产品 Demo 之间的歧义。

执行内容：

- 建立 canonical module map；
- 给文件标记 `domain`、`kernel`、`adapter`、`evaluation`、`legacy`、`product`；
- 固定 `data_vintage`、source manifest 和实验 artifact manifest；
- 保留当前 dirty worktree，不做 reset 或批量删除；
- 建立 Scenario Registry。

第一批 Frozen Scenarios：

1. `real_case_v0`：证据充分，完成完整事件链；
2. `blocked_evidence_v0`：证据缺失，必须 HumanTask；
3. `historical_replay_v0`：比较两个策略版本；
4. `quant_decision_v0`：量化因子、机会和组合闭环；
5. `opportunity_case_v0`：存在可解释机会，但要求反证；
6. `delivery_blocked_v0`：内部可审查但禁止对外交付。

出口标准：每个 Scenario 都有 input contract、required evidence、blockers、allowed artifacts、success metric 和 claim boundary。

### WP1：Harness Kernel 完整化

目标：让 Runtime 成为通用执行底座。

执行内容：

- `kernel/contracts.py`：Agent、Task、Tool、Permission、Context、Memory、Event、Checkpoint；
- `FlowRegistry` 从 Runtime 中继续外移到 composition root；
- `Case / Run / Event / Artifact` 统一持久化和版本；
- 增加 `FACTOR_COMPUTED`、`POLICY_EVALUATED`、`EVIDENCE_LINKED`、`PROMOTION_CANDIDATE` 等事件；
- 完善 restart、multi-process、upgrade migration、lease recovery；
- 保持 Legacy Graph 只实现 Executor Adapter。

出口标准：单独 Worker、重启、重复投递、异常恢复和 Replay 均能复现同一 Decision trace。

### WP2：量化决策原生化

目标：不重写已有数学模型，而是把已有量化资产接入 Harness 原生合同。

执行顺序：

1. 建立 `domains/gaokao/quant/`；
2. 包装现有 `QuantScorecard`；
3. 包装 `ArbitrageScore` 和 `MarketEvidence`；
4. 明确 Layer 1 group admission 与 Layer 2 major assignment；
5. 建立 `QuantDecision` 和 `PortfolioDecision`；
6. 将每个 factor contribution 写入 Event 和 Artifact；
7. 将 Pareto、prefix、safe anchor 和 risk budget 变成显式 Policy；
8. 在 RecommendationFlow 中以 Adapter 方式接入，保留旧链路回归。

出口标准：同一个 quant case 可以在 Legacy 路径和 native 路径执行，并能对比两者的 factor、Decision、Gate 和 Replay 差异。

### WP3：因子挖掘与研究闭环

目标：让“挖掘因子”成为可验证的研究过程，而不是在 Prompt 中堆概念。

固定循环：

```text
factor hypothesis
  -> data / evidence mapping
  -> no-leakage temporal computation
  -> frozen backtest
  -> calibration
  -> ablation
  -> critical slice audit
  -> failure mining
  -> shadow promotion
```

研究 Agent 可以：

- 发现专业组重组、历史锚定、低关注度等候选机制；
- 检索官方计划、章程、专业介绍和外部证据；
- 生成 EvidenceCard 和反证清单。

研究 Agent 不能：

- 直接修改 admission probability；
- 直接修改线上权重；
- 把没有来源的价值判断写成事实；
- 跳过 holdout、ablation 和 Promotion Gate。

出口标准：每个被提升的因子都有 `factor_version`、数据时间边界、公式、证据、覆盖率、校准结果和失败样本。

### WP4：Evidence Autopilot 原生接入

目标：将研究证据、量化候选和人工审核放进同一条 Run 链。

执行内容：

- source registry 和 data freshness；
- EvidenceCard candidate/reviewed/admitted/rejected 生命周期；
- supporting evidence 和 counter-evidence；
- claim coverage、source scope、evidence freshness；
- P0 blocker、review task 和 counselor decision；
- evidence 对 quant factor 的支持关系；
- 证据不足时输出 reviewable/block，不输出伪确定性推荐。

出口标准：一个 Opportunity Candidate 能完整回溯到 EvidenceCard、Claim、QuantDecision、Gate 和人工下一步。

### WP5：Native Gaokao Application Flow

目标：用通用 Harness 执行高考流程，但保留领域语义。

目标流程：

```text
Profile Intake
  -> Data Vintage Check
  -> Quant Candidate Generation
  -> Group Admission
  -> Major Assignment
  -> Opportunity / Arbitrage
  -> Research Evidence
  -> Risk / Counter-evidence Review
  -> Portfolio Policy
  -> Human Gate
  -> Replayable Delivery Draft
```

角色只保留真正不同的职责：

- Profile Worker：补齐和规范输入；
- Quant Worker：调用确定性量化服务；
- Research Worker：补证据和反证；
- Risk Guardian：检查尾部、黑名单、滑档和越界；
- Synthesizer：形成结构化 Decision，不绕过 Gate。

出口标准：一条高考 native flow 不依赖 Legacy Graph 也能完成受限 vertical slice。

### WP6：Policy、Multi-Agent 与 RL

目标：让模型学习调度和软权衡，而不是学习绕过硬约束。

分层：

```text
Level 0: hard constraints
Level 1: evidence validity
Level 2: decision quality
Level 3: cost / latency / human load
Level 4: wording / presentation
```

黑盒策略只允许学习：

- 是否继续研究；
- 是否请求人工；
- 是否重排候选；
- 是否替换工具或 Provider；
- 如何在冲、稳、保和专业适配之间分配有限预算。

不允许学习：

- 违反选科、批次、章程或黑名单；
- 绕过 Evidence Gate；
- 自动开放家庭交付；
- 用 reward 抵消硬约束失败。

出口标准：learned policy 只能作为 shadow ranker / reranker / route policy，且关键切片不退化才允许 Promotion。

### WP7：产品工作台

目标：让不同角色看到不同复杂度。

家庭表面：

- 输入和目标；
- 候选组合；
- 风险和不确定性；
- 下一步需要补什么。

内部工作台：

- Case / Run / Stage；
- 因子贡献和版本；
- EvidenceCard 和反证；
- Decision trace；
- HumanTask；
- Gate；
- Replay diff；
- Delivery allowed / blocked。

量化实验台：

- factor registry；
- backtest；
- calibration；
- ablation；
- slice scoreboard；
- failure mining；
- shadow promotion。

出口标准：家庭用户不需要理解 Harness 内部术语，但研究和审核人员能够完整审计决策。

### WP8：数据、部署与运营

目标：从本地可运行升级到可持续维护的研究和产品系统。

执行内容：

- official data provider 和抓取时间；
- source freshness、schema migration、data vintage；
- SQLite WAL 与多进程 Worker；
- container rebuild、health/readiness、restart、upgrade；
- provider smoke 与真实证据质量分开；
- cost、latency、token、human load 和 failure metrics；
- 定期生成 claim/evidence/decision/replay handoff。

出口标准：一版发布有完整 manifest、migration、acceptance report 和 rollback/replay 路径。

## 7. 研究与评估方案

### 7.1 必须同时评估四类结果

#### Decision quality

- group success / sliding rate；
- preferred-major hit；
- tail-assignment rate；
- blacklist hit；
- wasted-score rate；
- first-hit index；
- assigned-major utility；
- portfolio robustness。

#### Probability quality

- Brier score；
- calibration error；
- bucket calibration；
- reliability curve；
- out-of-time performance。

#### Evidence quality

- claim coverage；
- source validity；
- freshness；
- counter-evidence coverage；
- human review agreement；
- unsupported-claim rate。

#### System quality

- tool calls；
- latency；
- token/cost；
- retry count；
- pause/resume correctness；
- human intervention load；
- replay match；
- duplicate and lease safety。

### 7.2 最小 baseline matrix

- probability-only；
- current full policy；
- no-tradeoff；
- no-arbitrage；
- arbitrage-only；
- front-major boost；
- quant-tuned shadow；
- learned policy shadow。

### 7.3 Promotion 条件

一个新因子或新策略必须同时满足：

- 没有 hard constraint violation；
- success 不下降；
- blacklist 不上升；
- tail risk 不超过预算；
- preferred-major 或 utility 有明确提升；
- 关键 slice 没有显著退化；
- holdout 不低于当前策略；
- Evidence coverage 和解释质量不下降；
- 能够被 Replay；
- 有失败案例和回滚策略。

## 8. 执行顺序

### Phase A：收敛与冻结

先完成 WP0，不再同时扩展新 Agent、Prompt 或 UI。产物是 Scenario Registry、module map、data manifest 和 claim boundary。

### Phase B：量化领域原生化

优先完成 WP2。原因是量化是 GaokaoAgent 的核心差异化资产，也是新 Harness 当前最缺的连接层。第一条代码 vertical slice：

```text
RecommendationFlow
  -> QuantScorecard
  -> ArbitrageAdapter
  -> QuantDecision
  -> PortfolioDecision
  -> DecisionTrace
  -> Run Event / Replay
```

### Phase C：证据绑定

将 WP3 和 WP4 连接起来，确保每个 opportunity factor 都有 EvidenceCard、时间版本和反证状态。

### Phase D：Native Flow

完成 WP5，Legacy Graph 只保留兼容路径；同时保留两条路径的结果 diff 和 replay。

### Phase E：工作台和部署

完成 WP7 和 WP8，补齐 session/tool/artifact workbench、多进程和升级验收。

### Phase F：策略学习

最后再推进 WP6。先用已有 heuristic 和 deterministic quant engine 建立稳定 benchmark，再让 learned policy 进入 shadow。

## 9. 每个实验的固定执行协议

所有量化、因子和策略实验必须遵循：

```text
PLAN
  -> MINI_RUN
  -> FULL_RUN
  -> MONITOR
  -> AUDIT
  -> HANDOFF
```

每次必须记录：

- data version；
- prediction-time / evaluation-time boundary；
- seed；
- config；
- command；
- output directory；
- checkpoint or artifact；
- baseline；
- kill criterion；
- raw results；
- failure mode；
- claim boundary。

## 10. 最终完成定义

只有同时满足以下条件，才能说“完整构建完成”：

1. Kernel 与 Gaokao Domain 通过 import boundary；
2. QuantDecision 和 PortfolioDecision 是 typed、versioned、replayable；
3. 每个重要因子都有来源、时间边界、公式和失败审计；
4. Evidence Autopilot 能支撑 factor、claim 和 decision；
5. Native Gaokao Flow 可独立运行，Legacy Graph 只是 Adapter；
6. Human Gate 能阻止证据不足、风险过高和不允许交付的结果；
7. 多进程 Worker、重启、升级和 Replay 通过；
8. 产品 UI、研究工作台和交付边界分离；
9. 新策略经过 holdout、ablation、关键切片和 Promotion；
10. 仍然明确区分软件证据、研究证据、专家证据和真实录取结果证据。

## 11. 明确不走的路线

- 不把所有旧代码一次性迁移到新目录；
- 不先删除 LangGraph；
- 不先扩充十几个 Agent；
- 不先做大 Dashboard；
- 不先训练新的 Supervisor；
- 不把 quant score、LLM confidence 和 admission probability 混成一个数字；
- 不把历史回测直接外推成 2026 或未来效果；
- 不在专家数据和当前官方数据不足时扩大交付范围。

## 12. 下一条代码切片

下一步应直接实施 WP2 的最小垂直切片：

1. 新增 `domains/gaokao/quant/contracts.py`；
2. 定义 `FactorObservation`、`QuantDecision`、`PortfolioDecision`；
3. 创建 `QuantDomainAdapter`，包装现有 QuantScorecard、ArbitrageAdapter 和 MarketEvidence；
4. 在 RecommendationFlow 中保留旧 adapter，同时增加 quant decision output；
5. 将 factor contribution、policy version 和 data vintage 写入 result 与 Event；
6. 增加 quant case、missing evidence、tail-risk 和 replay tests；
7. 用现有 2025 frozen plan 做 shadow ablation，不立即替换默认权重。

这一步完成后，量化决策才真正从“旧推荐代码里的能力”变成“GaokaoAgent Harness 中可审计、可演化的领域服务”。
