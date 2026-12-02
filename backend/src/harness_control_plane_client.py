"""HTTP bridge from the family-facing API to the standalone Harness API."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx


class HarnessControlPlaneError(RuntimeError):
    """The family-facing API could not complete a Harness-controlled Run."""


@dataclass(frozen=True)
class HarnessAnalysisResult:
    """Family-facing projection extracted from a completed Harness Run."""

    success: bool
    message: str
    report: str | None = None
    research_report: str | None = None
    game_matrix: dict[str, Any] | None = None
    quantitative_blocker: dict[str, Any] | None = None
    user_profile: dict[str, Any] | None = None
    debug_logs: list[Any] | None = None
    orchestration_trace: list[Any] | None = None
    orchestration_reward: float | None = None
    agent_messages: list[Any] | None = None
    deliberation_summaries: list[Any] | None = None
    run_id: str | None = None


def _safe_case_id(raw: str | None) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", (raw or "").strip()).strip("-")
    if cleaned:
        return f"case_harness_{cleaned[:48]}_{uuid4().hex[:8]}"
    return f"case_harness_{uuid4().hex[:12]}"


def _state_from_projection(projection: dict[str, Any]) -> dict[str, Any]:
    for artifact in reversed(projection.get("artifacts") or []):
        if artifact.get("kind") != "recommendation_flow":
            continue
        content = artifact.get("content") or {}
        flow = content.get("flow") or {}
        state = flow.get("state") or {}
        if isinstance(state, dict):
            return state
    return {}


async def run_analysis(
    payload: dict[str, Any],
    *,
    base_url: str | None = None,
    timeout_seconds: float = 190.0,
    poll_seconds: float = 0.25,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HarnessAnalysisResult:
    """Create a Case/Run and wait for the independent Worker projection."""
    root = (base_url or os.getenv("PATHFINDER_HARNESS_API_URL", "http://127.0.0.1:18001")).rstrip("/")
    case_id = _safe_case_id(str(payload.get("session_id") or ""))
    inputs = dict(payload)
    inputs["flow"] = "recommendation"
    inputs["product_flow"] = "gaokao_admission_planning"
    async with httpx.AsyncClient(
        base_url=root,
        timeout=20.0,
        transport=transport,
    ) as client:
        try:
            case_response = await client.post(
                "/api/v1/cases",
                json={
                    "case_id": case_id,
                    "scenario_id": "recommendation_v1",
                    "inputs": inputs,
                },
            )
            case_response.raise_for_status()
            run_response = await client.post("/api/v1/runs", json={"case_id": case_id})
            run_response.raise_for_status()
            run_id = run_response.json()["run_id"]
            deadline = asyncio.get_running_loop().time() + timeout_seconds
            projection: dict[str, Any] = {}
            while asyncio.get_running_loop().time() < deadline:
                response = await client.get(f"/api/v1/runs/{run_id}")
                response.raise_for_status()
                projection = response.json()
                if projection.get("status") in {
                    "completed",
                    "failed",
                    "blocked",
                    "cancelled",
                    "waiting_human",
                }:
                    break
                await asyncio.sleep(poll_seconds)
            else:
                raise HarnessControlPlaneError(f"Harness Run timed out: {run_id}")
        except HarnessControlPlaneError:
            raise
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise HarnessControlPlaneError(
                f"Harness control plane request failed: {exc}"
            ) from exc

    state = _state_from_projection(projection)
    status = projection.get("status")
    if state.get("quantitative_blocker"):
        from engines.quantitative_boundary import QUANTITATIVE_BLOCK_MESSAGE

        # Also reject an older worker's completed projection carrying this marker.
        return HarnessAnalysisResult(
            success=False,
            message=QUANTITATIVE_BLOCK_MESSAGE,
            quantitative_blocker=state["quantitative_blocker"],
            research_report=state.get("research_report"),
            user_profile=state.get("user_profile"),
            debug_logs=state.get("debug_logs") or [],
            run_id=run_id,
        )
    if status == "waiting_human":
        task = (projection.get("human_tasks") or [{}])[-1]
        return HarnessAnalysisResult(
            success=False,
            message=str(task.get("prompt") or "需要人工补充信息后继续分析"),
            user_profile=state.get("user_profile"),
            debug_logs=state.get("debug_logs") or [],
            run_id=run_id,
        )
    if status != "completed":
        reason = (projection.get("gate") or {}).get("reason") or (
            f"Harness Run {status or 'unknown'}"
        )
        return HarnessAnalysisResult(
            success=False,
            message=str(reason),
            debug_logs=state.get("debug_logs") or [],
            run_id=run_id,
        )
    report = next(
        (
            str((artifact.get("content") or {}).get("report_markdown") or "")
            for artifact in reversed(projection.get("artifacts") or [])
            if artifact.get("kind") == "recommendation_flow"
        ),
        None,
    )
    return HarnessAnalysisResult(
        success=True,
        message="分析完成",
        report=report or None,
        research_report=state.get("research_report"),
        game_matrix=state.get("game_matrix"),
        user_profile=state.get("user_profile"),
        debug_logs=state.get("debug_logs") or [],
        orchestration_trace=state.get("orchestration_trace") or [],
        orchestration_reward=state.get("orchestration_reward"),
        agent_messages=state.get("agent_messages") or [],
        deliberation_summaries=state.get("deliberation_summaries") or [],
        run_id=run_id,
    )


__all__ = ["HarnessAnalysisResult", "HarnessControlPlaneError", "run_analysis"]
