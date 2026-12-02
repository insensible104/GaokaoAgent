# PathFinder 判断核心、量化准则与黑盒 RL 轨迹学习方案

日期：2026-08-03  
问题：之前积累的判断准则、量化准则和专家轨迹，能否进入新的 Agent Harness 并让系统持续进化？  
结论：可以，但不能把高风险约束一起黑盒化。

## 一、结论先行

我们应该采用：

```text
确定性硬约束 + 可解释量化特征
  -> Multi-Agent 结构化判断
  -> 黑盒策略学习 / 轨迹学习
  -> replay / offline evaluation
  -> promotion gate
```

黑盒 RL 最适合学习：

- 什么时候继续研究、什么时候停止；
- 选择哪个工具和哪个 Agent Stage；
- 在不同风险偏好下如何调节软权重；
- 如何把候选排序成组合，而不是只取 top-k；
- 什么时候应该请求人工审核；
- 如何从过去的失败轨迹中修复下一次运行。

黑盒 RL 不应该直接学习：

- 是否违反选科、批次、专业限制或招生规则；
- 是否绕过黑名单、尾部调剂和证据门；
- 是否把没有来源的文本写成事实；
- 是否允许客户交付；
- 是否用一个未定义的总 reward 覆盖所有价值判断。

## 二、我们之前已经构建了什么

这些准则没有消失，只是目前分散在代码中：

### 2.1 判断核心准则

| 判断层 | 现有表达 | 当前代码/文档形态 |
| --- | --- | --- |
| 录取可行性 | 位次、历史录取概率、首命中概率 | `admission_prob`、`expected_admission_prob` |
| 专业适配 | 专业效用、学校/专业偏好、城市适配 | `major_utility_mean`、`school_major_preference`、city score |
| 安全性 | 冲稳保、保底覆盖、滑档风险 | `strategy_tag`、`slip_risk`、prefix optimizer |
| 组内调剂 | 尾部专业、黑名单、专业效用离散 | `tail_assignment_risk`、`is_blacklist_risk`、`major_utility_dispersion` |
| 市场博弈 | 热门拥挤、平行志愿跟随、小计划波动 | `crowding_risk`、`herding_crowding`、`variance_opportunity_score` |
| 机会判断 | 计划变化、相对抬升、市场折价、前排专业命中 | `plan_change_score`、`arbitrage_score`、`front_major_arbitrage_score` |
| 用户痛点 | 浪费分、滑档焦虑、调剂后悔、城市错配 | `pain_point_flags` |
| 证据边界 | 事实、假设、反证、人工复核、客户交付 | Evidence Autopilot、claim/delivery gates |

### 2.2 量化准则

当前 [`tradeoff_policy.py`](../backend/src/recommendation/tradeoff_policy.py) 已经把不同位次段的判断写成 `ScoreBandPolicy`：学校、专业、城市、录取、安全、上行、配额稳定性、波动机会、尾部风险和拥挤惩罚都有显式权重。

当前 [`decision_trace.py`](../backend/src/recommendation/decision_trace.py) 已经能向用户暴露：

```text
supporting factors
risk factors
data confidence
warnings
eligibility checks
```

当前 [`evaluation/baselines.py`](../backend/src/evaluation/baselines.py) 还保存了 probability-only、safe-first、guarded-arbitrage、plan-change-guarded 等可比较策略。

这些正是 RL 可以学习的“行为先验”和“可观察特征”，不应该被重写掉。

## 三、当前 RL 为什么还没有真正学到这些准则

项目已经有 `SupervisorPolicy`、轨迹记录、learned ranker、reward model 和 GRPO 入口，但它们目前还不是一个统一的黑盒 RL 系统。

### 3.1 两套 RL 问题混在一起

现在至少有两个不同任务：

```text
Orchestration RL
学习下一步去 profiling / game / research / report / critic / stop

Recommendation RL
学习候选排序、志愿组合和 reward
```

它们的 state、action、reward 和 episode 定义不同，不能共用一个总 reward。

### 3.2 现在的 reward 仍然是代理指标

当前 supervisor reward 主要由审计通过、是否有结果、重试次数、issue、trace 长度、协议违规和志愿表预估指标组成。当前 `rl/environment.py` 的推荐 reward 主要由录取、位次利用、滑档风险和多样性组成。

这可以用于 sanity check，但还不能直接解释成真实效果，因为：

- 预估概率本身可能不准；
- 组合 reward 的尺度和权重是手工指定的；
- 历史数据和真实结果的时间切分必须严格；
- 合成 case 不代表真实家庭分布；
- 单步环境不能学习完整的“补信息—检索—复核—修改—交付”轨迹；
- 没有足够的专家行为覆盖，离线 RL 可能只是在拟合旧规则。

### 3.3 准则还没有被提升为版本化对象

很多准则目前是：

- Python 中的常数；
- `if` 阈值；
- Prompt 中的说明；
- report fallback 文本；
- 某个 agent 的局部判断。

这样 RL 即使学到差异，也无法回答“它学到了哪条准则”。下一步必须把准则变成 `CriteriaSpec`，有 ID、版本、类型、输入、检查器、惩罚/奖励和 evidence refs。

## 四、把准则拆成三类

### 4.1 Class A：硬约束，永远不交给黑盒策略

```text
Hard Constraint
```

例子：

- 省份、年份、批次和选科不匹配；
- 关键输入缺失；
- 命中明确的专业黑名单；
- 不满足招生章程或资格条件；
- 证据来源不适用当前省份/年份；
- 附件未脱敏；
- claim 没有最低证据覆盖；
- counselor 尚未完成必要审核。

这些由 deterministic shield 执行：

```text
candidate action
 -> hard constraint checker
 -> invalid actions masked or blocked
```

策略模型永远不能通过“高 reward”来买通硬约束。

### 4.2 Class B：量化特征和软评分，可以被学习调整

例子：

- `admission_prob`；
- `expected_first_hit_utility`；
- `tail_assignment_risk`；
- `quota_stability_score`；
- `variance_opportunity_score`；
- `crowding_risk`；
- `relative_lift`；
- `sacrifice_cost`；
- `major_utility_mean`；
- `data_confidence_score`。

这些特征先由领域服务计算，保持可解释；RL 学的是：

- 在什么 case 上提高/降低某个 soft weight；
- 哪些候选应进入组合；
- 如何在冲、稳、保和专业适配之间权衡；
- 哪些情况下应该把结果降级为“需要研究”。

### 4.3 Class C：专家判断和流程策略，最适合轨迹学习

例子：

- 看到高尾部风险后，是立即阻断还是先补一条证据；
- 热门拥挤和小计划波动同时存在时，是否启动深度研究；
- 证据不足时，是换工具、问用户，还是交给 counselor；
- 哪个 advisor 的 dissent 足以触发 reroute；
- 报告是否应该先讲风险再讲机会；
- 哪个候选应当作为安全锚点，而不是只看综合分。

这些不适合写成无穷 `if/else`，也不适合完全交给 LLM 自由发挥，可以作为有限 action space 的 policy learning 问题。

## 五、建议的黑盒 RL 设计

### 5.1 Policy 学什么

定义一个受限策略：

```text
πθ(action | observation, criteria_features, action_mask, budget)
```

其中：

```text
observation       = 当前 Case/Run/证据/候选/审核状态
criteria_features = 量化准则和判断信号
action_mask       = 当前硬约束允许的动作集合
budget            = 剩余步数、成本、延迟和人工审核预算
```

### 5.2 第一阶段只学习三类动作

不要一开始端到端学习 45 个志愿行。第一阶段动作空间限制为：

```text
CONTINUE_PROFILE
RUN_QUANT
RUN_RESEARCH
RUN_CRITIC
ASK_HUMAN
REPAIR_EVIDENCE
RERANK_PORTFOLIO
STOP_BLOCKED
STOP_REVIEWABLE
```

第二阶段再学习：

```text
adjust soft weights
choose candidate swap
choose portfolio allocation
choose report emphasis
```

### 5.3 Multi-Agent 如何进入 RL

Multi-Agent 不直接竞争最终答案，而是把结构化意见作为 policy observation：

```text
Risk Guardian      -> downside features
Opportunity Agent  -> upside/frontier features
Evidence Guardian  -> evidence coverage/features
Coordinator        -> consensus/dissent/quality
```

Supervisor policy 学的是：

```text
看到这些意见后，下一步是否研究、重排、追问、人工审核或停止？
```

这样 Workflow 仍控制状态转移，Multi-Agent 仍保留，RL 学的是调度和权衡，而不是取代所有模块。

## 六、不要做一个总分 Reward，要做分层约束目标

建议使用 lexicographic/constrained objective，而不是把一切压成一个 `total_reward`：

### Level 0：硬安全

```text
hard_violation = 0
```

任何硬约束违规都使 trajectory 进入 blocked 或 rejected，不允许靠其他奖励抵消。

### Level 1：证据有效性

```text
claim_coverage
source_scope_validity
evidence_freshness
counterevidence_reviewed
```

### Level 2：决策质量

```text
admission outcome
first-hit outcome
tail-risk control
major fit
rank utilization
regret reduction
portfolio robustness
```

### Level 3：流程效率

```text
tool calls
latency
token/cost
retry count
human intervention load
```

### Level 4：表达质量

```text
claim wording
uncertainty visibility
actionability
family-safe language
```

正确的比较不是“总 reward 高就赢”，而是：

```text
先满足安全和证据，再比较决策质量，最后优化成本和表达。
```

## 七、轨迹数据应该长什么样

每一步都要保存 `observation -> action -> result -> next observation`：

```json
{
  "trajectory_id": "traj-001",
  "case_id": "real_case_v0",
  "criteria_version": "criteria-v1",
  "data_versions": {"admissions": "2025-snapshot"},
  "policy_version": "heuristic-v1",
  "steps": [
    {
      "stage": "post_game_deliberation",
      "observation": {
        "expected_admission_prob": 0.84,
        "key_high_tail_count": 2,
        "evidence_coverage": 0.55,
        "dissent_count": 2
      },
      "action": "RUN_RESEARCH",
      "action_mask": ["RUN_RESEARCH", "ASK_HUMAN", "STOP_BLOCKED"],
      "tool_calls": ["official_source_lookup"],
      "result_refs": ["event-17", "evidence-03"],
      "step_reward": {
        "hard_violation": 0,
        "evidence_gain": 0.30,
        "risk_reduction": 0.18,
        "cost": 0.04
      }
    }
  ],
  "terminal": {
    "status": "reviewable",
    "gate_decision": "allow_internal_report_draft",
    "expert_score": null,
    "outcome_label": null
  }
}
```

`criteria_version`、`data_versions` 和 `policy_version` 必须进入轨迹，否则未来无法判断“策略变好”还是“数据变了”。

## 八、推荐的学习路线

### Step 1：把已有判断变成 CriteriaSpec

为每一条准则补：

```text
criterion_id
kind: hard / soft / process / wording
description
inputs
checker
severity
evidence_required
version
```

第一批建议整理 20-30 条，不要一次整理全部历史代码。

### Step 2：建立行为策略基线

将现有策略固定为：

```text
heuristic_v1
probability_only
safe_first
guarded_arbitrage
plan_change_guarded
```

这些不是旧代码，而是 behavior policies，用于产生可比较轨迹。

### Step 3：轨迹和偏好数据

来源按可信度排序：

1. counselor 明确审核的真实案例；
2. 历史案例回放和实际 outcome；
3. 专家比较两条候选轨迹；
4. 人工修改后的 accepted action；
5. 合成案例和模型自评。

合成数据可以 warm start，但不能单独决定策略晋级。

### Step 4：先做 BC / action ranker，再做黑盒优化

建议顺序：

```text
heuristic behavior cloning
 -> pairwise action ranker
 -> constrained contextual bandit
 -> offline RL / black-box policy search
 -> optional neural policy
```

所谓黑盒 RL，可以先采用 CEM、Bayesian optimization、evolutionary search 或有限 action 的 bandit，直接搜索策略权重、工具选择和 Stage 决策。它们比一开始训练一个端到端 GRPO policy 更容易审计。

### Step 5：离线评测和晋级

所有 candidate policy 都必须在：

- frozen real cases；
- blocked evidence cases；
- historical replay cases；
- adversarial/stale/conflict evidence cases；
- multi-agent disagreement cases；
- cost/latency budget cases。

策略只有在硬约束、证据覆盖和专家 rubric 不退化，并且目标指标有明确改善时，才进入 promoted。

## 九、现有代码应该怎样接入

### 9.1 保留并升级

```text
tradeoff_policy.py       -> CriteriaSpec + QuantFeatureEngine
decision_trace.py        -> Evidence/Decision explanation
baselines.py              -> BehaviorPolicy registry
supervisor_policy.py     -> OrchestrationPolicy adapter
orchestration_data_pipeline.py -> TrajectoryBuilder
compute_episode_summary  -> Multi-objective evaluator
```

### 9.2 暂时不要直接使用

```text
rl/environment.py 的旧单步环境
旧的 total_reward 直接训练策略
没有版本信息的 synthetic trajectory
没有专家或 outcome 标签的自评 reward
直接让 RL 修改硬约束和交付门
```

### 9.3 新的运行闭环

```text
Case
 -> deterministic domain computation
 -> Multi-Agent deliberation
 -> constrained policy action
 -> Workflow transition
 -> evidence / decision / human result
 -> trajectory event
 -> multi-objective evaluation
 -> candidate policy promotion
```

## 十、最终判断

这件事不仅可以做，而且应该做。但正确的叙述不是：

> 用黑盒 RL 让模型自己学会高考志愿。

而是：

> 把已有的领域判断、量化信号、Multi-Agent 争议和人工审核轨迹，编码成可观察的决策环境；让黑盒策略学习在硬约束保护下优化“下一步做什么、如何权衡、何时停止和何时请求人”，并通过回放和晋级门逐步进入系统。

这会把我们之前的工作真正串起来：

```text
判断核心准则 = Criteria
量化规则 = Features + Deterministic Services
Multi-Agent = Structured Deliberation
Workflow = Control Plane
黑盒 RL = Policy Improvement
轨迹 = System Memory
Evidence Gate = Safety Shield
Replay/Eval = Scientific Proof Boundary
```

这才是 PathFinder 从“有一套规则和几个 Agent”走向“能够随模型和经验进化的 Agent Harness”的关键一步。
