# PathFinder Harness Current Handoff

This is the compact restart point for future implementation turns. Do not
reread the full research history unless a listed boundary is stale or a test
failure requires it.

## Current State

- External study repos are cloned under `external/agent-study` and are read-only
  learning material.
- PathFinder owns the implementation: generic Harness runtime plus GaokaoAgent
  domain layer. LangGraph remains a Legacy Adapter.
- The Gaokao deterministic quant policy remains the decision authority. Model
  research proposals cannot create admitted evidence or admission outcomes.
- Tool metadata supports read/write safety, destructive behavior, concurrency,
  interruption, resource keys and optional result-size bounds.
- Safe contiguous read batches run concurrently; writes and unsafe reads remain
  serial; model order is preserved.
- AgentLoop checkpoints pending tool intent before side effects.
- Runtime persists batch results and propagates caller-owned cancellation into
  ToolExecutor calls.
- `cancel_run()` now sets the active Run cancellation event before the terminal
  state transition, so cooperative in-flight tools return typed cancellation
  results without waiting for their normal timeout.
- Permission approval is restartable through the same SQLite AgentLoop
  checkpoint; the allow decision is persisted before the pending tool resumes.
- The native Gaokao `ResearchWorker` stage now uses
  `build_agent_context()` plus `run_agent_session()` while the deterministic
  QuantWorker remains the decision authority. Research output stays
  proposal-only.
- The first post-Iteration-3 domain-pressure slice now has a generic
  `ConstraintReport` contract and a Gaokao plan gate. It blocks a volunteer
  row whose filled majors do not match the current source capacity, instead of
  silently treating a partial group as complete.
- Career planning now has versioned `CareerPathProfile`, `CareerPathEvidence`,
  `CareerPathAssessment`, and replay diff contracts. A completed career profile
  can require counselor review when a filled major lacks evidence for the
  requested role or pathway. This is path-support evidence, not an employment
  outcome claim.
- `plan_audit_summary` now carries two projections from the same plan state:
  `gaokao-counselor-projection-v1` keeps evidence provenance and allowed review
  actions, while `gaokao-family-projection-v1` removes source refs and exposes
  only supported/review-needed path explanations.
- `gaokao-plan-version-diff-v1` identifies added/removed/changed professional
  groups and career-profile changes without pretending that a descriptive diff
  recomputed admission outcomes.
- API intake now preserves explicit `career_target_roles` and
  `career_required_pathways` into the canonical `UserProfile` instead of
  silently dropping those fields.
- Counselor edits now persist as append-only generic `CaseFact` records with
  version, actor, idempotency, and supersession metadata. Gaokao plan revision
  and signoff facts snapshot the plan/profile/evidence needed for replay.
- The signed family view refuses to render when the latest counselor revision
  has no matching signoff; it renders only the exact signed revision and keeps
  internal source provenance out of the family projection.
- The Harness API now exposes `/api/v1/cases/{case_id}/family-projection` as a
  signed-only read boundary; missing cases are typed errors and unsigned drafts
  return a pending state instead of a family payload.
- When a newer revision supersedes a signed plan, the family read model now
  returns `requires_resignoff`, identifies the invalidated signoff and prior
  signed version, and never serves the stale family projection.

## Verified Evidence

- Current projection/API/fact slice: focused API/fact suite `16 passed, 1
  warning`; full backend suite `580 passed, 5 warnings`; `compileall` passed.
- Frontend `npm run build` passed; `npm run lint` passed with `0 errors, 3
  existing warnings`.
- `docker compose -f docker-compose.harness.yml config --quiet` and
  `git diff --check` passed.
- Full backend suite: `562 passed, 5 warnings` after Iteration 3 Task 6.
- Historical baseline snapshot: `558 passed, 8 warnings`.
- No real provider call was made.
- No fixture, replay or engineering result is admission-outcome evidence.

## Iteration 3 Provider-Free Evidence

- Focused provider-free scenarios and quant shadow checks:
  `17 passed, 1 warning` from
  `tests/harness_evaluation_test.py`,
  `tests/harness_gaokao_runtime_test.py`, and
  `tests/harness_gaokao_quant_policy_test.py`.
- `real_case_v0`: completed, `evidence_bundle`, replay matched, construction
  process tier only.
- `blocked_evidence_v0`: `waiting_human -> resumed -> completed`, replay
  matched, construction process tier only.
- `quant_decision_v0`: accepted with no unexpected events, replay matched, and
  `gaokao_quant_policy_v1` remained the deterministic policy authority.
- The detailed scenario ledger is in
  `docs/research_runs/2026-08-11-harness-iteration-3-provider-free.md`.
- This is not yet the Task 6 full-suite/frontend/Compose verification result.

## Active Work

1. Current invalidation focused suite is green (`5 passed, 1 warning`); the
   last full backend verification was `580 passed, 5 warnings`.
2. Preserve this handoff and stop before provider
   smoke, RL, Docker rebuild, UI redesign, or outcome claims.
3. Next domain slice: expose counselor-facing review reasons for the required
   re-signoff, without adding a UI redesign or outcome claims.
4. The scheduler matrix is covered, but its conservative write boundary is
   intentionally unchanged; do not relax it without a new contract.

## Read Protocol

At the start of a turn, read only this file, `git status --short`, and the
exact files named by the active work item. Use `rg -n` to locate symbols and
read narrow line windows. Run focused tests while iterating and the full suite
only at a slice boundary. Update this handoff after each completed slice.
