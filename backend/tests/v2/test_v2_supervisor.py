"""Offline contract tests for the V2 supervisor/executor boundary."""

from pathlib import Path

import pytest

from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.harness import AgentHarness, DeliveryBlockedError
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ConcessionProfile,
    EventType,
    EvidenceCard,
    EvidenceGap,
    MajorItem,
    RunStatus,
)
from gaokao_v2.core.supervisor import AdaptiveVoIPolicy, Decision, FixedBatchPolicy
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


class SevenUnits:
    """03 drops out on cost. Its replacement 06 has a language requirement."""

    province_name = "模拟省"

    def normalize_profile(self, profile):
        return profile

    def recall_units(self, profile, **kwargs):
        result = []
        for i, (rank24, rank25, seats, share) in enumerate(
            [
                (16500, 16800, 25, 0.9),
                (18900, 19100, 30, 0.9),
                (21800, 22200, 20, 1),
                (22200, 22600, 45, 1),
                (22400, 22800, 50, 0.95),
                (22600, 23000, 55, 0.95),
                (36000, 37000, 70, 0.8),
            ],
            1,
        ):
            uid = f"SM-9300{i}-201"
            favored = round(seats * share)
            majors = [
                MajorItem(
                    major_code=code,
                    major_name=name,
                    plan_quota=n,
                    historical_min_rank=rank25,
                    historical_year=2025,
                    is_target_match=code == "01",
                )
                for code, name, n in [("01", "计算机科学", favored), ("02", "应用数学", seats - favored)]
                if n
            ]
            gaps = []
            if i in (3, 6):
                gaps.append(
                    EvidenceGap(
                        gap_id=f"g{i}",
                        unit_id=uid,
                        category="charter_restriction",
                        severity="P0",
                        question="核实学费" if i == 3 else "核查单科限制",
                    )
                )
            result.append(
                AdmissionUnit(
                    unit_id=uid,
                    province=self.province_name,
                    subject_group="物理",
                    institution_code=f"9300{i}",
                    institution_name=f"模拟{i}",
                    unit_code="201",
                    target_year=2026,
                    plan_quota=seats,
                    school_tags=["985" if i < 7 else "211"],
                    majors=majors,
                    lineage_status="regime_break" if i == 3 else "official_same",
                    sector_tag={5: "engineering_sci", 6: "finance_law", 7: "engineering_sci"}.get(
                        i, "computing_ee"
                    ),
                    historical_cutoffs=[{"year": 2024, "rank": rank24}, {"year": 2025, "rank": rank25}],
                    annual_bucket_count=2,
                    official_observation_count=2,
                    data_status="PROVISIONAL" if i == 3 else "OFFICIAL",
                    evidence_gaps=gaps,
                )
            )
        return result


class Evidence:
    def __init__(self):
        self.calls = []

    def lookup_unit_evidence(self, unit_id, *args):
        self.calls.append(unit_id)
        i = int(unit_id.split("-")[1][-1])
        if i not in (3, 6):
            return []
        return [
            EvidenceCard(
                card_id=f"ev{i}",
                gap_id=f"g{i}",
                unit_id=unit_id,
                kind="hard_constraint",
                claim="年学费5万元" if i == 3 else "英语至少90分",
                source_title="章程",
                source_type="official_pdf",
                status="admitted",
                effect_payload={"tuition_annual": 50000}
                if i == 3
                else {"single_subject_requirements": {"英语": 90}},
            )
        ]

    def lookup_charter_rules(self, *args):
        return {}


def profile():
    return ConcessionProfile(
        province="模拟省",
        subject_group="物理",
        rank=18888,
        score=611,
        target_year=2026,
        max_choices=4,
        preferred_majors=["计算机"],
        max_annual_tuition=20000,
        subject_scores={"英语": 108},
        delivery_mode="counselor_signoff",
        as_of="2026-06-25T12:00:00Z",
    )


def build(tmp_path: Path, evidence, **kwargs):
    return AgentHarness(
        store=EventStore(tmp_path / "test.db"),
        province_adapter=SevenUnits(),
        quant_engine=QuantEngine(),
        evidence_connector=evidence,
        **kwargs,
    )


def test_default_preserves_original_batch_and_wait(tmp_path):
    ev = Evidence()
    h = build(tmp_path, ev)
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert ev.calls == ["SM-93004-201", "SM-93003-201", "SM-93007-201"]
    assert s.status == RunStatus.WAITING_EVIDENCE
    assert s.pending_wait.target_unit_ids == ["SM-93006-201"]
    assert [c.unit.unit_id for c in s.quant_result.choices] == [
        "SM-93004-201",
        "SM-93005-201",
        "SM-93006-201",
        "SM-93007-201",
    ]
    assert h.replay(s.run_id).verified
    events = h.store.load_events(s.run_id)
    assert sum(e.event_type == EventType.QUANT_COMPUTED for e in events) == 2
    assert sum(len(e.payload.get("calls", [])) for e in events) == 6


def test_replan_after_tuition_replaces_third_target(tmp_path):
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=AdaptiveVoIPolicy())
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert ev.calls == ["SM-93004-201", "SM-93003-201", "SM-93006-201"]
    assert s.status == RunStatus.WAITING_REVIEW
    assert not [g for g in s.quant_result.evidence_gaps if g.severity == "P0" and not g.resolved]
    assert not s.pending_intents and h.replay(s.run_id).verified
    events = h.store.load_events(s.run_id)
    assert sum(e.event_type == EventType.PLAN_AUDITED for e in events) == 1
    assert sum(e.event_type == EventType.QUANT_COMPUTED for e in events) == 3
    assert sum(len(e.payload.get("calls", [])) for e in events) == 6


@pytest.mark.parametrize(
    "proposal",
    [
        Decision("report"),
        Decision("repair"),
        Decision("research"),
        Decision("research", ("unknown",)),
        Decision("research", ("SM-93004-201", "SM-93004-201")),
        Decision("research", ("SM-93003-201", "SM-93004-201", "SM-93007-201")),
    ],
)
def test_invalid_action_fails_before_any_tool(tmp_path, proposal):
    class Invalid:
        name = "test_invalid"

        def decide(self, observation):
            return proposal

    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=Invalid(), research_budget=2)
    s = h.start_run(profile())
    assert s.status == RunStatus.FAILED and not ev.calls and not s.draft_report
    assert s.blocked_reasons[0].startswith("invalid_supervisor_decision:")
    assert h.replay(s.run_id).verified


@pytest.mark.parametrize("budget", [0, 2])
def test_exhaustion_and_strict_mode_survive_resume(tmp_path, budget):
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=AdaptiveVoIPolicy(), research_budget=budget)
    s = h.start_run(profile().model_copy(update={"rank": None}), require_evidence_resolution=True)
    assert s.status == RunStatus.WAITING_USER_INPUT
    # A fresh executor has no request-local policy, budget or strict flag.
    h = build(tmp_path, ev)
    s = h.resume(
        s.run_id,
        action="user_input",
        expected_version=s.version,
        wait_token=s.pending_wait.wait_token,
        payload={"rank": 18888},
    )
    assert len(ev.calls) == budget
    assert s.status == RunStatus.WAITING_EVIDENCE
    assert not s.draft_report and h.replay(s.run_id).verified
    if budget:
        assert s.pending_wait.target_unit_ids == ["SM-93006-201"]
    assert h.start_run(profile(), run_id=s.run_id).version == s.version
    assert len(ev.calls) == budget


@pytest.mark.parametrize("crash_point", ["intent", "outcome", "admitted", "replanned"])
def test_crash_does_not_reissue_completed_reads(tmp_path, monkeypatch, crash_point):
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=AdaptiveVoIPolicy())
    emit = h._emit

    def interrupt(rid, kind, payload, **kwargs):
        state = emit(rid, kind, payload, **kwargs)
        if (
            (crash_point == "intent" and kind == EventType.INTENT_RECORDED and "93003" in payload["intent_id"])
            or (crash_point == "outcome" and kind == EventType.OUTCOME_RECORDED and payload.get("cards"))
            or (crash_point == "admitted" and kind == EventType.EVIDENCE_RECORDED)
            or (crash_point == "replanned" and kind == EventType.QUANT_COMPUTED and state.evidence_cards)
        ):
            raise RuntimeError("interrupted")
        return state

    monkeypatch.setattr(h, "_emit", interrupt)
    with pytest.raises(RuntimeError, match="interrupted"):
        h.start_run(profile(), run_id="r", require_evidence_resolution=True)
    restarted = build(tmp_path, ev)
    s = restarted.recover_unsettled_intents("r")
    assert ev.calls == ["SM-93004-201", "SM-93003-201", "SM-93006-201"]
    assert s.status == RunStatus.WAITING_REVIEW
    assert not s.pending_intents and len(s.evidence_cards) == 2
    assert restarted.replay("r").verified
    assert restarted.recover_unsettled_intents("r").version == s.version


def test_policy_can_request_audit_early_but_not_override_hard_gates(tmp_path):
    class EarlyAudit:
        name = "early_audit"

        def decide(self, observation):
            return Decision("audit")

    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=EarlyAudit())
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert not ev.calls and s.status == RunStatus.WAITING_EVIDENCE
    assert not s.draft_report
    with pytest.raises(DeliveryBlockedError, match="cannot_signoff_before_review"):
        h.resume(s.run_id, action="counselor_signoff", expected_version=s.version, payload={})
    assert h.store.get_state(s.run_id).version == s.version


def test_custom_policy_gets_fresh_observations_and_cannot_bypass_human_review(tmp_path):
    class AuditOnly:
        name = "audit_no_repair"

        def __init__(self):
            self.observations = []

        def decide(self, observation):
            self.observations.append(observation)
            return Decision("audit" if "audit" in observation.allowed_actions else "report")

    policy = AuditOnly()
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=policy)
    s = h.start_run(profile(), enable_autonomous_repair=True)
    assert not ev.calls and s.status == RunStatus.WAITING_REVIEW
    assert s.audit_report.verdict == "PASS" and not s.repair_history
    assert [o.allowed_actions for o in policy.observations] == [("research", "audit"), ("repair", "report")]
    assert not hasattr(policy.observations[0], "profile")
    assert h.replay(s.run_id).verified and len(policy.observations) == 2


def test_http_policy_is_opt_in_and_whitelisted(tmp_path):
    from fastapi.testclient import TestClient

    from gaokao_v2.api.app import create_app

    client = TestClient(create_app(db_path=tmp_path / "test.db", province_adapter=SevenUnits(), load_env=False))
    body = {"profile": profile().model_dump(mode="json")}
    assert client.post("/api/runs", json=dict(body, supervisor_policy="arbitrary")).status_code == 422
    for extra, name in [({}, FixedBatchPolicy.name), ({"supervisor_policy": "adaptive_voi"}, "adaptive_voi")]:
        result = client.post("/api/runs", json={**body, **extra})
        assert result.status_code == 200
        events = EventStore(tmp_path / "test.db").load_events(result.json()["run_id"])
        assert events[0].payload["supervisor_policy"] == name


def test_same_attempt_cannot_research_the_same_unit_twice(tmp_path):
    class Repeater:
        name = "repeat"

        def decide(self, observation):
            return Decision("research", ("SM-93004-201",))

    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=Repeater())
    s = h.start_run(profile())
    assert s.status == RunStatus.FAILED and ev.calls == ["SM-93004-201"]


def test_fixed_batch_mid_read_recovery_retains_earlier_card(tmp_path, monkeypatch):
    ev = Evidence()
    h = build(tmp_path, ev)
    read = h.evidence_subagent.investigate_unit

    def crash_on_third(state, unit_id):
        if unit_id == "SM-93007-201":
            raise RuntimeError("before third lookup")
        return read(state, unit_id)

    monkeypatch.setattr(h.evidence_subagent, "investigate_unit", crash_on_third)
    with pytest.raises(RuntimeError, match="third lookup"):
        h.start_run(profile(), run_id="f", require_evidence_resolution=True)
    h = build(tmp_path, ev, supervisor_policy=AdaptiveVoIPolicy())
    s = h.recover_unsettled_intents("f")
    assert ev.calls == ["SM-93004-201", "SM-93003-201", "SM-93007-201"]
    assert [c.card_id for c in s.evidence_cards] == ["ev3"]
    assert s.pending_wait.target_unit_ids == ["SM-93006-201"]
    assert h.replay("f").verified and not s.pending_intents


def test_opt_in_repair_survives_wait_and_policy_rehydration(tmp_path):
    ev = Evidence()
    h = build(tmp_path, ev, supervisor_policy=AdaptiveVoIPolicy())
    s = h.start_run(
        profile().model_copy(update={"rank": None}),
        enable_autonomous_repair=True,
        max_repair_rounds=1,
        require_evidence_resolution=True,
    )
    h = build(tmp_path, ev)
    s = h.resume(
        s.run_id,
        action="user_input",
        expected_version=s.version,
        wait_token=s.pending_wait.wait_token,
        payload={"rank": 18888},
    )
    assert s.status == RunStatus.WAITING_REVIEW
    assert ev.calls == ["SM-93004-201", "SM-93003-201", "SM-93006-201"]
    assert all(rec.repair_round == 1 for rec in s.repair_history)
    draft = next(e for e in h.store.load_events(s.run_id) if e.event_type == EventType.DRAFT_COMMITTED)
    assert draft.payload["supervisor_action"] == "repair"


def test_repair_may_not_reintroduce_critical_gaps(tmp_path, monkeypatch):
    h = build(tmp_path, Evidence(), supervisor_policy=AdaptiveVoIPolicy())
    s = h.start_run(profile(), require_evidence_resolution=True)
    assert s.status == RunStatus.WAITING_REVIEW

    # Stress a replacement candidate with a fresh missing charter requirement.
    triggers = h._evaluate_triggers(s.quant_result, s.audit_report, None)
    triggers.update(triggered=True, reasons=["slip_risk_rate_high"])
    monkeypatch.setattr(h, "_evaluate_triggers", lambda *a: triggers)
    calculate = h._evaluate_quant

    def incomplete_candidate(**kwargs):
        result = calculate(**kwargs)
        result.evidence_gaps.append(
            EvidenceGap(
                gap_id="late",
                unit_id=result.choices[0].unit.unit_id,
                category="charter_restriction",
                severity="P0",
                question="核实单科限制",
            )
        )
        return result

    monkeypatch.setattr(h, "_evaluate_quant", incomplete_candidate)
    state, changed = h.run_autonomous_repair(s.run_id, max_repair_rounds=1)
    assert not changed and state.repair_history
    assert all(r.rejection_reason == "hard_invariant_failed" for r in state.repair_history)
    assert state.manifest.manifest_hash == s.manifest.manifest_hash
