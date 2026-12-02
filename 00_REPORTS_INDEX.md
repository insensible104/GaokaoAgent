# GaokaoAgent 报告索引

## 当前入口与历史材料的权限

- **[当前状态与审计问题账](docs/current_project_status_overview.md)**：当前问题、修复范围、证据、最小下一步与验收标准（更新于 2026-10-13）。
- **[AGENTS.md](AGENTS.md)**：唯一稳定产品合同；实验详细程序见 [experiment_runbook.md](docs/experiment_runbook.md)。
- 下方按日期保留的计划、审计、架构与测试结果是历史证据。其“主计划”“下一步”“完成度”只表示当时判断；与 AGENTS.md 或当前问题账冲突时，不作为执行授权或当前状态。历史文件不删除、不移动，本次仅增加这一入口说明。

> 按时间倒序排列，最新的在最上面

---

## 2026年8月4日 (260804) 产品界面调研

### 主要成果：从高考规划、申请 Dashboard、Canva 工作台和证据型 AI 提炼用户端信息架构

31. **[2026-08-04-pathfinder-product-ui-research.md](docs/2026-08-04-pathfinder-product-ui-research.md)** **PathFinder 产品界面调研**
   - **内容**: 对比掌上高考、BigFuture、Common App、Canva、Perplexity 和 Notion AI，并审计当前旧高考表单与 Harness 注入点。
   - **结论**: 用户端应从“大表单 + 大结果页”转为“我的方案 + 分阶段任务 + 可比较候选 + 就地依据”；Harness 继续隐藏为内部控制平面。
   - **用途**: 作为下一轮家庭用户端 UI/UX 重构的设计输入，先改信息架构，再做视觉 polish。

---

## 2026年8月3日 (260803) Agent Harness 竞品调研

### 主要成果：扩展高考 Agent 竞品调研并校准自建 Harness 方向

18. **[2026-08-03-qianwen-yuanbao-gaokao-agent-audit.md](docs/research_runs/2026-08-03-qianwen-yuanbao-gaokao-agent-audit.md)** **高考 Agent 竞品与 Harness 调研**
   - **内容**: 对比千问、夸克、腾讯元宝、百度 AI 志愿、教育部阳光志愿和高考小智；还原输入归一化、权威数据、候选生成、工具召排、反思检查、人工接管和反馈迭代七层流水线。
   - **结论**: 千问偏垂直领域专家 Agent，腾讯偏搜索基础设施任务 Agent，百度突出专家复核，垂直工具突出实时规则和确定性算法；PathFinder 应建设证据治理驱动的自建 Runtime。
   - **用途**: 明年自建 Runtime、工具注册、冻结案例评测和模型晋级机制的输入；不把厂商宣传指标或生成报告数量当作录取效果证据。

## 2026年8月3日 (260803) 架构重构与产品交接

### 主要成果：把项目从 LangGraph 中心转成 Case-Centric Agent Harness

19. **[2026-08-03-architecture-refactor-plan.md](docs/2026-08-03-architecture-refactor-plan.md)** **架构现状与重构方案**
   - **内容**: 盘点 API、SupervisorState、LangGraph、量化推荐、Evidence Autopilot、前端工作台和 RL 研究线，明确当前问题、目标边界和分阶段迁移路径。
   - **结论**: 重构中心对象应从 `SupervisorState + LangGraph` 转为 `Case + Run + Evidence + Claim + Gate`；采用 strangler migration，不做一次性重写。

20. **[2026-08-03-product-manager-handoff.md](docs/2026-08-03-product-manager-handoff.md)** **产品经理接手手册**
   - **内容**: 半天上手路径、产品边界、核心名词、Scenario Registry、证据—决策—交付表、30/60/90 天接手节奏。
   - **用途**: 交给产品经理朋友，先理解案例和证据边界，再推动一个可回放闭环；避免从 Prompt、Agent 数量或新 UI 开始。

21. **[2026-08-03-agent-harness-rebuild-master-plan.md](docs/2026-08-03-agent-harness-rebuild-master-plan.md)** **Agent Harness 重建总规划**
   - **内容**: 全量盘点现有量化推荐、LangGraph、Multi-Agent、Evidence Autopilot、Opportunity Radar、交付治理、前端、评测和 RL 研究线。
   - **结论**: 保留 Workflow 作为控制平面、Multi-Agent 作为受限执行平面，围绕 Case/Run/Evidence/Claim/Gate 重建；用 trace、durable execution、tool registry、replay/eval/promotion 和安全边界体现 Agent Harness 的前沿性。
   - **用途**: 作为新项目 `pathfinder-harness` 的总蓝图；旧仓库冻结为 Legacy + Research Archive，按阶段迁移而不是一次性重写。

22. **[2026-08-03-judgment-core-and-blackbox-rl-plan.md](docs/2026-08-03-judgment-core-and-blackbox-rl-plan.md)** **判断核心与黑盒 RL 轨迹学习方案**
   - **内容**: 把既有判断准则、量化信号、Multi-Agent 争议和人工审核拆成 hard constraints、soft features、process policy 三类。
   - **结论**: 黑盒 RL 可以学习调度、工具选择、软权衡和停止/人工介入，但不能越过硬约束、证据门和交付门；采用多目标 reward、版本化 CriteriaSpec、轨迹回放和 promotion gate。
   - **用途**: 把 `tradeoff_policy.py`、`decision_trace.py`、现有 baselines、SupervisorPolicy 和 trajectory pipeline 接入新 Harness，而不是推倒重来。

23. **[2026-08-03-coding-agent-harness-study.md](docs/2026-08-03-coding-agent-harness-study.md)** **Coding Agent 与 Harness 工程调研**
   - **内容**: 研究 Agent-Learning-Hub、learn-claude-code 和 12-factor-agents，拆解 Agent Loop、Context、Tool Registry、Permission、Hooks、Pause/Resume、Error Recovery、Task、Multi-Agent、MCP、Replay 和 Eval。
   - **结论**: Agent-Learning-Hub 提供学习地图，learn-claude-code 提供渐进式机制实现，12-factor-agents 提供生产原则；PathFinder 应自建 Harness Kernel，Workflow 做外层控制，Multi-Agent 做受限执行，不复制 Coding Agent 的自由探索形态。
   - **用途**: 作为 `pathfinder-harness` 的工程设计输入；首个切片是可重放的 Run/Event/Reducer/Tool/Gate/HumanTask 内核，不是继续增加 Agent 数量。

24. **[2026-08-03-lean-harness-version-roadmap.md](docs/2026-08-03-lean-harness-version-roadmap.md)** **减重版 Agent Harness 版本规划**
   - **内容**: 将目标架构压缩为 Legacy、v0.1 Kernel、v0.2 Evidence Flow、v0.3 Recommendation、v0.4 Bounded Multi-Agent、v0.5 Replay/Trajectory、v0.6 Product Workspace、v1.0 Stable Harness。
   - **结论**: 原规划作为目标架构保留，但执行顺序改为先证据工作流、后推荐、再协作和策略学习；MCP、自治团队、Cron、在线 RL 和复杂平台能力后置。
   - **用途**: 作为明年可落地的版本入口和停止膨胀的范围控制；v0.1-v0.3 先在当前仓库 `pathfinder_harness/` 内迁移，不立即新建第二个仓库。

25. **[2026-08-03-pathfinder-v1-implementation-plan.md](docs/2026-08-03-pathfinder-v1-implementation-plan.md)** **PathFinder Agent Harness 1.0 实施规划**
   - **内容**: 明确当前项目源自 Google Gemini Fullstack LangGraph Quickstart，盘点魔改后过重的耦合，并给出 v1 产品定义、五层架构、Case/Run/Event/Tool/Gate 契约、Runtime、Flow、Multi-Agent、迁移表、alpha/beta/RC 闸门和验证指标。
   - **结论**: 现在就按 v1 完整边界实施；alpha/beta/RC 是同一个 v1 项目的构建闸门，不是把 v1 延后。减重对象是旧图和跨层耦合，不是 Harness 的最终能力。
   - **用途**: 作为接下来实际开发的主计划；第一批工作包是边界契约、Runtime Kernel、Evidence Flow、Recommendation Flow。

26. **[2026-08-03-harness-frontend-backend-choice.md](docs/2026-08-03-harness-frontend-backend-choice.md)** **Harness 1.0 前后端配套选择**
   - **内容**: 选择 React/TypeScript/Vite + FastAPI/Python，明确 API、Worker、Store、SSE、SQLite/PostgreSQL、OpenAPI 类型生成和 Case/Run/Evidence/Delivery 工作台边界。
   - **结论**: 不换整套技术栈；保留现有前后端资产，但把后端拆成 API + Worker + Store，让 Harness Runtime 独立于 FastAPI 和前端；LangGraph 仅作为 Legacy Adapter。
   - **用途**: 作为 v1 Web、API 和运行时并行实施的工程边界，避免做聊天 UI 或重新引入一套微服务平台。

27. **[2026-08-03-multi-agent-development-governance.md](docs/2026-08-03-multi-agent-development-governance.md)** **1.0 多 Agent 开发治理方案**
   - **内容**: 区分开发 Multi-Agent 与产品 Runtime Multi-Agent，定义 Architect、Runtime、API/Worker、Frontend、Domain、Evaluation、Integration 角色、文件所有权、分支隔离、任务模板和合并顺序。
   - **结论**: 并行实现，但串行定义契约和集成主链；首轮最多五个 Agent，禁止多人同时修改 Contract、`main.py`、`SupervisorState`、数据库迁移和硬性 Gate。
   - **用途**: 作为实际启动多 Agent 开发前的协作规则；第一条共同验收链路是 Case -> Run -> Worker -> Event -> SSE -> UI -> HumanTask -> Resume -> Replay。

28. **[2026-08-03-interview-prep-gaokaoagent-pm.md](docs/2026-08-03-interview-prep-gaokaoagent-pm.md)** **GaokaoAgent 简历版面试准备文档**
   - **内容**: 按简历的用户研究、产品架构、候选生成、冲稳保、Multi-Agent、Harness、轨迹学习、100 例 90% 评测逐条拆解；补充非技术解释、市场分层与竞品定位、用户画像与旅程、产品-技术-指标对应表、技术追问和边界。
   - **结论**: 面试应把项目讲成“高约束决策推荐 + centralized supervisor + 角色化审查 + 轨迹评测”，不把离线 rubric 通过率包装成真实录取效果，也不把 RL 探索包装成稳定线上训练收益。
   - **用途**: 交给朋友作为面试主准备文档；已有 `interview_answer_memory_cards.md` 作为更深的追问卡片库。

29. **[2026-08-03-harness-rebuild-handoff.md](docs/2026-08-03-harness-rebuild-handoff.md)** **Harness 重建启动交接**
   - **内容**: 固化当前仓库边界、权威文档顺序、v1 架构决策、Case/Run/Event 等契约、第一条垂直链路、alpha/beta/RC 闸门、多 Agent 开发规则和新对话启动 Prompt。
   - **结论**: 准备阶段结束，正式实现从契约冻结和 Harness Kernel 开始；第一条验收链路是 Case -> Run -> Worker -> Event -> SSE -> UI -> HumanTask -> Resume -> Replay。
   - **用途**: 新对话进入实现阶段时的唯一启动交接，避免重新讨论方向或误把旧 LangGraph 主链当作新 Runtime。

30. **[2026-08-04-gaokaoagent-interview-pocket-guide.md](docs/2026-08-04-gaokaoagent-interview-pocket-guide.md)** **GaokaoAgent 产品经理面试口袋版**
   - **内容**: 统一 GaokaoAgent、PathFinder 和 Agent Harness 的项目口径，提供说人话的 30 秒/90 秒介绍、用户流程、产品与技术解释、高频追问和面试禁区。
   - **结论**: 面试只介绍一个项目 GaokaoAgent；PathFinder 是仓库/内部名称，Agent Harness 是产品内部的技术实现和升级方向。
   - **用途**: 面试前快速阅读和直接练习，不要求先理解完整 Harness 架构。

## 2026年7月5日 (260705) 项目最终收尾

### 主要成果：明确停止 2026 交付，保留证据系统资产

17. **[2026-07-05-project-closeout.md](docs/2026-07-05-project-closeout.md)** **PathFinder 最终收尾入口**
   - **内容**: 承认 2026 交付窗口已经错过，并补入 2026-07-05 时间锚点：广东常规志愿填报主窗口已结束，项目不能再被叙述为今年常规填报辅助工具。
   - **边界**: 不允许声明 2026 家长端可交付、不允许声明录取结果提升、不允许把内部机会挖掘当作已验证推荐。
   - **用途**: 后续重启前的唯一入口；下一步只允许做 `docs/case_studies/2026-retro-case-001.md` 这种单案例复盘；不要临时转成征集志愿 emergency delivery 叙事。

---

## 2026年6月30日 (260630) 赛后收敛与项目收尾

### 主要成果：停止 2026 实时交付叙事，保留可复盘研究资产

16. **[2026-06-29-post-score-season-project-summary.md](docs/2026-06-29-post-score-season-project-summary.md)** **赛后项目总结入口**
   - **内容**: 明确 PathFinder 不再按 2026 live delivery product 推进，改为 post-season research/product asset。
   - **边界**: 不能作为今年家长最终志愿建议，不能声明 2026 录取结果提升。
   - **用途**: 后续任何继续工作前，先确认项目处于赛后收敛模式。

15. **[2026-06-29-project-file-state-review.md](docs/2026-06-29-project-file-state-review.md)** **文件状态复盘**
   - **内容**: 区分已提交产品主线、未治理 2026-06-28 研究批次、历史文档和临时输出。
   - **结论**: 项目混乱主要来自未跟踪研究批次，不是主线代码不可用。
   - **用途**: 判断哪些文件可以进 GitHub，哪些只作为本地研究输出保留。

14. **[2026-06-28-special-control-opportunity-pipeline.md](docs/research_runs/2026-06-28-special-control-opportunity-pipeline.md)** **6月28日机会挖掘批次 manifest**
   - **内容**: 登记 special-control / elite opportunity discovery 批次的输入、输出、脚本范围和证据边界。
   - **边界**: 全部为 internal-only research run；不上传原始 500+ 输出和 80 个一次性脚本。
   - **用途**: 为后续单案例 retrospective audit 选择候选，不再让批量产物污染主线。

---

## 2026年6月5日 (260605) 自我迭代与交付闭环

### 主要成果：补齐 GitHub 提交之外的可复盘迭代记录

13. **[iteration_log.md](docs/iteration_log.md)** **当前迭代复盘入口**
   - **内容**: 按 Goal / Commits / What Changed / Why It Matters / Validation / Remaining Risk 记录 6 月自我迭代。
   - **覆盖**: 内部交付预检工作台、结构化志愿表进入交付质检、研究证据链、QuantLab/benchmark/claim readiness、失败挖掘和下一轮计划。
   - **用途**: 查看每次 push 背后的业务动机、工程改动、验证结果和残余风险，弥补短 commit title 不够企业级复盘的问题。

---

## 2026年4月26日 (260426) 面试最终复习入口

### 主要成果：合并所有面试材料，形成唯一主复习文件

12. **[interview_answer_memory_cards.md](docs/interview_answer_memory_cards.md)** **当前唯一主入口 - 面试最终复习包**
   - **内容**: 合并原面试入口、证据地图、通用拷打手册、Supervisor/RL Q&A 和回答记忆卡，包含 90 秒项目介绍、25 个高频问题、一句话记忆、代码证据表和推荐算法迁移说法。
   - **用途**: 面试前背诵、模拟问答和临场快速复习。

### 当前面试准备应优先阅读

1. **[面试最后复习包](docs/interview_answer_memory_cards.md)** - 当前唯一主文件。
2. **[当前项目状态总览](docs/current_project_status_overview.md)** - 当前完成度和缺口的事实基准。
3. **[Architecture Guide](docs/project_architecture_guide.md)** - 架构与代码阅读路径。

---

## 📅 2026年1月10日 (260110) 📁 **文件整理**

### 主要成果：项目文件规范化 + 时间前缀 + 目录整理

11. **[260110_FILE_ORGANIZATION_REPORT.md](docs/reports_archive/260110_FILE_ORGANIZATION_REPORT.md)** ⭐⭐⭐⭐ **推荐 - 文件整理报告**
   - **内容**: 完整的文件整理过程和规范
   - **包含**: 整理前后对比、文件移动详情、命名规范、维护建议
   - **何时读**: 了解项目文件组织规则、需要添加新报告时
   - **整理成果**:
     - ✅ 根目录文件从16个减少到2个（-88%）
     - ✅ 12个报告文件归档到 docs/reports_archive/
     - ✅ 所有报告添加时间前缀（260110/260109格式）
     - ✅ 2个数据文件移动到 data/ 目录
     - ✅ 更新索引文件到 v2.0
   - **命名规范**: YYMMDD_REPORT_NAME.md
   - **文件分类**:
     - 根目录：只保留核心文件
     - docs/reports_archive/：所有报告按日期组织
     - data/：所有数据文件统一管理
   - **适合人群**: 所有项目贡献者

---

## 📅 2026年1月10日 (260110) ✅ **简历功能验证**

### 主要成果：逐项验证简历声称功能的真实性 + 95%实现率确认

10. **[260110_RESUME_VERIFICATION_REPORT.md](docs/reports_archive/260110_RESUME_VERIFICATION_REPORT.md)** ⭐⭐⭐⭐⭐ **必读 - 简历验证报告**
   - **内容**: 逐项对照代码验证简历中所有声称功能
   - **包含**: 4大智能体20项功能的详细验证、代码证据、实现率统计
   - **何时读**: 准备面试、需要功能证明、确认简历真实性时
   - **验证结果**:
     - ✅ **简历真实度: 95%** - 所有核心功能均已实现
     - ✅ 画像挖掘智能体: 87.5% (3.5/4)
     - ✅ 博弈推荐智能体: 100% (7/7) - 所有功能完整
     - ✅ 报告生成智能体: 100% (4/4) - 离线回测、三大指标全实现
     - ✅ 反思审查智能体: 100% (5/5) - Reflexion + RAG完整
   - **关键发现**:
     - ✅ Tavily舆情API真实集成
     - ✅ Reflexion架构论文级实现
     - ✅ RAG招生简章检查（ChromaDB + PyMuPDF）
     - ✅ 离线回测框架（2021-2024数据）
     - ✅ 三大核心指标（遗憾值、滑档率、利用深度）
     - ✅ GRPO强化学习完整框架
   - **唯一调整建议**: "多轮对话"改为"语义理解提取"更准确
   - **面试准备**: 包含重点展示亮点和回答建议
   - **验证方法**: 代码搜索 + 文件读取 + 类型检查
   - **适合人群**: 求职者、面试官、技术评审

---

## 📅 2026年1月10日 (260110) 📚 **代码阅读指南**

### 主要成果：完整代码阅读文档 + 实例详解 + 模块依赖图

7. **[260110_CODE_READING_GUIDE.md](docs/reports_archive/260110_CODE_READING_GUIDE.md)** ⭐⭐⭐⭐⭐ **必读 - 代码阅读指南**
   - **内容**: 17,611行代码的系统性阅读指南
   - **包含**: 整体架构、核心流程、关键模块详解、阅读路径推荐
   - **何时读**: 想要理解整个项目代码逻辑和架构时
   - **关键特点**:
     - 🏗️ 整体架构鸟瞰（分层结构）
     - 🔄 核心业务流程详解（用户请求 → 推荐结果）
     - 🔑 10个关键模块逐一解析（附代码示例）
     - 🗺️ 3条阅读路径（快速/深入/完全掌握）
   - **涵盖模块**:
     - LangGraph编排层（main_graph.py）
     - 四大智能体（meta_router, preference, game, audit）
     - 三大数学引擎（quant, monte_carlo, pareto）
     - RL模块（GRPO策略、训练器、数据生成器）
   - **适合人群**: 所有想理解代码的开发者

8. **[260110_CODE_WALKTHROUGH_EXAMPLES.md](docs/reports_archive/260110_CODE_WALKTHROUGH_EXAMPLES.md)** ⭐⭐⭐⭐⭐ **必读 - 实例代码详解**
   - **内容**: 3个完整实例的逐行代码解释
   - **包含**:
     - **实例1**: 完整推荐流程（用户输入 → 10个志愿）
     - **实例2**: 蒙特卡洛模拟（10000次模拟详细过程）
     - **实例3**: GRPO训练（一个样本的完整训练过程）
   - **何时读**: 想要深入理解代码执行过程时
   - **关键特点**:
     - 📊 真实数据示例（排位12000，物理类考生）
     - 🔍 逐行代码解释（每个变量的值）
     - 💡 算法原理说明（为什么这样做）
     - 📈 中间结果展示（候选池、评分、最终推荐）
   - **实例1亮点**:
     - 5个关键步骤完整拆解
     - 100个候选 → 帕累托优化 → 10个推荐
     - 蒙特卡洛模拟75.23%录取概率
   - **实例2亮点**:
     - 10000次模拟的详细过程
     - 为什么比简单公式准确
   - **实例3亮点**:
     - GRPO vs PPO对比
     - 相对优势计算
     - Policy Gradient更新
   - **适合人群**: 想要深入理解算法的开发者

9. **[260110_MODULE_DEPENDENCY_DIAGRAM.md](docs/reports_archive/260110_MODULE_DEPENDENCY_DIAGRAM.md)** ⭐⭐⭐⭐ **推荐 - 模块依赖关系图**
   - **内容**: ASCII图表示的模块依赖关系
   - **包含**:
     - 5层架构图（Frontend → FastAPI → LangGraph → Agents → Engines）
     - 详细调用关系（每个模块依赖哪些模块）
     - 3条关键数据流（用户请求、录取概率、训练数据）
   - **何时读**: 想要快速理解模块关系时
   - **关键特点**:
     - 📐 清晰的ASCII树状图
     - 🔀 数据流可视化
     - 📊 依赖矩阵表格
   - **使用场景**:
     - 修改某个模块前，查看影响范围
     - 添加新功能，确定在哪个层级
     - 调试问题，追踪调用链
   - **适合人群**: 架构师、想要修改代码的开发者

**三份文档配合使用，效果最佳**:
1. **[260110_CODE_READING_GUIDE.md](docs/reports_archive/260110_CODE_READING_GUIDE.md)** - 先看整体架构和阅读路径
2. **[260110_CODE_WALKTHROUGH_EXAMPLES.md](docs/reports_archive/260110_CODE_WALKTHROUGH_EXAMPLES.md)** - 再看实例理解执行过程
3. **[260110_MODULE_DEPENDENCY_DIAGRAM.md](docs/reports_archive/260110_MODULE_DEPENDENCY_DIAGRAM.md)** - 最后看依赖关系图把握全局

---

## 📅 2026年1月9日 (260109) 🎓 **GRPO训练数据生成器**

### 主要成果：解决GRPO训练冷启动问题 + 真实数据生成器 + 100个训练样本

5. **[260109_REALISTIC_DATA_IMPLEMENTATION_SUMMARY.md](docs/reports_archive/260109_REALISTIC_DATA_IMPLEMENTATION_SUMMARY.md)** ⭐⭐⭐⭐⭐ **必读 - 方案1实现总结**
   - **内容**: GRPO训练数据来源问题完整解决方案
   - **包含**: 问题分析、方案对比、实现成果、测试结果、使用指南
   - **何时读**: 了解GRPO如何获得训练数据、数据质量如何保证
   - **关键成就**:
     - ✅ 真实训练数据生成器（432行代码）
     - ✅ 一键生成脚本（115行代码）
     - ✅ 100个真实训练样本（2.5MB JSON）
     - ✅ 数据真实度从20%提升至85%（+325%）
   - **技术亮点**: 离线策略评估 + 一分一段表采样 + 蒙特卡洛真实概率
   - **状态**: ✅ 已完成并测试 ✅ 可立即训练GRPO

6. **[260109_REALISTIC_DATA_GENERATOR_REPORT.md](docs/reports_archive/260109_REALISTIC_DATA_GENERATOR_REPORT.md)** ⭐⭐⭐⭐ **推荐 - 详细实现报告**
   - **内容**: 真实数据生成器完整实现文档
   - **包含**: 架构设计、代码详解、数据流程、质量分析、改进建议
   - **何时读**: 需要了解生成器实现细节、修改配置、扩展功能时
   - **关键特性**:
     - 真实排位采样（一分一段表按人数权重）
     - 真实候选池（量化引擎搜索）
     - 真实录取概率（10000次蒙特卡洛）
     - 真实学校层次（数据库）
   - **文件位置**:
     - `backend/src/rl/realistic_data_generator.py`
     - `backend/src/rl/generate_training_data.py`
     - `backend/rl_checkpoints/grpo_training_data_realistic.json`

---

## 📅 2026年1月9日 (260109) 🚀 **核心架构升级**

### 主要成果：两阶段推荐架构 + GRPO算法 + 专业分配预测 + 组合优化

4. **[260109_TWO_STAGE_RECOMMENDATION_REPORT.md](docs/reports_archive/260109_TWO_STAGE_RECOMMENDATION_REPORT.md)** ⭐⭐⭐⭐⭐ **必读 - 两阶段推荐架构**
   - **内容**: GRPO推荐引擎 + 组合优化器 + 专业分配预测 + 排位梯度策略
   - **包含**: 完整的两阶段架构实现、技术细节、使用指南
   - **何时读**: 了解RL如何真正应用于志愿推荐、理解核心算法
   - **关键成就**:
     - ✅ GRPO策略网络（从候选池选N个推荐）
     - ✅ 整数规划组合优化（从N个选10个志愿）
     - ✅ 专业分配预测（预测会被分配到哪个专业）
     - ✅ 排位梯度策略（动态候选池50-300个）
   - **技术亮点**: Group Relative Policy Optimization + 多目标整数规划
   - **状态**: ✅ 架构完成 ✅ 已集成到game_agent ✅ 可训练可推理

---

## 📅 2026年1月9日 (260109) 🔥 **关键修复**

### 主要成果：深度代码审查 + 9个致命问题修复 + 项目从不可用恢复到可运行

1. **[260109_PROJECT_FINAL_REPORT.md](docs/reports_archive/260109_PROJECT_FINAL_REPORT.md)** ⭐⭐⭐⭐⭐ **必读 - 项目最终状态报告**
   - **内容**: 项目完整状态总结 + 功能验证 + 技术栈清单
   - **包含**: 四大智能体详细验证、数据资产清单、性能指标、部署指南
   - **何时读**: 了解项目完整现状、向他人介绍项目时
   - **关键成就**: 项目完成度95%，生产就绪 (8.5/10评分)
   - **状态**: ✅ 所有核心功能已验证 ✅ 简历真实性9.2/10

2. **[260109_RESUME_VERIFICATION.md](docs/reports_archive/260109_RESUME_VERIFICATION.md)** ⭐⭐⭐⭐⭐ **必读 - 简历功能验证**
   - **内容**: 逐项验证简历中声称的功能是否真实实现
   - **包含**: 28项功能验证、代码证据、技术栈对照表
   - **何时读**: 准备面试、需要功能证明时
   - **关键成就**: 100%功能验证通过，9.2/10真实性评分
   - **状态**: ✅ 四大智能体全部实现 ✅ 核心算法全部到位

3. **[260109_CRITICAL_FIXES_REPORT.md](docs/reports_archive/260109_CRITICAL_FIXES_REPORT.md)** ⭐⭐⭐⭐⭐ **必读 - 关键修复完成**
   - **内容**: P0致命问题修复 + P1高优先级修复 + P2验证
   - **包含**: 3个导入错误修复、TypeScript编译错误修复、DEBUG清理、数据验证
   - **何时读**: 了解项目从"完全无法运行"到"可以启动"的修复过程
   - **关键成就**: 项目评分从4/10提升至8/10，100%修复成功率
   - **状态**: ✅ 后端可启动 ✅ 前端可构建 ✅ 数据完整 (33,846条)

4. **历史报告归档** 🗂️
   - **位置**: `docs/reports_archive/`
   - **内容**: 22个历史报告已归档（260102-260109系列）
   - **何时查看**: 需要回顾历史修复过程时

---

## 📅 2026年1月8日 (260108)

### 主要成果：四轮代码审查 + 17个问题修复 + 项目清理 + 代码质量9.0/10

**注意**: 本日所有报告已归档至 `docs/reports_archive/`，包括：
- 260108_PROJECT_CLEANUP_REPORT.md
- 260108_FOURTH_ROUND_FIXES_REPORT.md
- 260108_THIRD_ROUND_FINAL_REPORT.md
- 260108_SECOND_ROUND_FIXES_REPORT.md
- 260108_CRITICAL_FIXES_COMPLETION_REPORT.md
- 260108_LOGIC_FIXES_REPORT.md
- 260108_SCHOOL_MAJOR_INTEGRATION_PLAN.md
- 260108_INTEGRATION_COMPLETION_REPORT.md
- 260108_MEDIUM_FIXES_COMPLETION_REPORT.md
- 260108_MEDIUM_ISSUES_LIST.md
- 260108_ALL_ISSUES_REPORT.md
- 260108_P2_MEDIUM_FIXES_REPORT.md

---

## 📅 2026年1月7日 (260107)

### 主要成果：Prompt RL训练 + TTS实现

1. **260107_FINAL_SESSION_SUMMARY.md** ⭐ **推荐首先阅读**
   - **内容**: 本次会话的完整总结报告
   - **包含**: 所有完成的工作、项目结构、下一步行动
   - **何时读**: 开新窗口后第一个阅读的文档

2. **260107_TTS_IMPLEMENTATION_REPORT.md**
   - **内容**: Test Time Scaling (TTS) 实现详解
   - **包含**: Best-of-N采样原理、使用方法、参数调优
   - **何时读**: 想要启用TTS训练时

3. **260107_PROMPT_RL_TRAINING_RESULTS.md**
   - **内容**: Prompt RL训练的详细结果分析
   - **包含**: 20轮训练数据、学习到的参数、关键发现
   - **何时读**: 查看训练效果和最佳参数时

4. **260107_PROMPT_RL_IMPLEMENTATION_REPORT.md**
   - **内容**: Prompt RL系统实现报告
   - **包含**: 架构设计、核心组件、使用指南
   - **何时读**: 理解RL训练系统的工作原理时

---

## 📅 2026年1月2日 (260102)

### 主要成果：项目结构整理

1. **260102_PROJECT_STRUCTURE.md**
   - **内容**: 完整的项目文件结构说明
   - **包含**: 所有目录和文件的详细解释
   - **何时读**: 理解代码组织和查找特定文件时

---

## 📚 永久文档

### README.md
- **内容**: 项目概述和快速开始指南
- **何时读**: 新成员加入或快速了解项目时
- **位置**: 项目根目录

---

## 🗂️ 其他重要文档位置

### 后端文档
- `backend/tests/TESTING_GUIDE.md` - 测试指南
- `backend/.env.example` - 环境变量配置示例

### 前端文档
- `docs/FRONTEND_OPTIMIZATION_REPORT.md` - 前端优化报告

### 训练数据
- `backend/rl_checkpoints/final_checkpoint.json` - 最终训练参数
- `backend/rl_checkpoints/checkpoint_ep20.json` - Episode 20参数

---

## 📖 阅读顺序建议

### 第一次使用 GaokaoAgent
1. `README.md` - 了解项目概况
2. `260107_FINAL_SESSION_SUMMARY.md` - 了解最新进展
3. `260102_PROJECT_STRUCTURE.md` - 熟悉文件结构

### 想要训练 RL 模型
1. `260107_PROMPT_RL_IMPLEMENTATION_REPORT.md` - 了解如何训练
2. `260107_PROMPT_RL_TRAINING_RESULTS.md` - 查看之前的结果
3. `260107_TTS_IMPLEMENTATION_REPORT.md` - (可选) 启用TTS提升质量

### 开发新功能
1. `260102_PROJECT_STRUCTURE.md` - 找到相关代码位置
2. `README.md` - 了解技术栈
3. `backend/tests/TESTING_GUIDE.md` - 编写测试

---

## 🔍 快速搜索

### 按主题查找

| 主题 | 相关文档 |
|------|----------|
| **项目概览** | README.md |
| **最新进展** | 260107_FINAL_SESSION_SUMMARY.md |
| **文件结构** | 260102_PROJECT_STRUCTURE.md |
| **RL训练** | 260107_PROMPT_RL_IMPLEMENTATION_REPORT.md |
| **训练结果** | 260107_PROMPT_RL_TRAINING_RESULTS.md |
| **TTS功能** | 260107_TTS_IMPLEMENTATION_REPORT.md |
| **测试指南** | backend/tests/TESTING_GUIDE.md |
| **前端优化** | docs/FRONTEND_OPTIMIZATION_REPORT.md |

### 按功能查找

| 功能 | 文档位置 |
|------|----------|
| 量化指标 | 260107_FINAL_SESSION_SUMMARY.md (第3.1节) |
| 蒙特卡洛模拟 | 260107_FINAL_SESSION_SUMMARY.md (第3.2节) |
| 舆情分析 | 260107_FINAL_SESSION_SUMMARY.md (第3.3节) |
| 帕累托优化 | 260107_FINAL_SESSION_SUMMARY.md (第3.4节) |
| 离线回测 | 260107_FINAL_SESSION_SUMMARY.md (第3.5节) |
| 空间降维 | 260107_FINAL_SESSION_SUMMARY.md (第3.6节) |
| Prompt RL | 260107_PROMPT_RL_IMPLEMENTATION_REPORT.md |
| Test Time Scaling | 260107_TTS_IMPLEMENTATION_REPORT.md |

---

## 🎯 快速链接

### 开新窗口后首先阅读
👉 **260107_FINAL_SESSION_SUMMARY.md**

### 想要训练模型
👉 **260107_PROMPT_RL_IMPLEMENTATION_REPORT.md**

### 查看训练效果
👉 **260107_PROMPT_RL_TRAINING_RESULTS.md**

### 理解项目结构
👉 **260102_PROJECT_STRUCTURE.md**

---

**最后更新**: 2026-07-05
**索引版本**: v2.3

---

## 📂 文件组织说明

### 根目录文件
- `00_REPORTS_INDEX.md` - 本索引文件
- `README.md` - 项目说明
- `organize_files.bat` - 文件整理脚本

### 报告归档目录
- `docs/reports_archive/` - 所有报告文件（按日期排序）
  - 260110_*.md - 2026年1月10日报告
  - 260109_*.md - 2026年1月9日报告
  - 260108_*.md - 2026年1月8日报告
  - 更早报告...

### 数据目录
- `data/` - 所有数据文件
  - `2011-2025广东高考一分一段表.xlsx`
  - `广东省2025年夏季高考专家版.xlsx`
