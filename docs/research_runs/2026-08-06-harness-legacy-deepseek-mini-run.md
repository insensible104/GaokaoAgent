# Harness Legacy DeepSeek MINI_RUN

Date: 2026-08-06
Workflow stage: `PLAN -> MINI_RUN`
Scope: one synthetic recommendation Case through the standalone Harness Runtime
using `PATHFINDER_HARNESS_RECOMMENDATION_FLOW=legacy` and the existing local
DeepSeek key. The key and model response were not written to this report.

## Command Boundary

- Store: temporary SQLite database
- Case: score `620`, rank `12000`, subject group `物理`
- Provider: existing `DEEPSEEK_API_KEY`, `LLM_PROVIDER=deepseek`
- Flow: `LegacyGraphRunner -> LegacyFlowAdapter -> graph.dual_loop_supervisor`
- Stop condition: one Worker attempt, then inspect durable events and artifacts

## Observed Result

- Run status: `blocked`
- Event count: `9`
- Event types: `run_created`, `run_claimed`, `stage_started`, `tool_called`,
  `tool_succeeded`, `artifact_created`, `decision_created`, `gate_decided`,
  `run_failed`
- Artifact: `recommendation_flow`
- Gate: `blocked`
- Human tasks: `0`
- First blocking reason: the local Python environment could not import
  `langchain_openai`, which the legacy graph imports through its LLM factory.

After installing the missing local runtime packages, a second real attempt
successfully imported the graph and reached the DeepSeek-backed legacy path,
but ended as `blocked` with `9` events. The durable failure reason was
`'END'`, emitted by the legacy graph execution boundary. The Harness retained
the typed legacy failure and trace rather than treating the tool call as a
completed recommendation.

The legacy graph route normalization was then fixed at the existing adapter
boundary. A fresh real attempt completed with `10` events, a
`recommendation_flow` artifact, `replay_matches=true`, and
`acceptance_accepted=true`. No missing or unexpected events and no claim-boundary
violations were observed.

## Audit Boundary

This is a real provider-backed integration failure captured by the Harness; it
is not a passing product run and it is not recommendation-quality evidence. The
The remaining gate is a fresh container build and a bounded FULL_RUN through
the API/Worker Compose deployment. This MINI_RUN supports construction,
provider wiring, event durability, projection, replay, and acceptance only;
no admission-outcome claim is supported.
