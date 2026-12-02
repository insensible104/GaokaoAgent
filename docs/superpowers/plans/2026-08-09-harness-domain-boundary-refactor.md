# Harness Domain Boundary Refactor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 PathFinder / GaokaoAgent 改造成“通用 Harness 内核 + 高考领域插件”的结构：通用层负责长时运行、任务、权限、工具、Context、记忆、暂停恢复、事件、可观察性和回放；领域层负责 Case、招生证据、Claim、Decision、Gate 以及高考流程。第一阶段先让现有运行时通过 Flow Registry 选择流程，保持现有行为不变，再逐步拆分合同、Context 和领域实现。

**Architecture:** 保留现有 `HarnessRuntime`、SQLite Store、Worker、MessageBus、REST/SSE 和 Legacy LangGraph Adapter 的可用接口。将流程选择从 `HarnessRuntime` 中的分支判断抽成可注册的 `FlowSpec` / `FlowRegistry`。默认注册保持 Gaokao Pipeline、Recommendation、Evidence Review 和 Fixture fallback 的原有优先级；高考专属逻辑继续留在领域包，通用 Runtime 只调用流程合同。后续将进一步把通用内核、Gaokao 领域、Evidence/Review 端口和产品工作台分层。

**Tech Stack:** Python 3.11+, Pydantic, pytest, SQLite WAL, FastAPI, SSE, React/TypeScript, existing LangGraph and Nanobot-compatible adapters.

---

## 0. 当前边界与执行纪律

- [ ] 不回滚当前 dirty worktree；只在本次任务需要的文件中增量修改。
- [ ] 不把 fixture、replay、provider smoke 或 Harness 测试通过宣称为真实高考录取效果。
- [ ] 每个可运行实验遵循 `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`；本轮主要是代码边界改造，使用测试作为 MINI_RUN / FULL_RUN。
- [ ] 每个阶段都必须有合同测试、回归测试和明确的“没有证明什么”说明。
- [ ] Legacy LangGraph 只作为适配器，不重新把领域逻辑塞回图状态机。

## 1. 第一批垂直切片：Flow Registry 解耦

### 1.1 先写失败测试

- [x] 新增 `backend/tests/harness_flow_registry_test.py`。
- [x] 测试 `FlowRegistry` 能按注册顺序解析 Case，并拒绝重复 `route_id` 和无匹配流程。
- [x] 测试注入一个自定义流程后，`HarnessRuntime.create_run()` 使用自定义 `flow_id` / `flow_version`，`run_pending_once()` 调用自定义执行器并完成 Run。
- [x] 先运行目标测试，确认它因为生产代码缺少 Registry 接口而失败。

### 1.2 实现最小 Registry 合同

- [x] 新增 `backend/src/pathfinder_harness/flows/registry.py`。
- [x] 定义不可变 `FlowSpec`：`route_id`、`flow_id`、`flow_version`、`stage`、`matches`、`execute`、`resume_checkpoint`，以及可选的 `prepare`。
- [x] 定义 `FlowRegistry.register()`、`resolve_for_case()` 和只读 route 列表。
- [x] 让 Registry 只依赖 `Case` 和 callback 合同，不依赖 Gaokao 具体实现，避免通用层反向导入领域层。

### 1.3 迁移 Runtime 的控制路径

- [x] 给 `HarnessRuntime` 增加可选 `flow_registry` 参数，保留现有构造函数参数和调用方式。
- [x] 在默认 Registry 中按原顺序注册：Gaokao Pipeline、Recommendation、Evidence Flow、Fixture fallback。
- [x] 将 `create_run()` 的 flow metadata 选择改为 Registry 解析。
- [x] 将 `run_pending_once()` 的 stage 选择和 completed checkpoint 恢复改为 Registry callback。
- [x] 将 `_execute_stage()` 的流程分派改为 Registry callback；保留现有方法作为兼容执行器。
- [x] 抽出 default evidence/fixture 分支为单独方法，保证原有 `blocked_evidence_v0`、human resume 和 replay 行为不变。

### 1.4 MINI_RUN / FULL_RUN / AUDIT

- [x] MINI_RUN：运行 Registry 单测和自定义流程垂直测试，`3 passed`；同时先验证了预期的 ImportError RED。
- [x] FULL_RUN：运行 runtime、Gaokao、recommendation、evidence flow、worker、replay 相关 Harness 测试，`20 passed`。
- [x] AUDIT：全量 Harness/backend 测试 `525 passed, 8 warnings`；`compileall`、`ruff` 和 `git diff --check` 通过。
- [x] HANDOFF：在本计划和 closeout 文档中记录已解耦内容、未完成内容以及证据边界。

## 2. 第二批：通用内核合同与领域合同分离

- [ ] 建立 `backend/src/pathfinder_harness/kernel/`，承载 Agent action、Tool、Permission、Task、Context、Memory、Event、Checkpoint 的通用合同。
- [ ] 建立 `backend/src/pathfinder_harness/domains/gaokao/`，承载高考输入、志愿/院校约束、招生规则版本、专业解释和高考领域流程。
- [ ] 将现有混合 `contracts.py` 拆为内核合同和领域合同；第一步用 re-export 保持旧 import 不断裂，再迁移内部 import。
- [ ] 添加 import-boundary 测试：kernel 不得导入 `gaokao_pipeline`、`recommendation` 或产品 UI；domain 可以依赖 kernel，但 kernel 不得依赖 domain。
- [ ] 明确 `Case` / `Run` 是通用控制面实体，`Evidence` / `Claim` / `Decision` / `Gate` 是可被领域实现的审计对象；不要把“高考结论”硬编码到内核。

## 3. 第三批：Context / Memory / Tool Data Plane

- [ ] 把当前 Context projection、compaction、budget、memory retrieval、Dream candidate、permission、sandbox、SSRF、MCP、Skills 和 Channel 管理收束为内核端口。
- [ ] Runtime 只负责调度和状态转换；Agent 只能通过 typed action 调工具，不能直接写 admitted Evidence 或 Decision。
- [ ] 为每个 tool 记录 tool version、输入摘要、输出摘要、权限结果、耗时、错误和 artifact 引用。
- [ ] 实现按 Run/Task 隔离的 Context builder：system policy、case facts、evidence candidates、prior events、human instructions 分层注入；压缩必须可审计。
- [ ] 明确 memory 的三种状态：候选、已审核、已提升；模型生成的记忆不能自动成为产品事实。

## 4. 第四批：量化决策与因子挖掘领域层

- [ ] 建立 `domains/gaokao/quant/`，把量化能力作为高考领域智能层，而不是通用 Kernel 的职责。
- [ ] 固化 `FactorDefinition` / `FactorObservation` / `FactorEvidence` / `Scorecard` / `DecisionPolicy` / `PortfolioDecision` 合同。
- [ ] 保留现有因子族：rank buffer、history stability、trend、data confidence、quota stability、group admission probability、front-major hit probability、major utility、tail assignment risk、blacklist risk、market discount、rebound risk 和 student sacrifice tolerance。
- [ ] 保留两层决策：Layer 1 计算 `P(group admitted)`；Layer 2 计算 `P(front major | group admitted)`、tail assignment 和最差专业风险；不要用一个总分掩盖两层失败模式。
- [ ] 把 Opportunity Radar / Arbitrage 作为条件机会模型：`relative lift + market discount + personal acceptability + admission feasibility + assignment opportunity - sacrifice - tail risk - rebound risk`。
- [ ] 因子发现流程固定为：候选假设 -> 时间截断和数据版本 -> EvidenceCard -> 因子计算 -> frozen backtest -> calibration -> ablation -> critical-slice guardrail -> shadow promotion -> runtime version。
- [ ] LLM/Research Agent 只负责提出因子假设、检索和生成带来源的 EvidenceCard；不能直接修改录取概率、量化权重或最终 Decision。
- [ ] 每个量化输出都保存 factor contribution、formula/version、data vintage、evidence refs、uncertainty、missing-data policy 和 failure cases，接入 Run Event 与 Replay。
- [ ] 组合决策使用 Pareto / 约束优化，而不是简单按 `arbitrage_score` 排序；至少约束 safe anchors、sliding risk、tail assignment、blacklist、student sacrifice 和 critical-prefix coverage。
- [ ] 延续现有 `quant_tuning` 的 offline candidate 和 `quant_tuned_shadow` 机制，任何新权重必须 holdout、slice scoreboard 和 failure mining 通过后才可 Promotion。

## 5. 第五批：GaokaoAgent 领域流

- [ ] 把高考产品定义为一个领域插件，而不是整个 Harness：`case intake -> data/evidence retrieval -> rule normalization -> candidate plan -> contradiction/risk review -> human gate -> replayable delivery`。
- [ ] 为招生数据增加 source、effective date、region、batch、policy version、retrieved_at 和 provenance 合同。
- [ ] 为每条 Claim 记录支持它的 Evidence、适用条件、缺口、冲突和 confidence；缺证据时生成 human task，而不是补写确定性结论。
- [ ] 把推荐质量拆成可测量的 rule checks、coverage、traceability、uncertainty calibration 和 counselor review；不把“流程完成”当成“录取效果提升”。
- [ ] Legacy LangGraph 只实现 `LegacyExecutor` adapter；新 Gaokao flow 逐步直接使用 Harness contracts。

## 6. 第六批：产品工作台与运行验收

- [ ] React 工作台围绕 Session/Run/Stage/Task/Evidence/Claim/Decision/Gate/Replay 展示，不把 Harness 内核概念暴露成用户必须理解的术语。
- [ ] 支持运行中流式事件、工具调用、等待人工、恢复、失败重试、dead letter 和 replay diff。
- [ ] 补齐多进程 Worker、SQLite WAL、lease/ack/retry/idempotency、升级迁移和 restart acceptance；不能只用单进程测试代替部署验证。
- [ ] 真实 provider 只做明确标注的 provider smoke；真实招生结论需要独立的数据质量、专家审核和纵向结果验证。

## 7. 分阶段完成标准

- [ ] Phase A（本轮）：Flow Registry 解耦，旧行为回归通过。
- [ ] Phase B：kernel/domain import boundary 和 typed contracts 通过。
- [ ] Phase C：Context、Tool、Memory、Permission 的运行轨迹可回放。
- [ ] Phase D：量化因子、DecisionPolicy 和 Promotion Gate 能在 offline shadow path 中完成一条可回放 vertical slice。
- [ ] Phase E：Gaokao native flow 能在不依赖 Legacy LangGraph 的路径上完成一条受限 vertical slice。
- [ ] Phase F：Workbench、multi-process、upgrade、provider acceptance 完成；再讨论产品试点，不提前宣称真实录取收益。

## 8. 预期验证命令

```powershell
cd C:\PathFinder\backend
$env:PYTHONPATH = 'src'
python -m pytest tests/harness_flow_registry_test.py -q
python -m pytest tests/harness_runtime_test.py tests/harness_gaokao_runtime_test.py tests/harness_recommendation_runtime_test.py tests/harness_runtime_evidence_flow_test.py -q
python -m pytest -q
python -m compileall -q src
```

本计划的第一批只改变“流程如何被选择和恢复”，不改变 Evidence、Claim、Decision、Gate 的语义，也不改变现有默认 route。后续阶段必须在第一批回归通过后继续推进。
