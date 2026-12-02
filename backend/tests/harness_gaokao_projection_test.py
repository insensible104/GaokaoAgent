from __future__ import annotations

from models.game_matrix import MajorOption, StrategyTag, VolunteerChoice, VolunteerPlan
from models.user_profile import UserProfile
from pathfinder_harness.domains.gaokao.career_path import (
    CareerPathEvidence,
    CareerPathProfile,
)
from pathfinder_harness.domains.gaokao.plan_projection import (
    build_counselor_plan_projection,
    build_family_plan_projection,
    compare_plan_versions,
)
from evaluation.plan_audit import build_plan_audit_summary


def _plan(*, major_name: str, career_refs: list[str]) -> VolunteerPlan:
    return VolunteerPlan(
        choices=[
            VolunteerChoice(
                choice_index=1,
                school_code="S1",
                school_name="测试大学",
                major_group_code="G1",
                available_major_count=1,
                major_choices=[
                    MajorOption(
                        major_code="M1",
                        major_name=major_name,
                        career_path_evidence_refs=career_refs,
                    )
                ],
                group_admission_prob=0.8,
                expected_major_utility=0.8,
                strategy_tag=StrategyTag.TARGET,
            )
        ]
    )


def _profile() -> UserProfile:
    return UserProfile(
        score=620,
        rank=12000,
        subject_group="物理",
        career_assessment_status="completed",
        career_target_roles=["software_engineer"],
        career_required_pathways=["employment"],
    )


def _evidence() -> dict[str, CareerPathEvidence]:
    return {
        "career-1": CareerPathEvidence(
            evidence_id="career-1",
            major_code="M1",
            pathway_type="employment",
            target_roles=["software_engineer"],
            source_refs=["source-1"],
            data_vintage="2025",
        )
    }


def test_counselor_projection_keeps_gate_findings_and_evidence_provenance() -> None:
    projection = build_counselor_plan_projection(
        plan=_plan(major_name="软件工程", career_refs=["career-1"]),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        plan_version="plan-v2",
    )

    assert projection.protocol_version == "gaokao-counselor-projection-v1"
    assert projection.plan_version == "plan-v2"
    assert projection.constraint_status.value == "pass"
    assert projection.choices[0].major_evidence[0].source_refs == ["source-1"]
    assert "signoff" in projection.allowed_actions


def test_family_projection_hides_internal_source_refs_but_explains_review_boundary() -> None:
    projection = build_family_plan_projection(
        plan=_plan(major_name="软件工程", career_refs=["career-1"]),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        plan_version="plan-v2",
    )

    dumped = projection.model_dump()

    assert projection.protocol_version == "gaokao-family-projection-v1"
    assert "source_refs" not in dumped["choices"][0]["career_path"][0]
    assert "counselor" in projection.claim_boundary.lower()
    assert projection.choices[0].career_path[0].status == "supported"


def test_plan_version_diff_identifies_group_change_and_career_profile_change() -> None:
    before = _plan(major_name="软件工程", career_refs=["career-1"])
    after = _plan(major_name="数据科学", career_refs=[])
    before_profile = CareerPathProfile(
        target_roles=["software_engineer"],
        required_pathways=["employment"],
        version="career-v1",
    )
    after_profile = CareerPathProfile(
        target_roles=["civil_servant"],
        required_pathways=["qualification"],
        version="career-v2",
    )

    diff = compare_plan_versions(
        before=before,
        after=after,
        before_version="plan-v1",
        after_version="plan-v2",
        before_career_profile=before_profile,
        after_career_profile=after_profile,
    )

    assert diff.changed is True
    assert diff.changed_groups[0].changed_fields == ["major_names", "career_evidence_refs"]
    assert diff.career_profile_changed is True
    assert diff.admission_logic_recomputed is False


def test_plan_audit_summary_exposes_both_role_projections() -> None:
    summary = build_plan_audit_summary(
        _plan(major_name="软件工程", career_refs=["career-1"]),
        _profile(),
        career_evidence_by_id=_evidence(),
        plan_version="plan-v2",
    )

    assert summary["projections"]["counselor"]["protocol_version"] == "gaokao-counselor-projection-v1"
    assert summary["projections"]["family"]["protocol_version"] == "gaokao-family-projection-v1"
