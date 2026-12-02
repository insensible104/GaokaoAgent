# PathFinder Agent Harness 1.0 Final Handoff

Date: 2026-08-06
Repository: `C:\PathFinder`
Release status: `1.0` control-plane implementation expanded; final deployment gate remains open.

## Delivered

The new control plane implements the frozen vertical chain:

```text
Case -> Run -> Worker -> RunEvent -> Artifact -> Projection -> SSE -> UI
     -> HumanTask -> Resume -> Replay -> Evaluation -> Handoff
```

The domain contracts are independent of FastAPI, React, LangGraph, and LLMs.
SQLite is the durable local repository. The Worker is a separate Python process
with leases, attempts, heartbeats, stale recovery, checkpoints, retry, cancel,
and duplicate suppression. The API exposes REST commands, queries, health,
readiness, and replayable SSE. The existing family-facing UI remains the user
entry point at `?surface=harness`; the internal Harness operator console is
explicit at `?surface=harness&mode=operator`.

The Harness workspace UI is now fully localized to Simplified Chinese. Its
visual system uses a light editing-workspace treatment: restrained neutral
canvas, compact status pills, clear step hierarchy, evidence/artifact layers,
and responsive panels for desktop and mobile. The design takes inspiration
from modern creator workspaces without copying Canva branding or turning the
operational console into a marketing page.

The family-facing flow keeps the previous interaction: the user fills score,
rank, subject group, preferences, and optional career assessment, then clicks
`开始证据化分析`. Harness creates the Case/Run silently from that same request,
while the user remains in the original product flow. Harness fields, IDs, event
payloads, runtime status, and evidence capture controls are not shown or
required in the family-facing experience.

Model and evidence providers cross typed adapter boundaries. DeepSeek uses
structured JSON output and records provider/model/latency/token trace data.
`LegacyFlowAdapter` is a JSON-only, injected boundary for the existing legacy
supervisor. It does not import or replace the LangGraph control plane.

The current user-facing v0 supersedes the original long-form entry with a
progressive three-step intake: required score, rank, and subject group first;
optional preferences second; optional subject scores and career interest third.
The user can skip later steps and generate a first plan. The old form is not
rendered in the family-facing DOM.

The family-facing form now creates the same background Case with a hidden,
bounded DeepSeek candidate-draft prompt. The existing product result remains
the user-visible path; model drafts stay in Harness artifacts and are never
treated as admitted evidence or admission outcomes. If the provider is not
configured, the original product flow continues and only the background
Harness status reports unavailable.

## Verification Evidence

- Backend Harness suite: `96 passed` with the focused `harness_*_test.py` command.
- The recommendation path now has a typed Runtime contract, a selectable
  LegacyGraphRunner/LegacyFlowAdapter bridge, a hybrid typed-flow option, and
  a public recommendation acceptance contract. Attempts, leases, and
  checkpoints are queryable through the API.
- Python: `compileall` passed.
- Frontend: `npm run build` passed.
- Frontend lint: 0 errors, 3 existing Fast Refresh warnings.
- Browser E2E: Playwright Harness operator smoke and family-facing flow smoke,
  desktop and mobile, `4 passed` in the final full run.
- User UI v0: deployed three-step intake verified on desktop and mobile; the
  old long-form entry is not rendered in the family-facing DOM.
- Worker: real subprocess test covers stale lease recovery and duplicate-safe completion.
- Deployment: `docker compose config --quiet` passed. A fresh build with
  Legacy dependencies is still running through dependency resolution and has
  not been accepted as a reproducible image build.
- Compose runtime: legacy adapter `healthy`, Harness API `healthy`, Worker
  `healthy`, frontend `healthy`, using
  `HARNESS_API_PORT=18001` and `HARNESS_FRONTEND_PORT=15173` because host port
  `8001` is reserved by this Windows host's socket policy.
- Runtime integration: REST-created Case/Run completed through the independent
  Worker with 9 events, `evidence_bundle`, replay match, and SSE
  `run_completed` plus `stream_end`.
- Human recovery integration: blocked scenario paused at HumanTask, accepted a
  REST response, resumed through the Worker, and completed with the expected
  15-event sequence and admitted evidence.
- Deployed frontend: Playwright desktop/mobile smoke against the Nginx image,
  `2 passed`.
- Deployed UI smoke: a real browser created a run through Nginx/API/Worker and
  observed the Chinese `已完成` state with 9 timeline events.
- DeepSeek adapter smoke: `deepseek-chat`, 1 attempt, structured JSON, 117 prompt
  tokens, 10 completion tokens, 127 total tokens. The full runtime smoke is
  recorded in `docs/research_runs/2026-08-03-harness-deepseek-live-smoke.md`.
- DeepSeek live Compose Full Run: a temporary Case and Run used the existing
  local DeepSeek key through the independent API and Worker. The Run completed
  with 11 events, `model_call_trace` plus `evidence_bundle`, SSE `stream_end`,
  and `replay.matches=true`. The audit report is
  `docs/research_runs/2026-08-04-harness-deepseek-full-run.md`.
- DeepSeek-backed Legacy MINI_RUN after route-boundary repair: the standalone
  Runtime completed a real recommendation Case with `10` events,
  `recommendation_flow`, `replay_matches=true`, and
  `acceptance_accepted=true`. This is construction/provider/replay evidence,
  not recommendation-quality or admission-outcome evidence. The raw key and
  model response were not recorded.
- Hygiene: `git diff --check` passed; only existing line-ending warnings remain.

## Explicit Boundaries

This evidence proves construction, provider wiring, durability, replay,
projection, and delivery behavior. It does not prove source validity, expert
review quality, recommendation quality, improved 2026 admission outcomes, or
real admissions effectiveness.

The Docker Desktop Linux daemon is running. The default host port `8001` is
reserved by this Windows host's socket policy, so the verified Compose runtime
uses configurable host ports `18001` and `15173`.

The latest live DeepSeek Full Run used the existing images after an attempted
rebuild hit a Docker Hub `python:3.11-slim` metadata EOF. Rebuild
reproducibility remains an open deployment check even though the existing-image
runtime acceptance passed.

The old high-stakes Agent graph has not been migrated into domain logic. Its
adapter boundary is now implemented and the Compose API/Worker path selects it
through `LegacyGraphRunner` by default. A real local DeepSeek-backed MINI_RUN
reached the Harness gate but was blocked because the local environment lacked
the legacy `langchain_openai` dependency; this is an integration/deployment
failure, not a successful recommendation-quality result.

## Restart Order

1. Keep the verified port override when the default host port remains reserved:
   `HARNESS_API_PORT=18001`, `HARNESS_FRONTEND_PORT=15173`.
2. Open `http://127.0.0.1:15173/?surface=harness` for the existing Chinese
   family-facing product flow. Use `?surface=harness&mode=operator` only for
   internal Harness verification.
3. For future releases, repeat image build, health/readiness, REST/SSE,
   Worker, HumanTask, replay, and deployed frontend checks before changing code.
4. Keep the admission-outcome and high-stakes Agent migration gates separate
   from Harness construction and deployment acceptance.
