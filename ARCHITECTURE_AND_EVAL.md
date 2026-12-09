# GaokaoAgent v2 架构与评测说明（Converged Quant + Multi-Round Deep Research + Durable Harness）

> **系统定位**: 面向新高考「院校专业组两阶段博弈 + 跨年改码/扩缩招动态演化」的白盒量化决策、实时联网深度调研与可审计持久化执行平台；以 `core/` 领域无关 Agent Harness 为通用内核，以广东真实全量数据集（2021–2026）与 228 例回放基准为刚性标尺，`MockZhejiangAdapter` 验证零改动跨体制迁移。

---

## 一、系统分层与通用抽象边界

```text
  Student Portal (/)  ·  Deep Research (/research)  ·  Counselor & Eval Console (/console)
                                       │
                                       ▼
                FastAPI (gaokao_v2.api.app, /api/* + /app/ SPA)
                                       │
             ┌─────────────────────────┴─────────────────────────┐
             ▼                                                   ▼
  core/ (零省份硬编码 · 可迁移通用内核)              domains/gaokao/ (可插拔领域与因子层)
   ├─ EventStore (SQLite WAL + CAS + SHA256 + VCR)    ├─ GuangdongAdapter (谱系台账 + 局部密度 + 计划Diff)
   ├─ Reducer & ActionMask & Two-Phase Intent         ├─ MockZhejiangAdapter (3+3 无调剂迁移桩)
   ├─ ToolScheduler (读并发 / 写串行) & ContextCompiler ├─ factors.py (5 个可插拔 OpportunityFactor)
   ├─ 3-Agent 隔离编组 + ArtifactGroundingVerifier    ├─ QuantEngine v3 (EB收缩 + 双因子MC + CVaR + Pareto + VoI)
   └─ DeepResearchEngine (多轮规划/并发搜索/PDF解析)  └─ web_research.py (Tavily + HTML/PyMuPDF 抽取 + 类型化回写)
```

---

## 二、真量化与真 Deep Research 核心能力

1. **跨年专业组谱系与计划 Diff**：[lineage.py](file:///c:/PathFinder/backend/src/gaokao_v2/domains/gaokao/lineage.py) 与 [guangdong_adapter.py](file:///c:/PathFinder/backend/src/gaokao_v2/domains/gaokao/guangdong_adapter.py) 将专业包重合匹配替代裸组号拼接（例如精准追溯大连理工盘锦 `2025-207 → 2026-204(重合100%)`），并计算跨年计划增减 `PlanDiffSummary` 与基于一分一段表微分的局部位次密度 `local_rank_density`。
2. **层次经验贝叶斯（EB）+ 计划变动弹性 + 10,000 次蒙特卡洛**：[quant_engine.py](file:///c:/PathFinder/backend/src/gaokao_v2/domains/gaokao/quant_engine.py) 基于样本年数执行层次经验贝叶斯方差收缩与单年政策波动保底，结合局部密度算入扩缩招位移 `plan_rank_shift`，为每组输出 10,000 次确定性蒙特卡洛分位数（`P05/P10/P50/P90/P95`）、Z-score 与 16-bin 分布直方图。
3. **两因子结构相关性仿真 + $\text{CVaR}_{0.90}$ 压力测试**：模拟 `F_macro`（宏观年份共振）+ `F_sector`（学科板块热潮）+ 特质噪声对平行志愿「顺序首中截断」的共同冲击，同屏对照「天真独立假设滑档率」与「相关冲击真实滑档率」及最坏 10% 尾部损失 `cvar_90_downside_loss`，并支持交互压力测试接口 `POST /api/runs/{id}/stress_test`。
4. **同分段常规去向参照 + $[U_{\min}, U_{\max}]$ 认知区间 + NSGA-II 帕累托 + 5 个可插拔因子**：算清考生同位次常规院校均值作为平台跃升标尺，保留不可观测组内分专业变数的认知区间与 4 项诚实指标，[factors.py](file:///c:/PathFinder/backend/src/gaokao_v2/domains/gaokao/factors.py) 实现 `OpportunityFactor` 插件化拆解。
5. **反事实 VoI 调度 + 真实联网多轮 Deep Research**：[deep_research.py](file:///c:/PathFinder/backend/src/gaokao_v2/core/deep_research.py) 与 [web_research.py](file:///c:/PathFinder/backend/src/gaokao_v2/domains/gaokao/web_research.py) 接入 **Tavily 实时联网搜索**与 **HTML / PyMuPDF 官方章程 PDF 定向解析**，执行 `Plan → 并发搜索(SQLite VCR 缓存) → 网页/PDF 原文抓取 → Reflect 信息密度与缺口分析 → 2 轮定向追搜 → Markdown 合成`，并将提取到的学费、色觉/单科限报与拆组信号通过类型化 `effect_payload` 写回量化重算（不编造拍脑袋位次偏置）。

---

## 三、全量实测指标与门禁验收记录

### 1. 228 例冻结历史样本基准（`2025_frozen_228_v2_rescore`，口径 `resolved-assignment-v2`）

| 策略变体 | 进组命中 | 已解析 / 未知 | 已解析首选专业命中 | 已解析尾档调剂率 |
| :--- | :---: | :---: | :---: | :---: |
| `probability_only` | 147 / 228 (64.47%) | 147 / 0 | 22 (14.97%) | 47 (31.97%) |
| `full` (5 月基线) | 147 / 228 (64.47%) | 147 / 0 | 42 (28.57%) | 36 (24.49%) |
| `front_major_boost` (5 月消融) | 147 / 228 (64.47%) | 146 / 1 | 58 (39.73%) | 35 (23.97%) |
| **`v2_native_quant` (v3)** | 147 / 228 (64.47%) | 146 / 1 | **74 (50.68%)** | **35 (23.97%)** |

### 2. Walk-Forward 时点隔离分布校准（[walkforward_eval.py](file:///c:/PathFinder/backend/src/gaokao_v2/eval/walkforward_eval.py)，228 例 / 1,675 组-考生预测对）

- **Pinball Loss（`P10` / `P50 MAE` / `P90`）**：`5201.3` / `6140.9` / `2655.7` 位次
- **80% / 90% 预测区间覆盖率**：`52.72%` / `57.79%`
- **进组 Brier Score / 10-bin ECE**：`0.3181` / `0.2362`
- **事后全知 Oracle Regret 均值**：`0.0734`

### 3. 四大外环晋级门禁 & 五类混沌故障注入

- `promotion_gate.py` 全部 4 门禁通过（`all_gates_passed: true`）：盘锦 204 谱系命中 + 620 避广州 `0.998s`、17 席 vs 1 席双序单调性与学费预算翻转、VoI 工具调用降幅 `75%`（`24 → 6`）、51 行同年折叠、HITL 跨实例恢复、SHA256 篡改检测、`403` 未签拦截、省份不匹配阻断、无 Key 显式降级全部通过。
- [test_v2_chaos_and_calibration.py](file:///c:/PathFinder/backend/tests/v2/test_v2_chaos_and_calibration.py) 验证：Intent 后强杀恢复、重复 `wait_token` 幂等、CAS 并发冲突 `VersionConflictError`、LLM HTTP 超时显式 `fallback`、SQLite 状态篡改 `verify_replay` 报警。

---

## 四、本地启动与访问

```powershell
$env:PYTHONPATH = "backend/src"
backend\.venv\Scripts\uvicorn.exe gaokao_v2.api.app:app --host 127.0.0.1 --port 8000
```

- 志愿规划与压力测试主页：`http://127.0.0.1:8000/app/`
- 实时联网深度调研工作台：`http://127.0.0.1:8000/app/research`
- 咨询师签署与 Harness 评测台：`http://127.0.0.1:8000/app/console`

> **结论边界**：228 例与 Walk-Forward 回放基于 2025 冻结样本及事后专业位次代理，属构建与校准评测证据，不作为未来实际录取的因果保证；联网深度调研检索自公开网页与院校公告，关键报考红线（体检、单科、学费）建议结合对应院校当年招生章程原件人工核对。
