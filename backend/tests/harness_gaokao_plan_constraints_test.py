from __future__ import annotations

from models.game_matrix import MajorOption, StrategyTag, VolunteerChoice, VolunteerPlan
from models.user_profile import UserProfile
from pathfinder_harness.domains.gaokao.plan_constraints import (
    ConstraintStatus,
    audit_plan_constraints,
)
from pathfinder_harness.domains.gaokao.career_path import (
    CareerPathEvidence,
    CareerPathProfile,
    assess_major_career_path,
    compare_career_path_assessments,
)
from evaluation.plan_quality_audit import audit_plan_quality
from evaluation.plan_audit import build_plan_audit_summary


def _profile(*, career_completed: bool = False) -> UserProfile:
    return UserProfile(
        score=620,
        rank=12000,
        subject_group="物理",
        career_assessment_status="completed" if career_completed else "not_taken",
    )


def _choice(
    *,
    available_major_count: int,
    major_choices: list[MajorOption],
) -> VolunteerChoice:
    return VolunteerChoice(
        choice_index=1,
        school_code="S1",
        school_name="测试大学",
        major_group_code="G1",
        available_major_count=available_major_count,
        major_choices=major_choices,
        group_admission_prob=0.8,
        expected_major_utility=0.8,
        strategy_tag=StrategyTag.TARGET,
    )


def test_plan_constraints_block_a_group_that_is_not_filled_to_capacity() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=6,
                major_choices=[MajorOption(major_name="计算机类")],
            )
        ]
    )

    report = audit_plan_constraints(plan, _profile())

    assert report.status is ConstraintStatus.BLOCKED
    assert "major_group_capacity" in report.blocking_constraint_ids
    assert "测试大学G1" in report.blocking_subject_refs


def test_plan_constraints_require_counselor_review_for_missing_career_path_evidence() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=1,
                major_choices=[MajorOption(major_name="计算机类")],
            )
        ]
    )

    report = audit_plan_constraints(plan, _profile(career_completed=True))

    assert report.status is ConstraintStatus.HUMAN_REVIEW
    assert "career_path_evidence" in report.review_constraint_ids


def test_plan_constraints_pass_when_available_majors_and_career_evidence_are_complete() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=2,
                major_choices=[
                    MajorOption(
                        major_name="计算机类",
                        career_path_evidence_refs=["career-card-1"],
                    ),
                    MajorOption(
                        major_name="软件工程",
                        career_path_evidence_refs=["career-card-2"],
                    ),
                ],
            )
        ]
    )

    report = audit_plan_constraints(plan, _profile(career_completed=True))

    assert report.status is ConstraintStatus.PASS
    assert report.blocking_constraint_ids == []
    assert report.review_constraint_ids == []


def test_plan_quality_audit_surfaces_domain_constraint_gate() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=6,
                major_choices=[MajorOption(major_name="计算机类")],
            )
        ]
    )

    result = audit_plan_quality(plan, _profile())

    assert result["status"] == "blocked"
    assert any(item["area"] == "domain_constraints" for item in result["findings"])


def test_career_path_assessment_requires_evidence_for_each_requested_pathway() -> None:
    major = MajorOption(
        major_code="M1",
        major_name="软件工程",
        career_path_evidence_refs=["career-1", "career-2"],
    )
    profile = CareerPathProfile(
        target_roles=["software_engineer"],
        required_pathways=["employment", "graduate_school"],
        version="career-profile-v1",
    )
    evidence = {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
        ),
        "career-2": CareerPathEvidence(
            evidence_id="career-2",
            major_code="M1",
            pathway_type="graduate_school",
            target_roles=["software_engineer"],
            source_refs=["source-2"],
        ),
    }

    result = assess_major_career_path(major, profile, evidence)

    assert result.status is ConstraintStatus.PASS
    assert result.missing_pathways == []
    assert result.evidence_refs == ["career-1", "career-2"]


def test_career_path_replay_exposes_changed_target_role_without_rewriting_admission_logic() -> None:
    major = MajorOption(
        major_code="M1",
        major_name="软件工程",
        career_path_evidence_refs=["career-1"],
    )
    evidence = {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
        )
    }
    before = assess_major_career_path(
        major,
        CareerPathProfile(target_roles=["software_engineer"], version="v1"),
        evidence,
    )
    after = assess_major_career_path(
        major,
        CareerPathProfile(target_roles=["civil_servant"], version="v2"),
        evidence,
    )

    diff = compare_career_path_assessments(before, after)

    assert diff.changed is True
    assert diff.changed_fields == ["target_roles", "status"]
    assert after.status is ConstraintStatus.HUMAN_REVIEW
    assert after.admission_logic_untouched is True


def test_plan_constraints_use_career_path_profile_to_gate_mismatched_evidence() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=1,
                major_choices=[
                    MajorOption(
                        major_code="M1",
                        major_name="软件工程",
                        career_path_evidence_refs=["career-1"],
                    )
                ],
            )
        ]
    )
    profile = _profile(career_completed=True)
    profile.career_target_roles = ["civil_servant"]
    profile.career_required_pathways = ["employment"]
    evidence = {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
        )
    }

    report = audit_plan_constraints(plan, profile, evidence)

    assert report.status is ConstraintStatus.HUMAN_REVIEW
    assert "career_path_alignment" in report.review_constraint_ids


def test_plan_quality_audit_accepts_versioned_career_evidence_registry() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=1,
                major_choices=[
                    MajorOption(
                        major_code="M1",
                        major_name="软件工程",
                        career_path_evidence_refs=["career-1"],
                    )
                ],
            )
        ]
    )
    profile = _profile(career_completed=True)
    profile.career_target_roles = ["civil_servant"]
    evidence = {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
        )
    }

    result = audit_plan_quality(plan, profile, career_evidence_by_id=evidence)

    assert result["constraint_status"] == "human_review"
    assert any(item["area"] == "domain_constraints" for item in result["findings"])


def test_plan_audit_summary_preserves_career_constraint_status() -> None:
    plan = VolunteerPlan(
        choices=[
            _choice(
                available_major_count=1,
                major_choices=[
                    MajorOption(
                        major_code="M1",
                        major_name="软件工程",
                        career_path_evidence_refs=["career-1"],
                    )
                ],
            )
        ]
    )
    profile = _profile(career_completed=True)
    profile.career_target_roles = ["civil_servant"]
    evidence = {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
        )
    }

    summary = build_plan_audit_summary(
        plan,
        profile,
        career_evidence_by_id=evidence,
    )

    assert summary["constraint_status"] == "human_review"
