# Harness Iteration 3 Closeout Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (- [ ]) syntax for tracking.

**Goal:** 在今晚完成一个可验证的 Harness Iteration 3：把运行时取消、资源冲突、审批恢复和一个 Gaokao 单阶段 AgentLoop 接入收成闭环，并完成 provider-free replay/evaluation handoff。

**Architecture:** 保留当前 Gaokao 确定性 Quant Policy 作为唯一决策 authority。通用 AgentLoop 只负责受预算约束的 proposal、tool、checkpoint 和 resume；ResearchWorker 可以产生非证据 proposal，但不能直接写入 admitted Evidence、Decision 或录取结果。Legacy LangGraph 继续作为 adapter，不在本轮重写。

**Tech Stack:** Python 3.11, FastAPI, SQLite, Pydantic, pytest, React/Vite, Docker Compose；所有实验遵循 PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF，本轮不启动长时间训练。

---

## Scope Lock

今晚的“完成”只定义为：

- cancel_run() 能影响正在执行的 cooperative tool/stage；
- 同一资源键的读写冲突被 Scheduler 串行化，结果顺序保持稳定；
- permission wait 能通过 SQLite checkpoint 在新 session 中恢复，且副作用不重复执行；
- 一个 Gaokao ResearchWorker 单阶段使用 build_agent_context() + run_agent_session()；QuantWorker 仍由确定性 RecommendationFlow 负责；
- provider-free fixture/replay/evaluation 产出一份可审计 handoff；
- 后端全套测试、compileall、前端 build/lint 和 Compose config 重新通过。

本轮明确不做：真实 Provider 质量评估、Docker 镜像重建、2025 新回测、RL/GRPO、家庭交付、UI 重设计、官方数据扩充和任何“改善真实录取结果”的表述。

## Worktree Rules

- 开始前读取 docs/2026-08-10-harness-current-handoff.md 和 git status --short。
- 不使用 git reset、git checkout、git clean、pull 或批量删除。
- 不让多个实现者同时修改 backend/src/pathfinder_harness/runtime.py、核心 contracts、main.py 或数据库迁移。
- 每个独立 slice 先写失败测试，再做最小实现，再跑 focused tests；完整测试只在 slice 边界运行。

## Task 0: Baseline and Ownership Map

**Files:**

- Read: docs/2026-08-10-harness-current-handoff.md
- Read: backend/src/pathfinder_harness/runtime.py
- Read: backend/src/pathfinder_harness/tools/scheduler.py
- Read: backend/src/pathfinder_harness/agent_session.py
- Read: backend/src/pathfinder_harness/gaokao_pipeline.py
- Test: backend/tests/harness_runtime_durable_test.py, backend/tests/harness_tool_scheduler_contract_test.py, backend/tests/harness_agent_durable_test.py, backend/tests/harness_gaokao_runtime_test.py

- [ ] Step 1: Capture the baseline

~~~powershell
cd C:/PathFinder/backend
$env:PYTHONPATH = (Resolve-Path 'src').Path
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_runtime_durable_test.py tests/harness_tool_scheduler_contract_test.py tests/harness_agent_durable_test.py tests/harness_gaokao_runtime_test.py
~~~

Expected: current focused tests pass before edits. Record the exact count in the iteration handoff.

- [ ] Step 2: Make the ownership map

Use rg -n to record the existing symbols: HarnessRuntime.cancel_run, HarnessRuntime.execute_tool_batch, execute_tool_batches, CancellationToken, DurableAgentSession.run, DurableAgentSession._load_or_create, HarnessRuntime.run_agent_session, and GaokaoPipeline.run.

Acceptance: no implementation starts until each proposed edit has one owner file and one focused test file.

## Task 1: Bind Run Cancellation to In-Flight Work

**Files:**

- Modify: backend/src/pathfinder_harness/runtime.py
- Modify only if required by the existing contract: backend/src/pathfinder_harness/tools/executor.py, backend/src/pathfinder_harness/worker.py
- Test: backend/tests/harness_runtime_durable_test.py, backend/tests/harness_runtime_tool_batch_test.py

- [ ] Step 1: Add a blocking-stage regression test

Create a deterministic fake stage/tool that signals started, waits on the existing cooperative cancellation token/event, then returns a typed cancelled result. Start the Run in one thread, call runtime.cancel_run(run_id), and assert:

~~~text
Run status == cancelled
the in-flight cancellation signal is set
the stage returns without waiting for the normal timeout
the cancellation event/result is persisted exactly once
~~~

- [ ] Step 2: Run only the new regression

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_runtime_durable_test.py -k "cancel"
~~~

Expected: FAIL because cancel_run() currently changes persisted Run state but does not own the in-flight signal.

- [ ] Step 3: Implement the smallest runtime-owned binding

Register the active cooperative signal while a Run stage or tool batch is executing; have cancel_run() set that signal before or alongside the idempotent terminal state transition; remove the registration in a finally path. Reuse the existing CancellationToken and cancel_event contracts. Do not introduce a second cancellation protocol.

- [ ] Step 4: Verify focused behavior

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_runtime_durable_test.py tests/harness_runtime_tool_batch_test.py -k "cancel or durable"
~~~

Acceptance: cancellation is cooperative, idempotent, persisted, and does not turn a completed Run back into cancelled.

## Task 2: Add Resource-Key Conflict Rules

**Files:**

- Modify: backend/src/pathfinder_harness/tools/scheduler.py
- Modify only if the typed descriptor needs a helper: backend/src/pathfinder_harness/contracts.py
- Test: backend/tests/harness_tool_scheduler_contract_test.py

- [ ] Step 1: Add the conflict matrix tests

Cover these exact cases:

| Calls | Expected |
| --- | --- |
| safe read resource=a + safe read resource=a | concurrent read batch is allowed |
| safe read resource=a + write resource=a | separate serial batches |
| write resource=a + write resource=a | separate serial batches |
| write resource=a + write resource=b | preserve current conservative serial boundary unless the existing contract explicitly permits parallel writes |
| safe read resource=a + safe read resource=b | concurrent batch, model order preserved |
| destructive tool with any shared resource | serial boundary |

- [ ] Step 2: Run the scheduler tests before implementation

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_tool_scheduler_contract_test.py
~~~

Expected: the new shared-resource read/write cases fail.

- [ ] Step 3: Implement conflict-aware partitioning

Use ToolSpec.resource_keys, read_only, destructive, and concurrency_safe as the only scheduling facts. A batch may contain only calls that are mutually non-conflicting; writes, destructive calls, unsafe reads, approval waits, and domain-gated actions remain serial boundaries. Never infer safety from tool names.

- [ ] Step 4: Verify cancellation and ordering together

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_tool_scheduler_contract_test.py tests/harness_runtime_tool_batch_test.py
~~~

Acceptance: no result is dropped, returned results retain proposal order, and a resource conflict cannot run concurrently.

## Task 3: Make Approval Wait Restartable

**Files:**

- Modify: backend/src/pathfinder_harness/agent_loop.py
- Modify: backend/src/pathfinder_harness/agent_session.py
- Modify only if required by validation: backend/src/pathfinder_harness/contracts.py, backend/src/pathfinder_harness/store.py
- Test: backend/tests/harness_agent_durable_test.py, backend/tests/harness_runtime_agent_integration_test.py

- [ ] Step 1: Add the process-boundary test

Use a fake model that proposes one permission-gated tool call. Run DurableAgentSession until WAITING_PERMISSION, construct a fresh session against the same SQLite store, approve once, and assert:

~~~text
status becomes completed
the pending tool executes exactly once
the checkpoint no longer contains an unresolved pending proposal
RUN_PAUSED -> RUN_RESUMED -> tool result -> AGENT_COMPLETED facts are replayable
~~~

- [ ] Step 2: Run the new test and confirm the gap

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_agent_durable_test.py tests/harness_runtime_agent_integration_test.py -k "permission or approval"
~~~

- [ ] Step 3: Implement using the existing checkpoint schema

Persist the pending action proposal, permission decision boundary, seen-call fingerprint and attempt number before the side effect. On resume, accept the external approval through DurableAgentSession.run(permission_granted=True) and let the existing AgentLoop.resume() path execute the pending call once. Do not store raw model/tool output in the Run event payload.

- [ ] Step 4: Verify idempotency

Run the same approval request twice and assert the second request does not execute the tool again or append duplicate terminal facts.

## Task 4: Integrate One Gaokao Native Agent Stage

**Files:**

- Modify: backend/src/pathfinder_harness/gaokao_pipeline.py
- Modify: backend/src/pathfinder_harness/runtime.py
- Modify only if needed for stage input/output contracts: backend/src/pathfinder_harness/flows/recommendation.py
- Test: backend/tests/harness_gaokao_pipeline_test.py, backend/tests/harness_gaokao_runtime_test.py, backend/tests/harness_runtime_agent_integration_test.py

- [ ] Step 1: Freeze the stage boundary

Use ResearchWorker as the first AgentLoop-backed stage because its output is already explicitly a proposal and is forbidden from becoming admitted evidence. Keep this path unchanged:

~~~text
deterministic RecommendationFlow / QuantWorker
  -> bounded ContextProjection
  -> DurableAgentSession / Research proposal
  -> RiskGuardian / Evidence boundary
~~~

Do not move QuantWorker or the final Gate into the generic model loop tonight.

- [ ] Step 2: Add an integration test with a fake model

The test must create a real Harness Case and Run, build context through HarnessRuntime.build_agent_context(), execute the bounded Research stage through HarnessRuntime.run_agent_session(), and assert:

~~~text
the deterministic quant plan is present
the agent proposal is marked proposal-only
no admitted Evidence or Decision is created from model text
the lifecycle facts and artifact replay match
~~~

- [ ] Step 3: Implement the owning-boundary bridge

Pass the Runtime/session ports into the Research stage at the workflow boundary. Keep GaokaoPipeline pure enough for existing fixture tests, keep ProviderStatus explicit, and use the fixture adapter for the MINI_RUN. Do not call a real provider.

- [ ] Step 4: Run the vertical slice

~~~powershell
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_gaokao_pipeline_test.py tests/harness_gaokao_runtime_test.py tests/harness_runtime_agent_integration_test.py
~~~

Acceptance: one Case/Run completes or blocks through the native stage, the quant policy remains authoritative, and replay reproduces the same projection.

## Task 5: Provider-Free Replay and Evaluation Handoff

**Files:**

- Modify only if a failing contract requires it: backend/src/pathfinder_harness/evaluation.py, backend/src/pathfinder_harness/acceptance.py, backend/src/pathfinder_harness/promotion.py
- Create: docs/research_runs/2026-08-11-harness-iteration-3-provider-free.md
- Update: docs/2026-08-10-harness-current-handoff.md

- [ ] Step 1: Run the acceptance scenarios

Run the normal, blocked-evidence, and quant_decision_v0 scenarios with fixture adapters. Capture scenario id, command, test count, event sequence, artifact kinds, replay result, and any blocked reason.

- [ ] Step 2: Run the quant shadow checks

Use the existing typed DecisionPolicy and QuantPromotionGate only as an offline shadow gate. Record whether the current deterministic policy remains the default and why.

- [ ] Step 3: Audit claims

The handoff must explicitly state:

~~~text
fixture/replay/engineering evidence: yes
provider quality evidence: not run tonight
expert/counselor evidence: no
real admission outcome evidence: no
~~~

- [ ] Step 4: Write the restart order

Update the current handoff with the exact completed tests, remaining gaps, dirty-worktree state, and the next single slice. Do not describe this iteration as production-ready or outcome-validated.

## Task 6: Full Verification and Stop

**Files:**

- Read: docs/2026-08-11-project-status.md
- Update: docs/2026-08-11-project-status.md only for verified results that changed during this iteration

- [ ] Step 1: Run the full backend boundary

~~~powershell
cd C:/PathFinder/backend
$env:PYTHONPATH = (Resolve-Path 'src').Path
& '.venv/Scripts/python.exe' -m pytest -q
& '.venv/Scripts/python.exe' -m compileall -q src tests
~~~

Expected: zero test failures; warnings are listed, not hidden.

- [ ] Step 2: Verify frontend and static deployment configuration

~~~powershell
cd C:/PathFinder/frontend
npm run build
npm run lint
cd C:/PathFinder
docker compose -f docker-compose.harness.yml config --quiet
git diff --check
~~~

- [ ] Step 3: Stop at the gate

Do not start a long training run or a new feature after the full suite turns green. The iteration is complete only when the handoff exists and every result has an evidence tier.

## Parallelization and Token Budget

Use the available token budget for **parallel read-only investigation and review**, not uncontrolled parallel edits:

1. Runtime audit: inspect cancellation/resource-key ownership and propose exact tests; read-only.
2. Session audit: inspect permission checkpoint/resume and propose exact tests; read-only.
3. Domain audit: inspect the ResearchWorker boundary and propose the smallest native-stage integration; read-only.

After those three reports return, integrate code serially in Tasks 1 -> 4 because runtime.py is shared. Run Task 5 and Task 6 only after the code slices are stable. This uses tokens where they buy judgment while avoiding merge conflicts and repeated context.

## Final Stop Criteria

- [ ] Focused tests for all four implementation slices pass.
- [ ] Full backend suite passes.
- [ ] Frontend build passes; lint warnings are recorded.
- [ ] Replay matches the projection for the native Gaokao slice.
- [ ] No raw provider call, family delivery claim, or admission-outcome claim is made.
- [ ] Handoff names the next slice and preserves the dirty worktree boundary.

