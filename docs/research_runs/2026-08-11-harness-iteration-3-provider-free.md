# Harness Iteration 3 Provider-Free Run

Date: 2026-08-11
Scope: cancellation binding, scheduler contract coverage, restartable permission wait, and one native Gaokao ResearchWorker AgentLoop stage.

## Command

```powershell
cd C:/PathFinder/backend
$env:PYTHONPATH = (Resolve-Path 'src').Path
& '.venv/Scripts/python.exe' -m pytest -q tests/harness_evaluation_test.py tests/harness_gaokao_runtime_test.py tests/harness_gaokao_quant_policy_test.py
```

Result: `17 passed, 1 warning`.

The warning is the existing Pydantic class-based config deprecation from
`src/models/user_profile.py`. No real provider request was made.

## Scenario Ledger

### `real_case_v0`

- Final status: `completed`
- Event sequence: `run_created -> run_claimed -> stage_started -> artifact_created -> evidence_admitted -> claim_created -> decision_created -> gate_decided -> run_completed`
- Artifact kinds: `evidence_bundle`
- Replay: `matches=true`
- Evaluation tier: `construction_process`
- Admission-outcome claim allowed: `false`
- Blocked reasons: none

### `blocked_evidence_v0`

- Initial status: `waiting_human`; final status: `completed`
- Event sequence: `run_created -> run_claimed -> stage_started -> human_requested -> run_paused -> human_responded -> run_resumed -> run_claimed -> stage_started -> artifact_created -> evidence_admitted -> claim_created -> decision_created -> gate_decided -> run_completed`
- Artifact kinds: `evidence_bundle`
- Replay: `matches=true`
- Human recovery: one requested, one responded, one resumed
- Evaluation tier: `construction_process`
- Admission-outcome claim allowed: `false`
- Blocked reasons: none after the reviewed fixture response

### `quant_decision_v0`

- Final status: `completed`
- Event counts: `run_created=1`, `run_claimed=1`, `stage_started=1`, `tool_called=1`, `context_built=1`, `agent_completed=1`, `tool_succeeded=1`, `factor_computed=14`, `evidence_linked=14`, `policy_evaluated=2`, `artifact_created=1`, `evidence_admitted=1`, `claim_created=1`, `decision_created=1`, `gate_decided=1`, `run_completed=1`
- Artifact kinds: `gaokao_pipeline`
- Acceptance: accepted, event order matched, no unexpected events
- Replay: `matches=true`, acceptance replay mismatch `false`
- Deterministic quant policy remains `gaokao_quant_policy_v1`
- Blocked reasons: none

## Quant Shadow Gate

The existing typed `DecisionPolicy` and `QuantPromotionGate` were exercised
offline only. The default deterministic policy remains the authority because
the native run records its version and factor/policy facts, while the shadow
candidate is not promoted when blacklist, tail-risk, or critical-slice
regressions are present. The passing shadow fixture requires holdout evidence
and no regression; it does not promote a policy in this run.

## Claim Audit

- Fixture/replay/engineering evidence: yes
- Provider quality evidence: not run tonight
- Expert/counselor evidence: no
- Real admission outcome evidence: no
- Production deployment or family delivery readiness: no
- RL/GRPO training or Docker rebuild: no

## Restart Order

1. Run the full backend suite, `compileall`, frontend build/lint, Compose config, and `git diff --check`.
2. Record the fresh full-verification counts and warnings in the project status and current handoff.
3. Keep the next research slice limited to any verification failure or the remaining recovery/restart gap; do not start provider smoke, RL, Docker rebuild, UI redesign, or outcome claims.

The worktree remains intentionally dirty. Existing modified and untracked
files were preserved; no reset, checkout, clean, pull, or bulk deletion was
performed.
