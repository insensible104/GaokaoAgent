"""FastAPI command/query surface for the standalone Harness control plane."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    Header,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .acceptance import accept_run
from .adapters.model_adapter import ChatMessage, ModelAdapterError
from .bootstrap import build_runtime
from .bus import DurableMessageBus
from .chat_gateway import ChatCompletionRequest, ChatGateway
from .domain import EventType, RunStatus
from .domains.gaokao.plan_facts import build_signed_family_plan_projection
from .providers import (
    ProviderRouter,
    ProviderSelection,
    ProviderTarget,
    RoutedChatAdapter,
)
from .runtime import HarnessRuntime
from .scenario_registry import (
    GAOKAO_PIPELINE_RUN,
    QUANT_DECISION_RUN,
    RECOMMENDATION_RUN,
    build_production_registry,
)
from .security_runtime import ChannelAccessPolicy
from .session import JsonlSessionStore, WorkspaceScope
from .store import SQLiteStore


class CaseCreateRequest(BaseModel):
    case_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    inputs: dict = Field(default_factory=dict)


class RunCreateRequest(BaseModel):
    case_id: str = Field(min_length=1)


class HumanResponseRequest(BaseModel):
    response: dict = Field(default_factory=dict)


class CancelRequest(BaseModel):
    reason: str = Field(default="cancelled by operator", min_length=1)


class ChatAPIRequest(BaseModel):
    """Nanobot-compatible chat request with explicit session ownership."""

    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    model: str | None = None
    provider: str | None = None
    preset: str | None = None
    fallbacks: list[ProviderTarget] = Field(default_factory=list)
    idempotency_key: str = Field(min_length=1)
    stream: bool = False


class APIError(BaseModel):
    code: str
    message: str
    details: Any = None


class APIErrorResponse(BaseModel):
    error: APIError


class RetryResponse(BaseModel):
    source_run_id: str
    run: dict


class HarnessAPIError(Exception):
    """Typed command/query failure rendered consistently by the API."""

    def __init__(self, status_code: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


TERMINAL_STATUSES = {
    RunStatus.COMPLETED,
    RunStatus.FAILED,
    RunStatus.BLOCKED,
    RunStatus.CANCELLED,
}
HARNESS_VERSION = "1.0.0"


def _error(status_code: int, code: str, message: str, details: Any = None) -> None:
    raise HarnessAPIError(status_code, code, message, details)


def _event_cursor(events: list, last_event_id: str | None) -> int:
    """Return the first event index after an SSE cursor.

    Browsers send the opaque event id. Numeric cursors are accepted as a small
    operational convenience for CLI clients. An unknown cursor replays the
    complete stream rather than silently dropping facts.
    """
    if not last_event_id:
        return 0
    for index, event in enumerate(events):
        if event.event_id == last_event_id:
            return index + 1
    try:
        sequence = int(last_event_id)
    except ValueError:
        return 0
    return next((index for index, event in enumerate(events) if event.sequence > sequence), len(events))


def _format_sse(event: Any) -> str:
    return (
        f"id: {event.event_id}\n"
        f"event: {event.event_type.value}\n"
        f"data: {json.dumps(event.model_dump(mode='json'), ensure_ascii=True)}\n\n"
    )


def _chat_stream_error(code: str, message: str, error_class: str) -> str:
    payload = {"error": {"code": code, "message": message, "error_class": error_class}}
    return f"event: error\ndata: {json.dumps(payload, ensure_ascii=True)}\n\ndata: [DONE]\n\n"


def _sqlite_is_available(store: SQLiteStore) -> bool:
    """Run a read-only probe without creating or executing a Harness Run."""
    try:
        with store._connect() as connection:
            connection.execute("SELECT 1").fetchone()
    except Exception:
        return False
    return True


def _select_chat_adapter(app: FastAPI, request: ChatAPIRequest):
    """Use explicit provider routing without changing the legacy direct adapter path."""
    if not request.provider and not request.preset and not request.fallbacks:
        return app.state.model_adapter
    return RoutedChatAdapter(
        app.state.provider_router,
        ProviderSelection(
            provider=request.provider,
            preset=request.preset,
            model=request.model,
            fallbacks=tuple(request.fallbacks),
        ),
    )


def create_app(store: SQLiteStore | None = None, runtime: HarnessRuntime | None = None) -> FastAPI:
    """Build an isolated API app; the legacy API remains a separate entrypoint."""
    selected_runtime = runtime
    selected_store = store
    if selected_runtime is not None:
        selected_store = selected_store or selected_runtime.store
    else:
        selected_store = selected_store or SQLiteStore(os.getenv("PATHFINDER_HARNESS_DB", "runs/harness.db"))
        selected_runtime = build_runtime(selected_store)
    runtime = selected_runtime
    app = FastAPI(title="PathFinder Agent Harness API", version="1.0.0")
    app.state.runtime = runtime
    app.state.model_adapter = getattr(runtime, "model_adapter", None)
    app.state.provider_router = ProviderRouter()
    app.state.evidence_flow_adapter = getattr(runtime, "evidence_flow_adapter", None)
    app.state.recommendation_flow = getattr(runtime, "recommendation_flow", None)
    session_root = Path(os.getenv("PATHFINDER_HARNESS_SESSION_ROOT", str(selected_store.path.parent / "sessions")))
    app.state.session_store = JsonlSessionStore(session_root)
    message_bus_path = Path(
        os.getenv("PATHFINDER_HARNESS_MESSAGE_BUS_DB", str(selected_store.path.with_suffix(".messages.sqlite3")))
    )
    app.state.message_bus = DurableMessageBus(message_bus_path)
    app.state.channel_access_policy = ChannelAccessPolicy(allow_from={"websocket": {"local-ui"}})

    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "service": "pathfinder-harness-api",
            "harness_version": HARNESS_VERSION,
        }

    @app.get("/readyz")
    def readyz():
        checks = {
            "sqlite": {"ok": _sqlite_is_available(selected_store)},
            "model_adapter": {"configured": app.state.model_adapter is not None},
            "evidence_adapter": {"configured": app.state.evidence_flow_adapter is not None},
            "recommendation_flow": {"configured": app.state.recommendation_flow is not None},
        }
        ready = checks["sqlite"]["ok"]
        payload = {
            "status": "ready" if ready else "not_ready",
            "harness_version": HARNESS_VERSION,
            "checks": checks,
        }
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    @app.exception_handler(HarnessAPIError)
    async def handle_harness_error(_: Request, error: HarnessAPIError):
        return _json_error(error.status_code, error.code, error.message, error.details)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, error: RequestValidationError):
        return _json_error(422, "validation_error", "Request validation failed", error.errors())

    @app.exception_handler(HTTPException)
    async def handle_http_error(_: Request, error: HTTPException):
        message = error.detail if isinstance(error.detail, str) else "Request failed"
        return _json_error(error.status_code, "http_error", message, error.detail if not isinstance(error.detail, str) else None)

    @app.post("/api/v1/cases", status_code=201)
    def create_case(request: CaseCreateRequest):
        return runtime.create_case(request.case_id, request.scenario_id, request.inputs).model_dump(mode="json")

    @app.get("/api/v1/cases/{case_id}/family-projection")
    def get_family_projection(case_id: str):
        """Expose the family read model without bypassing counselor signoff."""
        if selected_store.get_case(case_id) is None:
            _error(404, "case_not_found", f"Unknown Case: {case_id}")
        return build_signed_family_plan_projection(
            case_id=case_id,
            facts=selected_store.list_case_facts(case_id),
        ).model_dump(mode="json")

    @app.get("/api/v1/scenarios")
    def list_scenarios():
        """List the registered acceptance contracts for operators and CI."""
        specs = list(build_production_registry().all()) + [
            GAOKAO_PIPELINE_RUN,
            QUANT_DECISION_RUN,
            RECOMMENDATION_RUN,
        ]
        return [spec.model_dump(mode="json") for spec in specs]

    @app.post("/v1/chat/completions")
    def chat_completions(request: ChatAPIRequest):
        """Expose OpenAI-compatible chat without replacing the Run API."""
        adapter = _select_chat_adapter(app, request)
        method_name = "chat_stream" if request.stream else "chat"
        if adapter is None or not callable(getattr(adapter, method_name, None)):
            _error(503, "model_not_configured", "No chat-capable model provider is configured")
        workspace_root = Path(os.getenv("PATHFINDER_HARNESS_WORKSPACE_ROOT", str(selected_store.path.parent / "workspaces")))
        scope = WorkspaceScope(
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            agent_workspace=workspace_root / request.workspace_id / "agent",
            project_workspace=workspace_root / request.workspace_id / "project",
        )
        gateway = ChatGateway(
            adapter,
            session_store=app.state.session_store,
            message_bus=app.state.message_bus,
            scope=scope,
        )
        chat_request = ChatCompletionRequest(
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            messages=request.messages,
            model=request.model,
            idempotency_key=request.idempotency_key,
        )
        if request.stream:
            def stream_body():
                try:
                    for chunk in gateway.stream(chat_request):
                        yield f"data: {json.dumps(chunk.model_dump(mode='json'), ensure_ascii=False)}\n\n"
                    yield "data: [DONE]\n\n"
                except ValueError as error:
                    yield _chat_stream_error("chat_request_invalid", "Chat request is invalid", str(error))
                except ModelAdapterError as error:
                    yield _chat_stream_error(
                        "provider_request_failed",
                        "Provider request failed",
                        error.error_class.value,
                    )
                except Exception:
                    yield _chat_stream_error("provider_request_failed", "Provider request failed", "unknown")

            return StreamingResponse(
                stream_body(),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )
        try:
            response = gateway.complete(
                chat_request
            )
        except ValueError as error:
            _error(422, "chat_request_invalid", str(error))
        except Exception as error:
            error_class = getattr(error, "error_class", "unknown")
            _error(502, "provider_request_failed", "Provider request failed", {"error_class": str(error_class)})
        return response.model_dump(mode="json")

    @app.websocket("/v1/channels/websocket")
    async def websocket_channel(websocket: WebSocket):
        """Route an allowlisted WebSocket channel through the same chat gateway."""
        identity = websocket.query_params.get("user_id", "anonymous")
        authorization = app.state.channel_access_policy.authorize("websocket", identity)
        await websocket.accept()
        if not authorization.allowed:
            await websocket.close(code=4403, reason="channel identity is not approved")
            return
        try:
            while True:
                payload = await websocket.receive_json()
                if payload.get("type") == "close":
                    await websocket.close(code=1000)
                    return
                request = ChatAPIRequest.model_validate(payload)
                adapter = _select_chat_adapter(app, request)
                method_name = "chat_stream" if request.stream else "chat"
                if adapter is None or not callable(getattr(adapter, method_name, None)):
                    await websocket.send_json(
                        {"error": {"code": "model_not_configured", "message": "No chat provider is configured"}}
                    )
                    continue
                workspace_root = Path(
                    os.getenv(
                        "PATHFINDER_HARNESS_WORKSPACE_ROOT",
                        str(selected_store.path.parent / "workspaces"),
                    )
                )
                scope = WorkspaceScope(
                    session_key=request.session_key,
                    workspace_id=request.workspace_id,
                    agent_workspace=workspace_root / request.workspace_id / "agent",
                    project_workspace=workspace_root / request.workspace_id / "project",
                )
                gateway = ChatGateway(
                    adapter,
                    session_store=app.state.session_store,
                    message_bus=app.state.message_bus,
                    scope=scope,
                )
                chat_request = ChatCompletionRequest(
                    session_key=request.session_key,
                    workspace_id=request.workspace_id,
                    messages=request.messages,
                    model=request.model,
                    idempotency_key=request.idempotency_key,
                )
                if request.stream:
                    for chunk in gateway.stream(chat_request):
                        await websocket.send_json(chunk.model_dump(mode="json"))
                    await websocket.send_json({"type": "done"})
                else:
                    await websocket.send_json(gateway.complete(chat_request).model_dump(mode="json"))
        except WebSocketDisconnect:
            return
        except Exception as error:
            error_class = getattr(error, "error_class", "unknown")
            await websocket.send_json(
                {
                    "error": {
                        "code": "channel_request_failed",
                        "message": "Channel request failed",
                        "error_class": str(error_class),
                    }
                }
            )

    @app.get("/api/v1/runs")
    def list_runs(limit: int = 50, status: RunStatus | None = None):
        """List durable Runs without exposing storage details to clients."""
        if limit < 1 or limit > 200:
            _error(422, "invalid_limit", "limit must be between 1 and 200")
        return [run.model_dump(mode="json") for run in selected_store.list_runs(limit=limit, status=status)]

    @app.post("/api/v1/runs", status_code=201)
    def create_run(request: RunCreateRequest):
        try:
            return runtime.create_run(request.case_id).model_dump(mode="json")
        except ValueError as error:
            _error(404, "case_not_found", str(error))

    @app.get("/api/v1/runs/{run_id}")
    def get_run(run_id: str):
        try:
            return runtime.get_projection(run_id).model_dump(mode="json")
        except ValueError as error:
            _error(404, "run_not_found", str(error))

    @app.get("/api/v1/runs/{run_id}/events")
    def get_events(run_id: str):
        try:
            return [event.model_dump(mode="json") for event in runtime.list_events(run_id)]
        except ValueError as error:
            _error(404, "run_not_found", str(error))

    @app.get("/api/v1/runs/{run_id}/events/stream")
    def stream_events(run_id: str, last_event_id: str | None = Header(default=None, alias="Last-Event-ID")):
        try:
            runtime.get_projection(run_id)
        except ValueError as error:
            _error(404, "run_not_found", str(error))

        def event_stream():
            cursor = last_event_id
            for _ in range(4):
                events = runtime.list_events(run_id)
                start = _event_cursor(events, cursor)
                for event in events[start:]:
                    yield _format_sse(event)
                    cursor = event.event_id

                projection = runtime.get_projection(run_id)
                if projection.status in TERMINAL_STATUSES:
                    yield (
                        "event: stream_end\n"
                        f"data: {json.dumps({'run_id': run_id, 'status': projection.status.value, 'last_event_id': cursor}, ensure_ascii=True)}\n\n"
                    )
                    return
                yield ": keep-alive\n\n"
                time.sleep(0.25)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/v1/runs/{run_id}/human-tasks")
    def get_human_tasks(run_id: str):
        try:
            runtime.get_projection(run_id)
        except ValueError as error:
            _error(404, "run_not_found", str(error))
        return [task.model_dump(mode="json") for task in selected_store.get_human_tasks(run_id)]

    @app.get("/api/v1/runs/{run_id}/attempts")
    def get_attempts(run_id: str):
        if not selected_store.get_run(run_id):
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        return [asdict(attempt) for attempt in selected_store.list_attempts(run_id)]

    @app.get("/api/v1/runs/{run_id}/lease")
    def get_lease(run_id: str):
        if not selected_store.get_run(run_id):
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        lease = selected_store.get_run_lease(run_id)
        return asdict(lease) if lease else None

    @app.get("/api/v1/runs/{run_id}/checkpoints/{stage}")
    def get_checkpoint(run_id: str, stage: str):
        if not selected_store.get_run(run_id):
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        checkpoint = selected_store.get_checkpoint(run_id, stage)
        if checkpoint is None:
            _error(404, "checkpoint_not_found", f"Unknown checkpoint: {run_id}/{stage}")
        return asdict(checkpoint)

    @app.post("/api/v1/human-tasks/{task_id}/respond")
    def respond_human_task(task_id: str, request: HumanResponseRequest):
        try:
            return runtime.respond_human_task(task_id, request.response).model_dump(mode="json")
        except ValueError as error:
            message = str(error)
            _error(404 if message.startswith("Unknown HumanTask") else 409, "human_task_not_found" if message.startswith("Unknown HumanTask") else "human_task_conflict", message)

    @app.post("/api/v1/runs/{run_id}/cancel")
    def cancel_run(run_id: str, request: CancelRequest | None = None):
        run = selected_store.get_run(run_id)
        if not run:
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        try:
            cancelled = run.transition(RunStatus.CANCELLED)
        except ValueError as error:
            _error(409, "run_transition_conflict", str(error))
        selected_store.update_run(cancelled)
        runtime._append(
            cancelled,
            EventType.RUN_CANCELLED,
            {"reason": (request or CancelRequest()).reason},
            "api",
            "run-cancelled",
        )
        return runtime.get_projection(run_id).model_dump(mode="json")

    @app.post("/api/v1/runs/{run_id}/retry", status_code=201, response_model=RetryResponse)
    def retry_run(run_id: str):
        run = selected_store.get_run(run_id)
        if not run:
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        if run.status not in {RunStatus.FAILED, RunStatus.BLOCKED, RunStatus.CANCELLED}:
            _error(409, "run_retry_conflict", f"Run cannot be retried from status: {run.status.value}")
        try:
            retry = runtime.create_run(run.case_id)
        except ValueError as error:
            _error(404, "case_not_found", str(error))
        return {"source_run_id": run_id, "run": retry.model_dump(mode="json")}

    @app.get("/api/v1/runs/{run_id}/artifacts")
    def get_artifacts(run_id: str):
        if not selected_store.get_run(run_id):
            _error(404, "run_not_found", f"Unknown Run: {run_id}")
        return [artifact.model_dump(mode="json") for artifact in selected_store.get_artifacts(run_id)]

    @app.post("/api/v1/runs/{run_id}/replay")
    def replay_run(run_id: str):
        try:
            return runtime.replay(run_id).model_dump(mode="json")
        except ValueError as error:
            _error(404, "run_not_found", str(error))

    @app.get("/api/v1/runs/{run_id}/acceptance")
    def accept_run_endpoint(run_id: str):
        """Run the read-only acceptance contract against persisted facts."""
        try:
            projection = runtime.get_projection(run_id)
        except ValueError as error:
            _error(404, "run_not_found", str(error))
        scenario = build_production_registry().get(projection.scenario_id)
        if scenario is None and projection.scenario_id == RECOMMENDATION_RUN.scenario_id:
            scenario = RECOMMENDATION_RUN
        if scenario is None and projection.scenario_id == GAOKAO_PIPELINE_RUN.scenario_id:
            scenario = GAOKAO_PIPELINE_RUN
        if scenario is None and projection.scenario_id == QUANT_DECISION_RUN.scenario_id:
            scenario = QUANT_DECISION_RUN
        if scenario is None:
            _error(404, "scenario_not_registered", f"No acceptance contract for scenario: {projection.scenario_id}")
        replay = runtime.replay(run_id) if scenario.replay_required else None
        case = selected_store.get_case(projection.case_id)
        return accept_run(
            scenario,
            projection,
            runtime.list_events(run_id),
            inputs=case.inputs if case else None,
            replay=replay,
        ).model_dump(mode="json")

    return app


def _json_error(status_code: int, code: str, message: str, details: Any = None):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=status_code,
        content=APIErrorResponse(error=APIError(code=code, message=message, details=details)).model_dump(mode="json"),
    )


app = create_app()
