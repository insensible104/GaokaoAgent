"""Controlled, offline comparisons of staged research plans on a changing slate."""

import json

import pytest
from test_v2_supervisor import Evidence, SevenUnits, build, profile

from gaokao_v2.core.schemas import EventType, ModelResponse, RunStatus
from gaokao_v2.core.supervisor import resolve_policy


class ScriptedPlanner:
    def __init__(self, *plans):
        self.plans = iter(plans)
        self.prompts = []

    def complete_json(self, *, prompt, schema_name, **kwargs):
        if schema_name != "supervisor_plan_v1":
            return ModelResponse(mode="fallback")
        self.prompts.append(json.loads(prompt))
        slots = next(self.plans)
        return ModelResponse(
            mode="llm",
            parsed={"action": "research" if slots else "audit", "slots": slots},
        )


def plans(h, run_id):
    return [e.payload for e in h.store.load_events(run_id) if e.event_type == EventType.SUPERVISOR_DECIDED]


@pytest.mark.parametrize(
    ("policy", "order", "unresolved"),
    [
        ("v2_fixed", [4, 3], 1),
        ("adaptive_voi", [4, 3], 1),
        ("critical_first", [3, 6], 0),
        ("llm_planner", [3, 6], 0),
    ],
)
def test_two_slots_for_tuition_then_new_language_requirement(tmp_path, policy, order, unresolved):
    ev = Evidence()
    model = ScriptedPlanner([2, 1], [2])
    h = build(
        tmp_path,
        ev,
        supervisor_policy=resolve_policy(policy, model_client=model),
        research_budget=2,
    )
    s = h.start_run(
        profile().model_copy(update={"notes": "secret note"}),
        require_evidence_resolution=True,
    )
    assert ev.calls == [f"SM-9300{i}-201" for i in order]
    assert s.status == (RunStatus.WAITING_EVIDENCE if unresolved else RunStatus.WAITING_REVIEW)
    assert sum(g.severity == "P0" and not g.resolved for g in s.quant_result.evidence_gaps) == unresolved
    assert sum(len(e.payload.get("calls", [])) for e in h.store.load_events(s.run_id)) == 4
    assert h.replay(s.run_id).verified
    if policy != "llm_planner":
        assert not model.prompts
        return
    first, second = model.prompts
    assert first["candidates"][1]["critical"]
    assert first["candidates"][1]["gaps"] == [["P0", "charter_restriction"]]
    assert second["previous_plan_slots"] == [1]
    assert second["candidates"][1]["new"] and second["candidates"][1]["critical"]
    assert second["remaining_budget"] == 1
    assert second["last_recomputed"] and second["last_target_removed"]
    assert not second["last_target_still_critical"]
    for sensitive in (
        "secret note",
        "18888",
        "SM-9300",
        "核实学费",
        "5万元",
        "英语",
        "计算机",
    ):
        assert sensitive not in json.dumps(model.prompts, ensure_ascii=False)
    trace = plans(h, s.run_id)
    assert [t["action"] for t in trace] == ["research", "research", "audit"]
    assert trace[0]["remaining_plan"] == ["SM-93004-201"]
    assert trace[1]["targets"] == ["SM-93006-201"]
    assert not any(t["fallback_reason"] for t in trace)


@pytest.mark.parametrize("policy", ["llm_planner", "llm_shadow"])
def test_model_has_a_real_choice_but_shadow_never_controls_dispatch(tmp_path, policy):
    model = ScriptedPlanner([2, 1, 3], [2, 1], [])
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=resolve_policy(policy, model_client=model))
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert s.status == RunStatus.WAITING_REVIEW and h.replay(s.run_id).verified
    assert len(model.prompts) == 3
    assert ev.calls == ["SM-93003-201", "SM-93006-201"] + (["SM-93004-201"] if policy == "llm_shadow" else [])
    step = plans(h, s.run_id)[2]
    assert step["model_queue"] == []
    assert step["action"] == ("research" if policy == "llm_shadow" else "audit")


def test_recovery_of_persisted_plan_before_dispatch(tmp_path, monkeypatch):
    model = ScriptedPlanner([2, 1], [2])
    ev = Evidence()
    h = build(
        tmp_path,
        ev,
        supervisor_policy=resolve_policy("llm_planner", model_client=model),
        research_budget=2,
    )
    original = h.store.append_event

    def crash(run_id, event_type, *args, **kwargs):
        result = original(run_id, event_type, *args, **kwargs)
        if event_type == EventType.SUPERVISOR_DECIDED:
            raise RuntimeError("interrupted")
        return result

    monkeypatch.setattr(h.store, "append_event", crash)
    with pytest.raises(RuntimeError, match="interrupted"):
        h.start_run(profile(), run_id="r", require_evidence_resolution=True)
    assert not ev.calls and len(model.prompts) == 1
    restarted = build(tmp_path, ev, model_client=model)
    s = restarted.recover_unsettled_intents("r")
    assert s.status == RunStatus.WAITING_REVIEW
    assert ev.calls == ["SM-93003-201", "SM-93006-201"]
    assert restarted.replay("r").verified and len(model.prompts) == 2
    assert not any(p["fallback_reason"] for p in plans(restarted, "r"))


def test_http_only_allows_observing_the_model(tmp_path):
    from fastapi.testclient import TestClient

    from gaokao_v2.api.app import create_app

    model = ScriptedPlanner([2], [], [])
    client = TestClient(
        create_app(
            db_path=tmp_path / "test.db",
            province_adapter=SevenUnits(),
            model_client=model,
            load_env=False,
        )
    )
    body = {
        "profile": profile().model_dump(mode="json"),
        "require_evidence_resolution": True,
    }
    assert client.post("/api/runs", json=dict(body, supervisor_policy="llm_planner")).status_code == 422
    result = client.post("/api/runs", json=dict(body, supervisor_policy="llm_shadow"))
    assert result.status_code == 200
    state = result.json()["state"]
    assert state["status"] == "WAITING_EVIDENCE" and not state["draft_report"]
    assert model.prompts


def test_duplicate_decision_writer_cannot_advance_to_audit(tmp_path, monkeypatch):
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=resolve_policy("critical_first"))
    original = h.store.append_event

    def lost_race(run_id, event_type, *args, **kwargs):
        event, state, created = original(run_id, event_type, *args, **kwargs)
        if event_type == EventType.SUPERVISOR_DECIDED:
            created = False
        return event, state, created

    monkeypatch.setattr(h.store, "append_event", lost_race)
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert s.status == RunStatus.RUNNING
    assert not ev.calls and not s.pending_wait and s.audit_report is None
    resumed = build(tmp_path, ev).recover_unsettled_intents(s.run_id)
    assert resumed.status == RunStatus.WAITING_REVIEW


def test_api_cannot_resume_an_offline_planner_in_a_shared_store(tmp_path):
    from fastapi.testclient import TestClient

    from gaokao_v2.api.app import create_app

    model = ScriptedPlanner([2], [2], [])
    h = build(tmp_path, Evidence(), supervisor_policy=resolve_policy("llm_planner", model_client=model))
    s = h.start_run(profile().model_copy(update={"rank": None}), run_id="offline")
    client = TestClient(
        create_app(
            db_path=tmp_path / "test.db", province_adapter=SevenUnits(), model_client=model, load_env=False
        )
    )
    body = {"profile": profile().model_dump(mode="json"), "run_id": s.run_id}
    assert client.post("/api/runs", json=body).status_code == 403
    result = client.post(
        "/api/runs/offline/resume",
        json={
            "action": "user_input",
            "expected_version": s.version,
            "payload": {"rank": 18888},
            "wait_token": s.pending_wait.wait_token,
        },
    )
    assert result.status_code == 403 and not model.prompts
    assert h.store.get_state(s.run_id).version == s.version


@pytest.mark.parametrize(("policy", "target"), [("llm_planner", 3), ("llm_shadow", 4)])
def test_compatible_json_client_can_choose_between_two_critical_units(tmp_path, monkeypatch, policy, target):
    import httpx

    from gaokao_v2.core.model_client import OpenAICompatibleModelClient
    from gaokao_v2.core.schemas import EvidenceGap

    class TwoCritical(SevenUnits):
        def recall_units(self, *args, **kwargs):
            units = super().recall_units(*args, **kwargs)
            units[3].evidence_gaps.append(
                EvidenceGap(
                    gap_id="g4",
                    unit_id=units[3].unit_id,
                    severity="P0",
                    category="regime_break",
                    question="核实变化",
                )
            )
            return units

    requests = []

    def answer(self, url, *, headers, json):
        requests.append(json)
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": '{"action":"research","slots":[2]}'}}]},
        )

    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")
    monkeypatch.setattr(httpx.Client, "post", answer)
    model = OpenAICompatibleModelClient(provider_override="openai", vcr_mode="off")
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=resolve_policy(policy, model_client=model), research_budget=1)
    h.province_adapter = TwoCritical()
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert s.status == RunStatus.WAITING_EVIDENCE and h.replay(s.run_id).verified
    assert len(requests) == 1 and requests[0]["response_format"] == {"type": "json_object"}
    options = json.loads(requests[0]["messages"][1]["content"])["candidates"]
    assert all(c["critical"] for c in options[:2])
    assert plans(h, s.run_id)[0]["model_queue"] == ["SM-93003-201"]
    assert ev.calls == [f"SM-9300{target}-201"]


def test_inconclusive_read_preserves_the_gap_and_never_repeats(tmp_path):
    class Inconclusive(Evidence):
        def lookup_unit_evidence(self, unit_id, *args):
            cards = super().lookup_unit_evidence(unit_id, *args)
            return [c.model_copy(update={"status": "candidate"}) for c in cards]

    ev = Inconclusive()
    model = ScriptedPlanner([2, 1], [])
    h = build(tmp_path, ev, supervisor_policy=resolve_policy("llm_planner", model_client=model))
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert s.status == RunStatus.WAITING_EVIDENCE and not s.draft_report
    assert ev.calls == ["SM-93003-201"] == s.pending_wait.target_unit_ids
    _, second = model.prompts
    assert second["last_target_still_critical"] and not second["last_recomputed"]
    assert not second["last_target_removed"]
    assert h.replay(s.run_id).verified


def test_invalid_model_plan_is_visible_in_events_without_logging_the_response(tmp_path):
    ev = Evidence()
    model = ScriptedPlanner(["forged-secret"])
    h = build(
        tmp_path, ev, supervisor_policy=resolve_policy("llm_planner", model_client=model), research_budget=1
    )
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert ev.calls == ["SM-93003-201"]
    trace = plans(h, s.run_id)
    assert trace[0]["model_queue"] is None and trace[0]["fallback_reason"] == "invalid_slot"
    assert "forged-secret" not in json.dumps(trace)
    assert h.replay(s.run_id).verified
