from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from harness_control_plane_client import run_analysis


def test_family_api_client_waits_for_harness_projection_and_extracts_legacy_artifact() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/v1/cases":
            payload = json.loads(request.content)
            assert payload["scenario_id"] == "recommendation_v1"
            assert payload["inputs"]["flow"] == "recommendation"
            return httpx.Response(201, json={"case_id": payload["case_id"]})
        if request.url.path == "/api/v1/runs":
            return httpx.Response(201, json={"run_id": "run-control"})
        if request.url.path == "/api/v1/runs/run-control":
            return httpx.Response(
                200,
                json={
                    "run_id": "run-control",
                    "status": "completed",
                    "artifacts": [
                        {
                            "kind": "recommendation_flow",
                            "content": {
                                "report_markdown": "# Harness report",
                                "flow": {"state": {"debug_logs": ["ok"]}},
                            },
                        }
                    ],
                },
            )
        raise AssertionError(request.url)

    result = asyncio.run(
        run_analysis(
            {"message": "620 score", "score": 620, "rank": 12000, "subject_group": "physics"},
            base_url="https://harness.test",
            transport=httpx.MockTransport(handler),
        )
    )

    assert result.success is True
    assert result.report == "# Harness report"
    assert result.run_id == "run-control"
    assert calls == ["/api/v1/cases", "/api/v1/runs", "/api/v1/runs/run-control"]


@pytest.mark.parametrize("status", ["completed", "blocked"])
def test_quantitative_rejection_overrides_completed_projection(status):
    blocker = {"code": "history_not_admitted", "reasons": ["unknown_lineage"]}
    state = {"quantitative_blocker": blocker, "research_report": "sources only",
             "game_matrix": {"stale": True}, "report_draft": {"full_markdown": "stale"}}

    def handler(request):
        if request.url.path == "/api/v1/cases":
            return httpx.Response(201, json={"case_id": "case-blocked"})
        if request.url.path == "/api/v1/runs":
            return httpx.Response(201, json={"run_id": "run-blocked"})
        return httpx.Response(200, json={"status": status, "artifacts": [{
            "kind": "recommendation_flow", "content": {
                "report_markdown": "stale", "flow": {"state": state},
            },
        }]})

    result = asyncio.run(run_analysis({"message": "fixture"},
        base_url="https://harness.test", transport=httpx.MockTransport(handler)))
    assert result.success is False
    assert result.report is None
    assert result.game_matrix is None
    assert result.research_report == "sources only"
    assert result.quantitative_blocker == blocker
