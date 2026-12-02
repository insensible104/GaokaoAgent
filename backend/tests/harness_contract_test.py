from datetime import datetime, timezone

import pytest

from pathfinder_harness.domain import (
    Artifact,
    Case,
    Claim,
    Decision,
    Evidence,
    Gate,
    GateStatus,
    HumanTask,
    Run,
    RunEvent,
    RunStatus,
    EventType,
)


def test_frozen_contract_objects_round_trip() -> None:
    case = Case(
        case_id="real_case_v0",
        scenario_id="real_case_v0",
        subject={"province": "Guangdong", "year": 2025},
        inputs={"source_text": "official source fixture"},
        constraints=[],
        privacy_class="internal",
        claim_boundary="candidate_opportunity_only",
    )
    run = Run.new(case_id=case.case_id, scenario_id=case.scenario_id)
    evidence = Evidence(
        evidence_id="ev-1",
        source_id="fixture:real_case_v0",
        source_version="v0",
        content="official source fixture",
        status="admitted",
    )
    claim = Claim(
        claim_id="claim-1",
        text="The fixture contains a usable source.",
        evidence_refs=[evidence.evidence_id],
        confidence_boundary="fixture_only",
    )
    decision = Decision(
        decision_id="decision-1",
        claim_refs=[claim.claim_id],
        gate_refs=["gate-1"],
        status="draft",
    )
    gate = Gate(gate_id="gate-1", status=GateStatus.PASS, reason="fixture complete")
    artifact = Artifact(
        artifact_id="artifact-1",
        run_id=run.run_id,
        kind="evidence_bundle",
        content={"evidence_id": evidence.evidence_id},
    )
    task = HumanTask(
        task_id="task-1",
        run_id=run.run_id,
        kind="evidence_needed",
        prompt="Provide evidence",
        status="open",
    )
    event = RunEvent(
        event_id="evt-1",
        run_id=run.run_id,
        sequence=1,
        event_type=EventType.RUN_CREATED,
        payload={"scenario_id": case.scenario_id},
        artifact_refs=[],
        actor="system",
        timestamp=datetime.now(timezone.utc),
        idempotency_key="run-created:1",
    )

    assert case.case_id == run.case_id
    assert run.status is RunStatus.PENDING
    assert gate.status is GateStatus.PASS
    assert task.status == "open"
    assert event.event_type is EventType.RUN_CREATED
    assert artifact.run_id == run.run_id
    assert decision.claim_refs == [claim.claim_id]


def test_run_state_machine_rejects_invalid_transition() -> None:
    run = Run.new(case_id="case-1", scenario_id="real_case_v0")
    with pytest.raises(ValueError, match="Invalid Run transition"):
        run.transition(RunStatus.COMPLETED)


def test_generated_evidence_cannot_be_admitted() -> None:
    with pytest.raises(ValueError, match="draft evidence"):
        Evidence(
            evidence_id="ev-draft",
            source_id="model",
            source_version="v0",
            content="model text",
            status="admitted",
            provenance="generated",
        )
