from __future__ import annotations

from models.game_matrix import MajorOption, StrategyTag, VolunteerChoice, VolunteerPlan
from models.user_profile import UserProfile
from pathfinder_harness.domain import Case, CaseFact
from pathfinder_harness.domains.gaokao.career_path import CareerPathEvidence
from pathfinder_harness.domains.gaokao.plan_facts import (
    build_counselor_plan_revision_fact,
    build_counselor_plan_signoff_fact,
    build_signed_family_plan_projection,
)
from pathfinder_harness.store import SQLiteStore


def _plan(major_name: str) -> VolunteerPlan:
    return VolunteerPlan(
        choices=[
            VolunteerChoice(
                choice_index=1,
                school_code="S1",
                school_name="测试大学",
                major_group_code="G1",
                available_major_count=1,
                major_choices=[MajorOption(major_code="M1", major_name=major_name)],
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


def test_case_facts_are_persisted_as_immutable_versioned_revisions(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "harness.db")
    store.create_case(Case(case_id="case-1", scenario_id="gaokao-plan"))
    first = CaseFact(
        fact_id="fact-1",
        case_id="case-1",
        fact_type="gaokao.counselor_plan_revision",
        version=1,
        payload={"plan_version": "plan-v1"},
        actor="counselor-a",
        idempotency_key="case-1:revision:1",
    )

    assert store.append_case_fact(first) == first
    assert store.append_case_fact(first) == first
    assert store.list_case_facts("case-1") == [first]


def test_family_view_refuses_unsigned_latest_revision() -> None:
    revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=1,
        plan_version="plan-v1",
        plan=_plan("软件工程"),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
    )
    next_revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=2,
        plan_version="plan-v2",
        plan=_plan("数据科学"),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
        supersedes_fact_id=revision.fact_id,
    )

    view = build_signed_family_plan_projection(
        case_id="case-1",
        facts=[revision, next_revision],
    )

    assert view.status == "pending_counselor_signoff"
    assert view.projection is None
    assert view.plan_version == "plan-v2"


def test_new_revision_explicitly_invalidates_previous_signoff() -> None:
    revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=1,
        plan_version="plan-v1",
        plan=_plan("软件工程"),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
    )
    signoff = build_counselor_plan_signoff_fact(
        revision=revision,
        signed_by="lead-counselor",
    )
    next_revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=2,
        plan_version="plan-v2",
        plan=_plan("数据科学"),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
        supersedes_fact_id=revision.fact_id,
    )

    view = build_signed_family_plan_projection(
        case_id="case-1",
        facts=[revision, signoff, next_revision],
    )

    assert view.status == "requires_resignoff"
    assert view.signoff_invalidated is True
    assert view.invalidated_signoff_fact_id == signoff.fact_id
    assert view.previous_signed_plan_version == "plan-v1"
    assert view.projection is None


def test_family_view_uses_signed_revision_and_never_exposes_internal_sources() -> None:
    revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=1,
        plan_version="plan-v1",
        plan=_plan("软件工程"),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
    )
    signoff = build_counselor_plan_signoff_fact(
        revision=revision,
        signed_by="lead-counselor",
    )

    view = build_signed_family_plan_projection(
        case_id="case-1",
        facts=[revision, signoff],
    )

    assert view.status == "signed"
    assert view.plan_version == "plan-v1"
    assert view.projection is not None
    assert "source_refs" not in view.projection.model_dump()
