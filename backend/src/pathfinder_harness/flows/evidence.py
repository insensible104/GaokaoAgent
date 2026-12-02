"""Evidence Flow contracts and policy.

The flow owns Harness-facing admission and claim-binding policy.  Providers and
the legacy Evidence Autopilot remain replaceable behind ``EvidenceFlowAdapter``.
In particular, an official-source provider can only produce a candidate; it
cannot create an admitted Harness ``Evidence`` object by itself.
"""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import Field

from ..domain import Claim, ContractModel, Evidence, Gate, GateStatus, HumanTask


class EvidenceFlowInput(ContractModel):
    """Immutable request snapshot for one Evidence Flow execution."""

    case_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    province: str = Field(min_length=1)
    school_name: str = Field(min_length=1)
    major_name: str = Field(min_length=1)
    target_year: int = Field(ge=2020, le=2100)
    enable_official_source_provider: bool = False
    enable_reviewed_evidence_ledger: bool = False
    reviewed_evidence_cards: list["ReviewedEvidenceCardInput"] = Field(default_factory=list)
    claim_boundary: str = "candidate_opportunity_only"


class EvidenceFlowTask(ContractModel):
    """Canonical Harness form of an Evidence Autopilot task."""

    task_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    title: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    priority: str = Field(min_length=1)
    query: str = Field(min_length=1)
    required_fields: list[str] = Field(default_factory=list)
    review_action: str = Field(min_length=1)


class EvidenceAttachmentInput(ContractModel):
    """Reference to an already stored reviewed-evidence attachment."""

    attachment_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    storage_ref: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    redaction_status: str = "pending"
    redaction_checklist: dict[str, Any] | None = None


class EvidenceReviewerInput(ContractModel):
    reviewer_id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    role: str = Field(min_length=1)


class ReviewedEvidenceCardInput(ContractModel):
    """Typed reviewed card accepted from the existing operator ledger seam."""

    task_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    status: str = "captured_candidate"
    source_title: str = ""
    source_url: str = ""
    source_type: str = "other"
    excerpt: str = ""
    captured_at: str = ""
    confidence: str = "low"
    review_action: str = ""
    attachments: list[EvidenceAttachmentInput] = Field(default_factory=list)
    redaction_status: str = "pending"
    reviewer_identity: EvidenceReviewerInput | None = None


class ProviderEvidenceCard(ContractModel):
    """Normalized result from an official-source provider.

    The ``provenance`` value is deliberately explicit so downstream code
    cannot confuse provider output with human-reviewed ledger evidence.
    """

    task_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    status: str = "captured_candidate"
    source_title: str = ""
    source_url: str = ""
    source_type: str = "other"
    excerpt: str = ""
    captured_at: str = ""
    confidence: str = "low"
    review_action: str = ""
    provenance: str = "official_source_provider"


class OfficialSourceCapture(ContractModel):
    """Provider output plus isolated warnings."""

    cards: list[ProviderEvidenceCard] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class EvidenceCandidate(ContractModel):
    """Candidate evidence before Harness admission."""

    candidate_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    source_title: str = ""
    source_url: str = ""
    source_type: str = "other"
    excerpt: str = ""
    captured_at: str = ""
    confidence: str = "low"
    review_action: str = ""
    provenance: str = Field(min_length=1)
    status: str = "candidate"
    attachments: list[EvidenceAttachmentInput] = Field(default_factory=list)
    redaction_status: str = "pending"
    reviewer_identity: EvidenceReviewerInput | None = None


class EvidenceAdmissionCheck(ContractModel):
    """Auditable result of the non-LLM admission policy."""

    task_id: str = Field(min_length=1)
    admissible: bool
    reasons: list[str] = Field(default_factory=list)
    provenance: str = Field(min_length=1)


class ReviewedEvidenceReceipt(ContractModel):
    """Receipt returned by the existing append-only reviewed ledger."""

    review_id: str = Field(min_length=1)
    case_id: str | None = None
    ledger_path: str = Field(min_length=1)
    recorded_at: str = Field(min_length=1)
    card: ReviewedEvidenceCardInput


class EvidenceFlowResult(ContractModel):
    """Complete typed result consumed later by Runtime/API projections."""

    case_id: str
    run_id: str
    outcome: str
    tasks: list[EvidenceFlowTask]
    candidate_evidence: list[EvidenceCandidate]
    admitted_evidence: list[Evidence]
    admission_checks: list[EvidenceAdmissionCheck]
    claims: list[Claim]
    gate: Gate
    human_task: HumanTask | None = None
    missing_p0_task_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    claim_boundary: str


class EvidenceFlowAdapter(Protocol):
    """Port for legacy Autopilot, fixtures, or a future native provider."""

    def generate_tasks(self, flow_input: EvidenceFlowInput) -> list[EvidenceFlowTask]: ...

    def capture_official_sources(self, flow_input: EvidenceFlowInput) -> OfficialSourceCapture: ...

    def lookup_reviewed_evidence(self, case_id: str) -> list[ReviewedEvidenceCardInput]: ...

    def submit_reviewed_evidence(
        self,
        flow_input: EvidenceFlowInput,
        card: ReviewedEvidenceCardInput,
        reviewer: str,
    ) -> ReviewedEvidenceReceipt: ...

    def validate_reviewed_evidence(
        self,
        card: ReviewedEvidenceCardInput,
    ) -> tuple[bool, list[str]]: ...


_HUMAN_CHANNELS = {"wechat_operator", "job_market_operator", "manual_review"}


class EvidenceFlow:
    """Run task generation, candidate normalization, admission, and binding."""

    def __init__(self, adapter: EvidenceFlowAdapter) -> None:
        self.adapter = adapter

    def lookup_reviewed_evidence(self, case_id: str) -> list[ReviewedEvidenceCardInput]:
        """Expose case-scoped lookup without introducing a second ledger."""
        return self.adapter.lookup_reviewed_evidence(case_id)

    def submit_reviewed_evidence(
        self,
        flow_input: EvidenceFlowInput,
        card: ReviewedEvidenceCardInput,
        reviewer: str,
    ) -> ReviewedEvidenceReceipt:
        """Append through the legacy ledger adapter and return its receipt."""
        return self.adapter.submit_reviewed_evidence(flow_input, card, reviewer)

    def run(self, flow_input: EvidenceFlowInput) -> EvidenceFlowResult:
        tasks = self.adapter.generate_tasks(flow_input)
        warnings: list[str] = []
        provider_candidates: list[EvidenceCandidate] = []
        if flow_input.enable_official_source_provider:
            capture = self.adapter.capture_official_sources(flow_input)
            warnings.extend(capture.warnings)
            provider_candidates = [self._provider_candidate(card) for card in capture.cards]

        reviewed_cards = list(flow_input.reviewed_evidence_cards)
        if flow_input.enable_reviewed_evidence_ledger:
            reviewed_cards.extend(self.adapter.lookup_reviewed_evidence(flow_input.case_id))

        # A reviewed card supersedes the provider candidate for the same task,
        # while the original provider result remains traceable in the adapter call.
        reviewed_candidates = [self._reviewed_candidate(card) for card in reviewed_cards]
        candidate_by_task = {candidate.task_id: candidate for candidate in provider_candidates}
        candidate_by_task.update({candidate.task_id: candidate for candidate in reviewed_candidates})
        candidates = [candidate_by_task[task.task_id] for task in tasks if task.task_id in candidate_by_task]

        task_by_id = {task.task_id: task for task in tasks}
        reviewed_by_task = {card.task_id: card for card in reviewed_cards}
        admission_checks: list[EvidenceAdmissionCheck] = []
        admitted_evidence: list[Evidence] = []
        claim_by_evidence_id: dict[str, str] = {}
        admitted_task_ids: set[str] = set()
        for candidate in candidates:
            check = self._check_admission(
                candidate,
                task_by_id[candidate.task_id],
                reviewed_by_task.get(candidate.task_id),
            )
            admission_checks.append(check)
            if not check.admissible:
                continue
            evidence = self._to_admitted_evidence(flow_input, candidate)
            admitted_evidence.append(evidence)
            claim_by_evidence_id[evidence.evidence_id] = candidate.claim
            admitted_task_ids.add(candidate.task_id)

        missing_p0_task_ids = [
            task.task_id
            for task in tasks
            if task.priority == "P0" and task.task_id not in admitted_task_ids
        ]
        claims = self._bind_claims(flow_input, admitted_evidence, claim_by_evidence_id)
        missing_tasks = [task_by_id[task_id] for task_id in missing_p0_task_ids]
        human_required = any(task.channel in _HUMAN_CHANNELS for task in missing_tasks)

        if not missing_p0_task_ids:
            outcome = "completed"
            gate = Gate(
                gate_id=f"gate_{flow_input.run_id}_evidence",
                status=GateStatus.PASS,
                reason="all P0 evidence tasks have admitted reviewed evidence",
            )
            human_task = None
            blocked_reasons: list[str] = []
        elif human_required:
            outcome = "human_required"
            reason = f"missing P0 evidence: {', '.join(missing_p0_task_ids)}"
            gate = Gate(
                gate_id=f"gate_{flow_input.run_id}_evidence",
                status=GateStatus.HUMAN_REVIEW,
                reason=reason,
            )
            human_task = HumanTask(
                task_id=f"task_{flow_input.run_id}_evidence",
                run_id=flow_input.run_id,
                kind="evidence_needed",
                prompt=(
                    "Provide reviewed source evidence for: "
                    + ", ".join(missing_p0_task_ids)
                ),
                required_fields=["source_title", "excerpt", "captured_at"],
            )
            blocked_reasons = []
        else:
            outcome = "blocked"
            reason = f"no admissible recovery path for P0 evidence: {', '.join(missing_p0_task_ids)}"
            gate = Gate(
                gate_id=f"gate_{flow_input.run_id}_evidence",
                status=GateStatus.BLOCKED,
                reason=reason,
            )
            human_task = None
            blocked_reasons = [reason]

        return EvidenceFlowResult(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            outcome=outcome,
            tasks=tasks,
            candidate_evidence=candidates,
            admitted_evidence=admitted_evidence,
            admission_checks=admission_checks,
            claims=claims,
            gate=gate,
            human_task=human_task,
            missing_p0_task_ids=missing_p0_task_ids,
            warnings=warnings,
            blocked_reasons=blocked_reasons,
            claim_boundary=flow_input.claim_boundary,
        )

    def _provider_candidate(self, card: ProviderEvidenceCard) -> EvidenceCandidate:
        return EvidenceCandidate(
            candidate_id=f"candidate_provider_{_safe_id(card.task_id)}",
            task_id=card.task_id,
            claim=card.claim,
            source_title=card.source_title,
            source_url=card.source_url,
            source_type=card.source_type,
            excerpt=card.excerpt,
            captured_at=card.captured_at,
            confidence=card.confidence,
            review_action=card.review_action,
            provenance="official_source_provider",
        )

    def _reviewed_candidate(self, card: ReviewedEvidenceCardInput) -> EvidenceCandidate:
        return EvidenceCandidate(
            candidate_id=f"candidate_reviewed_{_safe_id(card.task_id)}",
            task_id=card.task_id,
            claim=card.claim,
            source_title=card.source_title,
            source_url=card.source_url,
            source_type=card.source_type,
            excerpt=card.excerpt,
            captured_at=card.captured_at,
            confidence=card.confidence,
            review_action=card.review_action,
            provenance="reviewed_evidence_ledger",
            attachments=card.attachments,
            redaction_status=card.redaction_status,
            reviewer_identity=card.reviewer_identity,
        )

    def _check_admission(
        self,
        candidate: EvidenceCandidate,
        task: EvidenceFlowTask,
        reviewed_card: ReviewedEvidenceCardInput | None,
    ) -> EvidenceAdmissionCheck:
        if candidate.provenance != "reviewed_evidence_ledger":
            return EvidenceAdmissionCheck(
                task_id=candidate.task_id,
                admissible=False,
                reasons=["provider candidate requires human review before admission"],
                provenance=candidate.provenance,
            )

        reasons = []
        if candidate.claim != task.claim:
            reasons.append("reviewed claim does not match the generated task claim")
        if not candidate.source_title.strip():
            reasons.append("source_title is required")
        if not candidate.source_url.strip():
            reasons.append("source_url or operator review id is required")
        if not candidate.excerpt.strip():
            reasons.append("excerpt is required")
        if not candidate.captured_at.strip():
            reasons.append("captured_at is required")
        if not candidate.review_action.strip():
            reasons.append("review_action is required")
        if candidate.source_url.startswith("operator-review://"):
            if candidate.reviewer_identity is None:
                reasons.append("reviewer_identity is required for operator evidence")
            if candidate.redaction_status not in {"redacted", "not_required"}:
                reasons.append("operator evidence redaction must be complete")
            if not candidate.attachments:
                reasons.append("operator evidence requires an attachment")

        if not reasons and reviewed_card is not None:
            adapter_valid, adapter_reasons = self.adapter.validate_reviewed_evidence(reviewed_card)
            if not adapter_valid:
                reasons.extend(adapter_reasons)

        return EvidenceAdmissionCheck(
            task_id=candidate.task_id,
            admissible=not reasons,
            reasons=reasons,
            provenance=candidate.provenance,
        )

    def _to_admitted_evidence(
        self,
        flow_input: EvidenceFlowInput,
        candidate: EvidenceCandidate,
    ) -> Evidence:
        return Evidence(
            evidence_id=f"evidence_{flow_input.run_id}_{_safe_id(candidate.task_id)}",
            source_id=candidate.source_url,
            source_version=candidate.captured_at,
            content=candidate.excerpt,
            status="admitted",
            provenance="reviewed_evidence",
        )

    def _bind_claims(
        self,
        flow_input: EvidenceFlowInput,
        evidence: list[Evidence],
        claim_by_evidence_id: dict[str, str],
    ) -> list[Claim]:
        # Evidence IDs encode task IDs, so binding remains deterministic without
        # asking an LLM to infer which source supports which claim.
        claims: list[Claim] = []
        for item in evidence:
            task_id = item.evidence_id.rsplit("_", 1)[-1]
            claims.append(
                Claim(
                    claim_id=f"claim_{flow_input.run_id}_{task_id}",
                    text=claim_by_evidence_id[item.evidence_id],
                    evidence_refs=[item.evidence_id],
                    confidence_boundary=flow_input.claim_boundary,
                    status="bound",
                )
            )
        return claims


def _safe_id(value: str) -> str:
    return "".join(character if character.isalnum() else "-" for character in value).strip("-") or "item"
