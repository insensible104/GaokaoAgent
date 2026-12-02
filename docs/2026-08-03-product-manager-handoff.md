# PathFinder 产品经理接手手册

日期：2026-08-03  
目标：让第一次接触项目的产品经理，在半天内知道项目是什么、当前能证明什么、下一步该推动什么。

## 一、先记住这一句话

PathFinder 不是一个已经可以替家庭填志愿的产品，而是一个面向高风险决策的 Agent Harness 原型：

```text
把模型提出的候选、外部证据、规则检查、人工审核和交付边界组织成可回放的案例。
```

高考是当前领域入口，不是产品全部边界。当前项目最成熟的产品资产是 Evidence Autopilot 和内部审核链，不是“自动生成一份志愿表”。

## 二、半天上手路线

### 第 1 步：先读 4 个文件

按这个顺序读，不要从代码目录开始：

1. [`README.md`](../README.md)：知道项目能跑什么、不能声称什么。
2. [`docs/2026-07-05-project-closeout.md`](2026-07-05-project-closeout.md)：知道为什么暂停 2026 实时交付。
3. [`docs/evidence_autopilot/real_case_v0_handoff.md`](evidence_autopilot/real_case_v0_handoff.md)：知道当前最成熟的案例链路和证据边界。
4. [`docs/2026-08-03-architecture-refactor-plan.md`](2026-08-03-architecture-refactor-plan.md)：知道明年要怎样重构，而不是继续堆功能。

然后再看：

- [`data/evidence_autopilot/real_case_v0.json`](../data/evidence_autopilot/real_case_v0.json)：一个脱敏案例 fixture；
- [`docs/evidence_autopilot/real_case_v0_source_log.md`](evidence_autopilot/real_case_v0_source_log.md)：证据来源和捕获说明；
- `frontend/src/components/AdmissionsOpportunityDemoCasePanel.tsx`：目前公开演示如何展示案例；
- `backend/src/evidence_autopilot_api.py`：证据任务、提交、审核和附件协议。

### 第 2 步：先看三个 Demo，不要先看模型

依次理解：

1. 外部方案审计；
2. 趋势机会研究流；
3. 深度机会卡。

要问的不是“页面好不好看”，而是：

- 用户在这一步要做什么决定？
- 系统产生了哪个结构化对象？
- 它引用了什么证据？
- 哪些内容被明确阻断？
- 下一步是模型继续做，还是人来审核？

### 第 3 步：理解五个核心名词

| 名词 | 产品含义 |
| --- | --- |
| Case | 一个有边界的研究/推荐案例，不是一次聊天 |
| Evidence Card | 支撑某个具体 claim 的来源、摘录、时间和审核记录 |
| Claim Boundary | 当前系统允许说到哪里，哪些结论必须保留为假设 |
| Gate | 缺字段、缺证据、反证、脱敏或人工审核不通过时的阻断规则 |
| Promotion | 某个模型、Prompt、工具策略或规则经过 replay/eval 后成为默认版本 |

## 三、产品经理现在应该怎样理解用户问题

当前不要把问题写成：

> “帮学生找到最好的学校和专业。”

应该写成：

> “帮一个具体案例在明确约束下形成可审查的候选和证据包，并把不确定性、反证和下一步人工动作说清楚。”

这会直接影响产品设计：

- 产品输出不一定是答案，也可以是证据缺口；
- 阻断不是失败，而是高风险场景的正确结果；
- 用户故事需要包含审核、修正和重新运行；
- “模型更会说话”不等于产品更可靠。

## 四、当前产品边界

### 目前可以证明

- 可以把输入组织成结构化 profile/context；
- 可以从录取数据和研究结果生成候选与解释；
- 可以生成 Evidence Autopilot 任务；
- 可以保存和读取 case-scoped reviewed evidence；
- 可以处理附件、脱敏、审核身份和 P0 缺口；
- 可以生成内部 reviewer handoff 和 counselor decision；
- 可以让交付包明确显示 allowed 或 blocked。

### 目前不能证明

- 不能证明真实录取概率提升；
- 不能证明就业结果提升；
- 不能证明数据在所有省份和年份都实时可靠；
- 不能把内部 opportunity card 当成家庭最终建议；
- 不能把一次 smoke test 或报告生成成功当成模型效果；
- 不能把 `allow_internal_report_draft` 当成客户交付许可。

## 五、产品经理接手后先做什么

### 任务 A：建立 Scenario Registry

把所有未来需求先写成案例类型，而不是直接写 Feature：

```text
scenario_id
user_role
input_contract
desired_decision
required_evidence
blockers
reviewer_role
allowed_artifacts
success_metric
```

第一批只保留：

1. `real_case_v0`：真实、脱敏、证据完整性优先；
2. `blocked_evidence_v0`：故意缺证据，验证系统会不会正确阻断；
3. `historical_replay_v0`：比较旧策略和新策略，不做实时交付。

### 任务 B：画一张“证据—决策—交付”表

每个功能都要填：

| 产品问题 | 系统对象 | 数据来源 | 证据是否足够 | 谁审核 | 可以输出什么 |
| --- | --- | --- | --- | --- | --- |
| 某方向是否值得继续研究 | OpportunityCandidate | 官方计划变化、历史数据 | 可能足够 | 内部研究员 | 内部研究卡 |
| 某主张是否成立 | Claim | EvidenceCard 集合 | 不一定 | counselor | 支持/阻断/补证据 |
| 是否能展示给家庭 | DeliveryDecision | 全部 gate 结果 | 当前大多不足 | counselor/lead | 允许或阻断 |

### 任务 C：把“不能做”变成产品状态

不要把阻断显示成模糊的“系统暂不可用”。要让用户知道：

- 缺哪一个字段；
- 缺哪一条证据；
- 需要谁补充；
- 补充后会触发什么重算；
- 当前结果能否被保存、比较或交付。

### 任务 D：建立决策日志，而不是需求堆

产品文档每次只记录：

```text
decision_id
context
options_considered
chosen_option
why
evidence
rejected_alternatives
revisit_trigger
```

这会让朋友接手后能够继续演化，而不是重新猜过去为什么做成这样。

## 六、不要从这些地方开始

- 不要先改 Prompt；
- 不要先增加 Agent；
- 不要先做一套新的 dashboard；
- 不要先要求“全国覆盖”；
- 不要先追求用户看到一份完整报告；
- 不要把竞品的“工具数量”和“报告数量”当 roadmap；
- 不要把产品 KPI 定成“模型回答准确率”而不说明标签和评测集。

正确的第一步通常是：选一个案例，补齐输入和证据，跑一次，记录阻断，交给审核人，比较下一次运行是否减少了真实缺口。

## 七、推荐的产品工作节奏

### 每周产品会

固定回答四个问题：

1. 本周完成了哪个案例闭环？
2. 哪个 gate 阻断最多？
3. 哪个判断仍然没有证据？
4. 下周是补数据、改规则、改交互，还是暂时不做？

### 每个版本必须有的产物

- 一页 Scenario Brief；
- 一份输入与证据 schema；
- 一组 frozen cases；
- 一份 run trace；
- 一份 evaluator 结果；
- 一份 promotion 或 blocked decision。

### 产品经理的验收标准

一个功能只有同时满足以下条件才算完成：

- 用户知道自己在做什么决定；
- 系统知道输入是否完整；
- 结果能够追溯到证据和版本；
- 失败能解释为具体 blocker；
- 人工知道下一步怎么审核；
- 新版本能够和旧版本回放比较。

## 八、30/60/90 天接手建议

### 前 30 天：理解与收敛

- 完成上述四份文档和三个 Demo；
- 画出现有 Case、Run、Evidence、Review、Delivery 五个对象；
- 参与一个 Real Case v0 的完整复盘；
- 清点现有功能，标注 product / research / legacy / generated；
- 暂停新增大功能。

### 31-60 天：推动一个闭环

- 负责 `blocked_evidence_v0` 的需求和验收；
- 与工程一起冻结五个核心协议；
- 定义审核角色、状态和阻断理由；
- 比较旧 LangGraph 路径和新 Runtime adapter 路径；
- 产出一份可交给下一位成员的案例级 handoff。

### 61-90 天：开始产品化判断

- 评估 Evidence Autopilot 是否值得成为第一条产品主线；
- 根据真实案例决定哪些工具值得保留；
- 建立版本晋级标准和回归案例库；
- 再决定是否需要新的 UI、实时数据或外部用户试点。

## 九、接手后的第一封项目邮件应该包含什么

建议用下面的结构写给团队：

```text
我理解 PathFinder 当前不是家长端志愿产品，而是一个高风险决策 Harness 原型。
当前最成熟的资产是 Evidence Autopilot + Real Case v0 + 内部审核/交付门。
我先不增加 Agent，而是选择一个冻结案例，验证输入、证据、审核、回放和晋级协议。
本阶段成功标准是：案例可复现、阻断可解释、证据可追溯、人工知道下一步，
而不是生成更多报告或宣称录取效果提升。
```

这是最重要的交接语境。只要这段语境不丢，产品经理就不会被旧的 LangGraph、RL 或漂亮 Demo 带偏。
