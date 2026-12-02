# 官方院校专业组投档数据来源与准入边界

核验时间：2026-10-05（Asia/Shanghai）。本文件是组年度官方来源核验的当前入口；结构化证据索引见 [`official_group_cutoff_sources.json`](../../backend/data/source_manifests/official_group_cutoff_sources.json)。此次只核验来源和少量真实记录，未替换生产 CSV、启动模型实验或解除交付门禁。

## 结论

**已从广东省教育考试院取得 2023、2024、2025 年本科普通类物理投档原件，并核验长沙理工大学共 28 条组年度记录。2024 年广东 10536 / 205 组的官方投档最低排位是 71043，计划数 210、投档人数 210、最低分 550。** 该记录来自 2024 年官方 ZIP 内的物理 PDF 第 20 页，已逐项进行文本抽取与页面目验。

这解决了一个真实历史标签的来源问题，**尚未解决跨年 lineage**。2023 年目标学校物理组代码为 202、203、206、208、209、210、211、212、214；2024 年为 203、204、205、206、207、208、209、211、212；2025 年为 215 至 224。没有证据支持把这些代码按顺序、名称相似或录取分接近而自动连成时间序列。

本地 `2024_physics.csv` 的目标组有 51 行专业记录，最低分为 550，录取人数之和为 210；`最低分平均排位` 范围为 23522 至 71185。数字相符可作为待验证的关联线索，但 **71185 不是官方组最低排位 71043，录取人数求和也不自动成为有来源的招生计划数**。CSV 缺省份、批次、轮次和原始来源，不能仅凭学校所在地把数据归到湖南。加载代码明确使用广东选科约定，但代码注释不构成该 CSV 原始采集 provenance；应保留缺失状态，使用官方新记录单独建立 `province=广东` 的来源身份。

## 产品问题与最小切片

1. 决策失败：将专业平均位次或跨省、跨批次、跨年组码误配后作为组级预测真值。
2. 改变的产物：可审计的年度 cutoff/quota 标签索引，以及预测历史准入前的字段核查。
3. 验证真值：省考试院原始投档附件中的院校代码、组代码、计划数、最低投档排位；学校页面只作明确限定的补充。
4. 最小变化：保存来源 URL、原件 SHA-256、页码和目标记录，保留未知 lineage 与 availability；不改默认数据。
5. 不证明：未来预测更准、区间校准达标、专业分配安全、家庭交付可用，或任何跨年组继承关系。

## 来源集合一：广东省教育考试院首轮正式投档（当前适用候选）

| 年度 | 官方发布页与时间 | 官方原件 | 已核验范围 |
|---|---|---|---|
| 2023 | [正式投档通知](https://eea.gd.gov.cn/ptgk/content/post_4221648.html)，2023-07-19 18:23:47，页面未显式标时区，按境内发布站点解释为 Asia/Shanghai 并记录该解释 | [本科投档 ZIP](https://eea.gd.gov.cn/attachment/0/526/526559/4221648.zip) | 物理 PDF 第 21 / 58 页，长沙理工 9 组 |
| 2024 | [正式投档通知](https://eea.gd.gov.cn/ptgk/content/post_4458330.html)，2024-07-19 19:27:18，同上时区解释 | [本科投档 ZIP](https://eea.gd.gov.cn/attachment/0/554/554636/4458330.zip) | 物理 PDF 第 20 / 58 页，长沙理工 9 组 |
| 2025 | 官方 PDF 可直接确认所载排位，但不等于已确认首发时间；首发通知页和可靠发布时间仍未知，`published_at=null` | [本科普通类物理 PDF](https://eea.gd.gov.cn/attachment/0/585/585886/4746786.pdf) | 第 22 / 67 页，长沙理工 10 组；轮次需补首发通知链再正式准入 |

2023 / 2024 发布页明确这是本科批次正式投档，之后才进行未完成计划征集。因此不得把征集志愿记录覆盖同年首轮记录。2025 PDF 标题没有征集字样，但本轮不只凭标题推断其发布轮次已闭合。这里的计划数是投档阶段原表计划数，不能冒充志愿填报前已知的初始计划；模拟后可能追加计划，通知已明确这种情况。

### 2024 年长沙理工大学全部已核验目标组

| 组码 | 原表学校名称修饰 | 计划数 | 投档人数 | 最低分 | 官方最低排位 |
|---|---|---:|---:|---:|---:|
| 203 | 无修饰 | 23 | 23 | 544 | 78350 |
| 204 | 无修饰 | 18 | 18 | 551 | 68886 |
| 205 | 无修饰 | 210 | 210 | 550 | 71043 |
| 206 | 无修饰 | 20 | 20 | 549 | 71912 |
| 207 | 无修饰 | 9 | 9 | 551 | 69882 |
| 208 | 无修饰 | 9 | 9 | 581 | 36371 |
| 209 | 中外合作办学 | 2 | 2 | 538 | 86395 |
| 211 | 中外合作办学 | 5 | 5 | 582 | 35628 |
| 212 | 中外合作办学 | 4 | 4 | 561 | 57215 |

全部记录 `province=广东, subject_group=物理, school_code=10536`。学校名称中的中外合作修饰必须保留为招生类别信息，不能仅按学校总名称合并。普通投档表没有完整选科、收费、体检、语种和组内专业构成，空白不能解释为无限制。

采用机制：从官方发布页定位原件，在相同省份、年度、科类、批次、轮次和代码命名空间内逐行读取原生 rank 与 quota，并保存 ZIP 和成员 PDF 双层 hash。

拒绝方式：专业平均位次替代官方 rank；投档人数替代计划数；年度中后期计划作为此前已知 feature；2024 205 直接接 2025 218；中外合作等类别被学校名归一化抹掉。

本地验收：2024 205 精确读出 `(210, 210, 550, 71043)`，同一年度各组独立；缺 lineage 时不得产出可预测历史。2025 首发通知链、完整组内容与 lineage 未核实前不作准入声明。

## 来源集合二：湖南省考试院（跨省误配反例，禁止补入广东历史）

[2024 首轮发布页](https://jyt.hunan.gov.cn/sjyt/hnsjyksy/web/ksyzkzx/202407/t20240720_33360671.html)链接[官方 XLSX](https://www.hneeb.cn/hnxxg/741/742/2024072001.xlsx)；[2025 首轮发布页](https://jyt.hunan.gov.cn/jyt/sjyt/hnsjyksy/web/ksyzkzx/202507/t20250720_33744762.html)链接[官方 XLSX](https://jyt.hunan.gov.cn/jyt/sjyt/hnsjyksy/web/ksyzkzx/202507/33744762/files/b3230b1d6d374bc6858030c97267374b.xlsx)。两份均已下载、计算 hash 并读取目标行。

湖南目标学校的院校代号是 **4308**。2024 物理普通组有 106、107、108、109 等，2025 为 103、104、105、106 等；这不能否定广东 10536 / 205 的真实性，只能证明招生代码必须按省、年限定。2024 湖南第 106 组投档分 547，2025 同码 106 投档分 544，不能因同码就认定专业构成和 lineage 相同。

附件给出分数及末位同分排序项，没有官方最低位次列。若另用一分一段表换算，必须标 `derived_score_rank_interval`，保留同分段上下界、加分口径和排序不确定性，不能写入 `official_cutoff_rank`。本轮没有做这种转换。目标行属于普通本科首轮，国家专项、地方专项、中外合作的组名修饰分别保留，不当普通无条件选择。

采用机制：province 和 school-code namespace 强制绑定，批次、计划类别、轮次进入记录 scope。

拒绝方式：用湖南 4308 组记录修补广东 10536 组；把分数或推导位次伪装成官方 rank；抹掉专项资格。

本地验收：跨省 join 返回不匹配；score-only 记录不满足 `official_group_cutoff` 的 rank 契约；重用组码不能通过 lineage gate。

## 来源集合三：长沙理工大学本科招生网（补充与交叉核验）

[2024 湖南各组投档分](https://www.csust.edu.cn/zsw/info/1095/2323.htm)，页面发布日期 2024-07-21，给出各组计划和选科；[2025 普通类录取信息](https://www.csust.edu.cn/zsw/info/1095/2512.htm)包含湖南组分数。校方页面用于校内政策/组构成来源候选及交叉核验，不能以一所学校的跨省概括最低分替代某个省某一组的官方 cutoff。

采用机制：仅在省、年、组完整匹配时补充选科/计划证据，字段各自保存来源。

拒绝方式：以滚动更新表顶部早期发布日期证明全部后写入结果在该日已知；把湖南组计划补给广东同校组；由组名推定完整专业名单。

本地验收：独立校验省年组身份，cutoff/plan/group-composition 分别带来源与实际 availability；对照省考试院分数一致性仍不等于 rank 验证。

## 最小 adapter 契约建议

原始层保存 `source_url, landing_url, attachment_sha256, member_name, member_sha256, page_number, retrieved_at, published_at_raw, published_timezone_basis, source_row`。广东原件已持久保存到 [`backend/data/source_manifests/assets/`](../../backend/data/source_manifests/assets/)：2023/2024 官方 ZIP、其中实际核验的物理 PDF、2025 官方物理 PDF，以及 2023/2024 发布页 HTML 快照，共 7 个文件。没有复制其余提取成员或重新下载既有附件。manifest 中 `attachment_path`、`member_path`、`landing_snapshot_path` 全部相对仓库根目录；逐文件复核原 SHA-256，并核对提取 PDF 与 ZIP 内对应成员逐字节相同。来源副本保存不等于生产数据已导入。

规范层至少包含：

```text
province, subject_group, school_code, school_code_namespace,
major_group, year, batch, round, plan_category,
official_cutoff_score, official_cutoff_rank, rank_kind,
group_quota, quota_stage, filed_count,
subject_requirements, special_restrictions,
rank_source, quota_source,
lineage_status, lineage_target_year, lineage_source,
cutoff_available_at, quota_available_at, lineage_available_at,
available_at, data_version
```

当前 `build_group_year_history` 的年度 key 不含 batch/round/category，adapter 必须先冻结并隔离这些 scope；不能把混合 scope 交给聚合器。`available_at` 必须取 cutoff、quota、lineage 证据可用时刻的最大值；某项未知时保持未知，不填采集时间或文件创建时间来伪造历史可用性。

真实小样本离线核查只测试来源字段与 fail-closed 行为。当前 28 条记录均不具有经验证的 `same` lineage 到目标年，故不满足 `require_forecast_history`；官方值找到不等于预测入口应当放行。

本轮实际将 28 条记录逐条送入当前 `build_group_year_history`，再调用 `require_forecast_history`：**28 条均按预期拒绝、0 条准入**。官方 rank/quota 被正确保存，拒绝原因至少包括 `unknown_lineage` 与 `missing_or_invalid_available_at`。另将 2024 205 与 2025 218 同时传入，得到两条独立年度组记录与 `multiple_group_identities`，没有自动连接。这里冻结的目标年为各行年份加一、`as_of` 为该目标年 6 月 30 日 12:00 +08:00，纯粹用于准入诊断，不是历史回测。

聚焦验证命令（在 `backend` 下设置 `PYTHONPATH=src`）：`python -m pytest tests/official_cutoff_manifest_test.py -q`。首次来源契约结果为 **31 passed in 1.86s**；后续增加 3 个原件 hash / ZIP 成员 / 发布页快照核查，最新结果见 manifest 的 `verification`。测试固定真实 2024 205 的原始七列，检查来源身份、28 行逐行拒绝和跨年组码不自动连接；测试没有联网重新认证原件，也没有检验模型效果。

## 下一步的最小决定

先完成广东 2024 205 与目标年度组内专业清单、选科、类别的显式 lineage 审核，并闭合 2025 首发通知链；将本轮 28 条原始官方记录作为独立版本进入只读数据质检。随后才判断保留 `same` 模型、支持有证据的 recode/split/merge，还是使用明确标注的保守基线。任何模型比较仍须遵守 PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF，不以这次来源整理替代实验阶段。
