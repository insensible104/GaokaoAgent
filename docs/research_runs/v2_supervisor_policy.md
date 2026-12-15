# V2调研策略与执行边界

基线是[v2-converge的6749111](https://github.com/insensible104/GaokaoAgent/tree/6749111f1c1d699ecc321f221d4192eda6bb6ddb)。原流程一次选好调研对象。若查到学费超限并重排，替补志愿可能仍缺单科要求。只调初始排序权重无法利用执行中才出现的新证据。本次只拆出选取调研对象、申请审核及审核通过后是否请求修复这几项决策。

## 接口与责任

- [SupervisorPolicy](../../backend/src/gaokao_v2/core/supervisor.py)只接收不可变的Observation，返回Decision。输入含合法动作、量化引擎给出的有序候选ID、已查ID、关键缺口对应的ID、预算或审核警告数，不含完整考生档案、工具和数据库句柄。
- [AgentHarness](../../backend/src/gaokao_v2/core/harness.py)检查阶段、目标、重复调用和预算，再执行只读调研。仅已采信且带结构化约束的证据触发重算。策略可请求审核，无法签署、直接导出、改分数或决定证据是否采信。审核通过后，仅在用户启用自动修复时允许请求修复。候选修复仍需通过原来的风险与效用检查，严格模式下不可引入未解决的P0缺口。
- 在`POST /api/runs`的原请求体中指定`"supervisor_policy": "adaptive_voi"`可逐次选择，省略则使用`v2_fixed`。两者均为确定性策略。单次执行默认最多调查3个专业组，人工补充信息启动新一轮，同轮中断恢复沿用原预算。新任务在创建事件记录策略与约束。历史任务缺少新字段时按原版策略读取。
- 若强制要求关键证据齐全，需在创建请求中启用`require_evidence_resolution`。此设置会随补证和恢复保留。只有进入可签署状态、已有审核通过的草稿和对应清单时才允许签署。

## 三项设计依据与本地检验

| 一手资料 | 在V2中采用的做法 | 暂不采用的做法 | 对应测试 |
|---|---|---|---|
| [Anthropic，Building effective agents](https://www.anthropic.com/research/building-effective-agents) | 对固定流程和需动态选择的环节分别处理 | 把硬性审批交给模型 | 尝试越权出报告、超预算或传入未知ID，必须在调用工具前拒绝 |
| [ReAct，Yao等](https://arxiv.org/abs/2210.03629) | 观察新结果后再选择下一次行动 | 无上限反复检索或直接移植推理提示词 | 03组超预算后给06组补查机会，预算用完则移交人工 |
| [LangGraph，Checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers) | 记录已完成的读取，恢复时复用结果 | 新增第二套运行时或从头重新派工 | 在调研意图、结果、证据入库和重算后注入中断，以及固定批次中途重启 |

## 合成案例与复现

在仓库根目录执行`cd backend`，使用已安装项目依赖的环境运行`PYTHONPATH=src python -m pytest tests/v2/test_v2_supervisor.py -q`。测试使用[同一组7个模拟专业组](../../backend/tests/v2/test_v2_supervisor.py)、4个志愿位和冻结的证据。考生学费上限2万元、英语108分。03组学费5万元，替补06组要求英语至少90分。下表启用严格补证，按专业组计预算，每组调用2个只读工具。

| 策略 | 调研顺序 | 工具调用 | 量化计算（含初算） | 未解决P0 | 结束状态 |
|---|---|---:|---:|---:|---|
| v2_fixed | 04、03、07 | 6 | 2 | 1 | 等待人工补证 |
| adaptive_voi | 04、03、06 | 6 | 3 | 0 | 等待人工复核 |

两种策略最终志愿均为04、05、06、07。预算设为0、1、2时两者均仍缺1项关键证据。单个构造案例表明调度行为可以改变，无法推出真实录取率、总体成本或线上可靠性有改善。工具返回后、结果事件落盘前发生中断仍可能重读，不能承诺任何时点都只调用一次。

## Phase 2主Agent如何决定下一步

`adaptive_voi`已经会在每次调研后读取新排名，但每次仍取候选首位。要检验主Agent能否改善规划，可以把问题缩小到一次选择。假设只剩一次调研机会，排首位的专业组仅缺普通信息，另一组缺少可能导致退档的英语单科要求。主Agent能否优先核查后者，并在收到结果后重新判断是否还需要补证？

### 1. 让新证据改变计划

[Anthropic的多Agent调研系统](https://www.anthropic.com/research/multi-agent-research-system)由主Agent划分任务，收到结果后决定追查或结束。GaokaoAgent可把每次委派限定在一个候选专业组，保留后续调整机会。暂不把整批志愿同时派出，因为一次学费核查就可能改变后续名单。待验证的假设是，若03组超预算后06组进入志愿表且存在P0缺口，即使06组排在普通候选之后，最后一次机会也应留给06组。

### 2. 在同一处判断优先级和停止条件

[Anthropic关于合并子Agent的实践](https://claude.com/resources/articles/building-agents-when-to-fold-subagents-into-your-main-agent-loop)建议把依赖相同上下文的判断放回主循环。让主Agent同时看到可查对象、已查记录、关键缺口和剩余预算，避免为学费、体检、单科分别设立各自抢占预算的调度者。待验证的假设是，当唯一的P0缺口已查过但证据仍冲突，且没有其他可查候选时，应停止派工，严格模式下转人工补证，新增工具调用为0。

### 3. 委派任务时保留控制权

[OpenAI Agents SDK的Manager模式](https://openai.github.io/openai-agents-python/multi_agent/)让专家完成限定任务后返回结果。这里借用其职责划分，主Agent提出动作，Harness校验后执行，调研结果回到主循环。舍弃将整个流程移交给调研Agent的handoff。待验证的假设是，若策略提议查询名单外的专业组或在调研阶段直接出报告，Harness应在调用工具或生成报告前拒绝。

### 已实现的决策边界

每轮由Harness从量化引擎当前的高调研价值候选中去除已查对象，最多保留3组。主Agent可以安排这些组的调查顺序，也可以在没有可查P0时提前请求审核。调查由EvidenceResearchSubagent执行，组内的证据库查询和章程查询可以并行。是否采信、如何计算录取风险、是否允许交付均沿用原规则。审核后的自动修复仍由创建任务时的配置控制。

| 策略 | 如何选下一组 | 入口 |
|---|---|---|
| `v2_fixed` | 一次选定初始批次 | HTTP默认 |
| `adaptive_voi` | 重读当前排名，取第1组 | HTTP可选 |
| `critical_first` | 先查未解决P0，同级按量化顺序，每次只查1组 | HTTP可选 |
| `llm_shadow` | 记录模型建议，执行`critical_first` | HTTP可选 |
| `llm_planner` | 模型排列同级任务、调整后续计划或申请提前审核 | 仅Python离线实验 |

- 模型只看到本轮编号、冲稳保档位、量化引擎估计的调研收益、缺口等级与类别、预算、已查数量、旧计划中仍可查的编号、上轮是否重算和上个对象是否出表或仍有P0。规划请求不含专业组ID、院校名称、考生档案、证据原文和工具句柄。
- `{"action":"research","slots":[2,1]}`表示先查当前第2组，暂排第1组。编号每轮重新生成，旧计划按组ID重新对齐。Harness只执行首项。没有可查P0时，可返回`{"action":"audit","slots":[]}`。名单外及查过仍未解决的P0继续受严格补证检查。
- 每轮最多发起一次规划请求，预算用尽或没有候选时不请求。模型不可用、返回非法字段、越界、超预算或跳过可查P0时，放弃整份模型提议，回退到`critical_first`。客户端可能自行切换供应商，调研预算按组计，不代表总模型调用次数。
- 新策略在调工具前记录`SUPERVISOR_DECIDED`事件。按轮次和已用预算定位决策，保存量化摘要、候选、模型建议、实际目标、暂排顺序和回退原因码。重启会复用已记录的决定，回放不调用模型。工具返回后、结果写入前中断仍可能重读。

### 离线检验

固定前述7组、4个志愿位、证据快照与严格补证规则，预算改为2组。P0指未解决的关键证据缺口。

| 策略 | 实际调查 | 只读工具调用 | 剩余P0 | 结果 |
|---|---|---:|---:|---|
| v2_fixed | 04、03 | 4 | 1 | 等待人工补证 |
| adaptive_voi | 04、03 | 4 | 1 | 等待人工补证 |
| critical_first | 03、06 | 4 | 0 | 等待人工复核 |
| llm_planner，脚本回复 | 03、06 | 4 | 0 | 等待人工复核 |

这个案例用规则就能解决。为区分模型和规则，另设04、03均有P0且只够查1组。用模拟HTTP响应让兼容OpenAI的客户端选择第2组，离线执行03，影子模式记录03并执行04。再用3组预算模拟提前停止，模型经过两轮调查后申请审核，影子模式继续按规则调查04。测试覆盖断点恢复、重复提交、错误回复、未采信证据、共享数据库下的API隔离及严格补证。没有使用真实模型推理，无法据此判断模型是否优于规则。

用广东目录`gd-2021-2026-v3`做额外检查。固定2026-06-25T12:00:00Z，2026年、12个志愿位、3组预算、严格补证、本地证据库、禁网。物理18888名偏好数理基础科学，历史5183名偏好汉语言文学，均为合成画像。三个确定性策略和无模型的影子回退在每个画像上选中相同3组，各调用6次工具，8次回放全部通过且都等待补证。物理剩余12项专业组跨年调整、5项分专业历史位次缺失，历史分别为12项和4项。当前证据不足以消除这些缺口，无法据此判断真实录取结果是否改善。

### 复现与后续判断

在`backend`目录执行以下命令。测试使用本地数据和模拟响应。

```bash
PYTHONPATH=src python -m pytest tests/v2/test_v2_supervisor.py tests/v2/test_v2_research_planner.py tests/v2/test_v2_planner_failures.py -q
```

在`POST /api/runs`原请求体中加入`"supervisor_policy":"llm_shadow"`和`"require_evidence_resolution":true`，从`state.agent_traces`筛选`role == "Supervisor"`。对比`model_queue`与`targets`。前者为`null`表示没有有效模型建议，空列表表示建议提前审核，`fallback_reason`记录失败原因。

在隔离的临时数据库中可以用以下命令试跑同一模拟考生。规划使用已配置的模型客户端，其他组件保持离线。未配置供应商时可检查回退行为。

```bash
PYTHONPATH=src:tests/v2 python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory

from gaokao_v2.core.model_client import OpenAICompatibleModelClient
from gaokao_v2.core.supervisor import resolve_policy
from test_v2_supervisor import Evidence, build, profile

policy = resolve_policy("llm_planner", model_client=OpenAICompatibleModelClient())
with TemporaryDirectory() as tmp:
    runner = build(Path(tmp), Evidence(), supervisor_policy=policy, research_budget=3)
    state = runner.start_run(profile(), require_evidence_resolution=True)
    for step in state.agent_traces:
        if step.get("role") == "Supervisor":
            print(step["model_queue"], step["targets"], step["fallback_reason"])
    print(state.status, runner.replay(state.run_id).verified)
PY
```

下一步优先核对证据能解决哪一条缺口。当前本地连接器的部分卡片按传入列表第1项绑定缺口，不能靠重排列表来认定跨年关联已经核实。另留出多项同级P0竞争预算的案例，在同一证据快照上比较模型和`critical_first`的关键缺口残留、误删可行志愿、模型成本及耗时。默认策略保持不变。
