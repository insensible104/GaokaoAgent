# Harness DeepSeek Full Run

Date: 2026-08-04
Repository: `C:\PathFinder`
Evidence tier: `model_behavior` for provider/runtime wiring only

## Plan

The run followed `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`.
The existing local key was loaded from `C:\KDD\CertMem\.env` without printing
or copying it into the repository. The model provider was explicitly set to
`deepseek`; the API and Worker received the key only as container runtime
environment.

## MINI_RUN

- provider/model: `deepseek / deepseek-chat`
- attempts: `1`
- latency: approximately `1968 ms`
- token usage: `117` prompt, `10` completion, `127` total
- typed output: `candidate`, `rationale`

## FULL_RUN

- API readiness: `ready`; SQLite available; model adapter configured
- Case: temporary `real_case_v0` Case created through the Harness REST API
- Run: `run_fb2b18220772`
- final status: `completed`
- event count: `11`
- event chain: `run_created`, `run_claimed`, `stage_started`, `artifact_created`,
  `model_decision`, `artifact_created`, `evidence_admitted`, `claim_created`,
  `decision_created`, `gate_decided`, `run_completed`
- model provider/model: `deepseek / deepseek-chat`
- model attempts: `1`
- model latency: approximately `2435 ms`
- model token usage: `167` prompt, `79` completion, `246` total
- artifacts: `model_call_trace`, `evidence_bundle`
- projection: one admitted fixture Evidence, one fixture-bounded Claim, draft
  Decision, passing evidence Gate
- generated Evidence admitted: `false`
- SSE: emitted the persisted event stream and `stream_end`
- Replay: `matches=true`

The provider returned a valid `ModelProposal`, although this particular prompt
produced a generic clarification response in English. That is a model-quality
and prompt/product calibration issue, not a Harness transport or schema failure.

## MONITOR / AUDIT

The provider trace is secret-free and persisted with provider, model, latency,
attempt count, request id, prompt version, and token usage. The model output is
kept as a model decision artifact; it is not admitted as Evidence. The admitted
Evidence came only from the reviewed fixture, and the Claim boundary remains
`fixture_only; not an admission outcome`.

The attempted image rebuild was not completed because Docker Hub returned an
EOF while resolving `python:3.11-slim`. The existing Harness images were
recreated without rebuilding and the live Compose Full Run completed. This is
recorded as a deployment reproducibility blocker, not hidden as a pass.

## Claim Boundary

This run proves that the existing DeepSeek API can cross the standalone model
adapter, independent Worker, SQLite event store, projection, SSE, artifact,
and replay path. It does not prove source validity, expert review quality,
recommendation quality, or improved 2026 admission outcomes.
