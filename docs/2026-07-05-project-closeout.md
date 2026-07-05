# PathFinder 项目最终收尾

日期：2026-07-05
状态：停止作为 2026 实时交付项目推进；保留为研究/产品资产

## 2026-07-05 时间锚点

这里的收尾不是泛泛地说“高考出分后太晚了”，而是基于当前时间节点的硬边界。

截至 2026-07-05，广东省 2026 年普通高考常规志愿填报主窗口已经结束。广东省教育考试院在 2026 年普通高校招生志愿填报通知中给出的第二时段为 2026-06-29 19:00 至 2026-07-04 16:00，截止后仅保留短确认窗口；逾期未填报、未保存或未确认的，只能在征集志愿阶段补报有缺额计划的院校专业组志愿。官方通知入口：https://eea.gd.gov.cn/ptgk/content/post_4915574.html

因此，今天的项目状态不能再写成“今年还可用于填报辅助”。更准确的状态是：

```text
常规志愿填报窗口已结束。
PathFinder 不能再影响 2026 常规志愿方案。
当前只允许做赛后复盘、录取阶段观察、征集志愿风险研究和 2027 证据系统准备。
```

特别注意：不要把“征集志愿阶段可能还有补报机会”误读为 PathFinder 可以临时转成征集志愿交付工具。征集志愿更短、更高风险、更依赖实时官方缺额计划和资格状态；当前系统没有通过这类 live emergency workflow 的验证。

## 最终判断

PathFinder 应该正式结束 2026 录取季的交付叙事。

高考出分已经过去多日，常规志愿填报窗口也已经关闭。这个系统仍没有完成真实家长端交付所需要的证据、新鲜官方来源、脱敏、身份校验、专家签字、结果验证等关键门槛。继续说“今年还能上线交付”，是不诚实的。

但这不是一个应该丢掉的项目。

它最有价值的定位不是“AI 帮你填志愿”，而是：

```text
一个证据治理型高考机会发现与咨询审查系统。
```

项目真正做对的部分，是发现可能被忽略的志愿机会，解释机会机制，强制收集官方证据和反证，记录家庭适配硬问题，并且在证据不足时阻止交付。

## 必须承认的问题

今年最大的失败不是“完全没做出来”，而是没有足够早地收窄。

项目同时铺开了太多线：

- 推荐和风险建模；
- 图式智能体和编排；
- RL / GRPO / supervisor policy 实验；
- 公开 demo 和报告 UI；
- Evidence Autopilot；
- reviewed-evidence ledger；
- 附件、脱敏、审阅人身份门禁；
- counselor decision artifacts；
- 大批量机会挖掘 research run。

很多模块都有价值，但没有一条 live delivery 路线在 2026 志愿窗口前变成可信、可审、可交付的闭环。

这次的核心教训是：

```text
一个被审过的真实案例，胜过再加一个子系统。
```

## 已经留下的资产

应该保留的资产包括：

- 可运行的 FastAPI + React research prototype；
- 结构化推荐、风险控制和报告生成基础；
- 2025 招生计划/录取结果数据和 backtest 相关材料；
- Evidence Autopilot contract 与结果 normalizer；
- reviewed-evidence ledger 和证据连续性；
- operator attachment / redaction gates；
- Real Case v0 fixture；
- internal reviewer handoff 和 internal delivery preview；
- counselor decision artifacts；
- 已登记为内部研究运行的 2026-06-28 special-control opportunity-mining batch。

最值得保留的产品主线仍然是：

```text
quant positioning
-> Evidence Autopilot
-> Opportunity Radar
-> Deep Opportunity Card
-> internal Chinese review/report
-> counselor decision
```

## 不能再假装已经完成的事

项目目前不能宣称：

- 可以给家长做最终志愿建议；
- 已证明改善 2026 真实录取结果；
- 官方来源检索和新鲜度达到生产级；
- 机会结论已经专家或 counselor 批准；
- RL / GRPO 带来了稳定线上推荐收益；
- benchmark 和 regression coverage 足够；
- 多案例运营已经准备好；
- 商业交付流程可靠。

系统能展示有价值的证据工作流，但还不能宣称它带来了更好的录取结果。

## 现在允许的说法

可以说：

- PathFinder 是一个 evidence-first 的高考规划研究原型；
- 它有清晰的机会发现和审查流程；
- 它可以生成内部机会假设和证据 worklist；
- 它可以在证据不足时保留阻塞状态，而不是包装成建议；
- 它适合做赛后复盘和 2027 前置准备。

不能说：

- 它已经能面向 2026 家长端交付；
- 它改善了真实录取结果；
- 它生成的机会都被 counselor 批准；
- RL/GRPO 路线已经证明有实际推荐收益；
- 它还能在 2026 常规志愿阶段帮助改方案；
- 它可以直接转成征集志愿实时建议工具；
- 一份漂亮报告就等于一个已验证推荐。

## 仓库状态

当前收尾分支和 PR 应作为赛后状态记录保留：

- branch: `codex/evidence-attachment-audit`
- PR: `#2 [codex] close out PathFinder post-season state`
- mode: post-season consolidation, not live delivery

大批量研究输出继续由 manifest 管理：

- `docs/research_runs/2026-06-28-special-control-opportunity-pipeline.md`

不要为了显得项目更完整，就把原始 generated folders 全部上传。以后只提升 curated case dossier 或经过审计的结果摘要。

## 保留主线

继续保留这些作为项目 spine：

- `frontend/src/lib/evidenceAutopilot*`
- `frontend/src/lib/opportunityDiscoveryEngine.ts`
- `frontend/src/lib/planChangeOpportunityLedger.ts`
- `frontend/src/lib/planChangeDiffEngine.ts`
- `frontend/src/lib/evidenceTriangulationReport.ts`
- `frontend/src/lib/publicOpinionTrendAnalyzer.ts`
- `backend/src/evidence_autopilot_api.py`
- `backend/src/official_source_provider.py`
- `backend/src/reviewed_evidence_store.py`
- `backend/src/reviewed_evidence_attachment_store.py`
- `data/evidence_autopilot/real_case_v0.json`
- `docs/evidence_autopilot/real_case_v0_handoff.md`
- `docs/case_studies/README.md`
- `docs/research_runs/2026-06-28-special-control-opportunity-pipeline.md`

## 冻结范围

在出现一个 reviewed retrospective case 之前，冻结：

- 新 UI / dashboard 扩张；
- 新机会挖掘脚本；
- 新 agent 层；
- RL / GRPO delivery claims；
- client-facing report language；
- 多案例交付流程；
- 征集志愿 emergency delivery 叙事；
- “已经可以给家长用”的表达。

## 最小后续计划

收尾之后唯一值得做的项目动作是：

1. 从 2026-06-28 research batch 中选一个机会候选。
2. 创建 `docs/case_studies/2026-retro-case-001.md`。
3. 补齐官方来源、历史 rank / major anchor、反证、家庭适配硬问题、counselor decision。
4. 让它通过 Evidence Autopilot reviewed-evidence gates。
5. 等 2026 实际录取结果可用后，审计这个机会到底是真机会、假阳性，还是证据不足。
6. 先写出一个诚实复盘结果，再谈 2027 产品化。

在这个案例出现前，不要重启大范围产品开发。

## Stop Rule

如果下一项工作不能让一个 retrospective case 更可审，它大概率就是 scope creep。

项目现在应该被标记为暂停，而不是废弃：

```text
PAUSED: no 2026 live delivery
MAINTAIN: keep runnable demo and evidence spine
NEXT: one reviewed retrospective case
RESTART: only after outcome-backed audit or 2027 planning data
```

如果后面确实要研究征集志愿，也必须单独开一个极窄的研究问题：

```text
只做官方缺额计划监测和风险解释，不做最终填报建议。
```

## 下次重启提示词

未来如果重启，用这段：

```text
We are resuming C:\PathFinder after the 2026 delivery window passed.
Do not expand UI, agents, or RL claims.
Read README.md, docs/2026-07-05-project-closeout.md,
docs/2026-06-29-post-score-season-project-summary.md,
and docs/research_runs/2026-06-28-special-control-opportunity-pipeline.md.
The only valid next product/research step is one retrospective case dossier:
docs/case_studies/2026-retro-case-001.md.
Keep client_delivery.allowed=false unless evidence and counselor gates pass.
```
