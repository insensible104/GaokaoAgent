# PathFinder 量化领域重构 1 执行交接

日期：2026-08-10

## 本次完成

本次没有重写已有量化公式，而是完成了第一条可运行的 Gaokao 量化领域垂直切片：

```text
Legacy QuantScorecard + Arbitrage + MarketEvidence
        -> QuantDomainAdapter
        -> FactorObservation / QuantDecision / PortfolioDecision
        -> RecommendationFlow
        -> Runtime Event / Artifact / Replay
```

新增模块：

- `backend/src/pathfinder_harness/domains/gaokao/quant/contracts.py`
  - `FactorObservation`
  - `QuantDecision`
  - `PortfolioDecision`
- `backend/src/pathfinder_harness/domains/gaokao/quant/adapter.py`
  - 包装现有 `QuantScorecard`
  - 调用现有 `score_major_group_arbitrage`
  - 保留 `MarketEvidenceAssessment` 和 evidence cards
  - 输出稳定的 policy version、data vintage、factor contributions

## 运行链路变化

`RecommendationFlow` 现在对每个 candidate 执行：

1. 计算现有 rank/history quant scorecard。
2. 计算学校/专业/城市 tradeoff。
3. 通过 `QuantDomainAdapter` 计算 group admission、front-major hit、arbitrage、尾部风险和 rebound risk。
4. 把每个因子绑定到 `FactorObservation`，把当前公式权重记录为 `factor_contributions`。
5. 生成 `QuantDecision`，再生成 `PortfolioDecision`。
6. 继续使用原有 portfolio builder 和默认排序，不在本次切片中擅自替换权重。

`GaokaoPipeline` 的 `QuantWorker` 消息现在包含：

- `policy_version`
- `data_vintage`
- decision 数量
- factor observation 数量
- 是否形成 portfolio decision

Runtime 新增量化审计事件：

- `FACTOR_COMPUTED`
- `EVIDENCE_LINKED`
- `POLICY_EVALUATED`

每个事件都保留 candidate、factor、贡献值、policy version 或 evidence ref。已有 artifact 仍保存完整的 typed recommendation result，因此 replay 仍可重建同一结果。

## 边界

- `QuantDomainAdapter` 目前是兼容层，不是新权重引擎。
- `arbitrage_score` 已进入 typed decision 和审计链，但没有未经离线验证就替换默认 portfolio policy。
- `ResearchWorker` 仍不能直接修改录取概率或线上权重。
- `data_vintage` 仍是正式推荐的硬门槛。
- 所有输出仍然是 candidate opportunity / planning draft，不是 2026 真实录取结果证明。

## 验证

新增测试覆盖：

- 因子契约的范围和证据引用约束。
- legacy scorecard/arbitrage 到 typed quant decision 的绑定。
- portfolio selection、strategy mix、uncalibrated probability 风险标记。
- RecommendationFlow 暴露 decision、factor observations、policy version 和 data vintage。
- GaokaoPipeline QuantWorker 消息携带量化 provenance。
- Runtime 持久化 factor/policy 事件，并保持 replay 可用。

本次验证结果：

- `PYTHONPATH=src pytest -q`：`529 passed, 8 warnings`
- `ruff check`：通过
- `python -m compileall -q`：通过
- `git diff --check`：通过

## 下一步

下一条切片不应直接做 learned policy，而应依次完成：

1. 增加 `FactorDefinition` 和 Factor Registry，记录公式、输入字段、缺失策略、可用时间和来源。
2. 把 group admission、major assignment、arbitrage 拆成显式 Layer 1 / Layer 2 / Opportunity contracts。
3. 把 safe anchor、tail risk、blacklist、critical prefix 和 sacrifice cost 变成显式 `DecisionPolicy` 约束。
4. 为 `quant_decision_v0` 建立 frozen historical replay、ablation、calibration 和 slice scoreboard。
5. 让新 policy 只进入 shadow ranker；通过 Promotion Gate 后才允许改变默认 runtime。
