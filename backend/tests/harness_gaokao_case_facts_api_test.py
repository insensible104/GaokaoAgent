from __future__ import annotations

from models.game_matrix import MajorOption, StrategyTag, VolunteerChoice, VolunteerPlan
from models.user_profile import UserProfile
from pathfinder_harness.api import create_app
from pathfinder_harness.domains.gaokao.career_path import CareerPathEvidence
from pathfinder_harness.domains.gaokao.plan_facts import (
    build_counselor_plan_revision_fact,
    build_counselor_plan_signoff_fact,
)
from pathfinder_harness.store import SQLiteStore
from fastapi.testclient import TestClient


def _plan() -> VolunteerPlan:
    return VolunteerPlan(
        choices=[
            VolunteerChoice(
                choice_index=1,
                school_code="S1",
                school_name="测试大学",
                major_group_code="G1",
                available_major_count=1,
                major_choices=[MajorOption(major_code="M1", major_name="软件工程")],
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


def test_family_projection_api_exposes_only_latest_signed_revision(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "family-api.db")
    client = TestClient(create_app(store))
    assert client.post(
        "/api/v1/cases",
        json={"case_id": "case-1", "scenario_id": "gaokao-plan"},
    ).status_code == 201

    revision = build_counselor_plan_revision_fact(
        case_id="case-1",
        version=1,
        plan_version="plan-v1",
        plan=_plan(),
        profile=_profile(),
        career_evidence_by_id=_evidence(),
        actor="counselor-a",
    )
    store.append_case_fact(revision)

    pending = client.get("/api/v1/cases/case-1/family-projection")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending_counselor_signoff"
    assert pending.json()["projection"] is None

    store.append_case_fact(
        build_counselor_plan_signoff_fact(
            revision=revision,
            signed_by="lead-counselor",
        )
    )
    signed = client.get("/api/v1/cases/case-1/family-projection")

    assert signed.status_code == 200
    assert signed.json()["status"] == "signed"
    assert signed.json()["projection"]["plan_version"] == "plan-v1"
    assert "source_refs" not in signed.json()["projection"]

