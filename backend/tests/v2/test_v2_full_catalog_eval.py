"""Tests for 2025 Guangdong full-catalog 45-slot replay, Layer-2 major calibration, and unlinked groups audit."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from gaokao_v2.api.app import create_app
from gaokao_v2.core.schemas import ConcessionProfile
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import _repo_root
from gaokao_v2.eval.full_catalog_2025_eval import (
    _load_actual_2025_group_gt,
    _load_actual_2025_major_gt,
    evaluate_full_catalog_45_slot_replay,
    evaluate_layer2_major_calibration,
    evaluate_unlinked_groups_baseline_audit,
)


def test_2025_full_catalog_unit_builder_zero_future_leakage() -> None:
    adapter = GuangdongAdapter()
    adapter._ensure_loaded()
    prof = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=18888,
        target_year=2025,
        as_of="2025-06-25T12:00:00Z",
        preferred_majors=["计算机"],
    )
    units = adapter.recall_units(prof, as_of="2025-06-25T12:00:00Z", allow_provisional=True)
    assert len(units) >= 60
    for u in units:
        assert u.target_year == 2025
        for h in u.historical_cutoffs:
            if h.get("year"):
                assert int(h["year"]) < 2025
        for m in u.majors:
            if m.historical_year is not None:
                assert int(m.historical_year) < 2025


def test_unlinked_groups_audit_exact_counts() -> None:
    root = _repo_root()
    adapter = GuangdongAdapter()
    adapter._ensure_loaded()
    group_gt = _load_actual_2025_group_gt(root)
    audit = evaluate_unlinked_groups_baseline_audit(adapter, group_gt)

    assert audit["total_2025_gt_groups"] == 2975
    assert audit["linked_groups"] == 1681
    assert audit["unlinked_groups"] == 1294
    assert audit["school_history_coverage_rate"] >= 0.75
    assert audit["zero_fit_school_median_proxy"]["overall"]["n"] == audit["school_has_pre2025_history_count"]


def test_layer2_major_calibration_runs_on_real_2025_majors() -> None:
    root = _repo_root()
    adapter = GuangdongAdapter()
    engine = QuantEngine()
    group_gt = _load_actual_2025_group_gt(root)
    major_gt = _load_actual_2025_major_gt(root)

    res = evaluate_layer2_major_calibration(
        adapter,
        engine,
        group_gt,
        major_gt,
        max_groups=80,
        n_simulations=400,
    )
    assert res["groups_evaluated"] == 80
    overall = res["overall"]
    assert overall["n_obs"] == 240
    assert 0.0 <= overall["layer2_model"]["brier_score"] <= 1.0
    assert 0.0 <= overall["layer2_model"]["ece_10bin"] <= 1.0
    assert overall["major_order_audit"]["excluded_leaked_into_top6_count"] == 0
    assert "empirical_major_premium_t4" in res["by_basis"]
    assert "seat_share_fallback" in res["by_basis"]


def test_full_catalog_45_slot_replay_and_eval_api(tmp_path: Path) -> None:
    root = _repo_root()
    adapter = GuangdongAdapter()
    engine = QuantEngine()
    group_gt = _load_actual_2025_group_gt(root)
    major_gt = _load_actual_2025_major_gt(root)

    rep = evaluate_full_catalog_45_slot_replay(
        adapter,
        engine,
        group_gt,
        major_gt,
        max_profiles=6,
        n_simulations=400,
    )
    assert rep["cases"] == 6
    for s_key in ("last_year_greedy_45", "v2_layer1_only_45", "v2_ru_cvar_45"):
        m = rep["overall"][s_key]
        assert m["cases"] == 6
        assert m["mean_slate_len"] is not None and m["mean_slate_len"] > 10.0

    client = TestClient(create_app(db_path=tmp_path / "eval_api.db", load_env=False))
    resp = client.get("/api/eval/summary")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["available"] is True
    assert "full_catalog_2025_eval" in payload
