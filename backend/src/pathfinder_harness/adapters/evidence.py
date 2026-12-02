"""Legacy Evidence Autopilot adapter for the Harness Evidence Flow."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..flows.evidence import (
    EvidenceAttachmentInput,
    EvidenceFlowInput,
    EvidenceFlowTask,
    EvidenceReviewerInput,
    OfficialSourceCapture,
    ProviderEvidenceCard,
    ReviewedEvidenceCardInput,
    ReviewedEvidenceReceipt,
)


class LegacyEvidenceAutopilotAdapter:
    """Call the existing Autopilot API and ledger without creating new storage."""

    def __init__(
        self,
        *,
        ledger_path: Path | None = None,
        attachment_root: Path | None = None,
        official_providers: list[Any] | None = None,
    ) -> None:
        self.ledger_path = ledger_path or _default_ledger_path()
        self.attachment_root = attachment_root or _default_attachment_root()
        self.official_providers = official_providers

    def generate_tasks(self, flow_input: EvidenceFlowInput) -> list[EvidenceFlowTask]:
        from evidence_autopilot_api import (
            EvidenceAutopilotResearchRequest,
            build_evidence_autopilot_research_response,
        )

        response = build_evidence_autopilot_research_response(
            EvidenceAutopilotResearchRequest(
                province=flow_input.province,
                schoolName=flow_input.school_name,
                majorName=flow_input.major_name,
                targetYear=flow_input.target_year,
                caseId=flow_input.case_id,
                enableOfficialSourceProvider=False,
                enableReviewedEvidenceLedger=False,
            )
        )
        return [_task_from_legacy(task) for task in response.tasks]

    def capture_official_sources(self, flow_input: EvidenceFlowInput) -> OfficialSourceCapture:
        from evidence_autopilot_api import EvidenceAutopilotResearchRequest
        from official_source_provider import (
            ScutOfficialAdmissionPlanProvider,
            ScutOfficialAdmissionScoreProvider,
            ScutOfficialMajorProfileProvider,
            capture_official_source_evidence,
        )

        providers = self.official_providers
        if providers is None:
            providers = [
                ScutOfficialAdmissionPlanProvider(),
                ScutOfficialAdmissionScoreProvider(),
                ScutOfficialMajorProfileProvider(),
            ]
        result = capture_official_source_evidence(
            EvidenceAutopilotResearchRequest(
                province=flow_input.province,
                schoolName=flow_input.school_name,
                majorName=flow_input.major_name,
                targetYear=flow_input.target_year,
                caseId=flow_input.case_id,
                enableOfficialSourceProvider=True,
                enableReviewedEvidenceLedger=False,
            ),
            providers,
        )
        return OfficialSourceCapture(
            cards=[_provider_card_from_legacy(card) for card in result.cards],
            warnings=list(result.warnings),
        )

    def lookup_reviewed_evidence(self, case_id: str) -> list[ReviewedEvidenceCardInput]:
        from reviewed_evidence_store import load_reviewed_evidence_cards

        return [
            _reviewed_card_from_legacy(card)
            for card in load_reviewed_evidence_cards(
                ledger_path=self.ledger_path,
                case_id=case_id,
            )
        ]

    def submit_reviewed_evidence(
        self,
        flow_input: EvidenceFlowInput,
        card: ReviewedEvidenceCardInput,
        reviewer: str,
    ) -> ReviewedEvidenceReceipt:
        from reviewed_evidence_store import append_reviewed_evidence_record

        # The legacy ledger assigns ``operator-review://<reviewId>`` when an
        # operator card has no public URL. Validate that path before append,
        # while still letting the ledger generate the authoritative review ID.
        validation_card = card
        if not card.source_url.strip():
            validation_card = card.model_copy(update={"source_url": "operator-review://pending"})
        valid, reasons = self.validate_reviewed_evidence(validation_card)
        if not valid:
            raise ValueError("reviewed evidence is not admissible: " + "; ".join(reasons))
        record = append_reviewed_evidence_record(
            ledger_path=self.ledger_path,
            target_label=(
                f"{flow_input.province} {flow_input.target_year} "
                f"{flow_input.school_name} {flow_input.major_name}"
            ),
            card=_legacy_reviewed_card(card),
            reviewer=reviewer,
            case_id=flow_input.case_id,
        )
        return ReviewedEvidenceReceipt(
            review_id=record.reviewId,
            case_id=record.caseId,
            ledger_path=record.ledgerPath,
            recorded_at=record.recordedAt,
            card=_reviewed_card_from_legacy(record.reviewedEvidenceCard),
        )

    def validate_reviewed_evidence(
        self,
        card: ReviewedEvidenceCardInput,
    ) -> tuple[bool, list[str]]:
        reasons = []
        for field_name, value in (
            ("source_title", card.source_title),
            ("excerpt", card.excerpt),
            ("captured_at", card.captured_at),
            ("review_action", card.review_action),
        ):
            if not value.strip():
                reasons.append(f"{field_name} is required")
        operator_evidence = not card.source_url.strip() or card.source_url.startswith("operator-review://")
        if not operator_evidence and not card.source_url.strip():
            reasons.append("source_url or operator review controls are required")
        if operator_evidence:
            if card.reviewer_identity is None:
                reasons.append("reviewer_identity is required for operator evidence")
            if card.redaction_status not in {"redacted", "not_required"}:
                reasons.append("operator evidence redaction must be complete")
            if not card.attachments:
                reasons.append("operator evidence requires an attachment")
            else:
                from reviewed_evidence_attachment_store import validate_reviewed_evidence_attachment

                for attachment in card.attachments:
                    try:
                        validate_reviewed_evidence_attachment(
                            storage_root=self.attachment_root,
                            attachment=_legacy_attachment(attachment),
                        )
                    except ValueError as exc:
                        reasons.append(str(exc))
        return not reasons, reasons


def _default_ledger_path() -> Path:
    configured = os.getenv("EVIDENCE_AUTOPILOT_REVIEWED_LEDGER", "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "logs" / "evidence_autopilot" / "reviewed_evidence.jsonl"


def _default_attachment_root() -> Path:
    configured = os.getenv("EVIDENCE_AUTOPILOT_ATTACHMENT_DIR", "").strip()
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "logs" / "evidence_autopilot" / "attachments"


def _task_from_legacy(task: Any) -> EvidenceFlowTask:
    return EvidenceFlowTask(
        task_id=_value(task, "taskId"),
        claim=_value(task, "claim"),
        title=_value(task, "title"),
        channel=_value(task, "channel"),
        priority=_value(task, "priority"),
        query=_value(task, "query"),
        required_fields=list(_value(task, "requiredFields")),
        review_action=_value(task, "reviewAction"),
    )


def _provider_card_from_legacy(card: Any) -> ProviderEvidenceCard:
    return ProviderEvidenceCard(
        task_id=_value(card, "taskId"),
        claim=_value(card, "claim"),
        status=_value(card, "status"),
        source_title=_value(card, "sourceTitle"),
        source_url=_value(card, "sourceUrl"),
        source_type=_value(card, "sourceType"),
        excerpt=_value(card, "excerpt"),
        captured_at=_value(card, "capturedAt"),
        confidence=_value(card, "confidence"),
        review_action=_value(card, "reviewAction"),
    )


def _reviewed_card_from_legacy(card: Any) -> ReviewedEvidenceCardInput:
    reviewer = _value(card, "reviewerIdentity", None)
    attachments = _value(card, "attachments", [])
    return ReviewedEvidenceCardInput(
        task_id=_value(card, "taskId"),
        claim=_value(card, "claim"),
        status=_value(card, "status"),
        source_title=_value(card, "sourceTitle"),
        source_url=_value(card, "sourceUrl"),
        source_type=_value(card, "sourceType"),
        excerpt=_value(card, "excerpt"),
        captured_at=_value(card, "capturedAt"),
        confidence=_value(card, "confidence"),
        review_action=_value(card, "reviewAction"),
        attachments=[_attachment_from_legacy(item) for item in attachments],
        redaction_status=_value(card, "redactionStatus", "pending"),
        reviewer_identity=(
            EvidenceReviewerInput(
                reviewer_id=_value(reviewer, "reviewerId"),
                display_name=_value(reviewer, "displayName"),
                role=_value(reviewer, "role"),
            )
            if reviewer is not None
            else None
        ),
    )


def _legacy_reviewed_card(card: ReviewedEvidenceCardInput) -> Any:
    from evidence_autopilot_api import ReviewedEvidenceCard

    return ReviewedEvidenceCard(
        taskId=card.task_id,
        claim=card.claim,
        status=card.status,
        sourceTitle=card.source_title,
        sourceUrl=card.source_url,
        sourceType=card.source_type,
        excerpt=card.excerpt,
        capturedAt=card.captured_at,
        confidence=card.confidence,
        reviewAction=card.review_action,
        attachments=[_legacy_attachment(item) for item in card.attachments],
        redactionStatus=card.redaction_status,
        reviewerIdentity=(
            {
                "reviewerId": card.reviewer_identity.reviewer_id,
                "displayName": card.reviewer_identity.display_name,
                "role": card.reviewer_identity.role,
            }
            if card.reviewer_identity
            else None
        ),
    )


def _attachment_from_legacy(attachment: Any) -> EvidenceAttachmentInput:
    checklist = _value(attachment, "redactionChecklist", None)
    return EvidenceAttachmentInput(
        attachment_id=_value(attachment, "attachmentId"),
        kind=_value(attachment, "kind"),
        storage_ref=_value(attachment, "storageRef"),
        captured_at=_value(attachment, "capturedAt"),
        redaction_status=_value(attachment, "redactionStatus", "pending"),
        redaction_checklist=(
            checklist.model_dump() if hasattr(checklist, "model_dump") else checklist
        ),
    )


def _legacy_attachment(attachment: EvidenceAttachmentInput) -> Any:
    from evidence_autopilot_api import ReviewedEvidenceAttachment

    return ReviewedEvidenceAttachment(
        attachmentId=attachment.attachment_id,
        kind=attachment.kind,
        storageRef=attachment.storage_ref,
        capturedAt=attachment.captured_at,
        redactionStatus=attachment.redaction_status,
        redactionChecklist=attachment.redaction_checklist,
    )


def _value(item: Any, key: str, default: Any = "") -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)
