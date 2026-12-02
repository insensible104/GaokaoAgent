# Harness Qwen Compatible API MINI_RUN

Date: 2026-08-06
Workflow stage: `PLAN -> MINI_RUN -> AUDIT -> HANDOFF`

## Plan

- Scope: one synthetic structured proposal request through the new Harness
  `OpenAICompatibleAdapter`.
- Provider: the existing local `QWEN_API_KEY`, DashScope compatible endpoint,
  and `QWEN_MODEL=qwen-plus` from `backend/.env`.
- Stop condition: one request, no retry, no admission or recommendation claim.
- Secret policy: the key and full provider response are not written here.

## MINI_RUN

The adapter was constructed successfully with provider `qwen` and model
`qwen-plus`, then made one real network request with
`prompt_version=harness-qwen-live-mini:v1` and a typed `ModelProposal` response
contract.

Observed result:

- Request reached the provider.
- Provider returned HTTP `400` with error class `invalid_request`.
- Provider message identified account `Arrearage` / overdue-payment access
  denial.
- Adapter produced a secret-free trace with one attempt and no retry.

## AUDIT

This is real provider-connectivity and error-classification evidence only. It
does not demonstrate successful model completion, Harness recommendation
quality, or any 2026 admission outcome.

## HANDOFF

The code path is now ready to use an active OpenAI-compatible Qwen account once
the account/billing gate is cleared. DeepSeek remains a separate adapter path;
the current local environment did not contain `DEEPSEEK_API_KEY`, so no current
DeepSeek network call is claimed by this run.
