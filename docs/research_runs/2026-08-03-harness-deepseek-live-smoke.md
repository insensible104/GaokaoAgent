# Harness DeepSeek Live Smoke

Date: 2026-08-03
Repository: `C:\PathFinder`
Evidence tier: `model_behavior` for the adapter/runtime wiring only

## Configuration Boundary

The live call loaded the existing local DeepSeek configuration from the
machine without copying or printing the API key. No secret is stored in this
report or in the repository. The request used the configured `deepseek-chat`
model and `max_retries=0` for a bounded one-request smoke.

## Adapter Smoke

- `skipped`: `false`
- `provider`: `deepseek`
- `model`: `deepseek-chat`
- `attempts`: `1`
- `latency_ms`: approximately `1252.28`
- `prompt_tokens`: `117`
- `completion_tokens`: `10`
- `total_tokens`: `127`
- estimated cost: not returned because local cost rates were not configured

## Runtime Smoke

The same local configuration was used for a temporary SQLite database and one
frozen Case with fixture evidence plus a bounded model prompt.

- Run status: `completed`
- Model decision events: `1`
- Artifacts: `model_call_trace`, `evidence_bundle`
- Model trace provider: `deepseek`
- Model trace model: `deepseek-chat`
- Typed output keys: `candidate`, `rationale`
- Claim boundary: `fixture_only; not an admission outcome`
- Replay: `matches=true`

## Audit Boundary

This proves that the real DeepSeek adapter can make one structured call and
that its provider trace can enter the Harness event/artifact/projection/replay
chain. It does not prove source validity, expert review, recommendation
quality, or improved 2026 admission outcomes. The model candidate is retained
as a model decision artifact and is not admitted as Evidence.
