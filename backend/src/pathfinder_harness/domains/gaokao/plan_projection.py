"""Counselor and family projections for one versioned Gaokao plan."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from models.game_matrix import VolunteerChoice, VolunteerPlan
from models.user_profile import UserProfile

from ...constraints import ConstraintStatus
from ...domain import ContractModel
from .career_path import (
    CareerPathAssessment,
    CareerPathEvidence,
    CareerPathProfile,
    assess_major_career_path,
)
from .plan_constraints import audit_plan_constraints


def _career_profile(profile: UserProfile | None) -> CareerPathProfile | None:
    if not profile or profile.career_assessment_status not in {"completed", "measured_assessment"}:
        return None
    return CareerPathProfile(
        target_roles=list(profile.career_target_roles),
        required_pathways=list(profile.career_required_pathways),
        version="user-profile-career-path-v1",
    )


def _subject_ref(choice: VolunteerChoice) -> str:
    return f"{choice.school_name}{choice.major_group_code}"


class CounselorMajorProjection(ContractModel):
    major_code: str
    major_name: str
    evidence_refs: list[str] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    career_assessment: CareerPathAssessment | None = None


class CounselorChoiceProjection(ContractModel):
    choice_index: int
    subject_ref: str
    strategy_tag: str
    group_admission_prob: float
    tail_assignment_risk: float
    major_evidence: list[CounselorMajorProjection] = Field(default_factory=list)


class CounselorPlanProjection(ContractModel):
    protocol_version: str = "gaokao-counselor-projection-v1"
    plan_version: str
    constraint_status: ConstraintStatus
    findings: list[dict[str, Any]] = Field(default_factory=list)
    choices: list[CounselorChoiceProjection] = Field(default_factory=list)
    allowed_actions: list[str] = Field(default_factory=list)
    claim_boundary: str = (
        "Counselor projection contains internal evidence provenance and review state; "
        "it is not a family delivery or admission-outcome claim."
    )


class FamilyCareerPathProjection(ContractModel):
    pathway_type: str
    status: str
    explanation: str


class FamilyChoiceProjection(ContractModel):
    choice_index: int
    subject_ref: str
    strategy_tag: str
    career_path: list[FamilyCareerPathProjection] = Field(default_factory=list)
    discussion_points: list[str] = Field(default_factory=list)


class FamilyPlanProjection(ContractModel):
    protocol_version: str = "gaokao-family-projection-v1"
    plan_version: str
    status: str
    choices: list[FamilyChoiceProjection] = Field(default_factory=list)
    next_step: str
    claim_boundary: str = (
        "This family view explains supported paths and open questions. "
        "Final decisions require counselor review and do not guarantee admission or employment."
    )


class PlanGroupDiff(ContractModel):
    subject_ref: str
    changed_fields: list[str] = Field(default_factory=list)


class PlanVersionDiff(ContractModel):
    protocol_version: str = "gaokao-plan-version-diff-v1"
    before_version: str
    after_version: str
    changed: bool
    added_groups: list[str] = Field(default_factory=list)
    removed_groups: list[str] = Field(default_factory=list)
    changed_groups: list[PlanGroupDiff] = Field(default_factory=list)
    career_profile_changed: bool = False
    career_profile_fields: list[str] = Field(default_factory=list)
    admission_logic_recomputed: bool = False
    claim_boundary: str = (
        "This diff describes plan and preference changes. It does not infer future outcomes."
    )


def _assessment_for_major(
    major,
    career_profile: CareerPathProfile | None,
    evidence_by_id: dict[str, CareerPathEvidence],
) -> CareerPathAssessment | None:
    if career_profile is None:
        return None
    return assess_major_career_path(major, career_profile, evidence_by_id)


def build_counselor_plan_projection(
    *,
    plan: VolunteerPlan,
    profile: UserProfile | None,
    career_evidence_by_id: dict[str, CareerPathEvidence] | None = None,
    plan_version: str = "draft",
) -> CounselorPlanProjection:
    evidence_by_id = career_evidence_by_id or {}
    career_profile = _career_profile(profile)
    constraints = audit_plan_constraints(plan, profile, evidence_by_id)
    choices: list[CounselorChoiceProjection] = []
    for choice in plan.choices:
        major_evidence = []
        for major in choice.major_choices:
            records = [
                evidence_by_id[ref]
                for ref in major.career_path_evidence_refs
                if ref in evidence_by_id
            ]
            major_evidence.append(
                CounselorMajorProjection(
                    major_code=major.major_code or major.major_name,
                    major_name=major.major_name,
                    evidence_refs=list(major.career_path_evidence_refs),
                    source_refs=[source for record in records for source in record.source_refs],
                    career_assessment=_assessment_for_major(
                        major, career_profile, evidence_by_id
                    ),
                )
            )
        choices.append(
            CounselorChoiceProjection(
                choice_index=choice.choice_index,
                subject_ref=_subject_ref(choice),
                strategy_tag=choice.strategy_tag.value,
                group_admission_prob=choice.group_admission_prob,
                tail_assignment_risk=choice.tail_assignment_risk,
                major_evidence=major_evidence,
            )
        )
    if constraints.status is ConstraintStatus.BLOCKED:
        actions = ["repair_plan"]
    elif constraints.status is ConstraintStatus.HUMAN_REVIEW:
        actions = ["counselor_review", "request_evidence"]
    else:
        actions = ["signoff", "share_family"]
    return CounselorPlanProjection(
        plan_version=plan_version,
        constraint_status=constraints.status,
        findings=[finding.model_dump() for finding in constraints.findings],
        choices=choices,
        allowed_actions=actions,
    )


def build_family_plan_projection(
    *,
    plan: VolunteerPlan,
    profile: UserProfile | None,
    career_evidence_by_id: dict[str, CareerPathEvidence] | None = None,
    plan_version: str = "draft",
) -> FamilyPlanProjection:
    counselor = build_counselor_plan_projection(
        plan=plan,
        profile=profile,
        career_evidence_by_id=career_evidence_by_id,
        plan_version=plan_version,
    )
    choices: list[FamilyChoiceProjection] = []
    for choice in counselor.choices:
        paths: list[FamilyCareerPathProjection] = []
        points: list[str] = []
        for major in choice.major_evidence:
            assessment = major.career_assessment
            if assessment is None:
                continue
            for pathway in assessment.required_pathways or assessment.supported_pathways:
                supported = pathway in assessment.supported_pathways
                paths.append(
                    FamilyCareerPathProjection(
                        pathway_type=pathway,
                        status="supported" if supported else "review_needed",
                        explanation=(
                            "已有材料支持这条发展路径。"
                            if supported
                            else "这条路径还需要咨询师补充或核对材料。"
                        ),
                    )
                )
            points.extend(assessment.reasons)
        choices.append(
            FamilyChoiceProjection(
                choice_index=choice.choice_index,
                subject_ref=choice.subject_ref,
                strategy_tag=choice.strategy_tag,
                career_path=paths,
                discussion_points=points,
            )
        )
    status = "ready_for_counselor_discussion"
    if counselor.constraint_status is ConstraintStatus.BLOCKED:
        status = "blocked_pending_plan_repair"
    elif counselor.constraint_status is ConstraintStatus.HUMAN_REVIEW:
        status = "needs_counselor_review"
    next_step = {
        "ready_for_counselor_discussion": "由咨询师确认方案和职业路径后，再与家庭讨论取舍。",
        "needs_counselor_review": "先由咨询师补证据或确认未决问题，再与家庭讨论。",
        "blocked_pending_plan_repair": "先修复志愿表结构问题，暂不进入家庭讨论。",
    }[status]
    return FamilyPlanProjection(
        plan_version=plan_version,
        status=status,
        choices=choices,
        next_step=next_step,
    )


def _choice_map(plan: VolunteerPlan) -> dict[str, VolunteerChoice]:
    return {
        _subject_ref(choice): choice
        for choice in plan.choices
    }


def compare_plan_versions(
    *,
    before: VolunteerPlan,
    after: VolunteerPlan,
    before_version: str,
    after_version: str,
    before_career_profile: CareerPathProfile | None = None,
    after_career_profile: CareerPathProfile | None = None,
) -> PlanVersionDiff:
    before_map = _choice_map(before)
    after_map = _choice_map(after)
    added = sorted(set(after_map) - set(before_map))
    removed = sorted(set(before_map) - set(after_map))
    changed: list[PlanGroupDiff] = []
    for subject_ref in sorted(set(before_map).intersection(after_map)):
        left = before_map[subject_ref]
        right = after_map[subject_ref]
        fields: list[str] = []
        left_names = [major.major_name for major in left.major_choices]
        right_names = [major.major_name for major in right.major_choices]
        if left_names != right_names:
            fields.append("major_names")
        left_refs = [ref for major in left.major_choices for ref in major.career_path_evidence_refs]
        right_refs = [ref for major in right.major_choices for ref in major.career_path_evidence_refs]
        if left_refs != right_refs:
            fields.append("career_evidence_refs")
        if fields:
            changed.append(PlanGroupDiff(subject_ref=subject_ref, changed_fields=fields))

    career_fields: list[str] = []
    if before_career_profile and after_career_profile:
        if before_career_profile.target_roles != after_career_profile.target_roles:
            career_fields.append("target_roles")
        if before_career_profile.required_pathways != after_career_profile.required_pathways:
            career_fields.append("required_pathways")
    elif before_career_profile != after_career_profile:
        career_fields.append("profile_presence")
    return PlanVersionDiff(
        before_version=before_version,
        after_version=after_version,
        changed=bool(added or removed or changed or career_fields),
        added_groups=added,
        removed_groups=removed,
        changed_groups=changed,
        career_profile_changed=bool(career_fields),
        career_profile_fields=career_fields,
    )


__all__ = [
    "CounselorPlanProjection",
    "FamilyPlanProjection",
    "PlanVersionDiff",
    "build_counselor_plan_projection",
    "build_family_plan_projection",
    "compare_plan_versions",
]
