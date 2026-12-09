# PathFinder / GaokaoAgent Project Constitution

## Authority

Within this repository, use this order when instructions conflict:

1. The user's current explicit decision.
2. This `AGENTS.md`.
3. `docs/experiment_runbook.md`, only for detailed experiment procedure.
4. Dated plans, handoffs, audit reports, README descriptions, and external references.

Treat older conflicting documents as historical evidence, not an active roadmap.
This `AGENTS.md` is the only canonical stable product contract unless the user explicitly designates another file.

## Product Anchor

- `GaokaoAgent` is the product. `PathFinder` is the repository/internal name. Harness is supporting infrastructure, not a second product or the main contribution.
- This is an annual, high-stakes, extremely low-frequency decision system with sparse, delayed feedback.
- The applicant's provincial rank, subject group, preferences, blacklist, geography, tuition, and risk constraints are inputs.
- The primary forecast target is the next-year official cutoff-rank distribution for each university-major group. Score-to-rank conversion is input normalization, not the central prediction problem.
- Model major assignment separately as `P(major outcome | group admitted)`, including adjustment and unacceptable-major tail risk.
- The final product artifact is a complete, ordered, executable volunteer slate with evidence, counter-evidence, provenance, uncertainty, and worst-case consequences. A chat answer, school list, or top-k group list is not complete.

```text
Forecast -> Ordered Portfolio -> Evidence Research -> Human Review -> Delivery Gate
```

The product is not a generic Agent Harness, chatbot wrapper, RL showcase, or benchmark collection.

## Data And Decision Invariants

- One Layer-1 temporal observation represents exactly one `province + subject_group + school_code + major_group_code + year`.
- Aggregate major rows inside each group-year before fitting trends, uncertainty, simulation, or probability models. Several majors from one year are not several historical years.
- Connect groups across years only through explicit lineage: `same`, `recode`, `split`, `merge`, `new`, or `discontinued`. Never infer continuity from a reused code alone; ambiguous lineage stays separate and uses a conservative baseline or wider uncertainty.
- Official group-level cutoff rank is the primary ground truth. Averaged, inferred, synthetic, or major-level labels remain explicitly named proxies with provenance and cannot silently replace it.
- Two-tier admission governs online and research usage: Tier-1 hard invariants (missing rank/subject/`as_of`, future-year leakage, same-year major-row inflation) strictly `BLOCK`; Tier-2 gaps (proxy major-level ranks, lineage-derived recode mapping, missing major anchors) may enter provisional planning ONLY when explicitly stamped `PROVISIONAL` with provenance and structured `evidence_gaps`, never claimed as calibrated official cutoffs or delivered without review.
- Freeze `as_of`, target year, data version, feature availability, and missing-data policy for every forecast or backtest. Prediction-time features must not contain future data, post-hoc evidence, or evaluation labels.
- Output a predictive distribution or interval and calibration evidence. A point estimate alone is insufficient. Simulation sample count is not data quantity or validation evidence.
- Prefer strong simple baselines until a more complex method wins on temporal holdout, calibration, critical slices, and failure analysis.
- Admission rank is a market price, not educational value. Keep admission price, actual value, applicant fit, bundle risk, and uncertainty distinct.
- A volunteer slate is an ordered, correlated, first-hit portfolio. Do not evaluate its rows as independent assets.
- A safe option must also be acceptable after admission; easy entry with unacceptable major assignment is not safe.
- Do not collapse admission probability, quant score, value score, user utility, evidence confidence, and LLM confidence into one opaque score.
- Quant code computes forecasts, probabilities, constraints, and portfolio decisions. Research/LLM code retrieves evidence and counter-evidence, proposes hypotheses, and explains results; it must not directly set probabilities, policy weights, admitted evidence, or delivery status.
- Human signoff binds the latest counselor revision and an immutable delivery manifest covering profile, `as_of`, data, forecast, policy, evidence, slate, and report versions or hashes. Any change invalidates prior signoff and blocks family projection and delivery until re-signoff.

## Priority And Drift Gate

Use this default priority:

```text
DATA CORRECTNESS
  -> CUTOFF-RANK FORECAST
  -> TWO-LAYER OUTCOME MODEL
  -> ORDERED PORTFOLIO
  -> EVIDENCE AND COUNTER-EVIDENCE
  -> HUMAN REVIEW AND DELIVERY
  -> MINIMUM REQUIRED RUNTIME AND UI
```

Before implementation, state:

1. Which core decision failure this task fixes.
2. Which product artifact or metric it changes.
3. Which data and ground truth can validate it.
4. What the smallest adequate change is.
5. What the result will not prove.

If these cannot be answered, stop and report product drift. Harness, Agent, tool, scheduler, MCP, RL, or UI work requires a named Gaokao product blocker and evidence that a smaller domain fix is insufficient. Keep learned policies offline/shadow until deterministic baselines and promotion gates are stable.

## Research And Evaluation

Use an appropriate research-related skill before acting. Calibrate taste around one problem anchor, the smallest adequate mechanism, and claim-driven validation rather than architecture accumulation.

Every quantitative or ML experiment follows:

```text
PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF
```

These are hard stage gates. Do not launch long training directly; each stage requires a recorded pass before the next stage. A failed `MINI_RUN` stops the run. Without `AUDIT`, do not change the default policy, make effect claims, or enter delivery.

- Use rolling-origin or leave-one-year-out evaluation for annual forecasting.
- Compare at least last-year, robust multi-year, and simple trend baselines before a complex model.
- Report cutoff-rank error, interval coverage/width, probability calibration, critical-slice behavior, tail-assignment risk, and portfolio safety separately.
- Require ablation, failure cases, provenance audit, and explicit promotion criteria before changing the default policy.
- Tests, fixtures, replay, provider smoke, synthetic profiles, proxy labels, UI completion, and cached results are construction evidence. They do not prove future admission improvement, safe family delivery, or causal benefit.

For experiment details, read `docs/experiment_runbook.md`. Other documents may provide context, but this file controls the stable product, data, priority, and claim boundaries; verify current code and data rather than trusting dated results.

## Docs And References

- `AGENTS.md` stores stable project law; measurements, active blockers, and temporary status do not belong here.
- Maintain one current source of truth per concept. Update it instead of creating another dated overview, plan, handoff, reference map, or architecture document by default.
- Historical documents remain evidence, not simultaneous active specifications. Do not bulk-delete, move, or archive them without explicit user approval and a link audit.
- For one concrete bottleneck, study at most three directly relevant external projects or papers by default. Each reference must yield one adopted mechanism, one rejected idea, and one local acceptance test. References calibrate a solution; they do not define the roadmap.

## Working Protocol

- Start with `git status --short`; preserve the dirty worktree and all user changes.
- Read the smallest relevant code/data window and the fewest authoritative documents needed for the active branch.
- Work one minimal slice at a time: invariant or failing test -> implementation -> focused verification. Run the full suite only at a real phase boundary.
- A slice is complete only when the domain invariant is tested, outputs are traceable to data/evidence/version, missing-data and failure behavior are explicit, and the claim boundary is stated.
- Report what changed, what ran, raw results, remaining risks, and the next decision. Create a new handoff document only at a genuine phase boundary or when the user explicitly requests one.
