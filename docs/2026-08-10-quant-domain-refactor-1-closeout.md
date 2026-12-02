# Quant Domain Refactor 1 Closeout

Date: 2026-08-10

This closeout records the executable boundary completed tonight. It does not
claim improved real admission outcomes.

## Completed Boundary

The Harness kernel remains domain-neutral. The Gaokao domain now owns the
following contracts under `backend/src/pathfinder_harness/domains/gaokao/quant`:

- `FactorDefinition` and `FactorRegistry`: versioned factor identity, family,
  formula/rule, input fields, missing-data policy, data vintage, source refs,
  and prediction-time eligibility.
- `FactorObservation`: normalized value, raw value, confidence, coverage,
  evidence refs, candidate identity, factor version, and data vintage.
- `GroupAdmissionDecision`: Layer 1, `P(group admitted)`.
- `MajorAssignmentDecision`: Layer 2, conditional front-major opportunity and
  tail-assignment risk.
- `OpportunityDecision`: market discount, relative lift, acceptability,
  sacrifice cost, and rebound risk.
- `QuantDecision`: candidate-level result plus factor contributions and all
  three explicit layers.
- `PortfolioDecision`: ranked/selected identities, strategy mix, guardrails,
  policy evaluation, trace refs, human-review flag, and claim boundary.

The adapter preserves the existing `QuantScorecard`, arbitrage calculation,
and market-evidence calculation. It does not silently replace those formulas
with an unvalidated learned policy.

## Policy And Promotion

`DecisionPolicy` evaluates portfolio constraints separately from candidate
ranking. The current defaults check choice count, safe-anchor recommendation,
expected and individual tail risk, blacklist violations, sacrifice cost,
evidence coverage, and candidate identity. Hard failures block formal delivery;
warnings remain visible in the portfolio risk flags.

`QuantPromotionGate` is an offline-only typed shadow gate. It requires a
holdout boundary by default and blocks success regression, blacklist
regression, excessive tail-risk regression, missing preferred-major or utility
gain, replay mismatches, hard-constraint violations, and critical-slice
regressions. It never mutates the online policy.

`quant_decision_v0` is now a registered acceptance scenario routed through the
native Gaokao pipeline. It has a replay-required contract and accepts the
factor, evidence-link, and policy-evaluation audit events as optional facts in
the core event order.

## Runtime Trace

For each candidate, Runtime persists:

1. `FACTOR_COMPUTED` with the full observation and contribution lookup.
2. `EVIDENCE_LINKED` for each factor-to-evidence reference.
3. Candidate `POLICY_EVALUATED`.
4. Portfolio `POLICY_EVALUATED` with the final portfolio policy result.

The typed quant plan is also retained inside the artifact. Replay therefore
checks the resulting projection while the event stream preserves why the
candidate and portfolio were accepted or blocked.

## Verification

Fresh backend verification after the refactor:

- `PYTHONPATH=src; pytest -q`: **538 passed, 8 warnings**.
- Targeted quant/runtime/acceptance lint:
  `ruff check --select E4,E7,E9,F,I` on the changed Harness and quant files:
  **passed**.
- `python -m compileall -q src tests`: **passed**.
- `git diff --check`: **passed**.

The repository-wide default Ruff profile still reports pre-existing findings
in the legacy codebase and legacy test utilities. Those findings were not
rewritten as part of this domain refactor.

## Evidence Boundary

The completed code proves a typed, deterministic, replayable software path;
it does not prove expert approval, family outcomes, or improved 2026
admission outcomes. Existing 2025 backtest, calibration, ablation, and slice
scoreboard modules remain offline evaluation assets. A policy can become the
default only after a real frozen-plan evaluation supplies outcome labels,
holdout results, replay match, critical-slice checks, and a recorded promotion
decision.

## Next Promotion Run

The next research run should be executed as:

`PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`

It should produce a frozen-plan manifest, factor/version manifest, calibration
summary, ablation summary, critical-slice scoreboard, failure replay queue,
typed shadow-gate result, and a human promotion decision. Until those artifacts
exist, keep the current deterministic policy as the runtime default.
