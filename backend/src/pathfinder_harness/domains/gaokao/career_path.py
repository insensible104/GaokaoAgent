"""Versioned study-to-career path contracts for the Gaokao domain."""

from __future__ import annotations

from pydantic import Field

from models.game_matrix import MajorOption

from ...constraints import ConstraintStatus
from ...domain import ContractModel


class CareerPathProfile(ContractModel):
    target_roles: list[str] = Field(default_factory=list)
    required_pathways: list[str] = Field(default_factory=list)
    version: str = "career-profile-v1"


class CareerPathEvidence(ContractModel):
    evidence_id: str
    major_code: str
    pathway_type: str
    target_roles: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    data_vintage: str = "unknown"


class CareerPathAssessment(ContractModel):
    major_ref: str
    profile_version: str
    target_roles: list[str] = Field(default_factory=list)
    matched_target_roles: list[str] = Field(default_factory=list)
    required_pathways: list[str] = Field(default_factory=list)
    supported_pathways: list[str] = Field(default_factory=list)
    missing_pathways: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    status: ConstraintStatus
    reasons: list[str] = Field(default_factory=list)
    admission_logic_untouched: bool = True


class CareerPathAssessmentDiff(ContractModel):
    changed: bool
    changed_fields: list[str] = Field(default_factory=list)
    admission_logic_untouched: bool = True


def assess_major_career_path(
    major: MajorOption,
    profile: CareerPathProfile,
    evidence_by_id: dict[str, CareerPathEvidence],
) -> CareerPathAssessment:
    """Assess only career-path support; never modify admission calculations."""
    evidence = [
        evidence_by_id[ref]
        for ref in major.career_path_evidence_refs
        if ref in evidence_by_id
    ]
    target_roles = list(dict.fromkeys(profile.target_roles))
    matched_roles = sorted(
        {
            role
            for item in evidence
            for role in item.target_roles
            if role in target_roles
        }
    )
    supported_pathways = sorted(
        {
            item.pathway_type
            for item in evidence
            if item.pathway_type in profile.required_pathways
            and (not target_roles or set(item.target_roles).intersection(target_roles))
        }
    )
    missing_pathways = [
        pathway
        for pathway in profile.required_pathways
        if pathway not in supported_pathways
    ]
    reasons: list[str] = []
    if not evidence:
        reasons.append("no career-path evidence is attached to this major")
    if target_roles and not matched_roles:
        reasons.append("attached evidence does not cover the requested target role")
    if missing_pathways:
        reasons.append("required pathways are missing: " + ", ".join(missing_pathways))

    status = ConstraintStatus.PASS if not reasons else ConstraintStatus.HUMAN_REVIEW
    return CareerPathAssessment(
        major_ref=major.major_code or major.major_name,
        profile_version=profile.version,
        target_roles=target_roles,
        matched_target_roles=matched_roles,
        required_pathways=list(profile.required_pathways),
        supported_pathways=supported_pathways,
        missing_pathways=missing_pathways,
        evidence_refs=[item.evidence_id for item in evidence],
        status=status,
        reasons=reasons,
    )


def compare_career_path_assessments(
    before: CareerPathAssessment,
    after: CareerPathAssessment,
) -> CareerPathAssessmentDiff:
    """Return a small replay diff for consumer/counselor explanation."""
    changed_fields: list[str] = []
    if before.target_roles != after.target_roles:
        changed_fields.append("target_roles")
    if before.status != after.status:
        changed_fields.append("status")
    return CareerPathAssessmentDiff(
        changed=bool(changed_fields),
        changed_fields=changed_fields,
        admission_logic_untouched=(
            before.admission_logic_untouched and after.admission_logic_untouched
        ),
    )


__all__ = [
    "CareerPathAssessment",
    "CareerPathAssessmentDiff",
    "CareerPathEvidence",
    "CareerPathProfile",
    "assess_major_career_path",
    "compare_career_path_assessments",
]
