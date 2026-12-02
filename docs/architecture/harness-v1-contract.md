# PathFinder Agent Harness 1.0 Contract

Status: frozen for the first vertical slice (2026-08-03).

This contract defines the smallest durable execution surface. The legacy
LangGraph graph remains an adapter and is not imported by this control plane.

## Dependency Boundary

```text
domain <- runtime <- api / worker
domain <- evaluation
legacy LangGraph -> adapter only
```

The domain package depends only on the standard library and Pydantic. Runtime
does not import FastAPI, React, LangGraph, or an LLM provider.

## Objects

- `Case`: immutable input snapshot for a scenario. A Run never mutates it.
- `Run`: one execution attempt for a Case.
- `RunEvent`: ordered, idempotent fact about a Run.
- `Artifact`: durable output referenced by events and projections.
- `Evidence`: provenance-bearing input to a Claim; generated text is `draft`.
- `Claim`: structured assertion with evidence references and boundary.
- `Decision`: structured result with claim references and gate references.
- `Gate`: explicit `pass`, `revise`, `blocked`, or `human_review` result.
- `HumanTask`: durable request for a human response that pauses a Run.

## Run Status State Machine

```text
pending -> running -> completed
pending -> running -> waiting_human -> pending
pending -> running -> failed
pending -> cancelled
running -> paused -> pending
waiting_human -> cancelled
```

Terminal statuses are `completed`, `failed`, `blocked`, and `cancelled`.
`waiting_human` is the only status that allows a HumanTask response to resume
work. A worker claim is idempotent: an already completed stage is not run twice.

## Event Types

`run_created`, `run_claimed`, `stage_started`, `model_decision`,
`tool_called`, `tool_succeeded`, `tool_failed`, `artifact_created`,
`evidence_admitted`, `claim_created`, `decision_created`, `gate_decided`,
`human_requested`, `human_responded`, `run_paused`, `run_resumed`,
`run_completed`, `run_failed`, `run_cancelled`.

Every event includes `event_id`, `run_id`, monotonic `sequence`,
`event_type`, structured `payload`, `artifact_refs`, `actor`, timestamp, and
an idempotency key. Events are the source for replay and projections.

## API Commands and Queries

- `POST /api/v1/cases`
- `POST /api/v1/runs`
- `GET /api/v1/runs/{run_id}`
- `GET /api/v1/runs/{run_id}/events`
- `GET /api/v1/runs/{run_id}/events/stream`
- `GET /api/v1/runs/{run_id}/human-tasks`
- `POST /api/v1/human-tasks/{task_id}/respond`
- `POST /api/v1/runs/{run_id}/replay`

The API writes commands and reads projections. The worker performs stages.

## Golden Scenarios

### `real_case_v0`

Fixture evidence is present. The deterministic worker admits one evidence
record, creates one claim and decision, passes the gate, creates an artifact,
and completes the Run.

### `blocked_evidence_v0`

The initial fixture lacks required evidence. The worker creates a HumanTask
and pauses at `waiting_human`. A response with `evidence_text` appends human
events, requeues the Run, and lets the worker complete the affected stage.

These scenarios prove harness behavior only. They do not estimate or validate
real 2026 admission outcomes.

## Verification Commands

```powershell
cd C:\PathFinder\backend
$env:PYTHONPATH = "src"
python -m pytest tests/harness_contract_test.py tests/harness_runtime_test.py tests/harness_api_test.py -q
cd ..\frontend
npm run build
cd ..
git diff --check
```
