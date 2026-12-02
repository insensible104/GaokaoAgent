# Harness DeepSeek API FULL_RUN

Date: 2026-08-06
Workflow: `PLAN -> MINI_RUN -> FULL_RUN -> MONITOR -> AUDIT -> HANDOFF`

## PLAN

- Provider: DeepSeek OpenAI-compatible API, `deepseek-chat`.
- Case: synthetic offline evidence input with a typed `ModelProposal` request.
- Deployment: separate Docker API and Worker containers sharing SQLite.
- Stop condition: one Run reaches a terminal state; inspect events, artifacts,
  provider trace, and replay.
- Secret policy: the API key and full model response are not persisted here.

## MINI_RUN

The direct adapter smoke succeeded with `ok=true`, one request, 127 total
tokens, and no retry.

## FULL_RUN / MONITOR

The Docker API and independent Worker completed one Run:

- API health: `ok`
- API readiness: `ready`
- Model configured: `true`
- Run status: `completed`
- Event count: `11`
- Model decision: present
- Provider/model: `deepseek` / `deepseek-chat`
- Provider attempts: `1`
- Model total tokens: `192`
- Artifact count: `2`
- Replay: `matches=true`

## AUDIT

This proves current DeepSeek connectivity, typed structured output, durable
Model Decision/Artifact events, independent Worker execution, projection, and
replay. It is synthetic construction evidence only. It does not prove
recommendation quality, 2026 admission outcomes, or real family outcomes.

## HANDOFF

The DeepSeek provider path is now exercised end to end. Rotate the key used for
this run because it was exposed in the chat message used to authorize the
test. The next safe step is a bounded product-flow case with the same provider,
followed by review of claims and gates rather than treating provider success as
an admissions result.
