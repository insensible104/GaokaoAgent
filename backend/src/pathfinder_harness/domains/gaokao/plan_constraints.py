"""Gaokao plan constraints executed by the generic Harness gate."""

from __future__ import annotations

from models.game_matrix import VolunteerPlan
from models.user_profile import UserProfile

from ...constraints import ConstraintFinding, ConstraintReport, ConstraintStatus
from .career_path import CareerPathEvidence, CareerPathProfile, assess_major_career_path


MAX_MAJOR_CHOICES = 6


def _subject_ref(choice) -> str:
    return f"{choice.school_name}{choice.major_group_code}"


def audit_plan_constraints(
    plan: VolunteerPlan,
    profile: UserProfile | None = None,
    evidence_by_id: dict[str, CareerPathEvidence] | None = None,
) -> ConstraintReport:
    """Validate fillability and career-evidence readiness without scoring outcomes."""
    findings: list[ConstraintFinding] = []

    for choice in plan.choices:
        available = (
            choice.available_major_count
            if choice.available_major_count is not None
            else len(choice.major_choices)
        )
        expected = min(MAX_MAJOR_CHOICES, available)
        actual = len(choice.major_choices)
        if actual != expected:
            findings.append(
                ConstraintFinding(
                    constraint_id="major_group_capacity",
                    status=ConstraintStatus.BLOCKED,
                    message=(
                        f"{_subject_ref(choice)} has {actual} filled majors but "
                        f"the current source permits {expected}."
                    ),
                    subject_refs=[_subject_ref(choice)],
                )
            )

    career_completed = bool(
        profile
        and profile.career_assessment_status in {"completed", "measured_assessment"}
    )
    if career_completed:
        missing_career_refs = [
            f"{_subject_ref(choice)}::{major.major_name}"
            for choice in plan.choices
            for major in choice.major_choices
            if not major.career_path_evidence_refs
        ]
        if missing_career_refs:
            findings.append(
                ConstraintFinding(
                    constraint_id="career_path_evidence",
                    status=ConstraintStatus.HUMAN_REVIEW,
                    message=(
                        "Career-profile-aware plans need counselor-reviewed evidence "
                        "for the study-to-career path of every filled major."
                    ),
                    subject_refs=missing_career_refs,
                )
            )

        if (
            evidence_by_id
            and (profile.career_target_roles or profile.career_required_pathways)
        ):
            career_profile = CareerPathProfile(
                target_roles=list(profile.career_target_roles),
                required_pathways=list(profile.career_required_pathways),
                version="user-profile-career-path-v1",
            )
            for choice in plan.choices:
                for major in choice.major_choices:
                    assessment = assess_major_career_path(
                        major,
                        career_profile,
                        evidence_by_id,
                    )
                    if assessment.status is ConstraintStatus.HUMAN_REVIEW:
                        findings.append(
                            ConstraintFinding(
                                constraint_id="career_path_alignment",
                                status=ConstraintStatus.HUMAN_REVIEW,
                                message="; ".join(assessment.reasons),
                                subject_refs=[
                                    f"{_subject_ref(choice)}::{major.major_name}"
                                ],
                            )
                        )

    if any(finding.status is ConstraintStatus.BLOCKED for finding in findings):
        status = ConstraintStatus.BLOCKED
    elif findings:
        status = ConstraintStatus.HUMAN_REVIEW
    else:
        status = ConstraintStatus.PASS
    return ConstraintReport(status=status, findings=findings)


__all__ = ["ConstraintStatus", "audit_plan_constraints"]
