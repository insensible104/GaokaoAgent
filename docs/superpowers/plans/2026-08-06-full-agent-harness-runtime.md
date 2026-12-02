# PathFinder Full Agent Harness Runtime Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` or `superpowers:executing-plans` to implement this plan task-by-task. Every task must land with tests before the next task starts.

**Goal:** 将当前可回放的 Workflow Harness 扩展为真正具备通用 Agent Loop、工具运行时、权限治理、上下文工程、受限 Subagent、Skills/MCP、记忆、评测晋级和单机生产运维能力的 Evidence-Native Agent Harness。

**Architecture:** 保留 `Case -> Run -> Event -> Projection` 作为唯一控制平面，新增独立的 Tool Plane、Agent Execution Plane、Context/Memory Plane 和 Eval/Promotion Plane。Recommendation/Evidence Flow 继续作为业务流程，通用 Agent Loop 只存在于明确 Stage 内，Legacy LangGraph 只能通过 Adapter 调用，不能继续承担 Harness 控制权。

**Tech Stack:** Python 3.11, Pydantic v2, FastAPI, SQLite first, independent Python Worker, React/TypeScript/Vite, SSE, DeepSeek typed adapter, optional MCP adapter, pytest, Playwright.

---

## 0. Completion Definition

不能用“有更多 Agent”定义完成。最终 Harness 必须同时满足：

1. 任意模型动作都经过 `ActionProposal -> Permission -> ToolExecutor -> ToolResult -> Reducer`。
2. 每个 Run 都能恢复、暂停、取消、回放、评测，并能定位每一次工具、模型、权限和人工决策。
3. Tool Result、网页、附件、MCP 返回值都被视为不可信输入，不能直接改变系统策略或 Gate。
4. 多 Agent 只能通过带角色、输入、权限、预算和结果 Schema 的子任务协作。
5. 记忆只能从已审核、已验收的事实写入；失败轨迹不能自动成为模型记忆。
6. Prompt、Model、Tool、Data、Policy 任一版本变化都能产生新的可比较 Run。
7. 本地单机版先完成，但队列、存储和观测接口不能把未来扩展锁死。

## 1. Dependency Order

```text
Contract/Event extensions
  -> Tool Runtime + Permission + Hooks
  -> ContextProjection + Generic Agent Loop
  -> Child Task / Subagent Protocol
  -> Memory + Skills/MCP
  -> Eval + Promotion
  -> Security + Operations
  -> Recommendation Agent migration + Compose FULL_RUN
```

不得先迁移全部高考 Agent，也不得先做漂亮 Dashboard。每一阶段都要有可运行的 Golden Scenario。

## 2. Task 1: Freeze the Runtime Contracts

**Files:**
- Modify: `backend/src/pathfinder_harness/domain.py`
- Modify: `backend/src/pathfinder_harness/scenario_registry.py`
- Create: `backend/src/pathfinder_harness/contracts.py`
- Create: `backend/tests/harness_agent_contract_test.py`
- Modify: `docs/architecture/` contract documents

- [ ] **Step 1: Add failing contract tests**

The tests must validate strict Pydantic contracts for:

```python
ToolSpec(name, version, description, input_schema, output_schema,
         provenance, permission, timeout_seconds, cost_class, side_effects)
ToolCall(call_id, tool_name, tool_version, arguments, requested_by, run_id)
ToolResult(call_id, status, output, error_class, provenance, started_at, finished_at)
ActionProposal(action, tool_call, human_task, rationale, allowed_next_actions)
PermissionDecision(call_id, decision, reason, policy_version, actor)
ContextProjection(run_id, stage, objective, facts, evidence_refs, claims,
                  failures, allowed_actions, budget, memory_refs)
AgentTask(task_id, parent_run_id, role, objective, input_refs, output_schema,
          permission_scope, budget, status)
AgentMessage(message_id, task_id, role, kind, payload, refs)
MemoryRecord(memory_id, kind, source_run_id, content, provenance,
             acceptance_status, version)
```

Tests must reject undeclared fields, duplicated refs, negative budgets,
unbounded timeouts, generated evidence marked as admitted, and tool calls whose
`run_id` does not match the current Run.

- [ ] **Step 2: Run the contract tests and verify failure**

Run from `C:\PathFinder\backend`:

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/harness_agent_contract_test.py -q
```

Expected result before implementation: import or validation failures.

- [ ] **Step 3: Implement the contracts and event types**

Add explicit event types for `tool_permission_requested`,
`tool_permission_decided`, `hook_started`, `hook_finished`, `context_built`,
`context_compacted`, `agent_spawned`, `agent_claimed`, `agent_message_created`,
`agent_completed`, `memory_recalled`, `memory_written`, `policy_evaluated`,
`policy_promoted`, and `policy_rolled_back`. Add only the Run statuses needed by
the state machine: `waiting_permission`, `waiting_subagent`, and
`waiting_budget`.

- [ ] **Step 4: Run contract and existing Harness tests**

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/harness_*_test.py -q
```

Expected result: all existing tests pass and the new contract tests pass.

## 3. Task 2: Build the Tool Runtime

**Files:**
- Create: `backend/src/pathfinder_harness/tools/registry.py`
- Create: `backend/src/pathfinder_harness/tools/executor.py`
- Create: `backend/src/pathfinder_harness/tools/permissions.py`
- Create: `backend/src/pathfinder_harness/tools/hooks.py`
- Create: `backend/src/pathfinder_harness/tools/errors.py`
- Create: `backend/tests/harness_tool_runtime_test.py`
- Modify: `backend/src/pathfinder_harness/runtime.py`

- [ ] **Step 1: Write failing tests for registry, permission, hooks, and executor**

The tests must cover:

- versioned registration and duplicate rejection;
- input/output schema validation;
- permission denial before the callable runs;
- pre-hook mutation rejection for protected fields;
- post-hook redaction of secrets;
- timeout and cancellation;
- idempotency for the same `call_id`;
- tool output marked `untrusted_content=True` and never interpreted as policy;
- classified errors becoming durable `TOOL_FAILED` facts.

- [ ] **Step 2: Implement `ToolRegistry` and `ToolExecutor`**

The executor must expose one entrypoint:

```python
execute(call: ToolCall, context: ContextProjection) -> ToolResult
```

It must resolve the exact `name@version`, validate arguments, ask the
PermissionPolicy, run hooks, enforce timeout/budget, persist the call/result,
and return only a typed `ToolResult`. No Flow may call an arbitrary callable
directly after this task.

- [ ] **Step 3: Connect one existing deterministic service**

Register the existing quant recommendation calculation as
`quant.score_candidates@1`. Keep the implementation in the current domain
service; only its invocation crosses the Tool Runtime.

- [ ] **Step 4: Run tool tests and replay assertions**

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/harness_tool_runtime_test.py tests/harness_runtime_test.py -q
```

## 4. Task 3: Add ContextProjection and the Generic Agent Loop

**Files:**
- Create: `backend/src/pathfinder_harness/context.py`
- Create: `backend/src/pathfinder_harness/agent_loop.py`
- Create: `backend/src/pathfinder_harness/budget.py`
- Create: `backend/tests/harness_agent_loop_test.py`
- Modify: `backend/src/pathfinder_harness/runtime.py`
- Modify: `backend/src/pathfinder_harness/adapters/model_adapter.py`

- [ ] **Step 1: Define a scripted model test double**

The test double returns a finite sequence of typed `ActionProposal` values:

```text
tool_call -> tool_call -> ask_human -> tool_call -> finish
```

Tests must prove that the loop never receives the raw `SupervisorState`, only a
`ContextProjection`, and that disallowed actions are rejected before execution.

- [ ] **Step 2: Implement `ContextBuilder`**

`ContextBuilder` reads the Run Projection and event facts and produces only the
current stage objective, admitted evidence refs, bounded claim refs, prior
failures, available tools, allowed actions, and remaining budget. It must not
copy the entire event log into the model prompt.

- [ ] **Step 3: Implement the bounded loop**

The loop must support exactly these action kinds:

```text
call_tool | spawn_task | ask_human | compact_context | finish | stop
```

Each iteration persists proposal, permission, tool/task result, and reducer
events. Max steps, wall-clock budget, token budget, and repeated-call limits
must be enforced by code, not by prompt instructions.

- [ ] **Step 4: Add context compaction and resume**

Compaction keeps objective, unresolved gaps, admitted refs, final decisions,
failure summaries, and the latest checkpoint. It removes redundant raw model
messages. Resume must continue from the last completed action, not start a new
Run.

- [ ] **Step 5: Run deterministic loop tests**

```powershell
$env:PYTHONPATH='src'
python -m pytest tests/harness_agent_loop_test.py tests/harness_runtime_durable_test.py -q
```

## 5. Task 4: Implement Subagent Tasks and Agent Team Protocol

**Files:**
- Create: `backend/src/pathfinder_harness/tasks.py`
- Create: `backend/src/pathfinder_harness/agent_protocol.py`
- Create: `backend/src/pathfinder_harness/roles.py`
- Create: `backend/tests/harness_subagent_test.py`
- Modify: `backend/src/pathfinder_harness/store.py`
- Modify: `backend/src/pathfinder_harness/worker.py`
- Modify: `backend/src/pathfinder_harness/api.py`

- [ ] **Step 1: Add child-task persistence tests**

Tests must prove parent Run ownership, one active lease per task, bounded
parallelism, duplicate-safe completion, cancellation propagation, and resume
after a child failure.

- [ ] **Step 2: Implement typed role definitions**

Initial roles are limited to:

```text
ProfileWorker, QuantWorker, ResearchWorker, RiskGuardian, Synthesizer
```

Every role declares input refs, tool scope, output schema, budget, and whether
it can create claims. No role may directly mutate another role's state.

- [ ] **Step 3: Implement proposal/critique/summary messages**

Messages are persisted typed facts. `proposal`, `critique`, `vote`, and
`summary` are not free-form chat records; each must carry referenced task,
claim, evidence, and decision IDs where applicable.

- [ ] **Step 4: Add task APIs and Worker dispatch**

Expose read-only task/agent traces and commands for cancel/resume. Worker
dispatch must remain independent from FastAPI and React.

- [ ] **Step 5: Run the team scenario**

The Golden Scenario must execute:

```text
ProfileWorker -> QuantWorker + ResearchWorker
              -> RiskGuardian
              -> Synthesizer
              -> Evidence Gate -> Human Gate or Delivery
```

The scenario passes only when every child task is owned, bounded, persisted,
and replayable.

## 6. Task 5: Add Layered Memory and Session Continuity

**Files:**
- Create: `backend/src/pathfinder_harness/memory/store.py`
- Create: `backend/src/pathfinder_harness/memory/policy.py`
- Create: `backend/src/pathfinder_harness/memory/retrieval.py`
- Create: `backend/tests/harness_memory_test.py`
- Modify: `backend/src/pathfinder_harness/store.py`
- Modify: `backend/src/pathfinder_harness/context.py`

- [ ] **Step 1: Separate memory classes**

Implement separate stores for:

```text
session memory       current user/run continuity
case memory          immutable case facts
procedural memory    accepted workflow patterns
failure memory       classified failures, never direct prompt truth
```

- [ ] **Step 2: Enforce write policy**

Only accepted Evidence, Claims, Decisions, reviewed human responses, and
explicitly promoted procedural records can become durable memory. Generated
model text, raw tool output, and failed attempts remain trace artifacts.

- [ ] **Step 3: Add recall and compaction tests**

Tests must prove memory references are included in `ContextProjection` without
injecting raw untrusted content, and that a new Run can be linked to a previous
Case without sharing mutable state.

## 7. Task 6: Implement Skills and MCP Adapters

**Files:**
- Create: `backend/src/pathfinder_harness/skills/manifest.py`
- Create: `backend/src/pathfinder_harness/skills/loader.py`
- Create: `backend/src/pathfinder_harness/mcp/client.py`
- Create: `backend/src/pathfinder_harness/mcp/adapter.py`
- Create: `backend/tests/harness_skills_mcp_test.py`
- Modify: `backend/src/pathfinder_harness/tools/registry.py`

- [ ] **Step 1: Define a versioned Skill manifest**

Each Skill declares name, version, prompt assets, allowed tools, input/output
schemas, data scope, and checksum. Loading a Skill records its manifest hash in
the Run.

- [ ] **Step 2: Implement local Skill loading**

Load only from an allowlisted directory. A Skill can add context and tools but
cannot change hard constraints, evidence admission rules, or promotion policy.

- [ ] **Step 3: Implement MCP as an external adapter**

Support tool discovery, schema conversion, cancellation, progress, timeout,
error classification, and trust metadata. MCP results cross the same
`ToolExecutor` boundary as local tools; MCP never becomes a domain protocol.

- [ ] **Step 4: Run fake-server tests**

Use a deterministic in-process fake MCP server. Do not use a live external MCP
server as the contract test.

## 8. Task 7: Build Trace-Native Evaluation and Promotion

**Files:**
- Create: `backend/src/pathfinder_harness/evaluation/metrics.py`
- Create: `backend/src/pathfinder_harness/evaluation/cases.py`
- Create: `backend/src/pathfinder_harness/evaluation/promotion.py`
- Create: `backend/src/pathfinder_harness/evaluation/runner.py`
- Create: `backend/tests/harness_promotion_test.py`
- Modify: `backend/src/pathfinder_harness/evaluation.py`
- Modify: `backend/src/pathfinder_harness/api.py`

- [ ] **Step 1: Freeze evaluation metrics**

Every evaluated Run reports tool-call exactness, argument validity, evidence
binding, gate bypass count, human escalation correctness, replay equality,
latency, token usage, cost, and terminal outcome. Recommendation quality and
real admissions effectiveness remain separate metrics and stay blocked without
ground-truth labels.

- [ ] **Step 2: Implement trace-to-case mining**

Only an operator can convert a reviewed trace into a frozen Golden Scenario.
The generated case stores source trace ID, reviewer, reason, expected events,
and claim boundary.

- [ ] **Step 3: Implement policy candidate comparison**

Compare model/prompt/tool-policy candidates on the same frozen cases. A
candidate cannot promote if it increases gate bypasses, boundary violations,
replay mismatches, or budget violations, even if its text score improves.

- [ ] **Step 4: Implement promotion and rollback records**

Promotion records include candidate manifest, baseline manifest, metrics,
reviewer, timestamp, and rollback target. Runtime reads only the active policy
manifest; it never silently selects the newest prompt or model.

- [ ] **Step 5: Add CLI and API evaluation commands**

Expose evaluation as a background Run, not as a long synchronous HTTP request.

## 9. Task 8: Security and Operational Runtime

**Files:**
- Create: `backend/src/pathfinder_harness/security/trust.py`
- Create: `backend/src/pathfinder_harness/security/redaction.py`
- Create: `backend/src/pathfinder_harness/security/sandbox.py`
- Create: `backend/src/pathfinder_harness/observability.py`
- Create: `backend/tests/harness_security_observability_test.py`
- Modify: `docker-compose.harness.yml`
- Modify: `deploy/harness/Dockerfile.backend`
- Modify: `backend/src/pathfinder_harness/worker.py`

- [ ] **Step 1: Separate content from instructions**

Tool, web, PDF, attachment, and MCP output must enter the ContextProjection as
untrusted content with source metadata. It must not be concatenated into system
policy or allowed-action instructions.

- [ ] **Step 2: Add trust and redaction gates**

Implement source trust classes, secret redaction, attachment path checks,
official-host allowlists, prompt-injection markers, and human confirmation for
side-effecting tools.

- [ ] **Step 3: Add sandbox policy**

Local tools run with explicit filesystem roots, network policy, process timeout,
CPU/memory limits where available, and no inherited secret environment except
declared provider credentials.

- [ ] **Step 4: Add structured observability**

Emit Run, Stage, Tool, Model, Permission, Task, Memory, and Gate metrics with
correlation IDs. Include token usage, latency, retries, queue wait, and cost.

- [ ] **Step 5: Keep SQLite as the first backend but isolate ports**

Define repository and queue protocols so a future Postgres/Redis backend can be
added without changing domain contracts. Do not add distributed infrastructure
until the single-node scenarios are passing.

## 10. Task 9: Migrate Recommendation Agents Behind the Runtime

**Files:**
- Modify: `backend/src/pathfinder_harness/flows/recommendation.py`
- Create: `backend/src/pathfinder_harness/agents/profile_worker.py`
- Create: `backend/src/pathfinder_harness/agents/quant_worker.py`
- Create: `backend/src/pathfinder_harness/agents/research_worker.py`
- Create: `backend/src/pathfinder_harness/agents/risk_guardian.py`
- Create: `backend/src/pathfinder_harness/agents/synthesizer.py`
- Modify: `backend/src/pathfinder_harness/flows/hybrid_recommendation.py`
- Modify: `backend/src/pathfinder_harness/adapters/legacy_runner.py`
- Create: `backend/tests/harness_recommendation_team_test.py`

- [ ] **Step 1: Define migration boundaries**

Move deterministic profile validation, quant scoring, data vintage checks, and
claim/evidence binding first. Keep old LangGraph nodes behind the adapter until
the replacement role has the same typed output and replay trace.

- [ ] **Step 2: Migrate one role at a time**

The order is `ProfileWorker -> QuantWorker -> ResearchWorker -> RiskGuardian ->
Synthesizer`. Each migration requires a shadow comparison against the Legacy
Adapter on the same frozen cases.

- [ ] **Step 3: Switch only after dual-run agreement**

The new role becomes active only when its contract tests, replay tests, boundary
tests, and shadow comparison pass. The old role remains a rollback adapter until
the next release.

- [ ] **Step 4: Remove direct LangGraph control-plane access**

Only after all roles have replacement contracts, delete the direct family-facing
LangGraph path. Keep the adapter for historical replay and migration audits.

## 11. Task 10: Full Verification and Release Gates

Every phase uses:

```text
PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF
```

### MINI_RUN

- scripted model and fake tools;
- one normal completion;
- one permission denial;
- one human pause/resume;
- one child-task failure;
- one replay and acceptance check.

### FULL_RUN

- Compose API + Worker + frontend;
- DeepSeek provider smoke using the existing local key without logging the key;
- normal recommendation;
- missing-profile HumanTask;
- official evidence provider failure;
- MCP fake-server tool call;
- replay and promotion comparison;
- cancellation and retry under a real Worker process.

### Release blockers

Release remains blocked if any of the following is true:

- arbitrary callable bypasses `ToolExecutor`;
- a model/tool result is admitted as evidence without the required Gate;
- a Run cannot resume from its last checkpoint;
- replay differs for a deterministic scenario;
- a policy candidate bypasses permission, budget, or claim boundary;
- secrets appear in events, artifacts, logs, or reports;
- fresh Docker images cannot be rebuilt;
- recommendation quality is claimed without reviewed labels;
- real admission effectiveness is claimed without outcome data.

## 12. Multi-Agent Execution Order

The implementation should use separate agents only after Task 1 is frozen:

```text
Contract Agent       -> Task 1
Tool Runtime Agent   -> Task 2
Loop/Context Agent   -> Task 3
Team Protocol Agent  -> Task 4
Memory Agent         -> Task 5
Skills/MCP Agent     -> Task 6
Evaluation Agent     -> Task 7
Security/Ops Agent   -> Task 8
Integration Agent    -> Task 9 and Task 10
```

Each agent owns disjoint paths and returns changed files, tests, raw results,
unresolved risks, and claim-boundary notes. Integration remains serial for
contract changes, event state transitions, migration switches, and Docker
acceptance.

## 13. First Three Execution Slices

1. Freeze contracts and add failing tests for `ToolSpec`, `ActionProposal`,
   `ContextProjection`, and child `AgentTask`.
2. Implement `ToolRegistry + PermissionPolicy + ToolExecutor` with one quant
   tool and one fake MCP-shaped tool.
3. Implement the scripted generic Agent Loop with context compaction,
   permission denial, HumanTask, checkpoint resume, and replay.

Only after these three slices pass should the project begin Subagent migration,
Skills/MCP, or full Recommendation Agent migration.

## 14. Plan Self-Review

- Coding Agent study requirements covered: loop, tools, permissions, hooks,
  tasks, memory, context compaction, teams, work ownership, MCP, error
  recovery, evaluation, promotion, and security.
- PathFinder requirements preserved: domain remains independent of LangGraph and
  LLMs; Evidence/Claim/Gate remain authoritative; human review is explicit.
- No task depends on a hidden future file or an unspecified external service.
- No task claims recommendation quality or real admission effectiveness.
- The current 96-test Harness baseline is retained as a regression gate.
