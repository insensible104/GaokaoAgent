"""Versioned counselor facts and signed-only family projection."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from models.game_matrix import VolunteerPlan
from models.user_profile import UserProfile
from pydantic import Field

from ...domain import CaseFact, ContractModel
from .career_path import CareerPathEvidence
from .plan_projection import FamilyPlanProjection, build_family_plan_projection


COUNSELOR_PLAN_REVISION_FACT = "gaokao.counselor_plan_revision"
COUNSELOR_PLAN_SIGNOFF_FACT = "gaokao.counselor_plan_signoff"


class CounselorPlanRevisionPayload(ContractModel):
    protocol_version: str = "gaokao-counselor-plan-revision-v1"
    plan_version: str
    plan: dict[str, Any]
    profile: dict[str, Any] | None = None
    career_evidence: dict[str, dict[str, Any]] = Field(default_factory=dict)
    changed_fields: list[str] = Field(default_factory=list)


class CounselorPlanSignoffPayload(ContractModel):
    protocol_version: str = "gaokao-counselor-plan-signoff-v1"
    revision_fact_id: str
    plan_version: str
    signoff_note: str = ""


class SignedFamilyPlanProjection(ContractModel):
    protocol_version: str = "gaokao-signed-family-plan-v1"
    case_id: str
    status: str
    plan_version: str | None = None
    revision_fact_id: str | None = None
    signoff_fact_id: str | None = None
    signoff_invalidated: bool = False
    invalidated_signoff_fact_id: str | None = None
    previous_signed_plan_version: str | None = None
    projection: FamilyPlanProjection | None = None
    next_step: str
    claim_boundary: str = (
        "Family projection is released only from the latest counselor-signed revision; "
        "it does not guarantee admission or employment."
    )


def build_counselor_plan_revision_fact(
    *,
    case_id: str,
    version: int,
    plan_version: str,
    plan: VolunteerPlan,
    profile: UserProfile | None,
    career_evidence_by_id: dict[str, CareerPathEvidence] | None,
    actor: str,
    changed_fields: list[str] | None = None,
    supersedes_fact_id: str | None = None,
) -> CaseFact:
    """Capture a counselor edit as a durable, replayable Case fact."""
    payload = CounselorPlanRevisionPayload(
        plan_version=plan_version,
        plan=plan.model_dump(mode="json"),
        profile=profile.model_dump(mode="json") if profile is not None else None,
        career_evidence={
            evidence_id: evidence.model_dump(mode="json")
            for evidence_id, evidence in (career_evidence_by_id or {}).items()
        },
        changed_fields=list(changed_fields or []),
    )
    return CaseFact(
        fact_id=f"fact_{uuid4().hex[:12]}",
        case_id=case_id,
        fact_type=COUNSELOR_PLAN_REVISION_FACT,
        version=version,
        payload=payload.model_dump(mode="json"),
        actor=actor,
        supersedes_fact_id=supersedes_fact_id,
        idempotency_key=f"{case_id}:counselor-plan-revision:{version}",
    )


def build_counselor_plan_signoff_fact(
    *,
    revision: CaseFact,
    signed_by: str,
    signoff_note: str = "",
) -> CaseFact:
    """Record explicit human signoff for one exact counselor revision."""
    if revision.fact_type != COUNSELOR_PLAN_REVISION_FACT:
        raise ValueError("signoff must reference a counselor plan revision")
    revision_payload = CounselorPlanRevisionPayload.model_validate(revision.payload)
    payload = CounselorPlanSignoffPayload(
        revision_fact_id=revision.fact_id,
        plan_version=revision_payload.plan_version,
        signoff_note=signoff_note,
    )
    return CaseFact(
        fact_id=f"fact_{uuid4().hex[:12]}",
        case_id=revision.case_id,
        fact_type=COUNSELOR_PLAN_SIGNOFF_FACT,
        version=revision.version,
        payload=payload.model_dump(mode="json"),
        actor=signed_by,
        idempotency_key=f"{revision.case_id}:counselor-plan-signoff:{revision.fact_id}",
    )


def build_signed_family_plan_projection(
    *,
    case_id: str,
    facts: list[CaseFact],
) -> SignedFamilyPlanProjection:
    """Release a family view only when the latest revision has matching signoff."""
    revisions = [
        fact
        for fact in facts
        if fact.case_id == case_id and fact.fact_type == COUNSELOR_PLAN_REVISION_FACT
    ]
    if not revisions:
        return SignedFamilyPlanProjection(
            case_id=case_id,
            status="pending_counselor_edit",
            next_step="Create a counselor plan revision before family discussion.",
        )

    latest = max(revisions, key=lambda fact: (fact.version, fact.created_at))
    revision_payload = CounselorPlanRevisionPayload.model_validate(latest.payload)
    signoffs = [
        fact
        for fact in facts
        if fact.case_id == case_id and fact.fact_type == COUNSELOR_PLAN_SIGNOFF_FACT
    ]
    signoff_records = []
    for signoff in signoffs:
        signoff_payload = CounselorPlanSignoffPayload.model_validate(signoff.payload)
        signoff_records.append((signoff, signoff_payload))

    matching = []
    for signoff, signoff_payload in signoff_records:
        if (
            signoff_payload.revision_fact_id == latest.fact_id
            and signoff_payload.plan_version == revision_payload.plan_version
        ):
            matching.append((signoff, signoff_payload))
    if not matching:
        prior_signed = [
            (revision, signoff)
            for revision in revisions
            if revision.fact_id != latest.fact_id
            for signoff, signoff_payload in signoff_records
            if signoff_payload.revision_fact_id == revision.fact_id
            and signoff_payload.plan_version
            == CounselorPlanRevisionPayload.model_validate(revision.payload).plan_version
        ]
        if prior_signed:
            prior_revision, prior_signoff = max(
                prior_signed,
                key=lambda item: (item[0].version, item[0].created_at),
            )
            prior_payload = CounselorPlanRevisionPayload.model_validate(prior_revision.payload)
            return SignedFamilyPlanProjection(
                case_id=case_id,
                status="requires_resignoff",
                plan_version=revision_payload.plan_version,
                revision_fact_id=latest.fact_id,
                signoff_invalidated=True,
                invalidated_signoff_fact_id=prior_signoff.fact_id,
                previous_signed_plan_version=prior_payload.plan_version,
                next_step="A newer revision superseded the signed plan; counselor review and re-signoff are required.",
            )
        return SignedFamilyPlanProjection(
            case_id=case_id,
            status="pending_counselor_signoff",
            plan_version=revision_payload.plan_version,
            revision_fact_id=latest.fact_id,
            next_step="Counselor must sign off this revision before family discussion.",
        )

    signoff, _ = max(matching, key=lambda item: (item[0].version, item[0].created_at))
    plan = VolunteerPlan.model_validate(revision_payload.plan)
    profile = (
        UserProfile.model_validate(revision_payload.profile)
        if revision_payload.profile is not None
        else None
    )
    evidence = {
        evidence_id: CareerPathEvidence.model_validate(payload)
        for evidence_id, payload in revision_payload.career_evidence.items()
    }
    projection = build_family_plan_projection(
        plan=plan,
        profile=profile,
        career_evidence_by_id=evidence,
        plan_version=revision_payload.plan_version,
    )
    return SignedFamilyPlanProjection(
        case_id=case_id,
        status="signed",
        plan_version=revision_payload.plan_version,
        revision_fact_id=latest.fact_id,
        signoff_fact_id=signoff.fact_id,
        projection=projection,
        next_step="Use the signed plan for family discussion and record any new edit as another revision.",
    )


__all__ = [
    "COUNSELOR_PLAN_REVISION_FACT",
    "COUNSELOR_PLAN_SIGNOFF_FACT",
    "SignedFamilyPlanProjection",
    "build_counselor_plan_revision_fact",
    "build_counselor_plan_signoff_fact",
    "build_signed_family_plan_projection",
]
