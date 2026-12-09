"""Tests for Guangdong lineage resolution, two-tier admission, and honest QuantEngine invariants."""

from __future__ import annotations

import pandas as pd

from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, HonestIntraUnitMetrics, MajorItem
from gaokao_v2.domains.gaokao.admission_gate import evaluate_two_tier_admission
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


def test_panjin_2025_207_to_2026_204_lineage_and_target_seats() -> None:
    adapter = GuangdongAdapter()
    quant = QuantEngine()
    profile = ConcessionProfile(
        province="广东",
        subject_group="物理",
        score=611,
        rank=18888,
        target_year=2026,
        preferred_majors=["数理基础科学"],
    )
    units = adapter.recall_units(profile, as_of="2026-06-25T12:00:00Z")
    res = quant.evaluate(profile=profile, units=units, as_of="2026-06-25T12:00:00Z")
    panjin = next((c for c in res.choices if c.unit.unit_id == "GD-19141-204"), None)
    assert panjin is not None
    assert any("2025-207→2026-204" in x for x in panjin.unit.lineage_chain)
    assert all("2021-204" not in x for x in panjin.unit.lineage_chain)
    assert panjin.intra_unit.target_seat_count == 2
    assert panjin.intra_unit.total_seat_count == 13
    # Verify HonestIntraUnitMetrics exposes zero exact intra-group admission probability field
    assert "major_admission_prob" not in HonestIntraUnitMetrics.model_fields


def test_two_tier_admission_same_year_51_rows_and_future_year_block() -> None:
    same_year_df = pd.DataFrame(
        [
            {
                "province": "广东",
                "subject_group": "物理",
                "school_code": "10533",
                "major_group": "201",
                "year": 2024,
                "min_rank": 8000 + i,
                "rank_kind": "proxy_major_min",
                "available_as_of": "2024-08-01",
            }
            for i in range(51)
        ]
    )
    dec_prov = evaluate_two_tier_admission(
        same_year_df,
        unit_id="GD-10533-201",
        target_year=2025,
        as_of="2025-06-25T00:00:00Z",
        allow_provisional=True,
    )
    assert dec_prov.annual_bucket_count == 1
    assert dec_prov.tier == "PROVISIONAL"

    dec_off = evaluate_two_tier_admission(
        same_year_df,
        unit_id="GD-10533-201",
        target_year=2025,
        as_of="2025-06-25T00:00:00Z",
        allow_provisional=False,
    )
    assert dec_off.tier == "BLOCKED"

    # Future observation relative to as_of must be stripped (0 admitted obs -> BLOCKED in official-only);
    # and as_of after target_year must Tier-1 BLOCK unconditionally.
    future_df = pd.DataFrame(
        [
            {
                "province": "广东",
                "subject_group": "物理",
                "school_code": "10533",
                "major_group": "201",
                "year": 2025,
                "min_rank": 8200,
                "rank_kind": "official_group_min",
                "available_as_of": "2025-08-01",
            }
        ]
    )
    dec_stripped = evaluate_two_tier_admission(
        future_df,
        unit_id="GD-10533-201",
        target_year=2025,
        as_of="2025-06-25T00:00:00Z",
        allow_provisional=False,
    )
    assert dec_stripped.annual_bucket_count == 0
    assert dec_stripped.tier == "BLOCKED"

    dec_future_asof = evaluate_two_tier_admission(
        same_year_df,
        unit_id="GD-10533-201",
        target_year=2025,
        as_of="2026-06-25T00:00:00Z",
        allow_provisional=True,
    )
    assert dec_future_asof.tier == "BLOCKED"


def test_17_vs_1_seat_monotonicity_both_orders_and_filters() -> None:
    quant = QuantEngine()

    def _unit(uid: str, target_seats: int, total_seats: int, tuition: int = 6000) -> AdmissionUnit:
        majors = [MajorItem(major_code="1", major_name="电子信息工程", plan_quota=target_seats, is_target_match=True)]
        if total_seats > target_seats:
            majors.append(MajorItem(major_code="2", major_name="材料科学", plan_quota=total_seats - target_seats))
        return AdmissionUnit(
            unit_id=uid,
            province="广东",
            subject_group="物理",
            institution_code=uid,
            institution_name=f"高校{uid}",
            unit_code="201",
            target_year=2026,
            plan_quota=total_seats,
            tuition_annual=tuition,
            majors=majors,
            lineage_status="lineage_matched_recode",
            historical_cutoffs=[{"year": 2024, "rank": 20000}, {"year": 2025, "rank": 20000}],
            annual_bucket_count=2,
            official_observation_count=2,
            data_status="OFFICIAL",
        )

    prof = ConcessionProfile(province="广东", subject_group="物理", rank=18500, target_year=2026, preferred_majors=["电子信息"])
    u17 = _unit("U17", 17, 20)
    u1 = _unit("U01", 1, 20)
    assert quant.evaluate(profile=prof, units=[u17, u1]).choices[0].unit.unit_id == "U17"
    assert quant.evaluate(profile=prof, units=[u1, u17]).choices[0].unit.unit_id == "U17"

    # Tuition cap reversal
    adapter = GuangdongAdapter()
    p_low = ConcessionProfile(
        province="广东", subject_group="物理", score=611, rank=18888, target_year=2026,
        preferred_majors=["数理基础科学"], max_annual_tuition=20000,
    )
    p_high = p_low.model_copy(update={"max_annual_tuition": 100000})
    units = adapter.recall_units(p_low, as_of="2026-06-25T12:00:00Z")
    r_low = quant.evaluate(profile=p_low, units=units, as_of="2026-06-25T12:00:00Z")
    r_high = quant.evaluate(profile=p_high, units=units, as_of="2026-06-25T12:00:00Z")
    assert all(c.unit.unit_id != "GD-19141-204" for c in r_low.choices)
    assert any(c.unit.unit_id == "GD-19141-204" for c in r_high.choices)

    # City exclusion + province mismatch
    p_cs = ConcessionProfile(
        province="广东", subject_group="物理", score=620, rank=12000, target_year=2026,
        preferred_majors=["计算机"], excluded_cities=["广州"],
    )
    u_cs = adapter.recall_units(p_cs, as_of="2026-06-25T12:00:00Z")
    r_cs = quant.evaluate(profile=p_cs, units=u_cs, as_of="2026-06-25T12:00:00Z")
    assert len(r_cs.choices) > 0
    assert all("广州" not in c.unit.city for c in r_cs.choices)

    p_bj = ConcessionProfile(province="北京", subject_group="物理", rank=5000, target_year=2026)
    assert adapter.recall_units(p_bj, as_of="2026-06-25T12:00:00Z") == []
