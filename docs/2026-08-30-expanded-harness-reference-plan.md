# PathFinder 扩展 Harness 参考与源码审计计划

- 日期: 2026-08-30
- 目标: 把新增的 28 项参考清单转化为 PathFinder 可执行、可停止、可审计的定向阅读计划
- 当前基线: PathFinder 仍是 `pre-production internal prototype`；本计划服务于可信性恢复，不是新一轮功能扩张
- 命名边界: `GuidedFlow` 目前只是拟议中的专业科研 Harness 方向。当前仓库全局没有同名已实现模块，不得把它写成现有能力

## 1. 结论

这批项目不应全部 clone、平均阅读或按 star 数排序。PathFinder 已经有 Agent Loop、ToolSpec、Session、RunEvent、durable bus 和领域 Gate；眼下缺的不是更多 Agent 形态，而是四类可验证合同:

1. 研究合同与 evaluator 隔离。
2. 多进程 lease、fencing、cancel、resume 和 reconciliation。
3. 真正由不可变事件重建的 projection replay。
4. 可复现的 artifact、gate、评估 ledger 和 release evidence。

因此采用三级优先级:

- **A: 立即源码审计**。只选 7 个与当前 P0/P1 缺口直接相关的项目。
- **B: 问题触发式补读**。A 组形成合同后，遇到明确设计问题才读。
- **C: 目录级观察**。只记录能力边界，暂不做源码深读。

P0 身份认证、对象归属、WebSocket 授权和镜像密钥问题不能靠这 28 个项目自动解决。它们必须沿当前安全审计独立修复；任何参考项目的存在都不能替代 PathFinder 自己的 threat model 和越权测试。

## 2. 名称与证据修正

| 原清单表述 | 校准后的表述 |
|---|---|
| `997042353/ARIS` | 该地址是 fork；源码审计应以 canonical upstream [`wanshuiyin/Auto-claude-code-research-in-sleep`](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep) 为主，fork 只作差异对照 |
| `terminal-bench/terminal-bench` | 当前该 URL 返回 404；代码仓库应使用 [`harbor-framework/terminal-bench`](https://github.com/harbor-framework/terminal-bench)。前一个名字可作为 Harbor 中的数据集标识理解，不能当作可 clone 仓库 |
| `garrytan/gstack` | 更准确地称为 persona skills/commands Harness；现有公开证据不支持把它描述成有持久隔离、独立 runtime 的多 Agent 系统 |
| `Gyubin/autoresearch` | 最接近 ResearchContract、dev/gate/test 盲门和 WAL ledger，但默认 subprocess 不是强 OS 隔离；“隐藏 gate”不能写成“安全沙箱” |
| `Human-Agent-Society/Coral` | grader daemon 采用单进程 FIFO；Docker 隔离较强，host 执行需要显式选择。不能泛化成任意后端都强隔离、任意并发都异步 |
| `RUC-NLPIR/Arbor` | held-out/protected path 是评估边界，不等于 OS 级 evaluator 隔离 |
| `harbor-framework/harbor` | 支持 separate verifier，但不是所有任务默认启用；必须检查具体 task/config 的 verifier wiring |
| `openai/symphony` | 官方定位仍是 trusted preview；可以研究控制面，不应直接当作生产成熟度背书 |
| `anthropics/claude-code` | 官方仓库可证明公开的 plugin/agent/skill/hook/MCP 扩展面，不能证明未公开内部 scheduler、checkpoint 或 compaction 实现 |
| AI-Native SDLC Playbook | 是流程原文而非源码仓库；用于核对 artifact/gate/hook/eval 语义，不能充当可运行实现证据 |

统一证据规则:

- README、博客和架构图只用于定位入口，是 **orientation evidence**，不是 implementation evidence。
- 实现结论至少需要: 锁定 commit、源文件、调用路径、状态合同、失败路径和对应测试。
- “有类名/配置项”不等于“默认启用”；“有测试”不等于“跨进程、崩溃恢复或安全边界成立”。
- fork 的行为必须和 upstream 分开标注；不得用 fork README 反向证明 upstream。
- benchmark、fixture、replay 或 provider smoke 都不能证明真实 2026 录取改善。

## 3. A/B/C 优先级

### A. 立即源码审计

| # | 项目 | PathFinder 定向问题 |
|---:|---|---|
| 18 | [`Rath-Team/OpenRath`](https://github.com/Rath-Team/OpenRath) | lease/fencing、Effect Ledger、durable interrupt、tenant/action grant 的真实实现边界 |
| 2 | [`Gyubin/autoresearch`](https://github.com/Gyubin/autoresearch) | ResearchContract、盲门、protected evaluator、WAL ledger 的实际边界 |
| 3 | [`Human-Agent-Society/CORAL`](https://github.com/Human-Agent-Society/CORAL) | private grader、提交异步评分、attempt DAG、Docker/host 隔离边界 |
| 4 | [`RUC-NLPIR/Arbor`](https://github.com/RUC-NLPIR/Arbor) | Research Contract、IdeaTree、held-out merge、事件恢复和分支剪枝 |
| 19 | [`openai/codex` app-server](https://github.com/openai/codex/tree/main/codex-rs/app-server) | Thread/Turn/Item、事件流、审批、interrupt 和 resume 的协议边界 |
| 22 | [`harbor-framework/harbor`](https://github.com/harbor-framework/harbor) | task/environment/agent/verifier 分离、并发执行和结果 provenance |
| 7/28 | [AI-Native SDLC Playbook](https://claude.com/blog/the-ai-native-sdlc-playbook) + [`bashebr/ai-native-sdlc`](https://github.com/bashebr/ai-native-sdlc) | artifact、gate、hook、eval 与 approval ledger 如何成为可执行合同 |

### B. 问题触发式补读

| 项目 | 仅在以下问题出现时进入源码 |
|---|---|
| `karpathy/autoresearch` | 需要最小固定预算、单文件干预和 keep/reject 基线时；其 evaluator 保护主要是指令级 |
| canonical ARIS upstream | 需要夜间研究技能、reviewer 和 research wiki 串联时 |
| `OpenRaiser/NanoResearch` | 需要阶段状态机、Blueprint、workspace manifest 或远程执行时 |
| `obra/superpowers` | 需要把设计、TDD、subagent 和 review 固化为技能门时 |
| `SWE-agent/SWE-agent` | 需要 trajectory、工具界面和 benchmark runner 对照时 |
| `SWE-agent/mini-swe-agent` | 需要用最小 Loop 做复杂度对照或删减 PathFinder runtime 时 |
| `OpenHands/software-agent-sdk` | 需要 Conversation/Event/Workspace/Agent Server API 边界时 |
| `openai/symphony` | 需要单一 orchestrator、每 tick reconciliation、workspace 生命周期时；它仍是 trusted preview |
| `langchain-ai/langgraph` | 仅用于 Legacy Adapter、HITL/checkpointer 兼容边界，不作为新内核默认答案 |
| `SWE-bench/SWE-bench` | 需要校准软件工程 task schema 和 patch evaluator 时 |
| `harbor-framework/terminal-bench` | 需要终端环境任务、容器结果和 verifier 对照时 |
| `arize-ai/phoenix` | 核心正确性修复后，需要 dataset/experiment/evaluation trace 时 |
| `langfuse/langfuse` | 核心正确性修复后，需要 token/cost/prompt/session 观测时 |
| Anthropic 长期 Agent demo | 需要状态文件、progress、heartbeat、token 和 Git 恢复案例时 |

### C. 目录级观察，暂缓深读

| 项目 | 暂缓原因 |
|---|---|
| `garrytan/gstack` | persona/command 设计有启发，但不解决当前 durable runtime 阻断项 |
| `baryonlabs/pi-agent-harness` | 领域 prompt/skill 生成面偏后置，当前不缺更多 Agent 配置 |
| `anthropics/claude-code` | 现阶段仅补官方扩展面；已有本地研究，避免重复推测内部实现 |
| `Aider-AI/aider` | RepoMap、编辑和 Git 协作不是当前主阻断项 |
| `OpenHands/OpenHands` | 平台面过大；先读模块化 SDK，只有 SDK 无法回答问题才升级到全仓 |
| `aaif-goose/goose` | ACP/MCP/扩展生态暂不优先于 lease、replay 和 security |

以上三组覆盖用户清单中的 28 项；优先级不是质量排名，而是对当前 PathFinder 风险的边际价值排序。

## 4. PathFinder 定向阅读顺序

不要沿用“从零学习 Agent”的通用路线。PathFinder 已过最小 Loop 阶段，应按当前失败合同倒序阅读:

```text
当前 PathFinder 失败测试/审计复现
-> OpenRath: lease/fencing/effect/interrupt 与多租户边界
-> Gyubin + CORAL: ResearchContract、盲门、private grader 和失败归因
-> Harbor: evaluator/verifier/provenance 与可并发评估
-> Codex App Server: Run/Turn/Event/approval/resume 协议
-> Arbor: IdeaTree、held-out merge、分支剪枝与恢复
-> AI-Native SDLC: artifact/gate/hook/approval 的流程封装
-> Symphony/OpenHands/Karpathy: 只补仍未回答的 reconciliation、workspace 或最小循环问题
-> Phoenix/Langfuse/benchmarks: 正确性闭环后再做观测和规模评估
```

每次阅读必须先写一个 PathFinder 问题，例如“旧 worker 的 fencing token 如何在提交时被拒绝”，而不是“这个项目有哪些 feature”。没有明确问题，不开始 checkout。

## 5. 首波 7 项源码审计卡

### 5.1 OpenRath

- **问题**: lease 获取/续期/回收时 fencing token 如何生成并约束每次提交；Effect Ledger 如何预留、提交和处理不确定副作用；durable interrupt 如何跨进程恢复；tenant/project/action grant 是否覆盖对象级访问。
- **产物**: `openrath-runtime-source-audit.md`，附 PathFinder stale-worker、effect-after-crash、cancel/resume 和跨租户失败测试矩阵，以及一份 durable control-plane ADR 草案。
- **停止条件**: README 声明找不到对应 producer/store/CAS/test 时降为 `documented-only`；Agent Server HTTP 当前是 Beta，不能把上游自述当作 PathFinder 生产保证。

### 5.2 Gyubin/autoresearch

- **问题**: contract 从创建到执行的调用路径；dev/gate/test 的可见性；protected evaluator 的进程/文件边界；WAL 何时写、崩溃后如何恢复；subprocess 可以绕过什么。
- **产物**: `gyubin-autoresearch-source-audit.md`，含 gate attack matrix、WAL crash matrix，以及 PathFinder `ExperimentLedger` 候选合同。
- **停止条件**: 如果隔离只依赖目录/提示词/subprocess，则明确降级为 policy boundary；不把它升级描述为 sandbox。

### 5.3 CORAL

- **问题**: agent commit 如何进入 grader daemon；评分是否幂等；private grader/answer key 如何与 agent 隔离；detached grading worktree、attempt DAG 和硬超时怎样处理崩溃；Docker 与 host 模式差异是什么。
- **产物**: `coral-evaluator-source-audit.md`，附 grader attack matrix、PathFinder evaluator 隔离等级表和“candidate 不可读 evaluator/hidden labels”的失败测试设计。
- **停止条件**: Docker 用户隔离不能外推到 host 模式；单进程 FIFO daemon 不能写成并行 grader；可选配置未启用时只记为框架能力。

### 5.4 Harbor

- **问题**: task、environment、agent、trial、job、verifier 的 wiring；何时真正启用 separate verifier；结果文件与原始日志 provenance；并发失败、超时、重复试验和重试如何进入最终分数。
- **产物**: `harbor-source-audit.md`，附 PathFinder ResearchEvaluator 隔离级别表、evaluation manifest schema 和重复试验聚合合同。
- **停止条件**: 只在 README 看见 verifier 但具体 task/config 未连接时，结论限定为“框架支持”；不写成“默认隔离评分”。

### 5.5 OpenAI Codex App Server

- **问题**: Thread、Turn、Item 的 ID/lineage；事件是否是事实源或传输投影；interrupt/approval/resume 的状态迁移；重复请求的幂等；断线后客户端如何续流。
- **产物**: `codex-app-server-source-audit.md`，附 PathFinder Case/Run/Event/HumanTask 映射和“可借鉴/不可照搬”表。
- **停止条件**: 对未公开服务端行为只写 unknown；只依据协议类型而找不到 producer/consumer/test 时，不形成 runtime 结论。

### 5.6 Arbor

- **问题**: intake Research Contract 如何约束 Coordinator/Executor；IdeaTree 节点、实验分支和事件如何持久化；dev/held-out merge 与剪枝如何防止 evaluator 信息回流；resume 从什么事实源恢复。
- **产物**: `arbor-source-audit.md`，附 GuidedFlow 假设树/实验分支合同、held-out merge 攻击矩阵和 PathFinder branch lineage 草案。
- **停止条件**: protected path 与 held-out 纪律不等于 OS 隔离；弱配置允许无 held-out 时必须明确标注，不能用最强配置代表默认行为。

### 5.7 AI-Native SDLC 社区实现

- **问题**: skill/template/hook/eval 如何串成阶段合同；approval ledger 是否可审计；gate 是默认阻断还是提示；artifact 是否带版本和 producer lineage。
- **产物**: `ai-native-sdlc-source-audit.md`，同时对照官方 Playbook，形成 GuidedFlow（拟议方向）的阶段/产物/门禁草案。
- **停止条件**: 社区实现与原文不一致时分别记录，不能用原文补齐代码；若 gate 只是文档约定，则不进入 PathFinder enforcement 层设计。

## 6. 单项目执行协议

每个 A 项严格执行以下 8 步，一次只打开一个项目:

1. 从 `docs/2026-08-30-complete-project-audit.md` 选择一个未闭环问题。
2. 写出可证伪问题、预期合同和“不准备研究的范围”。
3. 先用 GitHub primary source 定位目录；只在需要调用路径时做 shallow/partial/sparse checkout。
4. 记录 canonical URL、commit SHA、branch、license、抓取日期；fork 同时记录 upstream/base。
5. 读取入口、state model、核心实现、失败分支和测试，至少追一条完整调用路径。
6. 能运行时只跑最小 upstream test；不能运行则写明原因，不用静态阅读冒充动态验证。
7. 输出 source audit，并将每个结论标为 `implemented`、`default-enabled`、`tested`、`documented-only` 或 `unknown`。
8. 只有形成新的 PathFinder 合同或失败测试，才进入 ADR/实现；否则结束该项目，不继续扩读。

禁止事项:

- 不 `clone-all`，不把 28 个仓库塞进当前 dirty worktree。
- 不以 README feature list、类名、截图、benchmark 表或博客措辞作为实现证据。
- 不复制未知许可证或 source-map 重构代码。
- 不为追求“对齐项目”扩展新 Agent、UI、memory 或 orchestration feature。
- 不用参考项目测试替代 PathFinder 自身跨进程、安全和领域 claim 测试。

## 7. 批次产物与停止条件

首波最终只应产生:

1. 7 份小型 source audit，每份包含 commit、调用路径、失败路径、测试和证据等级。
2. 1 份交叉合同矩阵: ResearchContract、Evaluator、Run/Turn/Event、Lease/Fencing、Cancel/Resume、Reconcile、Artifact/Gate。
3. 不超过 3 份 PathFinder ADR，分别面向 research integrity、durable control plane 和 evaluation isolation。
4. 每份 ADR 至少关联一个当前失败测试；没有失败测试或可观察验收标准，不进入实现。

首波满足任一条件即停止继续读新仓库:

- A 项已经能回答当前合同问题，新增仓库只提供同义 feature list。
- 连续两个项目没有产生新的失败模式、状态字段或可证伪测试。
- 研究开始挤占 P0 安全修复、clean-clone 纳管或 runtime correctness 工作。
- 无法在固定 commit 上复核调用路径，或许可证/来源不清。
- 结论只能依赖 README、宣传材料或未连接到默认配置的可选模块。

## 8. 完成门槛

本计划的完成不是“读完 28 个项目”，而是以下门槛成立:

- GuidedFlow 被明确为拟议方向，并有最小 ResearchContract/Artifact/Gate/Evaluator 合同，而非重新命名现有 Harness。
- 当前 replay、cancel、HumanTask、lease、event sequence 和 dead-letter 问题都有独立失败测试和 ADR 归属。
- evaluator 的“进程隔离、文件隔离、容器隔离、不可见数据、独立 verifier”被分开描述和验证。
- 每个引用结论可回到 canonical upstream 的固定 commit、源文件和测试。
- PathFinder 仍保持 claim boundary: 这些工程机制不证明真实咨询质量、家庭效果或 2026 录取改善。

达到这些门槛后才决定是否创建 GuidedFlow 模块；在此之前，正确动作是修复现有可信性缺口，不是继续扩大参考清单。
