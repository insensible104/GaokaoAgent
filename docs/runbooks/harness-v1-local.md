# Harness 1.0 Local Runbook

The Harness API is a separate control plane. The existing `backend/src/main.py`
continues to serve the Legacy LangGraph adapter and is not replaced by this
slice.

## Start The Control Plane

Terminal 1:

```powershell
cd C:\PathFinder\backend
$env:PYTHONPATH = "src"
$env:PATHFINDER_HARNESS_DB = "C:\PathFinder\runs\harness.db"
# Optional, explicit providers. Defaults are provider-free and deterministic.
# $env:PATHFINDER_HARNESS_MODEL_PROVIDER = "deepseek"
# $env:PATHFINDER_HARNESS_EVIDENCE_FLOW = "legacy"
python -m uvicorn pathfinder_harness.api:app --host 127.0.0.1 --port 8001
```

Terminal 2:

```powershell
cd C:\PathFinder\backend
$env:PYTHONPATH = "src"
python -m pathfinder_harness.worker --db "C:\PathFinder\runs\harness.db" --once
```

The worker command is intentionally independent of FastAPI. Run it again after
responding to a HumanTask.

To exercise a real Evidence Flow Case, set
`PATHFINDER_HARNESS_EVIDENCE_FLOW=legacy`, then create a Case with
`scenario_id=evidence_flow_v1` and inputs containing `province`, `school_name`,
`major_name`, and `target_year`. Provider candidates remain candidates until
the reviewed ledger admission policy accepts them.

To exercise the DeepSeek adapter, configure `DEEPSEEK_API_KEY` in the local
environment or `.env` and set `PATHFINDER_HARNESS_MODEL_PROVIDER=deepseek`.
For an existing local secret file, set `PATHFINDER_HARNESS_ENV_FILE` to its
path; the Harness reads it at startup and never copies its contents into the
repository or SQLite artifacts.
The adapter live smoke is deliberately skipped when the key is absent:

```powershell
cd C:\PathFinder\backend
$env:PYTHONPATH = "src"
python -c "from pathfinder_harness.adapters import deepseek_live_smoke; print(deepseek_live_smoke().model_dump(mode='json'))"
```

Terminal 3:

```powershell
cd C:\PathFinder\frontend
$env:VITE_DEV_API_PROXY = "http://127.0.0.1:8001"
npm run dev
```

Open the Vite URL with `?surface=harness` to use the existing family-facing
product flow. The form still collects score, rank, subject group, preferences,
and career assessment as before; Harness records the resulting request in the
background without exposing Case/Run/Event fields to the user.

The internal Harness operator console is explicit: use
`?surface=harness&mode=operator`. It is for contract checks, HumanTask
recovery, replay, and runtime diagnosis, not the family-facing entry point.

## What This Proves

The local slice proves durable Case/Run/Event behavior, deterministic fixture
execution, optional Model/Evidence adapter wiring, SSE delivery, projection
rendering, human pause/resume, Evidence Flow admission boundaries, and
event-sourced replay. It does not prove improved real 2026 admission outcomes.

## Docker Compose Deployment

The minimal deployment has four services: the legacy product adapter, Harness
`api`, the independent `worker`, and `frontend`. Nginx keeps the old product
API under `/api/` and routes only `/api/v1/` to Harness.
The API and Worker share the named `harness-data` volume, which stores the
SQLite database and optional reviewed-evidence files. The frontend is served by
Nginx and proxies `/api` and SSE traffic to the API service.

Before starting, set secrets in the shell or in a local Compose env file that
is not committed. Compose passes `DEEPSEEK_API_KEY` through the environment; no
secret file is copied into either image.

```powershell
cd C:\PathFinder
$env:PATHFINDER_HARNESS_MODEL_PROVIDER = "deepseek"
$env:DEEPSEEK_API_KEY = "use-your-local-key"
docker compose -f docker-compose.harness.yml config
docker compose -f docker-compose.harness.yml up --build
```

If the default host ports are reserved, override them without changing the
container ports:

```powershell
$env:HARNESS_API_PORT = "18001"
$env:HARNESS_FRONTEND_PORT = "15173"
docker compose -f docker-compose.harness.yml up --build
```

Open `http://127.0.0.1:5173/?surface=harness`. API liveness is available at
`http://127.0.0.1:8001/healthz`; readiness is available at
`http://127.0.0.1:8001/readyz`. The Worker is intentionally a separate
container and uses the same SQLite volume rather than FastAPI process state.

The default image is intentionally Harness-minimal and keeps the Legacy
Evidence Flow disabled. To build the optional legacy dependency set, use
`PATHFINDER_HARNESS_INSTALL_LEGACY_DEPS=1` together with
`PATHFINDER_HARNESS_EVIDENCE_FLOW=legacy`. This still does not migrate or
replace the Legacy LangGraph control plane.

The old LangGraph supervisor is represented only by the exported
`LegacyFlowAdapter`, which accepts a JSON-shaped request and an injected runner.
The new API and Worker do not import or invoke the old graph by default. This
keeps the adapter available for a controlled migration without making it the
Harness control plane.

Run the Docker-independent static checks from the repository root:

```powershell
python deploy/harness/check_static.py
```

The static check does not start Docker containers. If Docker is unavailable,
report image/build/runtime checks as unexecuted rather than treating static
configuration validation as deployment success.
