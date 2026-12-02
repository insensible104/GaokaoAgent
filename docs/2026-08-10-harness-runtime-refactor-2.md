# Harness Runtime Refactor 2

Date: 2026-08-10

This slice continues the PathFinder Harness reconstruction against the agreed
learning boundary:

- Nanobot: a long-running runtime needs a durable turn boundary.
- learn-claude-code: permissions, human waits, tasks, memory, hooks and
  checkpoints must be explicit mechanisms rather than prompt conventions.
- 12-factor-agents: context, control flow, tools, state, recovery and
  observability remain separate contracts.
- PathFinder: Case, Run, Evidence, Claim, Decision, Gate and Replay stay the
  domain control plane. The generic layer does not decide admission truth.

## Delivered

### 1. AgentLoop can cross a process boundary

`BudgetLedger.snapshot()` and `BudgetLedger.from_snapshot()` preserve limits,
usage, repeated-call fingerprints and elapsed wall time without serializing a
Python clock or provider object.

`AgentLoop.snapshot()` produces a validated JSON-safe
`AgentLoopCheckpoint`. `AgentLoop.from_snapshot()` reconstructs a loop with
fresh process-local model and tool ports while restoring:

- waiting or terminal status and reason;
- bounded ContextProjection;
- budget usage and limits;
- open/resolved HumanTask records;
- pending tool proposal;
- compacted projection;
- completed action and seen tool-call fingerprints.

### 2. SQLite-backed durable AgentSession

`DurableAgentSession` owns the generic pause/resume boundary. It stores a
checkpoint after every turn and emits typed lifecycle facts through an injected
event writer. It supports both synchronous and asynchronous turns.

The session covers:

- human response;
- tool permission approval;
- sub-agent result;
- budget extension;
- context compaction;
- terminal completion, stop, block and failure;
- idempotent re-execution of an already completed checkpoint.

The Runtime bridge is `HarnessRuntime.run_agent_session()`. It appends
`CONTEXT_BUILT`, `RUN_RESUMED`, `RUN_PAUSED`, `CONTEXT_COMPACTED`, human,
permission, sub-agent and `AGENT_COMPLETED` facts without copying raw model
messages into the event log.

### 3. Runtime-owned bounded context and memory boundary

`HarnessRuntime.build_agent_context()` builds the model projection from the
Run projection and ordered events. When a `MemoryStore` is supplied, it uses
`Retriever` and places only bounded memory references into the projection.

`write_memory()` and `recall_memory()` append metadata-only memory facts. The
existing memory admission policy remains authoritative: generated output, raw
tool output, unclassified failures and unreviewed human content cannot become
prompt truth.

### 4. Durable child tasks

`SQLiteTaskRepo` persists child task state, dependencies, leases and results in
the Runtime SQLite database. `TaskManager` keeps the same role, dependency,
parallelism and lease rules for both the in-memory test repository and SQLite.

Runtime helpers now expose:

- `create_agent_task()` -> `AGENT_SPAWNED`;
- `claim_agent_task()` -> `AGENT_CLAIMED`;
- `complete_agent_task()` -> metadata-only message and completion facts.

### 5. Tool and Hook observability bridge

`HarnessRuntime.tool_event_sink()` translates the safe metadata emitted by the
Tool Runtime and Hook Manager into typed PathFinder events. It allowlists event
types and payload fields, so an accidental `output` or raw provider field is
not copied into the Run event log.

## Verification

Focused durable runtime tests cover:

- budget snapshot and restore;
- waiting-human recovery in a fresh loop;
- SQLite pause/resume;
- context compaction checkpointing;
- permission resume and event idempotency;
- async durable turns;
- bounded context plus memory references;
- safe tool and hook event projection;
- SQLite child-task recovery, dependency ordering and Runtime facts.

Current evidence:

- focused baseline and durable tests: `68 passed, 1 warning`;
- full backend suite: `549 passed, 5 warnings`;
- changed-boundary Ruff checks: passed;
- `compileall`: passed;
- `git diff --check`: passed, with only existing line-ending warnings.

The warnings are pre-existing Pydantic/test warnings outside this slice. The
default full-repository Ruff configuration still contains legacy findings; the
changed boundary is checked with the focused rule set.

## Boundary That Remains Deliberately Open

This refactor proves runtime, contract and fixture/replay behavior. It does not
prove improved real 2026 admission outcomes. It also does not replace the
deterministic Gaokao quant policy with an unconstrained model loop.

The current correct split is:

```text
generic Harness Runtime
  -> bounded ContextProjection
  -> AgentLoop / AgentSession
  -> Tool, Permission, Hook, Task, Memory boundaries
  -> typed RunEvents and SQLite checkpoints

Gaokao domain adapter
  -> FactorDefinition / FactorObservation
  -> three-layer QuantDecision
  -> PolicyEvaluation and Gate
  -> Evidence / Claim / Decision / Replay
```

The generic runtime may propose actions and coordinate work. The domain layer
still decides whether evidence is admissible, whether a recommendation is
policy-compliant, and whether a delivery Gate can pass.

## Next Build Order

1. Add a Gaokao `agent_runtime_mode` adapter that uses
   `build_agent_context()` and `DurableAgentSession` for one bounded stage,
   while retaining the deterministic quant adapter as the decision authority.
2. Bind the existing Skills and MCP allowlist to the Runtime Tool Registry and
   use `tool_event_sink()` for one end-to-end permission and hook trace.
3. Map generic session status to the Run state machine at the owning workflow
   boundary, rather than letting a generic loop mutate domain status directly.
4. Add replay assertions for generic lifecycle facts and task/memory scope.
5. Only after the above is stable, run provider smoke tests and label them as
   provider evidence, never as admission-outcome evidence.

## Second Slice Progress

The source-study follow-up has now advanced the first two runtime boundaries:

- `ToolSpec` carries explicit read/write, destructive, concurrency, interrupt,
  resource and result-size metadata.
- `partition_tool_calls()` groups only contiguous safe reads; writes and unsafe
  tools form serial boundaries.
- `execute_tool_batches()` executes safe read batches concurrently while
  preserving model order in the returned results.
- `ToolExecutor.execute(..., parallel_safe=True)` is an explicit opt-in. The
  in-memory budget, fingerprint and idempotency state remains protected by a
  lock; ordinary calls retain the original serialized path.
- `HarnessRuntime.execute_tool_batch()` persists each typed result as an
  ordered Run event.
- A caller-owned cancellation event now propagates through the scheduler into
  every in-flight `ToolExecutor` call. Cancellation returns one ordered typed
  result per proposed call instead of silently dropping the rest of the batch.
- The executor bounds only tools that explicitly opt into
  `max_result_size_chars`; the bounded result carries a preview and original
  size, and emits `tool_output_truncated` for observability.
- `AgentLoop` writes a checkpoint containing the pending tool proposal before
  invoking a tool, so a crash after intent creation but before result handling
  is recoverable and auditable.
- Opted-in tool results are bounded into a preview envelope when they exceed
  `max_result_size_chars`; raw oversized output is not forwarded as the normal
  result.

This slice does not claim that every tool is parallel-safe. MCP tools, writes,
approval waits and domain-gated actions remain conservative until their own
contracts and tests are complete.
