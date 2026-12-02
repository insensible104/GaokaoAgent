from pathlib import Path

from fastapi.testclient import TestClient

from pathfinder_harness.adapters.model_adapter import ModelCall, ModelTrace
from pathfinder_harness.api import create_app
from pathfinder_harness.domain import Claim, Decision
from pathfinder_harness.flows.recommendation_runtime import RecommendationFlowResult
from pathfinder_harness.providers import ProviderRouter
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


class _AcceptanceRecommendationFlow:
    def run(self, flow_input):
        claim = Claim(
            claim_id=f"claim_{flow_input.run_id}",
            text="The Harness produced a bounded planning draft.",
            confidence_boundary="candidate_opportunity_only",
        )
        return RecommendationFlowResult.completed(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            report_markdown="draft",
            claim_boundary="candidate_opportunity_only",
            claims=[claim],
            decision=Decision(
                decision_id=f"decision_{flow_input.run_id}",
                claim_refs=[claim.claim_id],
                gate_refs=[f"gate_{flow_input.run_id}_recommendation"],
                rationale="bounded planning draft",
            ),
        )


class _ChatModel:
    provider = "fixture"
    model = "fixture-chat"

    def chat(self, request):
        return ModelCall(
            output="已收到你的问题。",
            raw_text="已收到你的问题。",
            trace=ModelTrace(
                trace_id="trace-api-fixture",
                provider="fixture",
                model="fixture-chat",
                model_version="fixture-chat",
                prompt_version=request.prompt_version,
                started_at="2026-08-06T00:00:00Z",
                finished_at="2026-08-06T00:00:00Z",
                latency_ms=1,
                attempts=1,
            ),
        )


def test_nanobot_chat_gateway_is_separate_from_run_control_plane(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "chat.db")
    runtime = HarnessRuntime(store, model_adapter=_ChatModel())
    client = TestClient(create_app(store, runtime))

    response = client.post(
        "/v1/chat/completions",
        json={
            "session_key": "webui:case-1:session-1",
            "workspace_id": "case-1",
            "messages": [{"role": "user", "content": "请开始"}],
            "idempotency_key": "turn-1",
        },
    )

    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "已收到你的问题。"
    assert response.json()["metadata"]["provider"] == "fixture"
    assert client.get("/api/v1/runs").status_code == 200


def test_chat_endpoint_can_select_a_provider_route_without_bypassing_gateway(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "routed-chat.db")
    runtime = HarnessRuntime(store)
    client = TestClient(create_app(store, runtime))
    client.app.state.provider_router = ProviderRouter(adapter_factory=lambda _: _ChatModel())

    response = client.post(
        "/v1/chat/completions",
        json={
            "session_key": "webui:case-1:session-routed",
            "workspace_id": "case-1",
            "provider": "qwen",
            "messages": [{"role": "user", "content": "璇疯矾鐢卞櫒"}],
            "idempotency_key": "turn-routed",
        },
    )

    assert response.status_code == 200
    assert response.json()["metadata"]["provider"] == "fixture"
def test_api_commands_and_sse_projection(tmp_path: Path) -> None:
    app = create_app(SQLiteStore(tmp_path / "api.db"))
    client = TestClient(app)

    case_response = client.post(
        "/api/v1/cases",
        json={
            "case_id": "real_case_v0",
            "scenario_id": "real_case_v0",
            "inputs": {"source_text": "fixture"},
        },
    )
    assert case_response.status_code == 201
    run_response = client.post("/api/v1/runs", json={"case_id": "real_case_v0"})
    assert run_response.status_code == 201
    run_id = run_response.json()["run_id"]

    client.app.state.runtime.run_pending_once()
    projection = client.get(f"/api/v1/runs/{run_id}")
    assert projection.status_code == 200
    assert projection.json()["status"] == "completed"

    events = client.get(f"/api/v1/runs/{run_id}/events")
    assert events.status_code == 200
    assert events.json()[0]["event_type"] == "run_created"

    with client.stream("GET", f"/api/v1/runs/{run_id}/events/stream") as stream:
        body = "".join(stream.iter_text())
    assert "event: run_completed" in body
    assert "event: stream_end" in body

    artifacts = client.get(f"/api/v1/runs/{run_id}/artifacts")
    assert artifacts.status_code == 200
    assert artifacts.json()[0]["kind"] == "evidence_bundle"
    replay = client.post(f"/api/v1/runs/{run_id}/replay")
    assert replay.status_code == 200
    assert replay.json()["matches"] is True

    attempts = client.get(f"/api/v1/runs/{run_id}/attempts")
    assert attempts.status_code == 200
    assert attempts.json()[0]["status"] == "completed"
    checkpoint = client.get(f"/api/v1/runs/{run_id}/checkpoints/evidence_review")
    assert checkpoint.status_code == 200
    assert checkpoint.json()["status"] == "completed"
    assert client.get(f"/api/v1/runs/{run_id}/lease").status_code == 200


def test_api_errors_are_typed_and_include_validation_details(tmp_path: Path) -> None:
    client = TestClient(create_app(SQLiteStore(tmp_path / "errors.db")))

    missing = client.get("/api/v1/runs/missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "run_not_found"
    assert missing.json()["error"]["message"] == "Unknown Run: missing"

    invalid = client.post("/api/v1/cases", json={"case_id": ""})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"
    assert invalid.json()["error"]["details"]


def test_api_lists_quant_decision_v0_acceptance_contract(tmp_path: Path) -> None:
    client = TestClient(create_app(SQLiteStore(tmp_path / "scenarios.db")))

    response = client.get("/api/v1/scenarios")

    assert response.status_code == 200
    assert "quant_decision_v0" in {item["scenario_id"] for item in response.json()}


def test_api_acceptance_supports_public_recommendation_case(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "recommendation.db")
    runtime = HarnessRuntime(store, recommendation_flow=_AcceptanceRecommendationFlow())
    client = TestClient(create_app(store=store, runtime=runtime))
    client.post(
        "/api/v1/cases",
        json={
            "case_id": "recommendation_case",
            "scenario_id": "recommendation_v1",
            "inputs": {
                "flow": "recommendation",
                "message": "score 620 rank 12000 physics",
                "score": 620,
                "rank": 12000,
                "subject_group": "physics",
            },
        },
    )
    run_id = client.post("/api/v1/runs", json={"case_id": "recommendation_case"}).json()["run_id"]
    runtime.run_pending_once()

    acceptance = client.get(f"/api/v1/runs/{run_id}/acceptance")
    assert acceptance.status_code == 200
    assert acceptance.json()["accepted"] is True


def test_sse_replays_after_last_event_id_and_emits_keep_alive(tmp_path: Path) -> None:
    app = create_app(SQLiteStore(tmp_path / "sse.db"))
    client = TestClient(app)
    client.post("/api/v1/cases", json={"case_id": "sse_case", "scenario_id": "real_case_v0", "inputs": {"source_text": "fixture"}})
    run_id = client.post("/api/v1/runs", json={"case_id": "sse_case"}).json()["run_id"]
    app.state.runtime.run_pending_once()
    events = client.get(f"/api/v1/runs/{run_id}/events").json()

    with client.stream(
        "GET",
        f"/api/v1/runs/{run_id}/events/stream",
        headers={"Last-Event-ID": events[2]["event_id"]},
    ) as stream:
        body = "".join(stream.iter_text())

    assert f"id: {events[3]['event_id']}" in body
    assert f"id: {events[2]['event_id']}" not in body
    assert "event: stream_end" in body

    pending_client = TestClient(create_app(SQLiteStore(tmp_path / "pending-sse.db")))
    pending_client.post("/api/v1/cases", json={"case_id": "pending_case", "scenario_id": "real_case_v0", "inputs": {}})
    pending_run_id = pending_client.post("/api/v1/runs", json={"case_id": "pending_case"}).json()["run_id"]
    with pending_client.stream("GET", f"/api/v1/runs/{pending_run_id}/events/stream") as stream:
        pending_body = "".join(stream.iter_text())
    assert ": keep-alive" in pending_body
    assert "event: stream_end" not in pending_body


def test_cancel_retry_and_artifact_commands_are_durable(tmp_path: Path) -> None:
    app = create_app(SQLiteStore(tmp_path / "commands.db"))
    client = TestClient(app)
    client.post("/api/v1/cases", json={"case_id": "command_case", "scenario_id": "real_case_v0", "inputs": {"source_text": "fixture"}})
    run_id = client.post("/api/v1/runs", json={"case_id": "command_case"}).json()["run_id"]

    cancelled = client.post(f"/api/v1/runs/{run_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    artifacts = client.get(f"/api/v1/runs/{run_id}/artifacts")
    assert artifacts.status_code == 200
    assert artifacts.json() == []

    retry = client.post(f"/api/v1/runs/{run_id}/retry")
    assert retry.status_code == 201
    assert retry.json()["source_run_id"] == run_id
    assert retry.json()["run"]["run_id"] != run_id
    assert retry.json()["run"]["status"] == "pending"

    invalid_cancel = client.post(f"/api/v1/runs/{retry.json()['run']['run_id']}/cancel")
    assert invalid_cancel.status_code == 200
