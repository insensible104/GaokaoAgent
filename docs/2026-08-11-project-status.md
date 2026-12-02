# PathFinder / GaokaoAgent 当前项目状态

日期：2026-08-11

这是一份基于当前工作区、最新交接文档和本轮新鲜验证的状态审计。这里把“代码已经实现”“运行时通过”“离线评测结果”和“真实招生/交付证据”严格分开。

## 0. 结论先行

```text
工程控制面：后端 test-green，前端可构建，Harness 核心机制已经成形。
产品状态：不是可直接交付家庭的 2026 高考产品，而是赛后研究/产品资产。
研究状态：有 2025 小规模真实标签回测和量化资产，但还不足以证明真实录取效果。
集成状态：Harness 还没有成为普通用户路径的唯一默认执行权威，Legacy LangGraph 仍在主路径中。
仓库状态：工作区高度 dirty；当前分支没有把最近 Harness 代码提交入 Git。
```

当前最准确的产品判断是：**GaokaoAgent 是产品名，PathFinder 是仓库/内部项目名，Agent Harness 是正在建设的通用运行时方向。它们不是三个项目。**

## 1. 当前系统到底由什么组成

| 层 | 当前真实状态 | 证据边界 |
| --- | --- | --- |
| GaokaoAgent 产品层 | 有结构化推荐、量化风险、深度研究、Opportunity Radar、Evidence Autopilot、内部审核和中文报告 | 研究原型/内部审核，不是家庭最终建议 |
| Legacy 主链 | 原有 FastAPI + React + LangGraph 双循环仍然存在 | 能跑不等于已通过当前官方数据和专家交付门槛 |
| Harness 控制面 | `Case -> Run -> Worker -> Event -> Artifact -> Projection -> Replay` 已有 SQLite、lease、重试、checkpoint、HumanTask、SSE/API 等机制 | 后端合同和 fixture/replay 已验证；产品级 1.0 仍未完全闭合 |
| 通用 Agent Runtime | 已有 AgentLoop、DurableAgentSession、Context/Memory、Tool Registry、Permission、Hook、Task、MessageBus、MCP、Automation 和安全运行时 | 主要是合同/单元/集成测试证据，尚未等价于完整生产部署 |
| Gaokao 领域适配 | `FactorDefinition/Observation -> QuantDecision -> PortfolioDecision` 已接入 RecommendationFlow，并写入量化审计事件 | 是 typed、deterministic、replayable 软件路径，不是录取效果证明 |
| UI | 普通用户仍进入原有产品流；`?surface=harness&mode=operator` 是内部运行工作台 | Operator console 可观察运行，但不是已验证的家庭交付界面 |

普通用户路径目前仍然是“旧主链优先”：`/api/analyze` 默认执行旧双循环；只有设置 `PATHFINDER_HARNESS_CONTROL_PLANE=1` 才走独立 Harness API bridge。普通用户提交时还会后台创建一条 Harness Case/Run，但可见结果仍保留原有产品路径。这是“正在迁移”，不是“迁移完成”。

## 2. 本轮新鲜验证

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| Backend 全套测试 | **558 passed, 5 warnings** | 使用 `backend/.venv` 并继承 `PYTHONPATH=src`；失败为零 |
| Import boundary smoke | **5 passed** | 单独子进程检查通过 |
| Python compileall | **通过** | `src` 和 `tests` 通过语法编译 |
| Frontend build | **通过** | `tsc -b` + Vite production build |
| Frontend lint | **0 errors, 3 warnings** | 3 个既有 Fast Refresh 警告 |
| Docker Compose 配置 | **通过** | `docker compose -f docker-compose.harness.yml config --quiet` |
| `git diff --check` | **通过** | 仅有已有的 LF/CRLF 提示 |
| 本轮真实 Provider 调用 | **没有** | 本轮只做 provider-free 验证；历史 DeepSeek smoke 只能证明接线/构建 |
| 本轮 Docker API/Worker 完整运行 | **未重跑** | 当前只验证了 Compose 配置，不能把历史运行记录当作当前部署验收 |

旧交接文档写过 `8 warnings`；本轮在当前 backend venv 中实际看到 `5 warnings`，均为 Pydantic 弃用提示或测试函数返回 bool 的警告，不影响 558 个测试通过。

## 3. 量化和数据证据到哪一步

仓库确实有 2025 实际标签文件：`data/actual_2025.csv` 以及 10,980 条 major-level、2,975 条 group-level 记录。`logs/frozen_plans_2025.jsonl`、backtest 和 ablation 结果文件也实际存在。

当前 2025 frozen backtest 的可复述结果是：

- 23 个 frozen synthetic profiles；
- `full`：success 95.7%，selected-major hit 69.6%，preferred-major hit 21.7%，tail-assignment 39.1%，blacklist hit 0%；
- `no_tradeoff_policy` 在同一切片上 preferred-major hit 47.8%、平均 utility 0.620，高于 `full` 的 21.7% 和 0.493；
- 因此这组结果更重要的结论不是“full 已经更好”，而是暴露了当前 tradeoff policy 可能过度惩罚偏好型候选；
- 2025 actual source 中的 major-level rank 是“最低分平均排位”代理字段，不能直接写成官方逐专业真实录取质量；回测也只有 23 个案例，不能外推到 2026 或 2027。

所以量化线的准确说法是：**已有真实标签回测基础和很有价值的负面证据，但还没有 holdout、足够覆盖的 benchmark、稳定校准和 promotion gate 结果。**

## 4. 已经做成的部分

1. 把运行事实和模型文本分开：RunEvent 是事实，Projection/Replay 是派生结果，模型输出不能直接变成 admitted Evidence 或 Decision。
2. 把 Worker、lease、attempt、heartbeat、retry、cancel、checkpoint、SSE 和 SQLite 持久化放进控制面。
3. 把通用 Agent 的暂停/恢复边界做成 `DurableAgentSession`，覆盖 human、permission、sub-agent、budget、compaction 和 terminal 状态。
4. 给工具加入 read/write、destructive、concurrency、interrupt、resource 和 result-size 元数据；连续安全只读批次可以并行，写入仍保守串行。
5. 把现有高考量化公式包装成版本化、可审计、可回放的 domain contract，没有未经离线验证就替换默认 policy。
6. 保留 Legacy LangGraph 作为适配器，而不是让旧图继续独占所有控制面语义。

## 5. 还没有闭合的关键门槛

按优先级排序，真正剩下的不是“再做一个 Agent”：

1. **Runtime 缺口**：把 `cancel_run()` 接到正在执行的取消事件；补 Scheduler 的 resource-key 冲突规则；让 approval wait 复用同一 checkpoint schema。
2. **领域集成缺口**：完成一个真正使用 `build_agent_context()` + `DurableAgentSession` 的 Gaokao 单 stage，并把 generic session 状态正确映射到 Run 状态机。
3. **Provider-free 评测缺口**：先完成 replay/evaluation handoff、quant frozen replay、calibration、ablation、critical-slice scoreboard 和 shadow promotion 记录，再做 provider smoke。
4. **部署缺口**：当前 Compose 配置有效，但本轮没有重做 API/Worker/Frontend 完整组合验收；历史记录里还存在 Docker rebuild 依赖/代理问题。
5. **证据缺口**：当前 2026 数据新鲜度、官方来源版本、反证覆盖、专家/counselor 标签和多案例审核闭环都不足。
6. **结果缺口**：没有经过适当设计的真实家庭使用、真实填报、录取结果和对照验证，因此不能说改善了真实招生结果。
7. **仓库治理缺口**：最近 Harness 实现、测试、部署文件和大量文档仍是 untracked，尚未形成可恢复、可审阅的提交边界。

## 6. 当前仓库状态

```text
branch: 0803new
HEAD:   31a8f76 (2026-07-05)
tracked modified files: 8
untracked entries: 105
total porcelain entries: 113
```

最近的 2026-08-03 至 2026-08-10 Harness 代码主要在工作区新增，并不出现在 `git diff --stat` 里。换句话说：**现在“能跑”的新系统主要存在于本机 dirty worktree，而不是当前 HEAD 的可交付版本。** 不要 reset、checkout、pull 或批量清理；下一步首先应做清单审阅和可恢复提交。

## 7. 允许和禁止的项目表述

可以说：

- PathFinder/GaokaoAgent 是 evidence-first 的高考规划研究原型；
- Harness 后端控制面已经 test-green，具备可暂停、可恢复、可审计、可回放的工程骨架；
- 现有高考量化资产已经开始接入版本化的 domain contracts；
- 2025 回测提供了真实标签上的离线诊断和负面证据。

不能说：

- 已经可以给家庭直接交付最终志愿建议；
- 已经改善了 2026 真实录取结果；
- Harness 1.0 已经完成生产部署和多进程升级验收；
- fixture、replay、UI、provider smoke 或测试通过率等于招生效果；
- RL/GRPO 或 learned policy 已经带来稳定线上收益。

## 8. 建议的下一步顺序

```text
冻结当前工作区清单和提交边界
  -> 补 Runtime 5 个 active gaps
  -> 完成一个 Gaokao single-stage native integration
  -> provider-free replay/evaluation + quant shadow audit
  -> 再做一次真实 provider / Docker 组合验收
  -> 只挑一个 retrospective case 做官方证据、反证和 counselor review
  -> 等 outcome-backed audit 或 2027 数据后再谈产品化
```

现在不建议继续扩 UI、继续加 Agent、重启 RL，或者把“内部运行工作台”包装成家庭交付。最值钱的下一步是把当前 dirty worktree 收成一个可恢复版本，并用一个可审的 retrospective case 检验整条证据链。

## 主要依据

- `docs/2026-08-10-harness-current-handoff.md`
- `docs/2026-08-10-harness-runtime-refactor-2.md`
- `docs/2026-08-10-quant-domain-refactor-1-closeout.md`
- `docs/2026-08-09-complete-retrospective-and-build-plan.md`
- `docs/2026-07-05-project-closeout.md`
- `docs/2025_real_backtest_results.md`
- `docs/2025_actual_outcome_inventory.md`

## Iteration 3 Fresh Verification (2026-08-11)

- Backend full suite: `562 passed, 5 warnings` using `backend/.venv` with
  `PYTHONPATH=src`.
- Backend `compileall -q src tests`: passed.
- Frontend `npm run build`: passed.
- Frontend `npm run lint`: passed with `0 errors, 3 warnings`; the warnings are
  the existing React Fast Refresh export warnings in
  `AdmissionsOpportunityDemoCasePanel.tsx`, `ui/badge.tsx`, and `ui/button.tsx`.
- `docker compose -f docker-compose.harness.yml config --quiet`: passed.
- `git diff --check`: passed.
- Iteration 3 provider-free evidence remains construction/replay evidence only;
  no real provider, Docker rebuild, RL run, counselor evidence, family delivery,
  or admission-outcome validation was performed.
