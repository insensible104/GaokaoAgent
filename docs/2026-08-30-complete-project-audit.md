# PathFinder / GaokaoAgent 完整审计与收口路线图

- 审计日期: 2026-08-30
- 审计对象: 当前工作区 `C:\PathFinder`
- 当前分支与基线: `0803new`, `HEAD=31a8f76` (2026-07-05)
- 审计目标: 判断项目现在真实处于什么阶段、哪些证据成立、哪些问题阻断发布，以及下一轮应该按什么顺序收口

## 1. 执行结论

### 1.1 一句话判断

PathFinder / GaokaoAgent 已经是一个功能面较完整、测试面较宽的内部原型，但还不是可以接收真实家庭数据并公开交付的生产系统。当前最准确的阶段定义是:

> **pre-production internal prototype（生产前内部原型）**，具备较强的构造证据，但安全边界、跨进程一致性、真实回放、单一路径部署和研究标签质量尚未闭环。

### 1.2 Go / No-Go

| 场景 | 结论 | 说明 |
|---|---|---|
| 本地、provider-free 开发与回归 | **GO** | 后端全量测试、前端构建、静态部署检查均通过 |
| 受控的离线研究与 2025 回测诊断 | **CONDITIONAL GO** | 可以做方法诊断，但必须保留代理标签、合成样本和 post-hoc 边界 |
| 内部受控 live provider smoke | **CONDITIONAL GO** | 仅限脱敏测试数据、受控账号和完整日志审计 |
| 真实考生/家庭数据试用 | **NO-GO** | 身份、授权、对象归属、WebSocket 和数据入口限制未闭环 |
| 公网发布或家庭交付 | **NO-GO** | 存在 P0 发布阻断项和多项 P1 运行时正确性问题 |
| 宣称改善 2026 录取结果 | **NO-GO** | 当前证据不支持真实 2026 录取结果、真实用户效果或因果改善 |

### 1.3 当前最应该做的事

暂停继续扩展 Agent、RL、模型搜索和新 UI，启动一轮 **Trust Restoration Iteration（可信性恢复迭代）**。顺序必须是:

1. 先封住密钥、匿名访问和直接暴露风险。
2. 再修跨进程租约、取消、审批恢复和真实回放。
3. 然后收敛为一条产品请求路径和一个可复现部署包。
4. 最后修正研究指标并重跑最小 2025 证据切片。

这不是推倒重来。现有领域模型、事件结构、工具调度、家庭投影版本控制和测试资产可以保留；现在要做的是把它们从“看起来完整”变成“失效时也可信”。

## 2. 审计范围与方法

本次是跨维度完整审计，不声称逐文件人工审阅整个仓库。覆盖范围如下:

- 代码与架构: 主 API、Harness API、runtime、store、durable bus、工具执行器、worker、前端 Harness 路径。
- 产品与部署: 两套后端入口、GitHub Pages、Dockerfile、Compose、Nginx、本地 runbook、健康检查。
- 安全与隐私: 身份认证、授权、对象归属、WebSocket、速率限制、请求体/附件、构建上下文和本地密钥。
- 研究完整性: 2025 frozen plan、actual outcome、backtest、metrics、ablation、结果产物和 claim boundary。
- 工程质量: 全量测试、构建、lint、E2E、依赖漏洞、Git 可复现性和 CI。

证据分为四类:

1. **动态复现**: 用 TestClient 或临时 SQLite 直接触发问题。
2. **自动化验证**: 运行测试、构建、静态检查和依赖审计。
3. **核心路径深读**: 检查关键状态迁移、数据流和部署路径。
4. **产物交叉核验**: 对比文档、JSON/JSONL、命令和实现口径。

本次没有完成云环境部署、外部渗透测试、真实 provider 端到端、真实手机/浏览器用户流程或 Docker 容器运行，因此不能把静态 Compose 通过解释为真实部署通过。

## 3. 当前证据快照

| 维度 | 本次结果 | 能证明什么 | 不能证明什么 |
|---|---|---|---|
| 后端全量测试 | `581 passed, 5 warnings` | 当前工作区在本地 Python 环境下回归通过 | 多 worker、进程崩溃、真实外部服务和生产并发可靠性 |
| Harness 核心聚焦测试 | `32 passed, 1 warning` | 核心契约在现有测试假设下成立 | 测试未覆盖的跨进程和持久化恢复语义 |
| Python 编译 | `compileall` 通过 | Python 文件可编译 | 类型、lint、运行时行为和覆盖率 |
| 前端生产构建 | `npm run build` 通过 | SPA 可生成生产 bundle | Harness 在真实反向代理和真实后端下可用 |
| 前端 lint | 0 errors, 3 warnings | 没有 lint error | 警告仍需处理；不等于运行时正确 |
| Playwright mocked smoke | 4 passed | 桌面/移动 mock UI 基本流程可渲染 | 真实 API、代理、鉴权、worker 和持久化集成 |
| Compose 静态配置 | legacy 与 Harness config 通过 | YAML/变量插值可解析 | 容器能启动、服务能互通、升级/恢复可行 |
| Harness 静态部署检查 | 通过 | 当前静态规则满足脚本 | 真实公网安全和运行可靠性 |
| Git 可复现性 | 未通过 | 无 | 干净 clone 能得到当前 Harness 系统 |
| 真实录取效果 | 无有效闭环证据 | 只能做离线诊断 | 2026 录取提升、用户成功率或因果效果 |

精确测试计数来自 2026-08-30 本次现场执行，不沿用相互矛盾的旧状态文档。后端全量命令为:

```powershell
Set-Location C:\PathFinder\backend
$env:PYTHONPATH=(Resolve-Path 'src').Path
.venv\Scripts\python.exe -m pytest -q
```

前端现场执行了 `npm run build`、`npm run lint` 和 mocked `npx playwright test`。`32 passed, 1 warning` 是本次 runtime 核心路径的临时聚焦套件，只作为诊断辅助；没有固化成独立 release artifact，不应替代 581 项全量结果或跨进程失败测试。

## 4. P0 发布阻断项

P0 的含义是“在公开发布或接收真实家庭数据前必须解决”，不表示已经发生攻击或数据泄露。

### P0-1: Harness 与部分 legacy 内部 API 缺少身份、授权和对象归属

**证据**

- `backend/src/pathfinder_harness/api.py:177-199,238-561`
- `backend/src/main.py:68-121,794-891`
- `backend/src/evidence_autopilot_api.py:203,313-390`
- `backend/src/pathfinder_harness/api.py:262-324` 的 `/v1/chat/completions` 也允许匿名 caller 选择 provider/fallback
- 匿名 TestClient 动态复现: `create_case=201`、`create_run=201`、`list_runs=200`
- HumanTask 响应保存为固定 `actor="human"`，没有可审计的 counselor 身份

**风险**

- 任何能访问接口的人可能创建、读取或驱动不属于自己的 case/run/task。
- 无法证明谁批准了什么，也无法实施家庭、咨询师、管理员之间的最小权限。

**退出标准**

- 建立 REST/SSE/WebSocket 路由矩阵；case、run、task、evidence、chat、acceptance 和 legacy delivery 入口都有认证 principal。
- 服务端按 tenant/family/counselor 归属授权，不能只依赖前端隐藏。
- HumanTask 记录真实 actor、角色、时间和审计上下文。
- 增加匿名拒绝、跨租户/跨对象拒绝、跨角色拒绝、越权审批拒绝、高成本 chat 拒绝和管理员例外测试。

### P0-2: WebSocket 把查询参数当身份

**证据**

- `backend/src/pathfinder_harness/api.py:326-379`
- `backend/src/pathfinder_harness/security_runtime/channel_access.py:83-102,183-185`
- 当前使用 `?user_id=local-ui` 字符串 allowlist，连接在完整校验前被 accept，未见 Origin 策略
- 动态复现: 仅提供 `user_id=local-ui` 即可连接

**风险**

- 查询参数可伪造，也可能进入代理和访问日志。
- 缺少浏览器 Origin 约束时，跨站连接边界不清晰。

**退出标准**

- 握手前验证短期 token/session，并从 token 派生 principal，不能信任 caller 自报的 `user_id`。
- 校验 Origin、频道归属和消息级权限。
- token 不进入 URL；失败连接在 accept 前拒绝。

### P0-3: 从当前工作区构建根 Docker 镜像会把本地密钥和日志复制进镜像层

**证据**

- 当前 `.dockerignore` 未排除 `.env` 和日志目录。
- 根 `Dockerfile:26-31` 使用宽范围 `COPY backend/ ./`；按当前文件树执行构建，这些文件会进入最终镜像层。
- 当前本地 `backend/.env` 中存在非空的 `QWEN_API_KEY`、`TAVILY_API_KEY`；值未在审计中输出。
- `backend/logs` 存在多份运行和交付产物。

**风险**

- 密钥和日志会进入不可通过后续删除文件消除的镜像层。
- 本次不确定的是该镜像是否已经被构建、推送或共享，因此不能宣称密钥已经泄露。

**立即动作**

1. 在根 `.dockerignore` 排除 `**/.env*`、日志、数据库、缓存、测试产物和本地上传目录，并为允许进入的示例 env 设置显式例外。
2. CI 增加镜像内容/历史密钥扫描。
3. 盘点本机和远端 registry 的镜像历史。如果镜像曾被推送、共享，或无法确认，轮换 QWEN/Tavily 密钥。
4. 后续构建使用最小白名单上下文，不再复制整个 backend 工作区。

## 5. 运行时正确性

以下 P1 问题不会被当前大量通过的单进程测试自动消除。多项问题已用临时 SQLite 动态复现；本节同时记录一个不阻断核心恢复语义、但应修复的 P2 状态码问题。

### P1-1: 多 worker 租约可能造成 split-brain

- `runtime.py:641-698` 只在 stage 开始时 heartbeat。
- `store.py:338-384` 会回收过期 lease。
- 后续状态写入没有 fencing token 或 compare-and-swap。

长 stage 超过 lease 后，第二个 worker 可以接管；旧 worker 仍能继续写入并完成同一个 run。当前不能宣称 exactly-once 或无重复副作用。

**修复门槛**: 周期 heartbeat + 单调 fencing token + 所有状态提交时 CAS；加入“双 worker + lease 过期 + 旧 worker 延迟提交”的失败测试。注意 fencing 只能拒绝旧 worker 的数据库提交，不能撤销已经发生的外部副作用。外部写操作还需要 durable in-flight reservation、provider idempotency key 或 transactional outbox，并测试“副作用已发生、结果保存前进程崩溃”。做不到时只能明确承诺 at-least-once，不能承诺 exactly-once。

### P1-2: 当前 replay 是同一可变 Run 的两次投影，不是独立 projection replay

- `runtime.py:1571-1585` 对同一 Run/event 状态投影两次。
- `runtime.py:1972-1993` 的 replay 参数未形成独立重建路径。
- 动态复现: 完成后篡改 Run 为 failed，`replay.matches` 仍可返回 true。

因此历史“replay matched”只能视为构造证据，不能证明事件日志可以恢复真实 projection。

必须拆开两种不同契约:

1. **Projection replay**: 只从不可变 event reducer 重建所有 projection 字段，禁止读取当前 Run 派生字段；完成时冻结事件清单/摘要，篡改或删除 event/artifact 必须被检出。
2. **Execution rerun**: 创建具有 lineage 的新 Run，固定 flow/tool/model 版本，并使用已记录的 provider/tool 输出或显式接受非确定性。它不能仅凭版本号保证结果完全相同。

**修复门槛**: 先完成 projection replay；负向测试覆盖篡改 Run、修改/删除事件、修改/删除 artifact 和不完整事件流。execution rerun 作为另一项能力单独命名和验收。

### P1-3: 取消不是跨进程 durable command

- 公共 cancel endpoint `api.py:492-508` 绕过 `HarnessRuntime.cancel_run`。
- `domain.py:150-171` 不允许 `RUNNING -> CANCELLED`，在途 API cancel 可返回 409。
- runtime cancellation map 位于进程内存 `runtime.py:135-136`；独立 worker 有自己的 runtime。

**修复门槛**: cancel 写入持久化 command/state；worker 在安全点检查；RUNNING 明确进入 CANCELLING，再由持有合法 fencing token 的 worker完成 CANCELLED；跨进程集成测试必须通过。

### P1-4: permission denied 被持久化缓存，批准后仍可能永远 denied

- `tools/executor.py:372-394` 的 durable cache 在权限复核前 early-return；相关执行路径还见 `:162-180,232-249`。
- `bootstrap.py:152-165` 默认启用 SQLite state store，而现有部分测试没有覆盖这个组合。
- 动态复现: 第一次等待批准后，第二次仍返回等待，副作用从未执行。

**修复门槛**: permission decision 不作为最终 tool result 缓存；缓存键包含 approval revision/principal/policy version；批准后必须产生新执行代次。

### P1-5: recommendation 路径的 HumanTask 回答没有合并回下一轮 flow input

- `runtime.py:1542-1558` 记录回答并重新排队。
- 下一次尝试仍从 immutable Case input 读取 `runtime.py:757-772`。
- 动态复现: 提交 major rank 后，recommendation flow 再次等待同一个问题。该结论不外推到已经显式合并最新回答的 evidence flow。

**修复门槛**: 将 HumanTask response 作为版本化事实或 resume payload 注入下一次执行；测试必须跑到最终 recommendation，而不是只断言第一次进入等待。

### P1-6: event sequence 分配非原子

- `runtime.py:1955-1969` 通过 `len(events)+1` 计算序号。
- `store.py:579-603` 在另一个事务插入。

并发 append 可得到相同序号并触发 UNIQUE 冲突，或迫使上层丢事件。

**修复门槛**: 数据库事务内分配 sequence，或使用每 run 原子计数器；加入并发 append 压测和顺序完整性断言。

### P1-7: Durable bus 的 lease-expiry redelivery 可绕过 max_attempts

- dead-letter 只在显式 retry 路径处理 `bus/durable.py:159-180`。
- 过期 lease 在 `:183-196,330-340` 直接重排队。
- 动态复现: `max_attempts=2` 时仍出现第 3、4 次领取且未 dead-letter。

**修复门槛**: lease 回收与显式 retry 共用一次原子 attempt/dead-letter 状态机；测试覆盖 worker crash、重复过期和最终告警。

### P2-1: 主 API 会把预期的 Harness 503 翻译成 500

- `main.py:619-635,767-791` 中原本期望返回的 Harness 503 会被外层异常捕获变成 500。

这是确定的错误语义，但相较于匿名访问和跨进程一致性属于 P2。应保留原始 status/detail，并增加 503 合约测试。

### P1-8: 入口重试缺少持久化幂等和 lineage

- `harness_control_plane_client.py:37-41,76-87` 每次调用都生成带 UUID 的新 Case，再创建新 Run。
- 网络超时、客户端重试或重连可能重复创建 Case/Run。
- retry/child lineage 未形成稳定的持久化契约。

**修复门槛**: 同一个 `Idempotency-Key` 在并发、超时重试和重连后映射到同一 canonical Case/Run；retry、rerun 和 shadow child 的 lineage 全部入库并可查询。

## 6. P1 产品、部署与运维

### P1-9: 一次家庭提交可能创建两个无统一归属的 Run

默认用户路径仍然是 legacy；开启 flag 后，前端 shadow path 可以创建 `real_case_v0`，同时 `/api/analyze` 创建 `recommendation_v1`。主请求没有把 Harness run id 作为正式结果返回，失败还可能被前端静默吞掉。

**目标**: 一次产品请求只创建一个 canonical Case/Run；shadow 必须是该 Run 的可追踪 child evaluation，不是第二条隐形产品路径。

### P1-10: GitHub Pages、legacy API 与 Harness API base 不一致

- workflow 配置了 `VITE_API_URL`，legacy helper 使用它。
- `frontend/src/features/harness/api.ts:24-28` 和 `HarnessWorkspace.tsx:238` 使用相对路径/EventSource，未统一读取 API 配置。
- 根 compose 只部署 legacy；Harness compose 是另一套入口。
- `deploy/harness/nginx.conf:9-34` 只代理 `/api/v1` 和 `/api`，没有 `/v1/chat` 或 WebSocket Upgrade 契约。

静态前端构建通过不能证明 Pages 上 Harness 可用。

**目标**: 一个 API client 配置、一个反向代理契约、一个部署拓扑；真实 E2E 禁止全量 mock 网络。

### P1-11: readiness 不能证明服务可处理任务

当前 readiness 主要检查 SQLite，worker health 偏向 PID 存活，frontend 也不依赖 worker ready。API 可能在没有可运行 worker 时继续接单。

**目标**: readiness 同时验证 schema/version、queue、有效 worker heartbeat、必要 provider/config 和可写存储；接单前做容量/可用性判断。

### P1-12: 请求体、附件、速率和成本缺少硬限制

- Base64 附件被整体加载到内存。
- 没有统一 body/input/model cost 上限。
- 当前 Harness Compose 没有配置可信代理，而 Nginx 位于另一容器；`main.py:592-596` 按 `request.client.host` 限流会把家庭用户聚合到代理容器 IP 的同一 10/min 桶。

**目标**: 入口层和应用层双重大小限制、流式上传、内容类型校验、每 principal/tenant 配额、模型预算和 kill criterion；显式配置可信代理链。

### P1-13: 当前工作区无法从干净 clone 重建

本次用 `git ls-files --others --exclude-standard` 枚举实际文件，报告生成前的快照为:

- 14 个 tracked modified 文件。
- 312 个 actual untracked 文件，包含整个 Harness 源码、测试、部署、E2E 和大量文档；本报告自身随后成为第 313 个 untracked 文件。
- 唯一 GitHub workflow 主要构建 Pages，没有运行后端测试、Harness clean-clone、依赖审计或镜像安全检查。

这意味着当前最有价值的系统能力主要存在于本地工作区，而不是可审查、可回滚、可复现的仓库基线。

**目标**: 先按领域边界拆成可审查提交，再从新 clone 执行后端测试、前端构建、Compose 构建和最小端到端。禁止用 `git add -A` 混成一个提交。

## 7. 依赖与工程治理

### 7.1 JavaScript 依赖

本次现场执行 `npm audit --omit=dev --json --registry=https://registry.npmjs.org`，npm audit metadata 对当前依赖树报告:

- 13 个 vulnerable dependency entries: 10 high、3 moderate、0 critical，生产依赖计数为 189。
- 涉及 `@langchain/core`、`react-router-dom`、`@langchain/langgraph-sdk` 及若干传递依赖。

其中部分 Vite/Rollup 属于构建工具，部分 React Router advisory 与 SSR 条件有关，未必可达当前 SPA。正确动作是逐项做版本、调用路径和部署模式的 reachability triage，而不是宣称存在 13 个可直接利用的生产漏洞。

### 7.2 Python 依赖

本地 venv 的 `pip-audit` 现场快照:

- 审计 123 个 package entries。
- 26 个 package 被命中，88 个唯一 package/advisory 对。
- 包括 aiohttp、cryptography、LangChain/LangGraph、Starlette、urllib3 等。

该 venv 混合了开发和 legacy 运行依赖，不能直接等同生产镜像可达漏洞。需要从锁文件和实际镜像生成 SBOM，按运行入口做可达性判断、升级和回归。

本次没有把 npm/pip scanner 版本和完整原始 JSON 固化为仓库 artifact，因此这些数字是 2026-08-30 的现场快照，不是可长期复核的发布证据。Gate 0 需要把 scanner 版本、精确命令、registry、原始 JSON 和 lockfile commit 一起归档。

### 7.3 尚未取得的质量证据

- Python Ruff 未完成: 本机缺少可用命令，临时下载因网络连接重置失败。
- 覆盖率未完成: 当前 venv 没有 coverage 模块。
- Playwright 使用的 `@playwright/test` 在当前安装中可用，但未成为可复现的正式项目依赖。

这些不是代码失败，但必须在 CI 中补成稳定门禁。

## 8. 研究完整性审计

总体结论为 **WARN，不是 FAIL**。2025 路径存在明确的预测/事后标签隔离，结果文件与核心数值基本一致；主要问题是 major-level ground truth 仍是代理标签、样本小且合成、tail 指标混入 unresolved major，以及部分历史对比缺少并行产物。

| 维度 | 结论 | 审计判断 |
|---|---|---|
| A. Ground truth provenance | WARN | 未发现直接读取 `actual_2025` 生成 plan；但 major cutoff 是“最低分平均位次”代理，且 445 个同名项按 max cutoff 折叠，需要官方 PDF 复核 |
| B. Metric correctness | WARN | 聚合是普通均值；`assigned_major_name=null` 会被计入 tail/utility=0，混淆“专业未解析”和“真实尾部结果” |
| C. Result completeness | WARN | 24 requested、23 generated、1 skipped，核心 JSON/JSONL 与文档数值匹配；旧的 `218/681=32%` 对比未找到同等级并行产物 |
| D. Dead metrics | PASS | 在本次审计的 2025 主路径上，未发现核心报告指标完全不参与结论 |
| E. Scope and fairness | WARN | 23 个合成 profile、1 个跳过；切片内 ablation 使用同候选池，具备内部公平性，但不是外部 benchmark |
| F. Evaluation type | WARN | 院校组录取接近真实事后标签；专业分配仍是 proxy/heuristic，不能称官方真实专业录取质量 |

### 8.1 可以声称

- 已建立一个使用 2025 事后院校组标签并结合专业代理标签的离线审计流程；group-level 更接近真实结果，major-level 仍是 proxy/heuristic。
- plan 生成路径有显式 `actual_2025` 隔离，当前审计未发现直接标签泄漏。
- 在当前 23-case 合成切片上，`no_tradeoff_policy` 的 preference/utility 高于 full，可作为负向方法诊断。
- 最新 counselor revision 会使旧 family signoff 失效，相关聚焦测试通过。

### 8.2 不可以声称

- 不能声称改善真实 2026 录取结果。
- 不能声称已经通过真实家庭、咨询师或学校场景验证。
- 不能把 major proxy 当作官方真实专业录取标签。
- 不能把本地测试、mock E2E、provider smoke、静态 Compose 或 signed projection 当作生产部署、身份认证或真实用户效果。
- 不能把当前 ablation 解释为对外部基线的稳定领先。

### 8.3 下一项最小研究实验

严格按 `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF` 执行:

1. 将 `group_admitted && assigned_major_name=null` 从 tail 中拆成独立 `unresolved_major` bucket。
2. 人工复核当前两个具体 unresolved case，并记录 ground truth 来源和匹配规则。
3. 在命令、artifact 和 summary 中显式记录 seed，不只依赖代码默认值。
4. 先重跑相同 23-case 切片，确认指标修正只改变预期 bucket。
5. 再增加独立 holdout/boundary slice；在此之前不扩大结论。

## 9. 分阶段收口路线图

每一阶段都以可自动验证的退出门槛结束。前一阶段未过，不进入公开交付。

### Gate 0: 证据冻结与风险止血

**工作**

- 如果任一后端当前可被公网访问，立即关闭 8000/8001 直出并限制网络来源，不等待仓库整理完成。
- 立即修复 Docker build context；扫描本地/远端已有镜像并完成分发盘点，按分发事实撤销或轮换旧密钥。
- 记录报告生成前 14 modified + 312 actual untracked 的文件清单和归属；本报告自身是第 313 个 untracked 文件。
- 按领域边界拆分提交: control plane、runtime、domain、frontend、deploy、tests、docs。
- 建立 clean-clone CI，至少跑后端全量、前端 build/lint、Compose config 和 secret scan。

**退出门槛**

- 干净 clone 可以复现当前系统。
- 镜像和构建上下文不含 `.env`、日志、SQLite、上传和测试产物。
- 已完成镜像分发盘点；需要轮换时，旧密钥已经撤销且新密钥没有进入镜像层。
- 当前关键证据均能追溯到 commit、命令和 artifact。

### Gate 1: 身份与网络边界

**工作**

- 建立 principal、role、tenant、object ownership 模型。
- 所有 REST/SSE/WebSocket/HumanTask/chat/acceptance/delivery 路径统一鉴权授权。
- API 不再直接暴露 worker/internal port；统一反向代理、TLS、Origin 和可信代理设置。
- 加入请求体、附件、速率、模型预算和审计日志上限。
- 定义 session/token 生命周期、撤销和续期；明确 CSRF、CORS、SameSite 策略。
- 定义 PII 最小化、保留期、删除、备份清除和静态加密责任。

**退出门槛**

- 匿名、跨租户、伪造 WebSocket 身份、越权审批全部被自动化测试拒绝。
- 安全日志能回答“谁在何时对哪个对象执行了什么”。
- 真实反向代理下的 REST、SSE、WebSocket、CORS 和认证续期测试通过；不用的 `/v1` 表面被显式删除，而不是留作匿名旁路。
- 过期/撤销 token、CSRF、删除请求和备份清除均有失败测试或演练证据。

### Gate 2: 运行时真相与恢复

**工作**

- heartbeat + fencing + CAS，原子 event sequence。
- cancel/permission/HumanTask 统一为 durable commands/facts。
- lease expiry 与 retry 使用同一 attempt/dead-letter 状态机。
- 外部写操作使用 durable reservation/outbox 和 provider idempotency；不支持幂等的 provider 明确采用 at-least-once 与补偿流程。
- projection replay 从不可变事件独立重建，并用完成时冻结的 event/artifact 清单或摘要校验完整性。

**退出门槛**

- 两 worker 抢占不会双完成；支持幂等的外部写不会重复，不支持幂等的写会进入可审计的补偿/人工对账状态。
- 逐缺陷的跨进程崩溃矩阵通过: lease takeover、外部副作用后崩溃、cancel、permission、recommendation HumanTask、event append 和 dead-letter。
- 篡改 Run 派生字段、修改/删除 event 或 artifact 都会被 projection replay/完整性校验检出。

### Gate 3: 单一产品路径

**工作**

- 一次 family request 只创建一个 canonical Case/Run。
- 同一 `Idempotency-Key` 在并发、超时重试和重连后仍映射到同一 canonical Case/Run。
- legacy 只能作为显式 adapter；shadow evaluation 具有 parent/child lineage、预算和可关闭开关。
- retry、rerun、shadow child 的 lineage 持久化并可查询。
- 前端统一 API base；SSE/WebSocket/REST 使用同一部署契约。
- readiness 覆盖 queue、worker、schema、provider/config 和存储。

**退出门槛**

- 真实浏览器对真实本地 Compose 完成 intake -> run -> human task -> recommendation -> family projection，不使用全量 API mock。
- 经真实 Nginx 反代验证 REST、SSE、WebSocket Upgrade、CORS、认证续期和断线重连；chat 要么可达且受保护，要么从发布表面删除。
- 并发和网络超时重试不会创建重复 Case/Run。
- 任何失败都能向用户返回可追踪但不泄密的 request/run id。

### Gate 4: 研究证据校正

**工作**

- 修复 unresolved-major/tail 指标，显式 seed，重跑 23-case。
- 对 major proxy 做官方来源抽检并记录匹配误差。
- 增加 holdout/boundary slice，区分 calibration、policy audit 和 outcome evaluation。

**退出门槛**

- 每个核心数字都能追溯到 raw row、代码版本、配置和聚合规则。
- 报告明确区分真实标签、代理标签、合成输入和人工判断。
- 新结论经过 result-to-claim 审核，不越过证据等级。

### Gate 5: 可控发布

**工作**

- 锁定生产依赖并完成 advisory reachability triage。
- clean-clone 构建镜像，运行真实 Compose/provider smoke。
- 做并发、超时、worker kill、重启、备份恢复、schema upgrade 和日志脱敏测试。
- 根公开镜像使用非 root 用户、固定 base image digest/installer，容器设置最小权限和 CPU/RAM/磁盘限制。
- 由产品、安全、运行时和研究四方分别签署 release checklist。

**退出门槛**

- Gate 0-4 全绿。
- 零未关闭 P0；P1 仅允许有 owner、补偿控制、到期日和批准人的书面例外。
- 回滚、恢复、密钥轮换和事件审计都有经过演练的 runbook。

## 10. 建议的首批最小实现切片

### Slice 0: 构建上下文与公网暴露立即止血

只处理 `.dockerignore`、最小 COPY、镜像 secret/content scan、镜像分发盘点；若服务已经公网可达，同时关闭后端端口直出。加入“镜像不含 `.env`/logs/SQLite/uploads”的失败测试。这个切片不假装已经解决 clean-clone。

### Slice 1: 可审查提交与 clean-clone 基线

先盘点 14 modified + 313 current actual untracked files，再按 control plane、runtime、domain、frontend、deploy、tests、docs 拆分提交。CI 必须从新 clone 运行，不能借用当前工作区或已安装的 extraneous Playwright 依赖。

### Slice 2: 身份、对象归属和 WebSocket 握手

先完成最小 principal/ownership contract，再接具体身份提供方。REST、SSE、WebSocket、HumanTask 必须共享同一授权器，不能各自补丁式判断。

### Slice 3: lease fencing、原子事件和外部副作用 reservation

先写双 worker、lease 过期和“副作用后崩溃”的失败测试。状态 fencing、event sequence 和外部 provider 幂等必须分别验收；不能用数据库 CAS 冒充外部 exactly-once。

### Slice 4: durable cancel、permission、recommendation HumanTask 和 dead-letter

把四种恢复都变成持久化状态机，并按故障点逐项做独立进程测试。evidence flow 已有的回答合并逻辑不能被误当作 recommendation 路径已经修复。

### Slice 5: projection replay

只先实现 event reducer 与完整性校验，确保修改/删除 Run、event、artifact 会被发现。execution rerun 另立切片，不能与 projection replay 共用一个 `matches` 结论。

每个切片都应更新 `docs/2026-08-10-harness-current-handoff.md` 或新建当日 handoff，记录变更、命令、原始结果、失败模式和未关闭风险。

## 11. 现在不要做

- 不新增 Agent、工具类型、模型供应商或自治层级。
- 不启动 RL/GRPO 或大规模训练。
- 不重做视觉设计来掩盖后端路径分裂。
- 不把 Harness 默认打开给真实家庭输入。
- 不继续累积未追踪文件或把全部脏工作区一次性提交。
- 不使用“production ready”“真实录取提升”“已完成回放一致性”等超出证据的表述。

## 12. 最终判断

项目并没有失败。相反，它已经积累了足够多的领域能力和测试资产，到了必须从“功能增长”切换到“可信收口”的节点。

下一轮成功标准不是再增加一个 feature，而是做到以下四件事:

1. 未授权的人进不来，也看不到不属于自己的对象。
2. worker 崩溃、超时、抢占和人工等待后，系统仍给出唯一、可解释的状态。
3. 从干净 clone 到真实 Compose 流程可以复现，不依赖本机隐含文件。
4. 每个研究数字都严格停留在其 ground truth 和实验设计允许的 claim 范围内。

在这些条件达到前，PathFinder / GaokaoAgent 应保持为内部预生产原型；达到后，再谈受控试点，而不是直接跳到公网生产。
