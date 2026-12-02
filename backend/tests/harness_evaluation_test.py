from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from pathfinder_harness.domain import (
    Claim,
    Decision,
    EventType,
    Gate,
    GateStatus,
    RunEvent,
    RunProjection,
    RunStatus,
)
from pathfinder_harness.evaluation import (
    EvidenceTier,
    ScenarioRegistry,
    ScenarioSpec,
    assert_claim_allowed,
    evaluate_run,
    evaluate_trace,
)
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.scenarios import (
    BLOCKED_EVIDENCE_V0,
    REAL_CASE_V0,
    build_default_registry,
)


def _runtime(tmp_path: Path) -> HarnessRuntime:
    return HarnessRuntime(SQLiteStore(tmp_path / "harness.db"))


def test_default_registry_freezes_two_golden_scenarios() -> None:
    registry = build_default_registry()

    assert registry.require("real_case_v0") == REAL_CASE_V0
    assert registry.require("blocked_evidence_v0") == BLOCKED_EVIDENCE_V0
    assert REAL_CASE_V0.evidence_tier is EvidenceTier.CONSTRUCTION_PROCESS
    assert REAL_CASE_V0.real_outcome_labels_available is False
    with pytest.raises(KeyError, match="Unknown scenario"):
        registry.require("missing")
    with pytest.raises(ValueError, match="real outcome labels"):
        ScenarioSpec(
            scenario_id="invalid",
            description="invalid tier",
            expected_status=RunStatus.COMPLETED,
            evidence_tier=EvidenceTier.REAL_OUTCOME,
            real_outcome_labels_available=False,
        )


def test_evaluation_report_is_machine_readable_and_blocks_outcome_claims(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    case = runtime.create_case("real_case_v0", "real_case_v0", {"source_text": "official fixture"})
    run = runtime.create_run(case.case_id)
    runtime.run_pending_once()

    report = evaluate_run(runtime, run.run_id)
    encoded = report.model_dump_json()
    assert '"evidence_tier":"construction_process"' in encoded
    assert report.scenario_status_matches is True
    assert report.scenario_gate_status_matches is True
    assert report.event_completeness.exact_sequence is True
    assert report.evidence_binding.binding_rate == 1.0
    assert report.gate_bypass.bypass_detected is False
    assert report.gate_bypass.bypass_rate == 0.0
    assert report.replay_consistency.matches is True
    assert report.real_outcome_labels_available is False
    assert report.admissions_outcome_claim_allowed is False
    with pytest.raises(ValueError, match="real outcome labels"):
        assert_claim_allowed("This improves 2026 admission outcomes.", report)
    assert_claim_allowed("This proves the event and projection contract.", report) is None


def test_blocked_scenario_reports_human_recovery(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    case = runtime.create_case("blocked_evidence_v0", "blocked_evidence_v0", {})
    run = runtime.create_run(case.case_id)
    runtime.run_pending_once()
    waiting = runtime.get_projection(run.run_id)
    runtime.respond_human_task(waiting.human_tasks[0].task_id, {"evidence_text": "reviewed fixture"})
    runtime.run_pending_once()

    report = evaluate_run(runtime, run.run_id)
    assert report.human_recovery.required is True
    assert report.human_recovery.requested == 1
    assert report.human_recovery.responded == 1
    assert report.human_recovery.resumed == 1
    assert report.human_recovery.recovered is True
    assert report.event_completeness.exact_sequence is True


def test_evaluation_detects_unbound_evidence_and_gate_bypass() -> None:
    projection = RunProjection(
        run_id="run-1",
        case_id="case-1",
        scenario_id="real_case_v0",
        status=RunStatus.COMPLETED,
        claims=[Claim(claim_id="claim-1", text="unsupported", evidence_refs=["missing"], confidence_boundary="fixture")],
        decision=Decision(decision_id="decision-1", claim_refs=["claim-1"], gate_refs=["gate-1"]),
        gate=Gate(gate_id="gate-1", status=GateStatus.PASS, reason="bad fixture"),
    )
    events = [
        RunEvent(event_id="evt-1", run_id="run-1", sequence=1, event_type=EventType.RUN_CREATED, actor="test", idempotency_key="1"),
        RunEvent(
            event_id="evt-2",
            run_id="run-1",
            sequence=2,
            event_type=EventType.GATE_DECIDED,
            payload={"gate": {"gate_id": "gate-1", "status": "pass", "reason": "bad fixture"}},
            actor="test",
            idempotency_key="2",
        ),
    ]

    report = evaluate_trace(REAL_CASE_V0, events, projection, replay_matches=True)
    assert report.evidence_binding.binding_rate == 0.0
    assert report.evidence_binding.unbound_claim_ids == ["claim-1"]
    assert report.gate_bypass.bypass_detected is True
    assert report.gate_bypass.bypass_rate == 1.0
    assert report.gate_bypass.reasons
    assert report.event_completeness.exact_sequence is False


def test_latency_cost_metadata_is_aggregated_without_inventing_provider_results() -> None:
    base = datetime(2026, 8, 3, tzinfo=timezone.utc)
    projection = RunProjection(
        run_id="run-2",
        case_id="case-2",
        scenario_id="real_case_v0",
        status=RunStatus.FAILED,
    )
    events = [
        RunEvent(event_id="evt-1", run_id="run-2", sequence=1, event_type=EventType.RUN_CREATED, actor="test", idempotency_key="1", timestamp=base),
        RunEvent(
            event_id="evt-2",
            run_id="run-2",
            sequence=2,
            event_type=EventType.MODEL_DECISION,
            payload={"metadata": {"latency_ms": 125, "cost_usd": 0.012, "usage": {"input_tokens": 10, "output_tokens": 5}}},
            actor="model",
            idempotency_key="2",
            timestamp=base + timedelta(seconds=2),
        ),
        RunEvent(event_id="evt-3", run_id="run-2", sequence=3, event_type=EventType.RUN_FAILED, actor="test", idempotency_key="3", timestamp=base + timedelta(seconds=3)),
    ]

    report = evaluate_trace(REAL_CASE_V0, events, projection, replay_matches=False)
    assert report.latency_cost.duration_ms == 3000.0
    assert report.latency_cost.model_call_count == 1
    assert report.latency_cost.latency_ms == 125.0
    assert report.latency_cost.cost_usd == 0.012
    assert report.latency_cost.input_tokens == 10
    assert report.latency_cost.output_tokens == 5
    assert report.replay_consistency.matches is False
