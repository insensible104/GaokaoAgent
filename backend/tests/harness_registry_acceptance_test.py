from datetime import datetime, timezone

import pytest

from pathfinder_harness.acceptance import accept_run
from pathfinder_harness.domain import (
    Claim,
    Decision,
    EventType,
    Evidence,
    Gate,
    GateStatus,
    ReplayResult,
    RunEvent,
    RunProjection,
    RunStatus,
)
from pathfinder_harness.scenario_registry import (
    EXPECTED_SCENARIO_IDS,
    build_production_registry,
)


def _event(run_id: str, sequence: int, event_type: EventType, payload: dict | None = None) -> RunEvent:
    return RunEvent(
        event_id=f"event-{sequence}",
        run_id=run_id,
        sequence=sequence,
        event_type=event_type,
        payload=payload or {},
        actor="fixture",
        timestamp=datetime(2026, 8, 6, tzinfo=timezone.utc),
        idempotency_key=f"fixture:{sequence}",
    )


def _normal_trace() -> tuple[RunProjection, list[RunEvent]]:
    run_id = "run-normal"
    evidence = Evidence(
        evidence_id="evidence-normal",
        source_id="official:fixture",
        source_version="2026-08-06",
        content="Official source fixture.",
        status="admitted",
        provenance="fixture",
    )
    claim = Claim(
        claim_id="claim-normal",
        text="This is a source-backed candidate opportunity.",
        evidence_refs=[evidence.evidence_id],
        confidence_boundary="candidate_opportunity_only",
        status="bound",
    )
    decision = Decision(decision_id="decision-normal", claim_refs=[claim.claim_id], gate_refs=["gate-normal"])
    gate = Gate(gate_id="gate-normal", status=GateStatus.PASS, reason="evidence and claim are bound")
    events = [
        _event(run_id, 1, EventType.RUN_CREATED, {"inputs": {"profile": {"score": 600}, "preferences": ["cs"], "target_year": 2026}}),
        _event(run_id, 2, EventType.RUN_CLAIMED),
        _event(run_id, 3, EventType.STAGE_STARTED),
        _event(run_id, 4, EventType.MODEL_DECISION),
        _event(run_id, 5, EventType.TOOL_CALLED),
        _event(run_id, 6, EventType.TOOL_SUCCEEDED),
        _event(run_id, 7, EventType.ARTIFACT_CREATED),
        _event(run_id, 8, EventType.EVIDENCE_ADMITTED, {"evidence": evidence.model_dump(mode="json")}),
        _event(run_id, 9, EventType.CLAIM_CREATED, {"claim": claim.model_dump(mode="json")}),
        _event(run_id, 10, EventType.DECISION_CREATED, {"decision": decision.model_dump(mode="json")}),
        _event(run_id, 11, EventType.GATE_DECIDED, {"gate": gate.model_dump(mode="json")}),
        _event(run_id, 12, EventType.RUN_COMPLETED),
    ]
    projection = RunProjection(
        run_id=run_id,
        case_id="case-normal",
        scenario_id="normal_recommendation_v1",
        status=RunStatus.COMPLETED,
        evidence=[evidence],
        claims=[claim],
        decision=decision,
        gate=gate,
    )
    return projection, events


def test_production_registry_registers_five_auditable_scenarios() -> None:
    registry = build_production_registry()

    assert {spec.scenario_id for spec in registry.all()} == set(EXPECTED_SCENARIO_IDS)
    assert len(registry.all()) == 5
    for spec in registry.all():
        assert spec.required_inputs
        assert spec.expected_events
        assert spec.terminal_status in RunStatus
        assert spec.claim_boundary

    with pytest.raises(KeyError, match="Unknown scenario"):
        registry.require("does-not-exist")


def test_acceptance_passes_a_complete_normal_recommendation_trace() -> None:
    projection, events = _normal_trace()
    spec = build_production_registry().require(projection.scenario_id)

    report = accept_run(
        spec,
        projection,
        events,
        inputs={"profile": {"score": 600}, "preferences": ["cs"], "target_year": 2026},
        replay=ReplayResult(
            run_id=projection.run_id,
            matches=True,
            persisted_fingerprint="same",
            replayed_fingerprint="same",
        ),
    )

    assert report.accepted is True
    assert report.missing_events == []
    assert report.terminal_status_matches is True
    assert report.claim_boundary_violations == []
    assert report.replay_mismatch is False


def test_acceptance_reports_missing_event_wrong_terminal_and_missing_inputs() -> None:
    projection, events = _normal_trace()
    spec = build_production_registry().require(projection.scenario_id)
    shortened = [event for event in events if event.event_type is not EventType.GATE_DECIDED]
    failed_projection = projection.model_copy(update={"status": RunStatus.FAILED})

    report = accept_run(spec, failed_projection, shortened, inputs={"profile": {"score": 600}}, replay=False)

    assert report.accepted is False
    assert "gate_decided" in report.missing_events
    assert report.terminal_status_matches is False
    assert set(report.missing_inputs) == {"preferences", "target_year"}
    assert report.replay_mismatch is True


def test_acceptance_reports_evidence_boundary_violation() -> None:
    projection, events = _normal_trace()
    claim = projection.claims[0].model_copy(
        update={
            "text": "This guarantees the 2026 admission outcome.",
            "confidence_boundary": "real_admission_outcome",
        }
    )
    unsafe_projection = projection.model_copy(update={"claims": [claim]})
    spec = build_production_registry().require(projection.scenario_id)

    report = accept_run(spec, unsafe_projection, events, inputs={"profile": {}, "preferences": [], "target_year": 2026}, replay=True)

    assert report.accepted is False
    assert report.claim_boundary_violations
    assert any("admission" in violation.lower() for violation in report.claim_boundary_violations)


def test_acceptance_reports_replay_mismatch_as_a_first_class_failure() -> None:
    projection, events = _normal_trace()
    spec = build_production_registry().require("replay_v1")
    replay_projection = projection.model_copy(update={"scenario_id": "replay_v1"})

    report = accept_run(
        spec,
        replay_projection,
        events,
        inputs={"profile": {}, "preferences": [], "target_year": 2026},
        replay=False,
    )

    assert report.accepted is False
    assert report.replay_mismatch is True
    assert report.replay_checked is True


def test_human_resume_acceptance_preserves_pause_response_resume_order() -> None:
    run_id = "run-human-resume"
    event_types = [
        EventType.RUN_CREATED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.HUMAN_REQUESTED,
        EventType.RUN_PAUSED,
        EventType.HUMAN_RESPONDED,
        EventType.RUN_RESUMED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.DECISION_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ]
    events = [_event(run_id, index, event_type) for index, event_type in enumerate(event_types, start=1)]
    projection = RunProjection(
        run_id=run_id,
        case_id="case-human-resume",
        scenario_id="human_resume_v1",
        status=RunStatus.COMPLETED,
    )
    spec = build_production_registry().require(projection.scenario_id)

    report = accept_run(
        spec,
        projection,
        events,
        inputs={"profile": {}, "preferences": [], "target_year": 2026},
    )

    assert report.accepted is True
    assert report.event_order_matches is True
