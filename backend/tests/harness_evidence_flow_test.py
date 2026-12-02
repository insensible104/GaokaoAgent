from pathlib import Path
import sys
import types

import pytest

from pathfinder_harness.adapters.evidence import LegacyEvidenceAutopilotAdapter
from pathfinder_harness.domain import GateStatus
from pathfinder_harness.flows.evidence import (
    EvidenceFlow,
    EvidenceFlowInput,
    EvidenceFlowTask,
    OfficialSourceCapture,
    ProviderEvidenceCard,
    ReviewedEvidenceCardInput,
    ReviewedEvidenceReceipt,
)


def _input(*, case_id: str = "case-evidence", run_id: str = "run-evidence") -> EvidenceFlowInput:
    return EvidenceFlowInput(
        case_id=case_id,
        run_id=run_id,
        province="Guangdong",
        school_name="Example University",
        major_name="Intelligent Manufacturing",
        target_year=2026,
        enable_official_source_provider=True,
        enable_reviewed_evidence_ledger=False,
    )


def _task(
    task_id: str,
    *,
    claim: str = "official_admission",
    channel: str = "official_pdf",
    priority: str = "P0",
) -> EvidenceFlowTask:
    return EvidenceFlowTask(
        task_id=task_id,
        claim=claim,
        title=task_id,
        channel=channel,
        priority=priority,
        query=f"query:{task_id}",
        required_fields=["source_url", "excerpt", "captured_at"],
        review_action="review before use",
    )


class FakeEvidenceAdapter:
    def __init__(self, tasks: list[EvidenceFlowTask], capture: OfficialSourceCapture) -> None:
        self.tasks = tasks
        self.capture = capture
        self.lookup_calls: list[str] = []
        self.submitted: list[ReviewedEvidenceCardInput] = []
        self.validation_calls: list[str] = []

    def generate_tasks(self, flow_input: EvidenceFlowInput) -> list[EvidenceFlowTask]:
        return self.tasks

    def capture_official_sources(self, flow_input: EvidenceFlowInput) -> OfficialSourceCapture:
        return self.capture

    def lookup_reviewed_evidence(self, case_id: str) -> list[ReviewedEvidenceCardInput]:
        self.lookup_calls.append(case_id)
        return []

    def submit_reviewed_evidence(
        self,
        flow_input: EvidenceFlowInput,
        card: ReviewedEvidenceCardInput,
        reviewer: str,
    ) -> ReviewedEvidenceReceipt:
        self.submitted.append(card)
        return ReviewedEvidenceReceipt(
            review_id="review-fixture",
            case_id=flow_input.case_id,
            ledger_path="fixture-ledger",
            recorded_at="2026-08-03T00:00:00Z",
            card=card,
        )

    def validate_reviewed_evidence(
        self,
        card: ReviewedEvidenceCardInput,
    ) -> tuple[bool, list[str]]:
        self.validation_calls.append(card.task_id)
        if card.source_url and card.excerpt and card.captured_at:
            return True, []
        return False, ["source_url, excerpt, and captured_at are required"]


def _reviewed_card(task_id: str, *, claim: str = "official_admission") -> ReviewedEvidenceCardInput:
    return ReviewedEvidenceCardInput(
        task_id=task_id,
        claim=claim,
        status="captured_candidate",
        source_title="Reviewed official source",
        source_url="https://example.test/source",
        source_type="official",
        excerpt="A bounded source excerpt.",
        captured_at="2026-08-03",
        confidence="high",
        review_action="Use as official rule evidence only.",
    )


def test_provider_candidate_is_normalized_but_never_admitted() -> None:
    adapter = FakeEvidenceAdapter(
        [_task("official-plan-charter")],
        OfficialSourceCapture(
            cards=[
                ProviderEvidenceCard(
                    task_id="official-plan-charter",
                    claim="official_admission",
                    status="captured_candidate",
                    source_title="Provider candidate",
                    source_url="https://official.test/charter",
                    source_type="official",
                    excerpt="Candidate excerpt.",
                    captured_at="2026-08-03",
                    confidence="high",
                    review_action="Review before use.",
                )
            ],
            warnings=[],
        ),
    )

    result = EvidenceFlow(adapter).run(_input())

    assert result.outcome == "blocked"
    assert result.gate.status is GateStatus.BLOCKED
    assert result.admitted_evidence == []
    assert result.candidate_evidence[0].provenance == "official_source_provider"
    assert result.admission_checks[0].admissible is False
    assert "provider candidate" in " ".join(result.admission_checks[0].reasons)


def test_reviewed_evidence_is_admitted_and_claim_is_bound() -> None:
    task = _task("official-plan-charter")
    adapter = FakeEvidenceAdapter(
        [task],
        OfficialSourceCapture(cards=[], warnings=[]),
    )
    flow_input = _input()
    flow_input = flow_input.model_copy(
        update={
            "enable_official_source_provider": False,
            "reviewed_evidence_cards": [_reviewed_card(task.task_id)],
        }
    )

    result = EvidenceFlow(adapter).run(flow_input)

    assert result.outcome == "completed"
    assert result.gate.status is GateStatus.PASS
    assert len(result.admitted_evidence) == 1
    assert result.admitted_evidence[0].status == "admitted"
    assert result.claims[0].evidence_refs == [result.admitted_evidence[0].evidence_id]
    assert result.claims[0].confidence_boundary == "candidate_opportunity_only"
    assert adapter.validation_calls == [task.task_id]


def test_missing_operator_p0_is_human_required_and_ledger_is_case_scoped() -> None:
    operator_task = _task(
        "employment-market",
        claim="employment_market",
        channel="job_market_operator",
    )
    adapter = FakeEvidenceAdapter(
        [operator_task],
        OfficialSourceCapture(cards=[], warnings=["provider unavailable"]),
    )
    flow_input = _input()
    flow_input = flow_input.model_copy(
        update={
            "enable_reviewed_evidence_ledger": True,
        }
    )

    result = EvidenceFlow(adapter).run(flow_input)

    assert result.outcome == "human_required"
    assert result.gate.status is GateStatus.HUMAN_REVIEW
    assert result.human_task is not None
    assert result.human_task.required_fields == ["source_title", "excerpt", "captured_at"]
    assert adapter.lookup_calls == [flow_input.case_id]
    assert result.warnings == ["provider unavailable"]


def test_legacy_adapter_reuses_reviewed_ledger_and_provider_registry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # The legacy API imports the optional LangGraph/Tavily stack at module load.
    # Stub only that import seam so this adapter test remains fixture-only.
    deep_research = types.ModuleType("subgraphs.deep_research")
    deep_research.build_evidence_autopilot_research_topics = lambda **_: []
    subgraphs = types.ModuleType("subgraphs")
    subgraphs.__path__ = []
    monkeypatch.setitem(sys.modules, "subgraphs", subgraphs)
    monkeypatch.setitem(sys.modules, "subgraphs.deep_research", deep_research)

    import evidence_autopilot_api
    import official_source_provider

    adapter = LegacyEvidenceAutopilotAdapter(ledger_path=tmp_path / "reviewed.jsonl")

    class Response:
        tasks = [
            type(
                "Task",
                (),
                {
                    "taskId": "official-plan-charter",
                    "claim": "official_admission",
                    "title": "Charter",
                    "channel": "official_pdf",
                    "priority": "P0",
                    "query": "charter",
                    "requiredFields": ["source_url"],
                    "reviewAction": "review",
                },
            )()
        ]

    monkeypatch.setattr(
        evidence_autopilot_api,
        "build_evidence_autopilot_research_response",
        lambda request, **_: Response(),
    )
    monkeypatch.setattr(
        official_source_provider,
        "capture_official_source_evidence",
        lambda request, providers: official_source_provider.OfficialSourceCaptureResult(
            cards=[], warnings=["fixture provider warning"]
        ),
    )

    tasks = adapter.generate_tasks(_input())
    capture = adapter.capture_official_sources(_input())
    assert tasks[0].task_id == "official-plan-charter"
    assert capture.warnings == ["fixture provider warning"]

    card = _reviewed_card("official-plan-charter")
    receipt = adapter.submit_reviewed_evidence(_input(), card, "reviewer-1")
    loaded = adapter.lookup_reviewed_evidence("case-evidence")
    assert receipt.review_id
    assert loaded[0].task_id == card.task_id
    assert loaded[0].source_url == card.source_url
