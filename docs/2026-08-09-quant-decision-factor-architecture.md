# GaokaoAgent 量化决策与因子挖掘架构

## 核心判断

量化决策不是 Harness 的附属字段，也不是应该被 LLM 取代的旧代码。它是 GaokaoAgent 的领域智能层。Harness 负责让它可运行、可暂停、可审计、可回放、可比较、可提升；量化层负责定义因子、计算候选、构造组合和承担决策约束。

```text
数据/证据
  -> 因子观察 FactorObservation
  -> 录取与分配模型
  -> 机会/套利模型
  -> DecisionPolicy 约束与 Pareto 组合
  -> Decision / Gate / 人工审核
  -> Run Event / Replay / Backtest / Promotion
```

## 已有资产

### 1. 录取可行性因子

已有 `QuantScorecard`：

- rank buffer
- history stability
- trend
- data confidence
- quota stability
- uncertainty width
- deterministic risk band

它解决的是“能不能进专业组”，不能单独回答“进组后是否能去到理想专业”。

### 2. 组内专业分配因子

已有 `AdmissionContext` 和相关行级字段：

- group admission probability
- front-major quota share
- front-major hit probability
- major heat
- tail assignment risk
- worst-case major
- blacklist risk
- major utility mean/min/dispersion

这正是之前两层推荐设计的核心：

```text
Layer 1: P(group admitted)
Layer 2: P(front major | group admitted)
```

### 3. 机会与因子挖掘

已有 `OpportunitySignals`、`ArbitrageScore` 和 `MarketEvidenceAssessment`：

- cold-major discount
- tuition/campus/region discount
- group restructure
- historical-anchor overdeterrence
- standalone-major anchor discount
- quota expansion
- low-attention signal
- sentiment shock discount
- rebound risk
- evidence strength

机会不是“分数低就是捡漏”，而是：

```text
相对价值仍高
+ 市场竞争暂时低估
+ 学生能承受折损
+ 组内尾部风险可控
```

### 4. 组合与策略

已有 Pareto、tradeoff policy、prefix optimizer、bundle risk、safe anchor、rush/target/guarantee 等机制。它们负责把候选行转换成一张有结构的志愿表，而不是简单排序。

### 5. 研究与提升闭环

已有 `quant_tuning`、2025 frozen backtest、ablation、slice scoreboard、failure mining 和 `quant_tuned_shadow`。当前正确原则是：权重搜索只能产生候选，不能自动修改 runtime。

## 正确的分层

```text
Harness Kernel
  Run / Task / Worker / Permission / Context / Tool / Event / Replay

Gaokao Quant Domain
  Factor Registry / Quant Engine / Probability / Arbitrage / Portfolio Policy

Evidence Domain
  Source / EvidenceCard / Claim / Provenance / Confidence / Counter-evidence

Decision Domain
  Decision / Gate / Human Review / Delivery Boundary
```

通用 Kernel 不应该知道 `rank buffer` 或 `front_major_hit_prob`。但它必须能记录：使用了哪个 factor version、输入数据是哪一版、输出如何影响 Decision、哪一个 Gate 阻止或允许了它。

## 因子挖掘闭环

1. 提出因子假设，例如“专业组重组造成历史锚定失真”。
2. 固定 `as_of` 时间、数据版本、可用字段和缺失值策略。
3. 由 Research Agent 搜索证据，生成带来源和截止日期的 EvidenceCard。
4. Quant Engine 计算 FactorObservation 和候选贡献，不让模型直接写权重。
5. 在 frozen plan 上做 backtest、calibration 和 ablation。
6. 检查关键 slices：位次边界、专业严格偏好、黑名单、保守风险、地域锁定、低数据覆盖。
7. 通过 Promotion Gate 后以新 policy/version 进入 shadow runtime。
8. 把 factor contributions、失败样本和 replay diff 留在 Run 中，之后再决定是否提升为默认策略。

## 当前研究结论

已有较大规模回测显示，不能只最大化通用 `arbitrage_score`。`arbitrage_only` 会增加尾部专业分配风险；目前更有价值的方向是约束下优化：

```text
maximize P(group admitted)
       * P(front major | group admitted)
       * front-major utility

subject to sliding risk
           tail assignment risk
           sacrifice cost
           blacklist and critical-prefix constraints
```

现有 73-case 结果中，`front_major_boost` 在保持 `64.4%` group success 的同时，把 preferred-major hit 从 `13.7%` 提高到 `28.8%`；这属于已有回测切片中的方法线索，不是普适录取效果证明。

## LLM 的边界

- LLM 可以发现候选因子、阅读政策、整理证据和生成解释。
- LLM 不能凭语言直觉修改 admission probability。
- LLM 不能把没有来源的“价值判断”写成 admitted Evidence。
- LLM 不能跳过 calibration、ablation、slice guardrail 和人工 Promotion。

所以最终形态不是“LLM Agent 替代量化引擎”，而是：

```text
Research Agent 发现和解释
Quant Engine 计算和验证
Decision Policy 组合和约束
Harness Runtime 运行和审计
Human Gate 最终审核
```

## 下一步实现

下一批不应该先继续扩展通用 Agent 能力，而应该在 `domains/gaokao/quant/` 建立 typed contracts，把现有 quant scorecard、arbitrage、market evidence、decision trace 和 offline promotion 接入 Harness 的 `Case -> Run -> Event -> Decision -> Gate -> Replay` 链。
