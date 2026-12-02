"""Rejected quantitative evidence must not become a successful research report."""
import asyncio
from types import SimpleNamespace

import pytest
from starlette.requests import Request

from agents.report_agent import report_agent_node
from agents.critic_agent_enhanced import critic_agent_node
from models.audit_result import AuditResult, AuditStatus
from models.intent import LoopType
from rl.supervisor_policy import HeuristicSupervisorPolicy


def blocked_state(loop=LoopType.SLOW):
    return {
        "quantitative_blocker": {
            "code": "history_not_admitted",
            "target_year": 2025,
            "as_of": "2025-06-01T00:00:00+08:00",
            "reasons": ["fixture-school-205: rank_proxy_only"],
        },
        "messages": [], "debug_logs": [], "loop_history": ["slow"],
        "active_loop": loop, "retry_count": 0,
        "user_profile": None, "game_matrix": None,
        "research_report": "# Research retained for source checking only",
        "report_draft": None,
        "audit_result": AuditResult(status=AuditStatus.PASS),
    }


def test_report_cannot_wrap_research_after_quantitative_rejection():
    state = blocked_state()
    state["report_draft"] = object()
    result = report_agent_node(state)
    assert result["report_draft"] is None
    assert result["audit_result"].is_approved is False
    assert result["quantitative_blocker"] == state["quantitative_blocker"]


@pytest.mark.parametrize("failure,expected_code", [
    ("profile", "missing_profile"), ("rank", "invalid_rank"),
    ("engine", "engine_initialization_failed"),
])
def test_game_early_failures_invalidate_old_results(failure, expected_code, monkeypatch):
    from agents import game_agent
    from models.user_profile import UserProfile

    state = blocked_state()
    state.pop("quantitative_blocker")
    state["report_draft"] = object()
    state["game_matrix"] = object()
    state["human_approved"] = True
    if failure != "profile":
        state["user_profile"] = UserProfile(score=550, rank=None if failure == "rank" else 50000,
                                           subject_group="物理")
    def fail_engine(**kwargs):
        raise ValueError("fixture engine initialization failure")
    monkeypatch.setattr(game_agent, "GaokaoQuantEngine", fail_engine)
    result = game_agent.game_agent_node(state)
    assert result["quantitative_blocker"]["code"] == expected_code
    assert result["game_matrix"] is None
    assert result["report_draft"] is None
    assert result["human_approved"] is False
    assert result["audit_result"].is_approved is False


@pytest.mark.parametrize("stage", ["decide_after_game", "decide_after_critic"])
def test_rejection_stops_research_retry_and_stale_approval(stage, monkeypatch):
    for flag in ("ENABLE_LEARNED_SUPERVISOR_POLICY", "ENABLE_LLM_SUPERVISOR_POLICY",
                 "ENABLE_REWARD_MODEL_SUPERVISOR"):
        monkeypatch.setenv(flag, "0")
    decision = getattr(HeuristicSupervisorPolicy(), stage)(blocked_state())
    assert decision.selected_action == "END"
    assert decision.candidate_actions == ["END"]


def test_learned_routing_never_runs_for_rejected_evidence(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("learned routing was consulted for a deterministic rejection")
    policy = HeuristicSupervisorPolicy()
    monkeypatch.setattr(policy, "_decision", forbidden)
    assert policy.decide_after_game(blocked_state()).selected_action == "END"
    assert policy.decide_after_critic(blocked_state()).selected_action == "END"


def test_rejected_episode_cannot_reward_research_or_stale_plan(tmp_path):
    import json
    from rl.supervisor_policy import compute_episode_summary, persist_trace

    state = blocked_state()
    state["game_matrix"] = SimpleNamespace(volunteer_plan=SimpleNamespace(
        expected_admission_prob=0.99, expected_first_hit_utility=1.0,
        expected_tail_risk=0.0, expected_plan_value=1.0, choices=[],
    ))
    summary = compute_episode_summary(state)
    assert summary.success is False
    assert summary.approved is False
    assert summary.reward_components["has_result"] < 0
    assert "expected_admission" not in summary.reward_components
    trace_file = persist_trace(session_id="blocked-fixture", state=state,
                               output_path=str(tmp_path / "trace.jsonl"))
    trace = json.loads(trace_file.read_text(encoding="utf-8"))
    assert trace["quantitative_blocker"] == state["quantitative_blocker"]
    assert trace["summary"]["success"] is False


@pytest.mark.parametrize("loop", [None, LoopType.SLOW, LoopType.FAST])
def test_critic_cannot_approve_rejected_quantitative_run(loop, monkeypatch):
    import agents.critic_agent_enhanced as critic
    monkeypatch.setattr(critic, "evaluate_execution_steps", lambda *a: [])
    monkeypatch.setattr(critic, "audit_slow_loop", lambda *a: AuditResult())
    monkeypatch.setattr(critic, "_apply_optional_llm_critic", lambda **kw: (AuditResult(), {}))
    result = critic_agent_node(blocked_state(loop))
    assert not result["audit_result"].is_approved
    assert result["report_draft"] is None


@pytest.mark.parametrize("loop", [None, LoopType.SLOW, LoopType.FAST])
def test_api_rejection_overrides_research_and_stale_artifacts(loop, monkeypatch):
    import main
    import rl.supervisor_policy as policy

    state = blocked_state(loop)
    state["report_draft"] = SimpleNamespace(full_markdown="stale recommendation")
    state["game_matrix"] = {"stale": True}
    monkeypatch.setenv("PATHFINDER_HARNESS_CONTROL_PLANE", "0")
    monkeypatch.setattr(main, "supervisor_graph", SimpleNamespace(invoke=lambda *a, **k: state))
    monkeypatch.setattr(main.rate_limiter, "is_allowed", lambda *a: (True, 100))
    monkeypatch.setattr(main.audit_logger, "log_request", lambda **k: None)
    monkeypatch.setattr(main.audit_logger, "log_analysis", lambda **k: None)
    monkeypatch.setattr(policy, "persist_trace", lambda **k: None)
    request = Request({"type": "http", "method": "POST", "path": "/api/analyze",
                       "headers": [], "client": ("127.0.0.1", 1234),
                       "server": ("localhost", 80), "scheme": "http"})
    result = asyncio.run(main.analyze_application(main.QueryRequest(message="规划志愿"), request))
    assert result.success is False
    assert result.report is None
    assert result.game_matrix is None
    assert result.quantitative_blocker == state["quantitative_blocker"]
    assert result.research_report == state["research_report"]


def test_pure_research_is_still_available_without_quantitative_failure():
    state = blocked_state()
    state.pop("quantitative_blocker")
    result = report_agent_node(state)
    assert result["report_draft"] is not None
    assert result["agent_messages"][0].metadata["report_mode"] == "research_only"


def test_api_control_plane_preserves_quantitative_rejection(monkeypatch):
    import main
    from harness_control_plane_client import HarnessAnalysisResult

    async def rejected(_):
        return HarnessAnalysisResult(success=False, message="rejected",
            research_report="sources only",
            quantitative_blocker=blocked_state()["quantitative_blocker"])
    monkeypatch.setenv("PATHFINDER_HARNESS_CONTROL_PLANE", "1")
    monkeypatch.setattr(main, "run_harness_analysis", rejected)
    monkeypatch.setattr(main.rate_limiter, "is_allowed", lambda *a: (True, 100))
    monkeypatch.setattr(main.audit_logger, "log_request", lambda **k: None)
    monkeypatch.setattr(main.audit_logger, "log_analysis", lambda **k: None)
    request = Request({"type": "http", "method": "POST", "path": "/api/analyze",
                       "headers": [], "client": ("127.0.0.1", 1234)})
    result = asyncio.run(main.analyze_application(main.QueryRequest(message="规划志愿"), request))
    assert result.success is False
    assert result.report is None
    assert result.game_matrix is None
    assert result.quantitative_blocker == blocked_state()["quantitative_blocker"]
    assert result.research_report == "sources only"


def test_rejection_survives_langgraph_state_transport():
    from langgraph.graph import END, START, StateGraph
    from models.state import SupervisorState

    builder = StateGraph(SupervisorState)
    builder.add_node("report", report_agent_node)
    builder.add_edge(START, "report")
    builder.add_edge("report", END)
    result = builder.compile().invoke(blocked_state())
    assert result.get("quantitative_blocker") == blocked_state()["quantitative_blocker"]
    assert result["report_draft"] is None
