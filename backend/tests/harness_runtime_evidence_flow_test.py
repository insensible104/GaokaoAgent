from pathlib import Path

from pathfinder_harness.domain import (
    Claim,
    Evidence,
    EventType,
    Gate,
    GateStatus,
    HumanTask,
    RunStatus,
)
from pathfinder_harness.flows.evidence import (
    EvidenceAdmissionCheck,
    EvidenceCandidate,
    EvidenceFlowInput,
    EvidenceFlowResult,
    EvidenceFlowTask,
)
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


class FakeEvidenceFlow:
    def __init__(self, result: EvidenceFlowResult) -> None:
        self.result = result
        self.calls: list[EvidenceFlowInput] = []

    def run(self, flow_input: EvidenceFlowInput) -> EvidenceFlowResult:
        self.calls.append(flow_input)
        return self.result


def _task(task_id: str = "official-plan") -> EvidenceFlowTask:
    return EvidenceFlowTask(
        task_id=task_id,
        claim="official_admission_rule",
        title="Official admission rule",
        channel="official_pdf",
        priority="P0",
        query="official admission rule",
        required_fields=["source_url", "excerpt", "captured_at"],
        review_action="review before use",
    )


def _completed_result(run_id: str) -> EvidenceFlowResult:
    task = _task()
    evidence = Evidence(
        evidence_id=f"evidence_{run_id}_official-plan",
        source_id="reviewed:official-plan",
        source_version="2026-08-03",
        content="Reviewed official admission rule.",
        status="admitted",
        provenance="reviewed_ledger",
    )
    candidate = EvidenceCandidate(
        candidate_id=f"candidate_{run_id}_official-plan",
        task_id=task.task_id,
        claim=task.claim,
        source_title="Reviewed official source",
        source_url="https://example.test/official-plan",
        source_type="official",
        excerpt=evidence.content,
        captured_at="2026-08-03",
        confidence="high",
        review_action="reviewed",
        provenance="reviewed_ledger",
        status="candidate",
    )
    claim = Claim(
        claim_id=f"claim_{run_id}_official-plan",
        text="The reviewed official rule supports this candidate opportunity.",
        evidence_refs=[evidence.evidence_id],
        confidence_boundary="candidate_opportunity_only",
        status="admitted",
    )
    return EvidenceFlowResult(
        case_id="case-evidence-flow",
        run_id=run_id,
        outcome="completed",
        tasks=[task],
        candidate_evidence=[candidate],
        admitted_evidence=[evidence],
        admission_checks=[
            EvidenceAdmissionCheck(
                task_id=task.task_id,
                admissible=True,
                reasons=[],
                provenance="reviewed_ledger",
            )
        ],
        claims=[claim],
        gate=Gate(
            gate_id=f"gate_{run_id}_evidence",
            status=GateStatus.PASS,
            reason="all P0 evidence tasks have admitted reviewed evidence",
        ),
        claim_boundary="candidate_opportunity_only",
    )


def _human_required_result(run_id: str) -> EvidenceFlowResult:
    task = _task("employment-market")
    human_task = HumanTask(
        task_id=f"task_{run_id}_evidence",
        run_id=run_id,
        kind="evidence_needed",
        prompt="Provide reviewed source evidence for: employment-market",
        required_fields=["source_title", "excerpt", "captured_at"],
    )
    return EvidenceFlowResult(
        case_id="case-evidence-flow",
        run_id=run_id,
        outcome="human_required",
        tasks=[task],
        candidate_evidence=[],
        admitted_evidence=[],
        admission_checks=[],
        claims=[],
        gate=Gate(
            gate_id=f"gate_{run_id}_evidence",
            status=GateStatus.HUMAN_REVIEW,
            reason="missing P0 evidence: employment-market",
        ),
        human_task=human_task,
        missing_p0_task_ids=[task.task_id],
        claim_boundary="candidate_opportunity_only",
    )


def _blocked_result(run_id: str) -> EvidenceFlowResult:
    task = _task("official-plan")
    reason = "no admissible recovery path for P0 evidence: official-plan"
    return EvidenceFlowResult(
        case_id="case-evidence-flow",
        run_id=run_id,
        outcome="blocked",
        tasks=[task],
        candidate_evidence=[],
        admitted_evidence=[],
        admission_checks=[],
        claims=[],
        gate=Gate(
            gate_id=f"gate_{run_id}_evidence",
            status=GateStatus.BLOCKED,
            reason=reason,
        ),
        missing_p0_task_ids=[task.task_id],
        blocked_reasons=[reason],
        claim_boundary="candidate_opportunity_only",
    )


def _runtime_with_flow(tmp_path: Path, result_factory) -> tuple[HarnessRuntime, object, FakeEvidenceFlow]:
    runtime = HarnessRuntime(SQLiteStore(tmp_path / "harness.db"), worker_id="evidence-flow-test")
    case = runtime.create_case(
        case_id="case-evidence-flow",
        scenario_id="evidence_flow_v1",
        inputs={
            "province": "Guangdong",
            "school_name": "Example University",
            "major_name": "Intelligent Manufacturing",
            "target_year": 2026,
        },
    )
    run = runtime.create_run(case.case_id)
    flow = FakeEvidenceFlow(result_factory(run.run_id))
    # Install the intended dependency-injection seam without changing production code.
    runtime.evidence_flow = flow
    return runtime, run, flow


def test_completed_evidence_flow_is_projected_and_replayable(tmp_path: Path) -> None:
    runtime, run, flow = _runtime_with_flow(tmp_path, _completed_result)

    completed = runtime.run_pending_once()

    assert flow.calls, "HarnessRuntime must invoke the injected EvidenceFlow"
    assert flow.calls[0].run_id == run.run_id
    assert completed is not None
    assert completed.status is RunStatus.COMPLETED

    events = runtime.list_events(run.run_id)
    event_types = [event.event_type for event in events]
    for event_type in (
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ):
        assert event_type in event_types
    assert event_types.index(EventType.EVIDENCE_ADMITTED) < event_types.index(EventType.RUN_COMPLETED)

    projection = runtime.get_projection(run.run_id)
    assert projection.status is RunStatus.COMPLETED
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.PASS
    assert projection.evidence
    assert projection.claims
    assert projection.artifacts
    assert projection.artifacts[0].kind == "evidence_flow"
    assert projection.artifacts[0].content["outcome"] == "completed"

    replay = runtime.replay(run.run_id)
    assert replay.matches
    assert replay.persisted_fingerprint == replay.replayed_fingerprint


def test_human_required_evidence_flow_creates_task_and_waits(tmp_path: Path) -> None:
    runtime, run, flow = _runtime_with_flow(tmp_path, _human_required_result)

    waiting = runtime.run_pending_once()

    assert flow.calls
    assert waiting is not None
    assert waiting.status is RunStatus.WAITING_HUMAN
    projection = runtime.get_projection(run.run_id)
    assert projection.status is RunStatus.WAITING_HUMAN
    assert len(projection.human_tasks) == 1
    assert projection.human_tasks[0].task_id == f"task_{run.run_id}_evidence"
    assert projection.human_tasks[0].required_fields == ["source_title", "excerpt", "captured_at"]
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.HUMAN_REVIEW


def test_human_response_is_forwarded_to_the_next_evidence_flow_attempt(tmp_path: Path) -> None:
    runtime, run, flow = _runtime_with_flow(tmp_path, _human_required_result)

    waiting = runtime.run_pending_once()
    task = runtime.get_projection(run.run_id).human_tasks[0]
    runtime.respond_human_task(
        task.task_id,
        {
            "task_id": "employment-market",
            "source_title": "Reviewed market source",
            "source_url": "https://example.test/market",
            "excerpt": "A bounded reviewed excerpt.",
            "captured_at": "2026-08-03",
            "review_action": "reviewed",
        },
    )
    resumed = runtime.run_pending_once()

    assert waiting is not None and resumed is not None
    assert len(flow.calls) == 2
    assert flow.calls[1].reviewed_evidence_cards[0].task_id == "employment-market"
    assert flow.calls[1].reviewed_evidence_cards[0].excerpt == "A bounded reviewed excerpt."


def test_blocked_evidence_flow_enters_blocked_with_blocked_gate(tmp_path: Path) -> None:
    runtime, run, flow = _runtime_with_flow(tmp_path, _blocked_result)

    blocked = runtime.run_pending_once()

    assert flow.calls
    assert blocked is not None
    assert blocked.status is RunStatus.BLOCKED
    projection = runtime.get_projection(run.run_id)
    assert projection.status is RunStatus.BLOCKED
    assert projection.gate is not None
    assert projection.gate.status is GateStatus.BLOCKED
    assert projection.gate.reason == "no admissible recovery path for P0 evidence: official-plan"
    assert EventType.GATE_DECIDED in [event.event_type for event in runtime.list_events(run.run_id)]
    assert EventType.RUN_COMPLETED not in [event.event_type for event in runtime.list_events(run.run_id)]
