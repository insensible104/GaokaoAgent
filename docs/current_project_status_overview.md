# GaokaoAgent 当前状态与审计问题账

更新：2026-10-13（北京时间，含盘点后的并行反例复核）。本页是**当前状态、未闭合问题及下一步验收的入口**；稳定产品合同以 [AGENTS.md](../AGENTS.md) 为准，实验程序以 [experiment_runbook.md](experiment_runbook.md) 为准。历史审计保留原文，其日期、测试数和路线不能自动继承为当前事实。

## 产品与当前判断

GaokaoAgent 要交付一份完整、有顺序、可执行的志愿表：输入考生位次、选科和家庭约束，预测院校专业组下一年官方投档位次分布，单独评估入组后的专业结果和不可接受尾部，再形成整表、证据与反证、人工修订和签署交付。

```text
Forecast -> Ordered Portfolio -> Evidence Research -> Human Review -> Delivery Gate
```

当前有可运行的研究与领域实现、局部构造性验证和历史离线诊断；**尚无足够证据证明当前完整路径具备官方数据上的时序校准、真实专业结果效力或安全家庭交付能力**。第二轮还动态确认了证据卡自报审核即可准入、专业黑名单与风险派生字段不一致、回测标签边界错误、默认校准非单调，以及取消/过期 Worker 仍可完成等缺陷，详见下方补充问题账。当前阻塞既有数据缺口，也有可在离线反例中直接修复的软件错误。本页不再使用旧版模块“70% / 80% 完成度”，也不以 Agent、Harness 或 RL 接口数量表示产品完成度。

此次整理针对一个实际问题：旧审计、修复记录和架构描述混在一起，后续容易重复开发、误把旧测试当当前结论，或绕开尚未满足的录取决策前提。最小变更是复核关键代码并维护同一张问题账，不重写平台。

## 2026-10-13 多 Agent 复核：实现到哪里

三个并行子 Agent 分别检查数据与预测、志愿组合与交付、前端与运行时，主 Agent 交叉复核源码，并在临时 SQLite 中构造人审恢复和 replay 反例。采用仓库 `research` 技能追溯一手源码、工件与当前执行结果，只维护本页。

本轮解决的是**旧完成记录与当前实现混用导致的错误续接**；改变的产物是本状态账。验证依据是当前源码、本地官方原件/manifest、契约测试和有界反例。最小变更是状态校正；未修复业务代码、重跑录取效果实验或更改默认策略。这些检查不能证明未来预测效力、真实专业结果或安全家庭交付。

起始工作区：分支 `0803new`，HEAD `31a8f764b66aca0fac7af83c5ca9210d85b0bd51`（2026-07-05）；36 个已跟踪文件有修改，334 个未跟踪文件。后续实现大量存在于工作区，不能用最后提交日期代表最后开发日期，也不能称干净 clone 已能复现。本轮保留原工作区；没有 fetch/push，远端同步状态未核实。

| 产品环节 | 当前已经实现 | 当前停止位置 / 证据边界 |
|---|---|---|
| 数据与历史准入 | group-year 聚合、官方来源准入、未来年份/未知沿革拒绝；MC、偏斜 MC 与 fallback 共用边界；拒绝状态传到图、API 和 worker | manifest 28 条官方组线（2023/2024/2025 为 9/9/10），lineage_status 与 available_at 非空均为 0；本轮逐条准入检查仍全部拒绝。见 D01–D03、E01 |
| 下一年组线预测 | 已有 MC 分位数、历史校准接口和离线结果工件 | last_year / robust_median3 / simple_drift3 在 src/tests/scripts 中未检索到对应新协议实现，仍为 PLAN 草案；未建立官方数据上的时序误差、覆盖/宽度和校准比较。历史 case_id 分折校准不能替代年度留出。见 F01 |
| 入组后的专业结果 | game_agent 调用 bundle_risk，处理偏好、黑名单、调剂、六个专业及尾部风险；resolved-assignment-v2 区分未知结果 | 活跃尾部风险为固定权重启发式；评估已解析专业仍为 cutoff_replay_proxy，不是个人实际录取结果。见 M01/M02 |
| 有序志愿表 | 有顺序、first-hit、效用、尾部风险和整表结构审计 | 组合概率标为 correlated_outcomes_heuristic / 未校准；相同 p=0.6 候选复制两行后，统计函数从 0.6 变成 0.84，尚不能表达完全相关结果。不表示上游必定生成重复组。见 P01 |
| 证据与反证 | Evidence Autopilot、reviewed-evidence ledger、附件 hash/脱敏清单、机会卡、内部报告及 Real Case v0 咨询师决定 helper | Real Case v0 为 reviewed fixture 与有限官方来源路径；score/rank 为 null。allow_internal_report_draft 只允许内部草稿，client_delivery.allowed=false；helper 测试不代表完整 UI 业务执行 |
| 人工审核与交付 | CaseFact 可追溯修订；新版方案使旧签署失效；内部预览与机构看板已接线 | 新补充位次未进入新 worker；签署未绑定完整依赖 manifest；旧打包路径把 pending_signoff 设为 allowed=true。见 H01/H02/H04 |
| 前端与运行时 | 默认 GaokaoPlannerIntake、结果/工作台/内部审核，独立 Harness API/worker/store/事件与 operator surface 已有代码；build/lint 通过 | 同一提交存在前端后台 Run 与 analyze 控制平面 Run 的重复启动路径；认证、replay 和打包边界未闭合。未启动浏览器/真实 provider/Docker 验收。见 H03、S01/S02、R03 |

两个旧结论需校正：**机构指挥中心已接入 InternalDeliveryReview**；**职业画像 fidelity 审计并非从未生成**，[历史 JSON](../logs/career_profile_fidelity_audit_2026-06-12.json) 的 generated_at 为 2026-06-14。但该审计当前重跑失败：numeric-only 历史调用缺 target_year，被新准入以 missing_target_year 拒绝。应修审计输入与协议的兼容性，不能放宽官方准入。旧审计还把一次概率计算复用于两侧值，并不独立验证完整推荐链的画像互换不变性。见 [审计实现](../backend/src/evaluation/career_profile_fidelity_audit.py):39–47、101–143 和 [机构看板](../frontend/src/components/InternalDeliveryReview.tsx):669。

### 本轮新执行与反例

| 执行范围 | 新结果 | 解释 |
|---|---|---|
| 数据/来源/未知专业/量化拒绝六文件 pytest | 136 passed, 1 warning in 27.72s | 软件契约与原件一致性，不是预测效果 |
| 交付与 CaseFact 聚焦 pytest | 13 passed, 1 warning in 2.02s | 旧 delivery smoke 自身断言 pending_signoff 可交付；通过仍与当前产品合同冲突 |
| 职业画像审计/机构看板聚焦 pytest | 1 failed, 3 passed, 10 deselected, 1 warning in 12.46s | 失败为 HistoryAdmissionError: missing_target_year；未改旧结果文件 |
| Harness health/bootstrap/control-plane 三文件 pytest | 15 passed, 1 warning in 2.25s | 构造验证；readyz 仍仅由 SQLite 检查决定 |
| frontend npm run build / npm run lint | 两者 exit 0；build 1965 modules、4.10s；lint 0 errors / 3 warnings | 既有 Fast Refresh 警告；不是浏览器 E2E |
| 前端四文件 node --test + 两条独立 counselor decision 脚本 | 四文件 4 passed / 0 failed；两条均输出 test passed | 有一个 preview 测试被两 Agent 重复执行，不计为新增覆盖；含源码接线/fixture/adapter 检查 |
| deploy/harness/check_static.py | Harness deployment static checks: PASS | 未实际构建或启动 Docker |
| group-year 真实 CSV 诊断 | 51 行 → 1 桶 → 0 准入；MC/fallback 拒绝；行序不变；target=2022 仅保留 2021 | 10-05 的输入修复在本轮仍成立 |
| 新 Worker 读取人工回答的临时 SQLite 反例 | submitted_rank=12000；fresh_worker_seen_ranks=[null]；status=waiting_human | H01 动态复现 |
| 同一临时库的 replay 反例 | 仅把当前 Run.status 改成 completed，事件数不变；replay.matches 仍 true，projection=completed | H03 动态复现；matches 不证明由事件独立重建 |
| 临时 delivery builder 反例 | status=pending_signoff；allowed=true；客户 artifact 含 expectation_packet、final_report | H04 动态复现，不声称发生真实交付 |
| 重复候选概率反例 | 单行 0.6；复制后两行 0.84；calibrated=false | P01 统计函数缺少联合相关输入 |

Python 警告均为既有 Pydantic class-based Config 弃用。不同进程结果不合称“全仓通过”。SQLite 首次探针已输出反例，但 Windows 连接未释放导致临时目录清理失败；增加 gc.collect 后同一探针重跑 exit 0，未改业务实现。

## 2026-10-05 历史修复证据（保留原结果）

| 维度 | 当前证据 | 可以支持的结论 | 仍不能支持 |
|---|---|---|---|
| 历史输入正确性 | [group_year_history.py](../backend/src/engines/group_year_history.py)；[原始测试输出](../backend/logs/group_year_history_focused_tests.txt) 为 `48 passed, 1 warning in 3.73s` | 主 MC、偏斜 MC 与解析 fallback 共同执行 group-year 准入；同年专业行不再充当多个年度；未来年份、proxy、未知 lineage 和缺少时间来源时拒绝 | 预测更准确、所有数据入口都闭合、概率已校准 |
| 本地真实数据反例 | [诊断 JSON](../backend/logs/group_year_history_diagnostic.json)；来源 SHA-256 `7fb4db5085221fe81d8a2ea698007c69dfc1228e01d9dbfc6ede2cbd5a003239` | 长沙理工大学 10536 / 205 组 2024 年的 51 行保留为 1 个诊断桶、0 个准入官方观测；两条概率路径均拒绝；行序不影响结果 | 这 51 行能够训练趋势；有足够官方组级历史 |
| 版本与溯源 | `history_admission` 保存 target/as_of、输入 hash、来源、拒绝理由和 `calibration_status=not_validated` | 可解释为什么不能预测，且不以数值 fallback 掩盖来源缺口 | 数据来源本身已由官方材料独立认证 |
| 官方来源核验 | [来源核验与字段边界](research_runs/official_group_cutoff_sources.md)、[28 条记录 manifest](../backend/data/source_manifests/official_group_cutoff_sources.json)：广东 2023/2024/2025 长沙理工分别 9/9/10 组；2024 年 205 组官方排位 71043、计划 210、投档 210 | 找到原生官方标签及其原件/页码；专业行 proxy 71185 不能替代该组官方 71043；28 条因沿革/完整 availability 缺失继续拒绝 | 组码跨年连续、28 条可用于预测、区间已校准 |
| 量化拒绝传播 | `quantitative_blocker` 贯穿 report、critic、路由、API、LegacyRecommendationFlow、控制平面 bridge 和轨迹标签；本轮新反例先失败后修复 | 研究文字、旧报告、旧 PASS 和旧 worker 的 completed 状态不能覆盖量化拒绝；拒绝不记作训练轨迹成功 | 所有交付路径已完整审计，或 Harness/签署已经安全 |
| 预测方法调研 | [当前协议与历史综述](gaokao_matching_literature_review.md)：三个一手来源，明确 last-year / median3 / drift3、年度留出及区间样本限制 | 形成 PLAN 草案与准入/停止条件，区分志愿排序基线和位次预测基线 | 已获 PLAN pass、运行 MINI/FULL 或选出优胜方法 |
| 专业结果可观测性 | `resolved-assignment-v2` 区分 resolved / unresolved / not_admitted；[聚焦原始输出](../backend/logs/major_assignment_observability_focused_tests.txt) 为 `54 passed, 1 warning in 1.36s` | 未知不算确认尾部或安全；专业指标以 resolved_admitted 为分母；不完整或不同版本的指标不能晋级/复合排名/声称专业风险改善 | 个人真实录取专业已知、专业分配模型有效；当前已解析结果仍是 cutoff_replay_proxy |
| 本轮旧问题复核 | 下表所列当前源码窗口和两份历史审计；未重跑全仓测试、历史回测或部署 | 区分局部已修、代码仍开、未重现及外部数据缺口 | 新的全仓审计结论、跨模型独立实验审计、生产放行 |

以上 48 项和独立 44 项复核的完整范围见 [runbook](experiment_runbook.md#group-year-history-admission-check)。这些为 10-05 记录，不是 10-13 新增实现。警告为既有 Pydantic Config 弃用警告。

10-05 改动后的两组综合聚焦验证为 **154 passed（14.93s）+ 54 passed（1.36s）**，每组仅上述既有警告。[154 项原始输出](../backend/logs/quantitative_rejection_focused_tests.txt) 包含状态传递、SQLite worker、两条 API、历史输入与官方原件 hash 检查；[54 项输出](../backend/logs/major_assignment_observability_focused_tests.txt) 包含未知专业、first-hit、分母、校准/消融/排行/声明消费者及旧快照兼容检查。这 208 项是构造与软件契约验证，不是 208 次模型拟合或录取效果实验。

## 状态与严重性口径

- **已修（限定范围）**：有当前实现与针对性验证；不外推到未经过该边界的入口。
- **仍开**：当前代码可见同一缺口，或有已复现的失败；标明本轮是否只作静态核查。
- **待复核**：只保留历史发现，尚未获得当前复现或闭合证据。
- **外部数据缺口**：缺官方标签、来源、可用时间、lineage 或真实结果，不能靠增加 Agent 或模拟次数解决。
- **P0 发布门**：进入真实家庭/公网前必须闭合，不代表已经发生事故。**P1 决策正确性**：可能改变数据、概率、志愿顺序、尾部风险或签署语义。**P2 证据/工程**：阻碍可靠复核和维护。

## 可行动问题账：数据、预测与志愿表

| ID / 严重性 | 决策失败与状态 | 发现来源与当前证据 | 最小下一步 | 验收与结论边界 |
|---|---|---|---|---|
| D01 / P1 | 同年多专业被当多年，历史不足回退纳入目标年以后数据：**已修（主 MC / fallback 输入范围）** | 10-05 诊断，10-13 重验；`engines/group_year_history.py:121,251`；`docs/experiment_runbook.md:53` | 保留该共享边界，后续入口必须调用它，不恢复数值容错 | 51 行只为 1 个桶；打乱行序结果不变；target=2022 只保留 2021；proxy 不能进入主 MC/fallback。证明输入不变量，不证明效果 |
| D02 / P1 | 已找到官方组线/计划，但尚不能让历史准入：**局部来源已核验，沿革与 availability 缺口仍开** | [28 条来源记录](research_runs/official_group_cutoff_sources.md)；2024 10536/205 官方 rank=71043/quota=210，旧 CSV 缺 provenance；全部真实新记录仍被拒绝 | 在隔离的广东物理官方 snapshot 上补组内成员、选科、沿革和各字段 availability；固定批次/轮次，不能直接混载旧 proxy | 原件 hash/页/行可重建数值；scope 不混；未知字段继续拒绝。找到官方标签不等于三年历史连续，也不能拿投档阶段计划当填报前已知计划 |
| D03 / P1 | 代码复用被误认跨年连续；拆分/合并/改码尚未实现可审核映射：**已修保守拒绝 / 外部映射缺口** | `group_year_history.py:196–205`；当前仅接受有来源且指向 target_year 的 `same` | 先为 D02 切片人工核对 `same`；遇 recode/split/merge/new/discontinued 保留独立身份，再决定是否支持一种映射 | 未知 lineage 必须拒绝；同码异组不能拼接。当前“拒绝复杂映射”是安全边界，不能宣称已支持完整跨年 lineage |
| F01 / P1 | 正确准入后仍缺当前协议下的预测误差、区间覆盖/宽度和概率校准证据：**外部数据缺口 + 待实验** | `group_year_history.py:246` 明示未验证；历史审计 §8 为小样本/proxy；`recommendation/probability_calibration.py:28,115–133` 有历史校准应用接口 | D02/D03 通过后冻结 target/as_of/data，先比较 last-year、稳健多年、简单趋势；按时间留出运行最小切片 | 分别报告位次误差、覆盖/宽度、Brier/校准、关键选科/位次/缺失切片；校准 artifact 必须绑定训练年、来源和适用范围。“有校准器”不等于当前官方组线协议已校准 |
| F02 / P2 | 职业画像 fidelity 历史审计与新准入不兼容：**仍开，10-13 pytest 失败** | `evaluation/career_profile_fidelity_audit.py:39–47,101–143`；历史 JSON 已生成，但当前 missing_target_year；概率不变性在两侧复用同一数值 | 使用明确标识的受控输入适配时间/来源/lineage 协议，并独立调用画像互换前后的真实消费者；不得伪造官方数据或放松准入 | 画像只作用于允许的效用，MBTI/录取概率不变性在实际链路验证；旧五个 true 不视为当前通过 |
| D04 / P1 | 旧 RL 数据生成器在概率失败后独立产生 sigmoid 数值：**仍开（源码确认）** | `rl/realistic_data_generator.py:358–380` 对 MC 异常广泛捕获后按 rank_diff 生成 admission_prob；runbook:117–119 | 将准入失败保留为 missing/rejected；只允许显式命名的 offline synthetic 模式产生模拟标签并隔离其消费者 | proxy 或缺 target/as_of 的输入不能获得“真实概率”；产物标 synthetic 且不可晋级默认策略。未确认所有调用场景，不声称现网已受影响 |
| M01 / P1 | 入组但专业未解析被计作真实尾部损失：**已修（评估与已检查消费者）** | 8 月审计 §8.1/§8.3；`backend/tests/major_assignment_observability_test.py`、`major_assignment_claim_guard_test.py`、`failure_mining_unknown_major_test.py`；54 项聚焦检查通过 | 保留 v2 状态/计数/分母及 proxy basis；历史指标如需重算须冻结旧输入并单独记录，不能直接与 v2 排名 | 3 admitted / 2 resolved / 1 unknown / 1 tail 的反例为 tail=1/2，unknown 单列；全未知=N/A；首命中未知不借后续；新旧分母或不完整标签禁止专业改善/晋级声明。个人真实专业标签仍缺 |
| M02 / P1 | 活跃专业层仍是固定权重启发式，未构成已校准条件分配模型：**仍开数据与效力缺口** | 10-13 追活跃调用：`agents/game_agent.py:519` 调 `recommendation/bundle_risk.py:105`；旧 `MajorAssignmentPredictor` 在 two_stage 引擎构造时实例化，未检索到该引擎调用其预测方法 | 冻结组内成员、分配规则与 target/as_of；取得个人真实专业结果后验证条件分配及不可接受尾部 | 黑名单、可接受比例和最低效用计算不是 `P(major outcome given group admitted)`；旧模块存在不表示线上已采用 |
| P01 / P1 | 逐项 survival 乘积未表达联合相关结果：**仍开，10-13 构造反例复现** | `models/game_matrix.py:194,263–304`；同一 p=0.6 候选单行结果 0.6，复制两行结果 0.84，标记未校准 | 在有限官方切片上构造共同位次冲击/情景输入，验证重复、完全相关、独立极端和换序 | 重复/完全相关不能凭数量提高安全性；此次仅证明统计函数边界，不表示上游必定产生重复组，更不是效果实验 |
| E01 / P1 | 量化拒绝后研究文字/旧 PASS 被当作成功报告：**已修（已覆盖的 legacy 图与两条 API 路径）** | `engines/quantitative_boundary.py`、`backend/tests/quantitative_rejection_boundary_test.py`；独立复核找到 control-plane 和状态白名单绕过，均加反例并修复；154 项聚焦检查通过 | 持续用显式 blocker 清除旧矩阵/报告/批准；只有重新计算出非空有效候选才能清除；其他领域入口另行验收 | 无画像/无位次/引擎失败/无历史/全被筛掉均拒绝；report/critic、状态重注入、路由、两条 API、worker 和轨迹保持拒绝；纯研究正常保留。只证明覆盖的拒绝传播，不替代完整 delivery manifest |

源码路径均相对 `backend/src/`，除非已写完整相对路径。这里的“下一步”是验收工作项，不代表已经运行实验或获得新的官方材料。

## 可行动问题账：人工确认、交付与必要运行时

| ID / 严重性 | 决策失败与状态 | 发现来源与当前证据 | 最小下一步 | 验收与结论边界 |
|---|---|---|---|---|
| H01 / P1 | 人工补充信息未进入恢复后的推荐输入：**仍开，10-13 动态复现** | `pathfinder_harness/runtime.py:757–772,1542–1558`；临时 SQLite 中提交 rank=12000 后，新 HarnessRuntime/worker 读取 rank=null，仍 waiting_human | 为补充建不可变 input revision，绑定 human_request_id、expected revision、actor 和允许字段；恢复读取新版本 | 新 worker 读到补充并进入推荐；重复提交幂等；旧 checkpoint 不覆盖新输入；非法字段拒绝。该探针为 fake flow + 真实 store/runtime，无 provider |
| H02 / P1 | 新 counselor revision 会失效旧签署，但数据/预测/证据/报告变化未完整绑定：**局部已修，完整 manifest 仍开** | `domains/gaokao/plan_facts.py:21–34,134–177`；签署只有 revision_fact_id、plan_version、note | 在现有签署上绑定不可变 manifest：profile/as_of/data/forecast/policy/evidence/slate/report 的版本或 hash | 任一依赖变化即阻断 family projection 和 delivery，直至最新 revision 重签；仅签署版本机制不证明真实身份、知情理解或录取效果 |
| H03 / P1 | replay 与当前可变 Run 共用状态，不能独立证明历史决定：**仍开，10-13 动态复现** | `runtime.py:1571–1585,1972–1985`；只把 Run.status 改为 completed，未增加事件，replay.matches 仍 true 且 projection=completed | 投影只由不可变事件与冻结 artifact 构造，将 execution rerun 单独命名 | 改当前 Run 不改变事件重建；删改 event/artifact 被发现。通过仅证明所覆盖历史投影，不证明 exactly-once |
| H04 / P0 发布门 | 旧交付路径待签署仍允许客户包：**仍开，10-13 动态复现** | `evaluation/delivery_bundle.py:123`；`test_delivery_bundle_smoke.py:95–97` 明确断言 pending_signoff/allowed=true；`main.py:804–839` 返回报告；`InternalDeliveryReview.tsx:581,608,1335` 消费该门 | 统一签署交付判断，pending_signoff 禁止包含最终报告的客户包，缺 allowed 时拒绝；绑定 H02 manifest | 未签/旧签/依赖变化均不能取最终报告；operator evidence gate 仍可阻止部分案例，不能说全部按钮开放；不声称已有真实泄露或交付 |
| S01 / P0 发布门 | 无可信 principal/对象归属的写入与读取，签署身份不可验证：**仍开（关键端点静态确认）** | 8 月审计 P0-1/2；`pathfinder_harness/api.py:238–250` 关键 case/family endpoint；`:327–333` WebSocket 接受 caller 自报 user_id 且先 accept | 在拟用的单条产品路径上加身份和 case/run/task 归属；WebSocket 握手前认证，绑定 actor | 匿名/跨家庭/跨角色读取、审批均拒绝；签署记录身份；未对所有端点做本轮渗透或动态测试，不能宣称实际泄露 |
| S02 / P0 发布门 | Docker 宽范围复制可能把本地配置/日志带入镜像：**仍开（静态确认）** | 8 月审计 P0-3；根 `.dockerignore:1–12` 仍无 env/log 排除；`Dockerfile:31` 为 `COPY backend/ ./` | 增加明确排除与白名单构建检查；另行盘点已经共享的镜像历史 | 构建上下文/镜像扫描不含配置秘密和案例日志；仅确认打包规则风险，本轮未读取密钥、构建、推送或确认泄露 |
| R01 / P1–P2 | 旧 worker 回写、取消、事件顺序：**第二轮已在受控交错中复现，见R04–R06；其他历史项待复核** | 8 月审计 P1-1/3/4/6/7/8/9；第二轮用独立runtime/store与临时库验证三个写入问题 | 分别对取消终态、失效租约写入、事务内序号分配做最小修复；审批缓存/超时重试不沿旧表推断 | 受控交错不等于真实多进程压力测试；不能用单进程smoke或replay matches宣称exactly-once |
| R02 / P2 | 未跟踪领域/runtime 文件多，当前结果不能从干净 clone 重建：**仍开（git status 确认）** | 本轮起始 git status 显示大量已改/未跟踪文件；8 月审计 P1-13 | 保留用户脏树；按获授权的最小切片整理明确文件清单与可复现环境，另行提交/干净检出验收 | 干净 checkout 能加载本次入口并跑聚焦检查；未实施 commit/reset/清理。工作区能跑不等于仓库交付可复现 |
| R03 / P1–P2 | 同次提交独立启动后台 case/run 与 analyze 路径：**10-13 源码确认，动态影响待验** | `frontend/src/App.tsx:309,322`、`features/harness/userFlow.ts:44–63`；`main.py:620` / `harness_control_plane_client.py:78–86`；Compose 默认 CONTROL_PLANE=1 | 先明确产品唯一执行归属与关联 id，再以一次提交仅产生所需 Run 为验收 | 未启动服务测并发或费用，不能声称已产生双倍收费；operator 隐藏不等于鉴权 |

下列历史项没有在两轮核查中升级为当前已确认失败：完整 legacy/API-base 部署路径、readiness、请求/附件/成本限制、依赖漏洞版本、真实 provider E2E、真实多进程压力及R04–R06之外的其他竞态。原始清单仍保存在 [8 月完整审计](2026-08-30-complete-project-audit.md)，以后只在相关产品路径要使用时做有界复核。

## 第二轮补充：数据、约束、证据与恢复反例

本轮先读取《盘点 PathFinder 项目实现进度》（`01a13343-0b3e-7993-9a3f-a751dddbdef1`）的盘点结果，再由三个子 Agent 分查数据、专业约束、交付证据，主 Agent 查运行恢复与前端取消。沿用 `research` 技能与当前工作区，**只更新本问题账和本地复现材料，没有修业务代码、提交 Git、更改默认策略、调用真实 provider 或使用真实家庭库**。本轮改变的是缺陷证据与后续验收条件；所有软件反例均不构成录取效果实验。

相较第一轮，下表记录 **15 条新增或进一步具体化的问题**；H02/S01 的额外读取链验证另列，未重复计数。P1 表示决策或执行正确性缺口，P2 表示底层验证缺口。既有 H04/S01/S02 的 P0 发布门仍然有效。

| ID | 已观察行为与真实边界 | 当前源码定位（相对 backend/src，另标前端） | 最小修复与验收 |
|---|---|---|---|
| D05 / P1 | 实际标签 CSV 只按学校/组键合并。构造广东物理 2025 cutoff=10000，再加入其他省、选科或年份 cutoff=90000，位次50000从未命中变为命中；同范围冲突也取最大值。**真实 loader + backtest 复现，未证明现有历史文件已污染** | `evaluation/backtest_2025.py:96,108`；`evaluation/schemas.py:18`；`evaluation/metrics.py:31` | 标签必须保留完整省/科/校/组/年、来源与冻结时点；不同范围隔离，同范围矛盾拒绝；四种冲突 fixture 不得改变原范围结果 |
| D06 / P1 | 没有任何实际组线标签时，p=.9 的一行仍计作未录取并产生 Brier=.81；输出丢失 `missing_actual_outcome`。**校准调用链复现** | `evaluation/metrics.py:197–212`；`evaluation/calibration.py:87–119,189–200` | 组结果显式区分 observed/missing；缺标签排除二元指标分母并报告覆盖率；零标签时 Brier=N/A，不能算作零录取 |
| D07 / P2 | 三个底层概率入口接受rank=0/-1/1.5；NaN在解析法产生NaN概率、MC产生0且z_score为NaN。**仅底层函数反例；game上层已有非正rank拒绝** | `engines/probability.py:75,120`；`engines/monte_carlo_sim.py:84,222`；上层保护 `agents/game_agent.py:410` | 共享正有限整数校验，含bool拒绝；输出全部有限；不把非法输入数值化为成功/失败概率 |
| F03 / P1 | 默认2025 artifact对历史科 raw .95→.402498、.99→.375643、1→.166866，global也局部递减；实际在线helper同样复现。**真实工件变换错误，非真实考生效果** | `recommendation/probability_calibration.py:64–98`；`agents/game_agent.py:83,673`；`backend/data/probability_calibration_2025.json` | 拒绝非单调/非有限artifact并保留raw与未校准标记；各选科和fallback做密网格及0/1边界验收；重新拟合仍须独立时序验证，不手改系数冒充效果 |
| F04 / P1 | target=2025/as_of=2025-06-01的上下文中，真实在线helper接受标成2099的构造校准器并返回 `probability_is_calibrated=true`。**F01适用性边界具体化，未跑完整game** | `agents/game_agent.py:92–120,673–677`；`recommendation/probability_calibration.py:26–38,138` | 绑定校准训练标签年、可用时间、省科、输入协议和晋级记录；调用端传冻结预测上下文；未来、错范围、旧proxy协议均拒绝 |
| I01 / P1 | 省份、学费上限、完整选科、调剂意愿在 UserProfile 尚无字段，额外传入会忽略；game的历史查询也不传province。精确引擎调用可接受单一错误省份历史；构造game可保留10万元学费/要求化学专业。**能力缺项，不称已支持后的回归；跨省完整game未验** | `models/user_profile.py:32–60`；`agents/game_agent.py:536–543`；`engines/quant_engine.py:295–309`；`models/game_matrix.py:174` | 明确支持省份或强制固定并拒绝其他省；typed硬约束贯穿入口/候选/历史/计划，未知和不支持条件显式阻断；不能丢字段后输出正式可执行表 |
| P02 / P1 | 已支持的 `excluded_cities=['广州']` 仍可输出中山大学，blocker为空。**真实game节点、构造候选/概率输入** | `agents/game_agent.py:733–740`；`utils/city_mapping.py` | 排除城市在硬过滤中执行，不能仅乘评分系数；仅有排除城市候选时应拒绝而非继续凑表 |
| P03 / P1 | 六个可填专业外仍有绝对黑名单专业，表继续服从调剂、标safe，`blacklist_violation_count=0`；正确重算风险后真实RecommendationFlow仍可PASS。**不是全黑名单都能通过，也非真实结果概率** | `models/game_matrix.py:245–249`；`recommendation/major_choice_planner.py:94`；`pathfinder_harness/domains/gaokao/quant/policy.py:64–100` | 黑名单检查覆盖调剂可达的全组，不只六个志愿；不可接受尾部不能作为safe锚；必须拒绝、消除该尾部或得到明确的新约束修订，不能只提醒后判硬门通过 |
| M03 / P1 | 当年专业计划为空时，以历史专业名回填后出现空专业代码、`formal_recommendation_ready=false`，仍输出clean_fit、tail=.04、服从调剂和safe志愿。**真实game节点、构造计划缺失** | `agents/game_agent.py:516–531`；`recommendation/major_choice_planner.py:23`；`recommendation/bundle_risk.py:105` | 当年计划/专业代码/资格缺失只能做待核查候选；未知组内成员与调剂尾部不能判低风险，正式表门必须消费ready状态 |
| M04 / P1 | 新profile重算专业效用后，传入row的旧派生风险仍被保留：两项已标黑名单，row却ratio=0、tail=.138、clean_fit。新options重算bundle为.4675，QuantDecision为.5375，最终Plan仍.138。**真实无mock Flow、单候选构造输入；不是已复现真实画像编辑事故** | `pathfinder_harness/flows/recommendation.py:354–372`；`recommendation/major_choice_planner.py:105` | 画像相关派生字段同时重算并绑定输入版本；row/decision/plan/report须区分各风险定义与一致来源。policy实际取decision/plan风险最大值，不能把本例PASS解释成只看旧低值；.5375低于默认.55 |
| E02 / P1 | HTTP输入塞8张卡，即使 `rejected/generated/not-a-url/not-a-date`，无审核人、无台账，仍8条admitted、6个P0任务满足、gate=pass、human_tasks=0。**真实API/Runtime/Flow/生产adapter/临时库，无外连** | `pathfinder_harness/runtime.py:1360`；`flows/evidence.py:218,330–407`；`adapters/evidence.py:133`（后两者同属pathfinder_harness） | 请求卡保持candidate；仅凭服务器审核回执准入，绑定case/task/claim/source hash/reviewer/status；人工渠道要求按任务策略验证，不能按URL前缀决定；认证本身不能替代此边界 |
| R04 / P1 | 推荐计算中取消先返回cancelled，计算结束又写completed并保存报告，同时存在两种终态事件。**真实runtime/legacy adapter，慢计算为受控fixture** | `pathfinder_harness/runtime.py:1101,1171,1758–1777`；`store.py:279` | 取消成为不可逆终态；结果/checkpoint/事件提交原子检查当前租约与未取消状态；慢调用返回不能重新发布 |
| R05 / P1 | 新Worker已blocked，过期旧Worker迟到又写completed并保存旧报告；投影gate仍blocked、artifact表与投影不一致。**公开恢复API注入过期时点的受控交错，不表示发生频率** | `pathfinder_harness/runtime.py:689,1713,1758`；`store.py:279,499,626` | 每次写入绑定不可复用lease/attempt token；旧执行权不得修改新结果、checkpoint、artifact或attempt状态；不是只测旧进程已退出后恢复 |
| R06 / P1 | 两个不同事件同时读log长度后追加，一条因 `UNIQUE(run_id, sequence)` 失败。**真实_append/store、barrier安排允许交错** | `pathfinder_harness/runtime.py:1955–1970`；`store.py:579–603` | 序号分配、幂等查找、事件写入同一事务；不同key全部落库，同key只落一次；不是负载测试或exactly-once证明 |
| R07 / P1 | 前端caller已abort，真实fetchWithTimeout内部signal仍未abort，请求继续完成。**AST提取当前TS helper执行，非浏览器E2E** | `frontend/src/App.tsx:144–161,296–300,337,360–380` | 合并timeout/caller signal，并按提交代次保护状态更新；旧请求不得覆盖新画像/报告。浏览器乱序影响尚未动态验证，后端Run取消另需显式处理 |

### 新证据、有效控制与尚未覆盖的范围

- **H02 补证**：真实family API只读取CaseFact，新同case Run/artifact没有进入签署判断。追加构造的新依赖工件后仍signed，进一步确认缺manifest绑定；尚无“当前交付工件”选择语义，不能声称这已模拟全部8种依赖的真实更新命令。新增counselor revision则正确返回requires_resignoff，重签恢复，其他case不串入。
- **S01/H04 补证**：family projection已因新revision拒绝时，无凭据调用通用`/artifacts`仍HTTP 200取得构造未签报告。这是内部读取权限缺口，不等于已经发生家庭外泄，也不把operator接口直接称为家庭交付接口。
- **通过的反向控制**：历史准入继续拒绝NaN官方标签、未来availability、错误lineage目标及选科alias冲突；构造game切换INTJ/ESFP未改变输出；真实family revision失效机制正常。未覆盖处不宣称安全。
- **范围限制**：专业/组合探针只有少量候选、固定概率和构造计划/证据；真实Flow探针也直接提供候选和ready标记，不经过主game官方历史准入。它们验证约束与派生字段，不验证45行整表、录取概率、真实风险或现实家庭业务。没有全仓套件、Docker构建/上线、真实provider或浏览器E2E验收。

本轮执行及本地原始材料：

| 执行 | 原始结果 | 脚本/证据 |
|---|---|---|
| 数据边界A–G | 最终probe exit 0；6项发现及4个历史拒绝控制；退出成功表示诊断完成，不表示产品通过 | [报告](../logs/deep_audit_2026-10-13/data/FINDINGS.md)、[脚本](../logs/deep_audit_2026-10-13/data/probe_data_boundaries.py)、[JSON](../logs/deep_audit_2026-10-13/data/probe_data_boundaries.results.json) |
| game约束与真实RecommendationFlow + 四文件既有pytest | probe最终exit 0；**26 passed, 1 warning in 1.02s**；城市/计划缺失/黑名单/字段缺项反例、MBTI独立互换，以及旧row/重算/高tail拒绝对照 | [报告](../logs/deep_audit_2026-10-13/constraints/findings.md)、[game脚本](../logs/deep_audit_2026-10-13/constraints/probe_constraints.py)、[Flow脚本](../logs/deep_audit_2026-10-13/constraints/probe_stale_bundle.py) |
| 证据与签署新反例 + 五文件既有pytest | probe最终exit 0；**26 passed, 1 warning in 2.82s**，但新准入反例仍通过错误路径 | [报告及命令](../logs/deep_audit_2026-10-13/delivery/findings.md)、[探针输出](../logs/deep_audit_2026-10-13/delivery/probe_output.txt)、[pytest](../logs/deep_audit_2026-10-13/delivery/focused_pytest.txt) |
| runtime五文件既有pytest | **22 passed, 1 warning in 7.71s**；不能覆盖下列新受控交错 | [报告及命令](../logs/deep_audit_2026-10-13/runtime/findings.md) |
| runtime三种交错 + 前端helper取消 | 两脚本exit 0，四项`violation=true`；独立Agent已复核源码/脚本与结论边界 | [runtime脚本](../logs/deep_audit_2026-10-13/runtime/reproduce_runtime.py)、[原始JSON](../logs/deep_audit_2026-10-13/runtime/observations.json)、[前端脚本](../logs/deep_audit_2026-10-13/runtime/probe_frontend_abort.cjs)、[JSON](../logs/deep_audit_2026-10-13/runtime/frontend_abort_observations.json) |

上述日志属于现有Git忽略的`logs/`，保留在本机；不能假称干净clone自带这些新增反例。data/constraints/runtime目录另含相关源码SHA-256。三组既有pytest可能与第一轮覆盖重叠，不合并为全仓通过数量。探针编写期间的fixture缺列/必填字段、Windows socketpair防外连误拦及临时SQLite清理失败已在各分报告披露，最终版本完成；这些探针基础设施错误未计作项目缺陷。专业Flow的quota由120修正为实际8专业合计80后重跑，关键反例不变。

## 下一轮最值得投入的三个切片

1. **先修可离线验证的数据与校准边界，再接一个官方切片。** 最小首片可选D06：缺实际标签不计作未录取；随后分别验收D05完整标签身份、F03/F04无效校准拒绝。同时按D02/D03补少量官方组线/计划/公开时间/lineage；冻结后才比较三基线。不得因旧榜单有数值就绕过这些前提；D04 synthetic fallback仍需隔离。
2. **让正式志愿表兑现用户硬约束。** 各自以P02排除城市、P03调剂黑名单、M03缺当年计划、M04派生风险重算为独立失败切片；I01先明确实际支持范围。不扩大模型复杂度，也不把SAFE标签解释为尾部已被验证安全。
3. **在家庭试用前封闭证据、人审和结果发布。** 先封E02自报审核卡准入及H04未签报告读取，再串H01输入修订与H02最新manifest签署；推荐执行结果提交需同时满足R04/R05取消与租约约束。S01/S02公网发布门仍不可跳过。每次只做一个有反例的最小修复，不新增调度平台。

任何定量实验仍执行 `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`；失败 MINI 不升级。公网或真实家庭试用还必须完成 S01/S02 等发布门。当前不启动大模型扫参、RL 晋级或广泛 UI 改造。

## 历史材料如何使用

- [2026-08-30 完整审计](2026-08-30-complete-project-audit.md)：保存当时的动态反例、测试和发布问题；本页引用其问题 ID，当前状态由上表覆盖。
- [2026-09-22 历史复盘](2026-09-22-pathfinder-history-review.md)：保存产品目标、历史转折、证据等级和 9 月源码发现；不是与 AGENTS.md 并列的路线。
- [实验 runbook](experiment_runbook.md)：记录程序、10-05 group-year 原始验证与边界。历史 581 项、23 个 synthetic profile 等数值只能带原日期/协议引用。
- 新调研必须服务于上表一个具体失败，默认每个瓶颈最多三篇直接相关材料，并写清采用机制、拒绝内容与本地验收；引用数量不代表进展。

## 2026-10-13 聚焦验证命令

以下为本轮实际命令；每段在注释目录的独立 shell 执行，环境变量不跨段继承；测试结果在本页前部。不是全仓测试清单，不运行训练、联网 provider 或真实家庭交付。

```powershell
# C:\PathFinder；136 passed
$env:PYTHONPATH='backend/src'
backend\.venv\Scripts\python.exe -m pytest backend/tests/group_year_history_test.py backend/tests/official_cutoff_manifest_test.py backend/tests/major_assignment_observability_test.py backend/tests/major_assignment_claim_guard_test.py backend/tests/failure_mining_unknown_major_test.py backend/tests/quantitative_rejection_boundary_test.py -q -p no:cacheprovider
backend\.venv\Scripts\python.exe backend/scripts/diagnose_group_year_history.py
backend\.venv\Scripts\python.exe deploy/harness/check_static.py

# C:\PathFinder\backend；13 passed
$env:PYTHONDONTWRITEBYTECODE='1'
./.venv/Scripts/python.exe -m pytest -p no:cacheprovider -q tests/harness_gaokao_case_facts_test.py tests/harness_gaokao_case_facts_api_test.py tests/harness_gaokao_projection_test.py src/test_first_hit_prefix_smoke.py src/test_volunteer_plan_probability_boundary_smoke.py src/test_delivery_bundle_smoke.py

# C:\PathFinder\backend；15 passed
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m pytest -q tests/harness_health_test.py tests/harness_bootstrap_test.py tests/harness_control_plane_client_test.py

# C:\PathFinder\backend；1 failed, 3 passed, 10 deselected
.\.venv\Scripts\python.exe -m pytest -q src/test_career_profile_fidelity_audit_smoke.py src/test_agency_command_center_smoke.py src/test_backend_api_status_smoke.py -k "career_profile_fidelity_audit or agency_command_center"

# C:\PathFinder\frontend
npm run build
npm run lint
node --test src/components/StudentCareerProfile.test.mjs src/components/InternalDeliveryReviewReviewedEvidence.test.mjs src/components/EvidenceAutopilotApi.test.mjs src/components/EvidenceAutopilotRealCaseCounselorDecisionDeliveryPreview.test.mjs

# C:\PathFinder；独立子 Agent 执行，第二条与上组重叠
node frontend/src/components/EvidenceAutopilotRealCaseCounselorReviewDecision.test.mjs
node frontend/src/components/EvidenceAutopilotRealCaseCounselorDecisionDeliveryPreview.test.mjs
```

交付 pytest 命令中的 `test_first_hit_prefix_smoke.py` 仅有 main()，没有被 pytest 收集执行；本轮首命中证据来自独立重复候选 probe。临时 probe 只使用构造数据：H01 通过 fake recommendation flow 请求 rank，再以真实 store/runtime 保存回答并由新 runtime 恢复；H03 只更新该临时库 Run.status、不增加事件；P01 复制相同 VolunteerChoice；H04 调用现有 smoke 的真实 delivery builder。它们不接入真实用户案例。
