# 高考志愿填报、匹配机制与认知风险：研究综述

## 当前适用结论与最小预测实验协议（2026-10-05）

**当前结论：先补足可追溯的官方专业组年度投档位次及组沿革，再比较三个简单预测器。现有代码和历史综述都不能证明下一年投档位次已可可靠预测。** 本节依据当前 `AGENTS.md`、本地代码及下列三个一手资料页面整理；状态为 **PLAN 草案，未通过数据准入，未运行 MINI_RUN/FULL_RUN，不改变默认策略**。

原第 1–10 节保留为历史研究笔记，未在本轮重新核验其中全部文献与数值。其“决策 harness”“认知/情绪层”等扩展不是当前路线；“计划越多越稳”等说法只是待检验假设，不能直接变成概率权重。唯一稳定产品契约仍是 [AGENTS.md](../AGENTS.md)：官方 cutoff-rank forecast → ordered portfolio → evidence → human review → delivery gate。

### A. 这轮解决什么、暂时不解决什么

| Drift Gate | 本轮边界 |
| --- | --- |
| 核心决策失败 | 把同年多专业当多个历史年份、把平均专业位次当官方投档线，以及在没有年度留出误差时把模拟分位数解释为已校准风险 |
| 改变的产品产物/指标 | 先定义可审计的专业组下一年位次预测记录、MAE 与区间覆盖/宽度的评估口径；本轮仅更新研究协议 |
| 验证数据与真值 | 固定省份、科类、批次/轮次范围内的官方 group-year cutoff rank；每条关联官方来源、版本、可得时间及到目标年的组沿革 |
| 最小充分机制 | 同一输入清单上的 last-year、最近三年中位数、三年简单趋势；统一 rolling-origin、历史残差池和失败输出 |
| 不会证明 | 不证明录取概率校准、专业分配尾部风险降低、组合安全、真实家庭收益或交付可用；本轮没有新增效果证据 |

### B. 当前代码证据与尚缺的东西

| 已核对入口 | 实际作用 | 不能据此声称 |
| --- | --- | --- |
| [group_year_history.py](../backend/src/engines/group_year_history.py) | 一组一年一个证据桶；官方标签/来源、quota、`available_at`、`as_of`、指向目标年的 `same` lineage 均有准入检查；元数据明确 `calibration_status=not_validated` | 准入通过不等于官方来源已被独立核实，也不等于预测有效；当前尚不支持 recode/split/merge |
| [monte_carlo_sim.py](../backend/src/engines/monte_carlo_sim.py) | 近三年加权位次、MAD 或默认 5% 波动、quota/sentiment 修正后抽样；输出模型内部的分位数 | 模拟的 90%/95% 区间不是经验覆盖证明；增加 `n_simulations` 只减少数值抽样误差，不能增加真实年度样本 |
| [evaluation/baselines.py](../backend/src/evaluation/baselines.py) | 从同一候选池构建 probability-only、safe-first 等**志愿排序/组合消融** | 不是 last-year / robust multi-year / simple-trend 的 cutoff forecasting 基线 |
| [evaluation/calibration.py](../backend/src/evaluation/calibration.py) | 依据冻结志愿及实际结果构造 choice-level 概率诊断 | 同一个 group-year 在多个 profile/choice 中重复出现，不能算更多独立投档线或年度 |
| [evaluation/quant_tuning.py](../backend/src/evaluation/quant_tuning.py) | 按 case_id 或行序划分概率混合权重的 train/holdout | 不能替代按目标年份隔离的位次预测回测 |
| [group_year_history_diagnostic.json](../backend/logs/group_year_history_diagnostic.json) | 已有本地诊断记录：长沙理工 10536/205 的 2024 年 51 条专业记录合成一个诊断桶，0 条获准官方年度观测 | 此个例不能推出整个数据集的准入率；不能把 51 改称 51 年或 51 个官方组样本 |

因此当前阻塞在真实数据契约和独立年度验证。最小下一步是官方年度适配器及数据清单；不再新增预测框架或大模型。输入准入的已有检查与数值诊断见 [experiment_runbook.md](experiment_runbook.md#group-year-history-admission-check)。

**官方快照接入的当前限制（2026-10-05 聚焦复核，未修复这些准入规则）**：

| 证据类型 | 核查结果 | 最小适配器要求/仍应拒绝的条件 |
| --- | --- | --- |
| 静态代码与测试阅读 | `rank_source`、`lineage_source` 只检查非空；通过的测试使用 `fixture://`。`_source_sha256` 来自本地 CSV，并非自动核验原始 PDF | 独立绑定官方 PDF URL/hash、页码、表格行及原列头；非空字符串不能充当内容审计。专业组计划人数与投档人数分开存，只有明确计划列可映射 `group_quota` |
| 构造探针，真实调用 `build_group_year_history` | 一条完整 fixture、`target_year=2025`、`as_of=2025-12-31T00:00:00+08:00` 返回 `forecast_eligible=True` | 当前只限制 `as_of` 不晚于目标年，未检查官方填报截止/投档公布日期；适配器需冻结 scope 的决策截止和来源，规则尚待单独冻结 |
| 构造探针，真实调用同上 | 两条人为赋予不同 `batch`、其他键和官方数值相同的 fixture，合并为一条获准年度观测 | batch/round 不在当前 KEY 或校验中；官方 snapshot 须先限定单一批次/轮次，不能把常规和征集混载。这个探针不代表已发现真实数据混批 |
| 构造探针，真实调用同上 | 一条完整官方 fixture 加一条缺省份的 legacy proxy，返回 `forecast_eligible=False`，包含 `multiple_group_identities` 与来源/lineage 缺失原因 | 不把新官方 CSV 直接丢进旧 `data/` 混载以期待解锁；通过具名、scope 固定的官方 snapshot 输入，旧 proxy 保留诊断身份，不补造省份或沿革 |
| 静态代码与既有测试阅读 | 当前准入可以接收一条完整年度 fixture；不检查三年历史/校准残差量 | 数据接入通过与预测可用性分开；下文年数、区间不足和降级协议尚未在 MC 实现 |

三次探针只验证构造输入下的边界行为，不是官方数据接入验收、年度实验或效果证据。本轮未修改 `as_of`/batch/source 准入规则。已找到的官方记录及原字段核验在 [official_group_cutoff_sources.md](research_runs/official_group_cutoff_sources.md) 维护；即使单年排位被核实，未知跨年沿革也必须继续拒绝，不能按组码自动连接。

### C. 只采用三个一手页面中的必要机制

| 一手来源（2026-10-05 阅读） | 采用的机制 | 明确不采用/不外推 | 本地验收 |
| --- | --- | --- | --- |
| Hyndman & Athanasopoulos, *Forecasting: Principles and Practice*, [5.2 Simple methods](https://otexts.com/fpp3/simple-methods.html) | 将上一观测与 drift 作为必须比较的简单基线；中位数版本是本地鲁棒基线选择，不是该节的原结论 | 不照搬季度季节性；不因基线简单就认定它最优；不把市场价格预测成功外推为教育价值 | 常数年度序列三法一致；等差序列 drift 得到下一项；打乱原始专业行后年度预测不变 |
| 同书 [5.10 Time series cross-validation](https://otexts.com/fpp3/tscv.html) | 每个预测 origin 只使用测试年份之前的观测，按多个年度 origin 评估 | 不随机拆专业行，不用未来年份预测过去；训练拟合残差不充当年度预测误差 | 每个训练/校准记录均早于测试 origin；目标年度及更晚数据注入后输出不变或明确拒绝 |
| Angelopoulos & Bates, [*A Gentle Introduction to Conformal Prediction*, v6](https://arxiv.org/abs/2107.07511v6)，重点 §1.1、§3.1、§4.6 | 校准误差分位数使用有限样本次序统计量；区分边际与分组覆盖 | 不声称池化后的高考年度残差满足交换性；不把整体覆盖外推为每组/每年覆盖；不声称近期加权可自动消除分布漂移 | 手工校验分位数索引、小样本无有限区间、切片覆盖及目标年残差污染；输出必须携带 `empirical_only` 和来源年份 |

上述来源支持方法与限制，不提供高考预测效果证据。以下阈值、窗口和分层均为待冻结的本地实验选择，不是论文推荐值。

### D. 冻结同一份输入与预测时点

**研究问题**：对于目标年 `T`、决策时点 `as_of_T` 已公布的有效院校专业组，三种简单历史预测哪一种能以更小位次误差和更有用的区间预测该年官方首轮投档位次？本协议只评估 Layer 1。

1. **范围先锁定**：选一个省份、一种科类、一种招生批次/轮次；同键不同批次不得混为一条。组的最小主键仍是 `province + subject_group + school_code + major_group_code + year`，批次/轮次是本次数据集的固定 scope。特殊招生及征集志愿暂不混入。
2. **一条真值**：每个键最多一个明确官方 `official_cutoff_rank`。重复的相同官方记录去重并保留来源；冲突记录退出，不取平均/最大值裁决。专业最低位次、平均位次、由分数反推的位次均单列 proxy，不能进入主结果。官方并列位次/同分排序口径也要保留；阈值事件不直接等价于个体真实录取。
3. **时间契约**：逐目标年冻结带时区 `as_of_T`，必须早于该 scope 的填报截止和该年投档结果公布；日期须来自该年官方安排，不用统一猜测的日历日。历史位次、组定义、lineage 和 quota 的 `available_at <= as_of_T`；缺发布时间/存档证据则拒绝。评估真值可以在之后获得，但只能进入单独、不可被预测器读取的 evaluation snapshot。
4. **沿革**：所有输入年须有指向目标组、在 `as_of_T` 前可得的证据。当前准入仅支持 `same`。recode 需要一对一映射与语义延续证明的另行审计；split/merge/new/discontinued/unknown 不自动借用旧组历史。沿用数字代码不构成连续性证明。
5. **共同输入**：三法消费完全相同的 manifest、目标组清单、年度顺序和 `as_of_T`；主比较要求 `T-3,T-2,T-1` 连续三年均有合格官方观测。候选组全集依据 `as_of_T` 已知的当年招生目录确定，不能由事后“实际有投档结果”反向筛选；事后缺真值须报告而非默默丢弃。
6. **不加可疑特征**：第一版不使用舆情、LLM 评分、quota 增减修正或本年度事后信息。现有边界要求的 group quota 仍保存及审计，但不据此制造默认波动；缺失时照现有严格准入退出，不放宽它来凑样本。跨省、科类不混池；考生总量变化只作切片解释，暂不靠事后总量标准化。
7. **重放清单**：保存 scope、source URL/hash、source revision、official/proxy 类型、row locator、lineage/hash、`available_at`、`as_of_T`、target years、代码版本、参数、缺失策略、被排除键及原因；结果逐条保存输入清单 hash。数据 hash 改变后旧结果失效。

### E. 三个预测器与降级表

记前三年官方位次为 `r[T-3], r[T-2], r[T-1]`，数值越小表示竞争越强。三法都先生成实数预测 `p_raw`，再取 `p=max(1,p_raw)`；保留未裁剪值与裁剪标记，计算误差用实数，不提前取整。没有 `as_of_T` 前可得的合法排名上限时不编造上限。

| 名称 | 三年主比较的固定计算 | 最小历史与行为 |
| --- | --- | --- |
| `last_year` | `p_raw = r[T-1]` | 必须有上一年可连接的官方值 |
| `robust_median3` | `p_raw = median(r[T-3], r[T-2], r[T-1])` | 固定三年窗口，抵抗单个极端年；不宣称能适应结构变化 |
| `simple_drift3` | `p_raw = r[T-1] + (r[T-1] - r[T-3])/2` | 采用最小的直线 drift，不搜索窗口/斜率收缩；三年门槛是保守协议选择，尽管二年也可代入公式 |

三者不是同一个统计损失下的最优估计器；比较以预先指定的 MAE 为主、RMSE 为补充，禁止见结果后切换主指标。drift 使用端点，是一个容易被端点异常年击败的对照，不是“更高级”的默认方案。

| 数据状态 | 明确输出/降级 | 禁止行为 |
| --- | --- | --- |
| 连续三年且全部准入 | 三法主比较；若有合格历史残差池，再输出经验区间 | 不将内部抽样分位数写成验证覆盖 |
| 仅上一年有效 | 仅 `last_year_reference` 点参考，`history_status=one_year`；不能独立构成产品 forecast，区间不足时 `forecast_status=insufficient_calibration` | 不由一条值计算方差或默认 5% 波动 |
| 上一年及再前一年有效 | 仅上一年参考；两年中位数可作具名诊断但不混入 median3 主表，trend 不启动 | 不宣称有稳定趋势或充分区间校准 |
| 三条历史但缺上一年/年份断档 | 无三法主比较；上一年缺失即输出 `missing_last_year`，旧值只展示为有年份的证据 | 不把“最近一次”伪称“去年”，不填补年份 |
| lineage 未知、split/merge/new/discontinued，或当前不支持的 recode | `unsupported_or_unknown_lineage`，不跨组拼接；停用数值预测并进入人工补证 | 不直接放宽区间就称问题解决 |
| 官方位次、范围身份、来源、quota 或可得时间缺失/冲突 | 保留证据与拒绝原因，`forecast_status=not_admitted` | 不用 proxy、全体均值、任意 prior 冒充官方值 |
| 有点预测但无合格残差池 | 区间为 `null`，`calibration_status=insufficient`；不输出录取概率 | 不用零宽度区间、抽样次数或全范围区间伪装可用预测 |

该表是拟实施的离线输出契约，不声称当前 MC 已按此降级。

### F. 时间留出与经验区间

**外层验证**采用 expanding rolling-origin，一次预测下一年：目标 `T` 的所有拟合/校准信息仅来自 `<T` 且当时可得的记录；每个历史 origin 都重建当时 lineage 和特征。不要采用“留一年、其余所有年份训练”的普通 LOYO，因为未来年份会泄漏到早年预测。最晚有官方真值的年份作封存确认集，较早 origin 仅用于开发与候选选择；封存确认集一旦看过，后续调整须新版本并标记为探索，不能继续叫独立确认。

**区间的本地候选**固定为基于历史一步预测误差的相对尺度区间。每个模型在同一份合格历史 origin/组清单上产生 `s_i=abs(r_i-p_i)/max(p_i,1)`；这不是训练拟合残差。对当前 origin 只用它之前、结果当时已可得的残差。同一 `group-year` 只算一次，同组不同学生/profile 不复制残差。默认池固定为相同省份+科类+批次/轮次、此前最近三个可用 target 年；模型各自校准，但池的键清单必须相同。

对名义覆盖 `1-alpha`，取 `k=ceil((n+1)*(1-alpha))`；`k<=n` 时取升序残差的第 `k` 项 `q`，输出 `[max(1,p-q*max(p,1)), p+q*max(p,1)]`。使用精确次序统计量而非含糊的插值分位数。主覆盖为 90%，80%/95% 为诊断；当 `k>n` 或残差池少于两个不同 target 年时输出区间不足。90% 时 `n<9`、95% 时 `n<19` 无有限次序统计量；达到 9/19 仅意味着能计算，绝不表示足够校准。区间若供整数排名展示，下界向下、上界向上取整。

**先查年份数量，避免注册无法执行的实验**：连续三年拟合加一个留出年，至少四个年度数据才有一次三法点预测检验；再要求两个更早 origin 的残差后，至少六个年度数据才有第一个可检验区间的 origin，两个区间测试 origin 至少需要七年。这是上述窗口规则的算术下界，还未计入官方标签、lineage 和发布时间的缺失。多个 target 年也不意味着统计独立。若只有四年，只交付点预测诊断和“区间证据不足”，不能跨入效果晋升；不得通过降低准入、复制专业行或事后借用测试年残差补足。

这里**只借用校准构造，不主张已获得 conformal 有限样本覆盖保证**。传统保证需要校准与新样本在相应机制下可交换（i.i.d. 是常见充分条件）；高考同年各组受共同政策/偏好冲击，同组跨年相关，院校层级和 quota 异质，年度市场漂移，且 rolling-origin 会更换拟合样本。按省份/科类分池或除以预测值并不消除这些问题。协议必须写 `calibration_status=empirical_only`，并报告真实年度覆盖；不能说某个专业组有保证的 90% 覆盖，也不能从一个 90% 区间反推出个人录取概率。

### G. 预注册输出、判断门槛与停止条件

| 项目 | 固定输出/规则 |
| --- | --- |
| 真样本数 | 逐年 group-year 数、distinct school 数、distinct target 年数；另报 raw major rows、排除原因、缺真值率、可预测率、可输出区间率；simulation count 单列为计算量 |
| 位次误差 | MAE 主指标、RMSE 和有符号偏差辅助；先给逐年指标，再给年份等权均值，附 pooled-group 结果；三法使用共同键配对比较 |
| 区间 | 每个覆盖水平的 coverage、平均/中位 width、interval score、上下两侧漏覆率；缺区间行不混作“覆盖失败”或自动删掉，另报 abstention 分母 |
| Interval score | `U-L + (2/alpha)*(L-y)*I(y<L) + (2/alpha)*(y-U)*I(y>U)`；与区间宽度/覆盖共同读取，不能靠无限放宽区间取胜 |
| 关键切片 | 按 target 年、历史年数、最近官方位次固定段（≤1万、1–3万、3–6万、>6万）、目标年已知 quota（≤10、11–30、>30）、lineage 状态及缺数据原因；小切片保留分母并标记不稳定 |
| 依赖性 | 展示逐年配对差值及 leave-one-target-year-out 稳健性；只有 1–2 个测试年时不报告伪精确显著性；不以逐组 i.i.d. bootstrap 或 MC 次数缩窄年度不确定性 |
| 概率/Layer 2/组合 | 概率校准、不可接受专业尾部、组合 first-hit safety 分开保留为 `not_evaluated`；位次阈值回放不等同个体实际录取结果 |
| 原始输出 | 一行一个 `model + target group + target year`，含预测、区间/缺失状态、真值引用、数据/as-of/lineage/参数/hash、校准池年份及大小；统一保存未入组原因，不只交平均指标 |

候选比较的预设门槛：相对 `last_year`，较复杂基线须在开发 origin 的年份等权 MAE 至少下降 5%，且每个有至少 30 个 group-year 的关键切片 MAE 不劣化超过 10%；90% 区间总体及这些切片覆盖至少 85%，interval score 不劣于 last-year 配套区间。数字是**离线筛选容忍度**，不是安全交付或“校准成立”的标准；小切片/缺失切片不能按通过处理。须在封存年份仍满足门槛，且逐年差值无明显反转；不满足、封存年不足或来源审核不完整即无胜者，保留简单基线为研究参考。该过程最多提名离线 shadow 候选，**不自动晋升默认概率/志愿策略**。

阶段严格执行 [experiment_runbook.md](experiment_runbook.md) 与 `AGENTS.md`：

1. **PLAN**：先输出数据可用性表、manifest、确切 origin 年份/省份/科类/批次、各年 `as_of` 来源、封存年与全部参数，并记录审查结论。当前这些真实数据字段未齐，因此本节不是已放行实验。
2. **MINI_RUN**：仅在 PLAN pass 后，用小规模真实官方记录做数据流重放，检查重复行、来源冲突、未来年、不可得时间、未知 lineage、缺校准、常数/等差构造输入；构造输入单独标识，不能进入真实 MAE。任一泄漏或来源失败即停，不能用增大样本覆盖错误。
3. **FULL_RUN**：MINI_RUN pass 后跑清单内全部 origin 和三法，不临时加入复杂模型；没有足够旧 origin 形成区间池，则完整记录 abstention，停止区间效果主张。
4. **MONITOR**：逐 origin 记录 eligible/excluded/failed 数、耗时、输出完整性；任务结束/日志条数都不是 AUDIT pass。
5. **AUDIT**：独立核对来源、真值、时间切分、重复样本、配对共同键、异常切片、封存年与所有失败案例；任何数据版本变动重跑受影响 origin。
6. **HANDOFF**：在已有状态/实验记录中写原始结果及继续/停止决定；只有走完 AUDIT 才允许效果结论，进入产品还需另做概率、两层结果、组合、人工签署与交付门禁验证。

本轮完成的是代码边界与一手方法核验及协议整理；未新增离线预测脚本，因为缺官方年度清单时新增一个未被真实数据验收的计算入口并不能解除当前阻塞。

---

## 历史研究笔记（原第 1–10 节，保留供追溯）

## 1. 核心问题

高考志愿填报不只是“根据往年分数线推荐学校”，而是一个由匹配机制、考生策略、信息不对称、群体预期和后悔风险共同构成的高风险决策市场。合理的项目定位应该从“录取概率预测”升级为“匹配机制约束下的认知与风险决策辅助”。

一句话记忆：

> 高考志愿不是静态推荐，而是在机制、信息和情绪共同作用下做风险选择。

## 2. 文献主线一：匹配机制、稳定性与合理妒忌

匹配理论的基本概念来自 Gale-Shapley 延迟接受机制。后续学校选择研究把录取机制分成即时接受机制、延迟接受机制和平行机制，并比较它们在策略性、稳定性和公平性上的差异。

在学校选择和高考录取中，“合理妒忌”是衡量匹配不稳定和不公平的重要指标。直观地说，如果学生 A 的优先级高于学生 B，却更喜欢 B 被录取的学校，那么 A 对 B 存在合理妒忌。没有合理妒忌通常意味着匹配更稳定、更公平。

| 文献 | 核心结论 | 对项目的启发 |
| --- | --- | --- |
| Gale & Shapley (1962) | 延迟接受机制给出稳定匹配的经典框架 | 高考录取可以被看作匹配问题，而不是普通排序问题 |
| Abdulkadiroglu & Sonmez (2003) | 学校选择机制需要兼顾策略激励和公平 | 推荐系统要解释机制约束，不只是给列表 |
| Pathak & Sonmez (2008) | Boston / IA 机制会让复杂策略伤害不熟练家庭 | “割韭菜感”可理解为机制复杂度下的信息弱势 |
| Chen & Kesten (2017) | 中国平行机制介于 IA 和 DA 之间，较 IA 更稳定、更少可操纵 | 平行志愿降低风险，但不等于没有策略问题 |
| Kang, Ha, Song & Zhou (2025 working paper) | 平行机制减少合理妒忌、落榜和复读，中等成绩学生改善更明显 | 中分段用户应作为重点风险人群 |

一句话记忆：

> 合理妒忌把“我是不是被不公平地挤掉了”变成可计算的匹配稳定性问题。

## 3. 重点论文：康乐等关于合理妒忌的研究

康乐、哈巍、宋阳、周森的论文《Matching Mechanisms, Justified Envy, and College Admission Outcomes》直接对应南京大学讲座主题。论文使用 2005-2011 年数百万考生个体数据，比较即时接受机制和平行机制下的合理妒忌与学生结果。

主要发现：

| 发现 | 含义 |
| --- | --- |
| 平行机制显著降低合理妒忌 | 机制改革提高了匹配稳定性 |
| 平行机制减少未录取和复读 | 机制设计影响真实教育结果，不只是理论公平 |
| 中等成绩学生合理妒忌更高，收益更大 | 中分段更容易被机制、策略和拥挤影响 |
| 平行志愿数量增加的效果不一定线性 | “多填几个”不必然等于更公平或更优 |
| 低 SES / 贫困地区学生合理妒忌更高，但改革缩小差距 | 信息和策略能力差异会转化为匹配不公平 |

项目启发：

> 系统不应只输出“你能上哪些学校”，还应输出“这个方案是否容易产生后悔、妒忌或被低分竞争者挤占的感受”，也就是 ex-post regret / justified envy proxy。

一句话记忆：

> 康乐这条线证明：志愿填报的核心风险之一是匹配稳定性，而不是单个学校概率。

## 4. 文献主线二：中国高考平行志愿改革的经验研究

中国高考录取机制提供了天然实验：不同省份在不同年份从顺序志愿 / 即时接受机制转向平行志愿机制。

| 文献 | 数据和方法 | 核心结论 |
| --- | --- | --- |
| Ha, Kang & Song (2020) | 全国 Tier I 高校录取面板，DID / event study | 从 IA 到平行机制提高匹配稳定性，第一平行志愿带宽更大时效果更强，但非线性 |
| Chen, Jiang & Kesten (2020) | 省份局部改革自然实验 | 平行机制后学生填更多学校，第一志愿更敢填高层次学校，匹配更稳定 |
| Bo, Liu, Shiu, Song & Zhou (2019) | 2005-2011 行政数据 | 平行机制约降低 6% 错配；知分填报约降低 18% 错配 |
| Pu (2021) | 广西、河北、四川反事实模型 | BM 与 DA 在福利上可能存在权衡，不是所有维度 DA 都更好 |
| Chen, Kesten 等动态机制研究 | 内蒙古动态机制，理论与实验 | 信息实时反馈能降低部分不确定性，但也引入策略和时间压力 |

项目启发：

> 你的系统可以把“机制理解”变成一个模块：先解释用户所在省份的志愿机制，再判断用户是否在用错误的机制直觉做决策。

一句话记忆：

> 平行志愿改善稳定性，但仍留下信息、策略和偏好表达问题。

## 5. 文献主线三：偏好、信息误差与策略错误

高考志愿的用户问题不只是“不知道能不能上”，还包括“不知道自己真正偏好什么”和“误解专业、学校、就业与风险”。这与偏好估计、信息干预和行为错误文献相连。

| 文献 | 核心结论 | 对项目的启发 |
| --- | --- | --- |
| Fack, Grenet & He (2019) | 即便在策略简单机制下，不能简单把申请列表当真实偏好 | 系统要区分 stated preference 和 inferred preference |
| Shorrer & Sovago (2017) | 在策略简单环境中，申请者仍会犯明显错误 | 不能假设用户理解机制和机会成本 |
| Wiswall & Zafar (2015) | 信息实验会改变学生对专业收益和能力的信念 | 专业误解纠偏可以改变选择 |
| Conlon (2017) | 学生对不同专业收入风险估计较差，风险信息会改变偏好 | 报告不能只给平均收入，要给风险分布 |
| Leighton & Speer (2024) | 专业选择受就业、课程难度、工作灵活性等多维信息影响 | 不能把“就业薪资”当唯一专业价值 |

项目启发：

> 应增加 `Preference Elicitation` 和 `Misconception Correction`：系统先识别用户对专业/学校的隐含假设，再判断这些假设是否来自误解、焦虑或热门叙事。

一句话记忆：

> 用户填的志愿不一定是真偏好，可能是信息误差和焦虑后的表面选择。

## 6. 文献主线四：羊群行为、信息级联与“热门专业加速期”

你提出的索罗斯“加速期”可以更学术地接到信息级联和反身性上。高考志愿市场中，往年分数线、机构推荐、短视频叙事和家长焦虑会相互强化：大家认为某专业热门，于是报考人数增加；报考增加推高录取位次；位次上升又被解释为“更有价值”，形成自我强化。

对应理论：

| 理论 | 对高考志愿的解释 |
| --- | --- |
| 信息级联 | 当个体不确定时，会观察前人的选择，往年录取线成为“他人行动”的信号 |
| 羊群行为 | 家长和考生追逐热门专业，可能忽视自身适配 |
| 反身性 | 群体对专业价值的认知会影响报考行为，报考行为又改变录取线这一“价格” |
| 情绪放大 | 滑档恐惧、浪费分焦虑、学校 title 焦虑会改变风险偏好 |

项目启发：

> 应加入 `Crowding / Reflexivity Risk`：识别某院校专业是否处于热度加速期，提醒用户区分“真实价值提升”和“报考拥挤推高”。

一句话记忆：

> 分数线上涨不一定代表价值上涨，也可能代表群体预期拥挤。

## 7. 与 GaokaoAgent 项目的结合

基于上述文献，项目可以从“推荐系统”改造成“四层决策 harness”：

| 层 | 目标 | 输出 |
| --- | --- | --- |
| 机制层 | 解释省份平行志愿规则、投档和退档逻辑 | `MechanismProfile` |
| 概率层 | 估计专业组录取概率、波动、冲稳保 | `GameMatrix` |
| 认知层 | 识别专业误解、学校 title 偏差、群体热度 | `PerceptionRisk` |
| 情绪层 | 识别滑档恐惧、浪费分焦虑、后悔风险 | `EmotionRisk` |
| 审计层 | 检查保底、黑名单、证据、合理妒忌 proxy | `AuditResult` |

新增 schema 建议：

```json
{
  "mechanism_profile": {
    "province": "广东",
    "mechanism": "parallel",
    "choice_unit": "院校专业组",
    "one_shot_submission": true,
    "dropout_risk_after_admission": "medium"
  },
  "crowding_risk": {
    "entity": "计算机类",
    "heat_level": "high",
    "acceleration_signal": "recent_cutoff_rank_rising",
    "warning": "该专业可能存在群体预期推高风险"
  },
  "misconception_risk": {
    "assumption": "AI 专业等于大模型算法岗直通车",
    "correction": "本科 AI 仍以数学、统计、编程和工程基础为主，就业路径并不唯一"
  },
  "regret_risk": {
    "loss_aversion": "high",
    "prestige_anxiety": "medium",
    "likely_regret": "因害怕浪费分而过度冲刺"
  }
}
```

一句话记忆：

> 下一版项目应从“录取概率推荐”升级为“机制 + 概率 + 认知 + 情绪 + 审计”的决策 harness。

## 8. 招生计划人数与专业组：不要把“稳”和“捡漏”混在一起

招生计划人数和专业组结构应该成为下一版推荐核心。直觉上，招生名额多的专业组往往更稳定，因为个体随机波动被更大的样本吸收；招生名额少的专业组更容易出现波动，因此既可能带来捡漏机会，也可能带来更高滑档风险。系统不能简单把“小计划”判成坏，也不能简单把“大计划”判成好，而要把它拆成两个信号：稳定性和机会性。

一句话记忆：

> 名额多代表稳定性，名额少代表波动性；波动既可能是风险，也可能是捡漏。

### 8.1 为什么专业组是最小分析单元？

新高考里，院校不是最小风险单位，专业组才是。一个学校的不同专业组可能有不同选科要求、不同专业组合、不同招生计划、不同调剂范围和不同录取位次。只按学校推荐会掩盖真正的风险。

| 分析粒度 | 问题 | 为什么不够 |
| --- | --- | --- |
| 学校 | 只知道学校层次和大致分数线 | 无法判断专业组内调剂风险 |
| 专业 | 看起来精确 | 实际投档常按专业组，不是单专业 |
| 专业组 | 同时包含选科、计划、调剂范围和历史位次 | 应作为推荐和风险评估的核心单位 |

项目口径：

> 我们不是推荐“某个学校”，而是推荐“某个院校专业组”，因为用户真正承担的是专业组录取和调剂风险。

一句话记忆：

> 学校是品牌，专业组才是投档风险单位。

### 8.2 小计划专业组为什么可能捡漏？

小计划专业组的核心特征是波动更大。招生少时，少数考生的选择变化就可能显著影响最低位次；如果该专业组名称冷门、信息不充分、往年波动大或被热门叙事遮蔽，就可能出现低估机会。

可能捡漏的条件：

| 条件 | 含义 |
| --- | --- |
| 招生计划少 | 分数线对少数考生行为更敏感 |
| 历史位次波动大 | 说明不是稳定热门资产 |
| 专业名称被误解 | 用户可能因为刻板印象回避 |
| 学校强但专业组不热门 | 学校品牌和专业组热度不一致 |
| 近年没有连续上移 | 不是已经被市场追热 |
| 与用户真实偏好匹配 | 捡漏不是为了便宜，而是适配但被低估 |

风险提示：

> 小计划不是天然捡漏。它只是更容易出现价格偏差，方向可能向上也可能向下。系统应该把它标成 high variance opportunity，而不是直接推荐用户冲。

一句话记忆：

> 小计划的价值在于波动，不在于一定更好。

### 8.3 大计划专业组为什么更稳定？

大计划专业组通常更接近“流动性好”的资产。名额多、样本大、历史线更平滑，单个考生行为对录取线影响较小，因此更适合做稳妥和保底。但大计划也可能因为热门专业组拥挤而被推高，不能只看人数。

稳定信号：

| 信号 | 解释 |
| --- | --- |
| quota 大 | 样本更大，随机波动被摊薄 |
| 历史最低位次标准差小 | 往年录取更稳定 |
| 招生计划连续 | 没有突然扩招或缩招 |
| 专业组内部专业差异小 | 调剂后体验落差较小 |
| 不处于热度加速期 | 没有明显群体追逐 |

一句话记忆：

> 大计划适合做安全垫，但仍要检查是否被热门叙事推高。

### 8.4 应该新增的指标

下一版 `GameMatrix` 里，每个 `MajorGroupRow` 不应只存 `admission_prob` 和 `strategy_tag`，还应该显式存招生规模和专业组结构风险。

建议字段：

```json
{
  "quota": 42,
  "quota_bucket": "small",
  "quota_stability_score": 0.38,
  "variance_opportunity_score": 0.72,
  "major_group_dispersion": 0.64,
  "adjustment_range_risk": 0.57,
  "crowding_adjusted_prob": 0.61,
  "recommendation_role": "rush_opportunity"
}
```

字段解释：

| 字段 | 含义 |
| --- | --- |
| `quota` | 该院校专业组招生计划人数 |
| `quota_bucket` | small / medium / large |
| `quota_stability_score` | 名额越多、历史波动越小，稳定性越高 |
| `variance_opportunity_score` | 名额少、波动大、未被追热时，机会分更高 |
| `major_group_dispersion` | 专业组内部专业差异，差异越大调剂不确定性越高 |
| `adjustment_range_risk` | 被调剂到非偏好专业的风险 |
| `crowding_adjusted_prob` | 考虑热门拥挤后的录取概率 |
| `recommendation_role` | rush_opportunity / target_core / safe_anchor / avoid |

一句话记忆：

> 每个专业组要同时打三类标签：稳定性、机会性、调剂风险。

### 8.5 代码层需要修正的地方

当前实现里已经读取了 `quota`，但需要避免两个问题：

| 当前问题 | 应该修改 |
| --- | --- |
| `quota` 参与概率计算，但没有作为 `MajorGroupRow` 字段输出 | 在 `MajorGroupRow` 中保存 quota 和 quota_bucket |
| 小招生规模判断使用 `major_count <= 3` | 改成基于招生计划人数 `quota` 判断 |
| 小计划只被当成惩罚 | 同时计算 volatility risk 和 opportunity score |
| 调剂风险主要看专业数量 | 应加入专业组内部专业差异和黑名单占比 |
| 报告只解释录取概率 | 应解释“为什么这是稳定保底 / 波动捡漏 / 拥挤风险” |

推荐算法上的改法：

> 小计划专业组不应该简单降权，而应该分流到“机会候选池”；大计划专业组不应该简单加权，而应该作为“稳定候选池”。最终 portfolio 同时需要 stable anchors 和 variance opportunities。

一句话记忆：

> 小计划进机会池，大计划进稳定池，最后做组合而不是单点排序。

### 8.6 面试里怎么讲这个优化

推荐回答：

> 后来我意识到录取风险不能只看学校和往年最低位次，还要看专业组和招生计划。名额多的专业组更像高流动性资产，历史线通常更稳定，适合做稳妥和保底；名额少的专业组波动更大，可能产生捡漏，也可能产生滑档。所以我会把 quota 拆成两个信号：稳定性和机会性。系统不直接惩罚小计划，而是把它标成 high-variance opportunity，再结合历史波动、热度拥挤和用户偏好决定是否纳入冲刺候选。

一句话记忆：

> 招生少不是坏，招生多也不是绝对好；关键是它在组合里扮演机会还是安全垫。

## 9. 可以放进面试的一段话

> 我后来重新理解这个项目：高考志愿不是普通推荐问题，而是一个机制约束下的高风险匹配市场。文献里用合理妒忌衡量匹配稳定性，说明学生不只关心能不能录取，也关心自己是不是因为机制、信息或策略被错配。平行志愿改革确实降低了合理妒忌和复读，但中分段、低信息家庭和热门专业拥挤仍然有风险。所以我的系统不只做录取概率预测，还希望建一个 decision harness：先解释所在省份的匹配机制，再基于历史数据生成专业组候选，同时识别热门专业的拥挤风险、用户对院校专业的误解和情绪驱动的后悔风险，最后用 critic 检查保底、调剂和证据充分性。

一句话记忆：

> 大部分系统问“你能不能上”，我的系统还问“你为什么想上、这个想法是否被机制误解和群体情绪放大”。

## 10. 参考文献与链接

- Kang, L., Ha, W., Song, Y., & Zhou, S. Matching Mechanisms, Justified Envy, and College Admission Outcomes. SSRN. https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4548508
- 南京大学教育研究院讲座回顾：康乐：匹配机制，合理妒忌，与高考录取结果。https://edu.nju.edu.cn/52/3d/c8769a545341/page.htm
- Ha, W., Kang, L., & Song, Y. (2020). College matching mechanisms and matching stability: Evidence from a natural experiment in China. Journal of Economic Behavior & Organization. https://www.sciencedirect.com/science/article/abs/pii/S0167268120301475
- Chen, Y., & Kesten, O. (2017). Chinese College Admissions and School Choice Reforms: A Theoretical Analysis. Journal of Political Economy. https://colab.ws/articles/10.1086%2F689773
- Chen, Y., & Kesten, O. (2019). Chinese college admissions and school choice reforms: An experimental study. Games and Economic Behavior. https://www.sciencedirect.com/science/article/pii/S0899825619300132
- Chen, Y., Jiang, M., & Kesten, O. (2020). An empirical evaluation of Chinese college admissions reforms through a natural experiment. PNAS. https://ideas.repec.org/a/nas/journl/v117y2020p31696-31705.html
- Bo, S., Liu, J., Shiu, J.-L., Song, Y., & Zhou, S. (2019). Admission mechanisms and the mismatch between colleges and students. Economics of Education Review. https://www.sciencedirect.com/science/article/pii/S0272775718300712
- Zhu, M. (2014). College admissions in China: A mechanism design perspective. China Economic Review. https://ideas.repec.org/p/hal/journl/halshs-00871352.html
- Pu, Y. (2021). College admissions in three Chinese provinces: Boston mechanism vs. deferred acceptance mechanism. China Economic Review. https://www.sciencedirect.com/science/article/abs/pii/S1043951X21000407
- Fack, G., Grenet, J., & He, Y. (2019). Beyond Truth-Telling: Preference Estimation with Centralized School Choice and College Admissions. American Economic Review. https://www.aeaweb.org/articles?id=10.1257%2Faer.20151422
- Pathak, P. A., & Sonmez, T. (2008). Leveling the Playing Field: Sincere and Sophisticated Players in the Boston Mechanism. American Economic Review. https://economics.mit.edu/sites/default/files/publications/aer.98.4.1636.pdf
- Wiswall, M., & Zafar, B. (2015). Determinants of College Major Choice: Identification Using an Information Experiment. Review of Economic Studies. https://www.newyorkfed.org/research/staff_reports/sr500.html
- Conlon, J. J. (2017). Knowledge of earnings risk and major choice. Economics of Education Review. https://www.sciencedirect.com/science/article/pii/S0272775716300334
- Bikhchandani, S., Hirshleifer, D., & Welch, I. (1992). A Theory of Fads, Fashion, Custom, and Cultural Change as Informational Cascades. Journal of Political Economy. https://cpb-us-e2.wpmucdn.com/sites.uci.edu/dist/c/362/files/2011/02/A-Theory-of-Fads-Fashion-Custom-and-Cultural-Change-in-Informational-Cascades.pdf
