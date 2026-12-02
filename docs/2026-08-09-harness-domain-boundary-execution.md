# Harness 通用层与高考领域层改造执行记录

日期：2026-08-09

## 结论先行

PathFinder 现在不是“一个高考 Prompt Agent”，而是一个已经有控制面骨架、正在从高考流程专用运行时演化为通用 Harness 的系统。正确改造方向不是把所有项目概念堆进高考 Agent，而是保持两条边界：

1. 通用 Harness 负责运行时机制：Run 状态、任务调度、Worker、lease、重试、暂停恢复、权限、工具、Context、Memory、事件、SSE、审计、回放和评估。
2. GaokaoAgent 领域层负责业务事实和业务判断：考生 Case、招生数据和版本、Evidence、Claim、风险、推荐候选、Decision、Gate、咨询师审核和交付边界。

这次先执行不改变业务语义的第一批改造：把流程选择从 `HarnessRuntime` 的硬编码分支抽成 `FlowRegistry`。这让同一个 Harness 可以挂载高考流程、研究流程、Coding Agent 流程或其他领域流程，而不需要修改内核调度循环。

## 本次已执行

- 新增 [Flow Registry](C:/PathFinder/backend/src/pathfinder_harness/flows/registry.py)：`FlowSpec` 描述 route、版本、stage、执行和 checkpoint 恢复；`FlowRegistry` 负责有序解析和重复 route 防护。
- 修改 [HarnessRuntime](C:/PathFinder/backend/src/pathfinder_harness/runtime.py)：支持注入 Registry；默认仍按 `Gaokao Pipeline -> Recommendation -> Evidence -> Fixture fallback` 的顺序工作。
- 新增 [Registry 测试](C:/PathFinder/backend/tests/harness_flow_registry_test.py)：覆盖 route 顺序、重复 route、无匹配 route、自定义 flow metadata、执行和完成。
- 新增 [长期改造计划](C:/PathFinder/docs/superpowers/plans/2026-08-09-harness-domain-boundary-refactor.md)：包含 kernel/domain 拆分、Context、Memory、Tool Plane、Gaokao native flow、Workbench 和部署验收顺序。

## 证据

- RED：新测试先因 `pathfinder_harness.flows.registry` 不存在而 ImportError 失败。
- MINI_RUN：Registry 垂直测试 `3 passed`。
- 相关回归：runtime、Gaokao、recommendation、evidence flow、durable tests `20 passed`。
- FULL_RUN：backend 全量 `525 passed, 8 warnings`。
- 静态检查：`python -m compileall -q src`、目标文件 `ruff check`、`git diff --check` 通过。

## 这次没有证明什么

- 没有证明真实招生数据的时效性、来源完整性或政策解释正确性。
- 没有证明推荐方案能提高真实 2026 录取结果。
- 没有完成多进程生产部署、升级迁移和真实 provider 的端到端验收。
- fixture、Mock、replay 和测试通过只证明软件控制流与当前合同一致，不是专家审核或招生结果证据。

## 量化决策没有被删除

上一版 Harness 总结把量化决策和因子挖掘讲得过轻，这是表达上的遗漏，不是架构上的取舍。当前代码状态要区分两部分：

- 新 Harness 的 `RecommendationFlow` 已经接入 `QuantScorecard`，能计算 rank buffer、history stability、trend、data confidence、quota stability，并通过 `QuantWorker` 记录量化计划。
- 旧推荐主链已经有更丰富的 `ArbitrageScore`、`MarketEvidence`、segment demand、front-major hit、tail-risk、Pareto 和 offline ablation；但这些机会挖掘能力还没有全部提升为 Harness native typed contract。

因此下一批量化改造不是重写已有模型，而是把它们包装为可版本化、可审计、可回放的 `FactorObservation -> Scorecard -> DecisionPolicy -> PortfolioDecision` 链。详细边界见 [量化决策与因子挖掘架构](C:/PathFinder/docs/2026-08-09-quant-decision-factor-architecture.md)。

## 下一步执行顺序

1. 把混合的 `contracts.py` 拆成 `kernel/` 通用合同和 `domains/gaokao/` 领域合同，先 re-export 保证旧 import 不断裂，再迁移内部 import。
2. 添加 import-boundary 测试，确保 kernel 不反向依赖 Gaokao；将 Case/Run 作为控制面对象，将 Evidence/Claim/Decision/Gate 作为领域可实现的审计对象。
3. 把 Context builder、compaction、tool permission、MCP、Skills、Memory candidate/promotion 收束为内核端口，并确保模型不能直接写 admitted Evidence 或 Decision。
4. 让 GaokaoAgent 形成一条不依赖 Legacy LangGraph 的受限 native flow：`intake -> evidence -> rule normalization -> candidate plan -> risk review -> human gate -> replayable delivery`。
5. 最后补产品工作台、multi-process Worker、SQLite WAL restart/upgrade acceptance 和真实数据/专家审核边界，再讨论试点。
