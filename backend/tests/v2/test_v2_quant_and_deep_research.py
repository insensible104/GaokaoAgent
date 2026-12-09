"""Tests for Quant v3 (EB shrinkage, 2-factor MC + CVaR, SameRankBaseline, Pareto, Factors) and multi-round DeepResearch."""

from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient

from gaokao_v2.api.app import create_app
from gaokao_v2.core.deep_research import DeepResearchEngine
from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, MajorItem, PlanDiffSummary, WebSearchHit
from gaokao_v2.domains.gaokao.factors import DEFAULT_OPPORTUNITY_FACTORS, PlanChangeDiffFactor
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import _row_to_admission_unit
from gaokao_v2.eval.walkforward_eval import evaluate_rolling_origin_baselines
from models.game_matrix import MajorGroupRow, MajorOption, StrategyTag


class _DeterministicMockSearchClient:
    provider_name = "mock_search"

    def __init__(self) -> None:
        self.search_calls: list[str] = []
        self.fetch_calls: list[str] = []

    def is_configured(self) -> bool:
        return True

    def search(self, query: str, *, max_results: int = 4, search_depth: str = "basic") -> list[WebSearchHit]:
        self.search_calls.append(query)
        if "edu.cn" in query or ("招生章程" in query and len(self.search_calls) > 4):
            return [
                WebSearchHit(
                    title="高校本科招生网官方章程PDF",
                    url="https://zs.example.edu.cn/charter_2026.pdf",
                    snippet="2026年本科招生章程：药学专业不招色盲色弱，学费85000元/年，盘锦校区就读。",
                    score=0.95,
                    source_tier="official_edu",
                )
            ]
        return [
            WebSearchHit(
                title=f"公开评测：{query[:28]}",
                url=f"https://info.example.com/article/{len(self.search_calls)}",
                snippet="介绍专业培养与就业趋势，未列出官方章程体检条款。",
                score=0.72,
                source_tier="web_search",
            )
        ]

    def fetch_document(self, url: str, *, keywords: list[str] | None = None) -> str:
        self.fetch_calls.append(url)
        if url.endswith(".pdf"):
            return "官方章程原文摘录：药学类不招色盲色弱；学费85000元/年；转专业需大一绩点前20%。"
        return "公开网页摘录：近年来培养方案加强数理基础与工程实践。"


def test_quant_v3_two_factor_cvar_baseline_factors_and_stress_test() -> None:
    adapter = GuangdongAdapter()
    quant = QuantEngine()
    profile = ConcessionProfile(
        province="广东",
        subject_group="物理",
        score=611,
        rank=18888,
        target_year=2026,
        preferred_majors=["数理基础科学"],
        accept_remote_campus=True,
        accept_sino_foreign=True,
    )
    units = adapter.recall_units(profile, as_of="2026-06-25T12:00:00Z")
    r1 = quant.evaluate(profile=profile, units=units, as_of="2026-06-25T12:00:00Z")
    r2 = quant.evaluate(profile=profile, units=units, as_of="2026-06-25T12:00:00Z")

    assert r1.quant_digest == r2.quant_digest
    assert r1.same_rank_baseline is not None
    assert r1.same_rank_baseline.user_rank == 18888
    assert r1.same_rank_baseline.local_score_density > 0

    assert r1.portfolio_metrics is not None
    pm = r1.portfolio_metrics
    assert pm.n_simulations == 10000
    assert pm.cvar_90_downside_loss >= 0.0
    assert pm.pareto_frontier_count >= 1
    assert pm.slip_risk_rate >= pm.independent_slip_risk_rate

    top = r1.choices[0]
    assert top.monte_carlo is not None
    assert top.monte_carlo.min_rank_p05 <= top.monte_carlo.min_rank_p10 <= top.monte_carlo.min_rank_p50 <= top.monte_carlo.min_rank_p90 <= top.monte_carlo.min_rank_p95
    assert sum(top.monte_carlo.histogram_counts) == 10000
    assert 0.0 <= top.utility_min <= top.robust_utility <= top.utility_max <= 1.0
    assert len(top.factor_contributions) == len(DEFAULT_OPPORTUNITY_FACTORS)

    # Stress test with high correlation increases downside slip risk / CVaR vs low correlation
    pm_low, _ = quant.stress_test_slate(
        user_rank=18888, choices=r1.choices, macro_rho=0.05, sector_rho=0.05, risk_aversion_lambda=0.35
    )
    pm_high, _ = quant.stress_test_slate(
        user_rank=18888, choices=r1.choices, macro_rho=0.60, sector_rho=0.30, risk_aversion_lambda=0.60
    )
    assert pm_low is not None and pm_high is not None
    assert pm_high.slip_risk_rate >= pm_low.slip_risk_rate


def test_plan_change_factor_and_local_density_elasticity() -> None:
    quant = QuantEngine()
    prof = ConcessionProfile(province="广东", subject_group="物理", rank=20000, target_year=2026, preferred_majors=["计算机"])
    u_expand = AdmissionUnit(
        unit_id="GD-EXP-201",
        province="广东",
        subject_group="物理",
        institution_code="10001",
        institution_name="扩招高校",
        unit_code="201",
        target_year=2026,
        plan_quota=60,
        majors=[MajorItem(major_code="1", major_name="计算机科学与技术", plan_quota=60, is_target_match=True)],
        lineage_status="official_same",
        historical_cutoffs=[{"year": 2023, "rank": 20000}, {"year": 2024, "rank": 20000}, {"year": 2025, "rank": 20000}],
        data_status="OFFICIAL",
        prev_plan_quota=30,
        plan_diff=PlanDiffSummary(prev_year=2025, prev_plan_quota=30, plan_quota_delta=30, plan_change_rate=1.0),
        local_rank_density=1200,
    )
    res = quant.evaluate(profile=prof, units=[u_expand], as_of="2026-06-25T12:00:00Z")
    ch = res.choices[0]
    assert ch.unit.plan_diff is not None and ch.unit.plan_diff.plan_rank_shift > 0
    f_res = PlanChangeDiffFactor().evaluate(prof, ch.unit, ch.intra_unit)
    assert f_res.score > 0


def test_deep_research_multi_round_typed_writeback_and_stress_api(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "dr.db")
    mock_search = _DeterministicMockSearchClient()
    engine = DeepResearchEngine(search_client=mock_search, store=store, max_rounds=2)

    res = engine.research("大连理工大学盘锦校区 204组 招生章程与转专业", unit_id="GD-19141-204")
    assert res.rounds_executed == 2
    assert res.information_density >= 0.5
    pdf_cards = [c for c in res.evidence_cards if c.source_type == "official_pdf"]
    assert pdf_cards
    # Typed fact write-back extracted tuition=85000 & charter restrictions cleanly without magic rank numbers
    assert pdf_cards[0].effect_payload.get("tuition_annual") == 85000
    assert "色盲" in pdf_cards[0].effect_payload.get("charter_restrictions", [])

    # Cached replay skips duplicate network searches
    calls_before = len(mock_search.search_calls)
    res_cached = engine.research("大连理工大学盘锦校区 204组 招生章程与转专业", unit_id="GD-19141-204")
    assert len(mock_search.search_calls) == calls_before
    assert len(res_cached.sources) == len(res.sources)

    app = create_app(db_path=tmp_path / "api_dr.db", search_client=mock_search, load_env=False)
    client = TestClient(app)

    r_deep = client.post(
        "/api/research/deep",
        json={"topic": "华南理工大学计算机培养方案与保研", "institution_name": "华南理工大学", "max_rounds": 2},
    )
    assert r_deep.status_code == 200
    assert r_deep.json()["rounds_executed"] >= 1

    r_run = client.post(
        "/api/runs",
        json={
            "profile": {
                "province": "广东",
                "subject_group": "物理",
                "score": 611,
                "rank": 18888,
                "target_year": 2026,
                "preferred_majors": ["数理基础科学"],
                "delivery_mode": "self_service_draft",
            }
        },
    )
    assert r_run.status_code == 200
    rid = r_run.json()["run_id"]
    uid = r_run.json()["state"]["quant_result"]["choices"][0]["unit"]["unit_id"]

    # Stress test API works
    r_stress = client.post(
        f"/api/runs/{rid}/stress_test",
        json={"macro_rho": 0.55, "sector_rho": 0.30, "risk_aversion_lambda": 0.5},
    )
    assert r_stress.status_code == 200
    assert r_stress.json()["portfolio_metrics"]["correlation_rho"] == 0.55

    r_unit_dr = client.post(f"/api/runs/{rid}/research/{uid}", json={"max_rounds": 2, "attach_to_run": True})
    assert r_unit_dr.status_code == 200
    assert client.post(f"/api/runs/{rid}/replay").json()["verified"] is True


def test_student_t_heavy_tail_mc_sync_and_calibration_status() -> None:
    quant = QuantEngine()
    assert quant.STUDENT_T_DF == 4

    prof = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=20000,
        target_year=2026,
        preferred_majors=["计算机"],
    )
    u_official = AdmissionUnit(
        unit_id="GD-OFF-201",
        province="广东",
        subject_group="物理",
        institution_code="10001",
        institution_name="官方基线高校",
        unit_code="201",
        target_year=2026,
        plan_quota=30,
        majors=[MajorItem(major_code="1", major_name="计算机科学与技术", plan_quota=30, is_target_match=True)],
        lineage_status="official_same",
        historical_cutoffs=[
            {"year": 2023, "rank": 20500, "kind": "official_group_cutoff"},
            {"year": 2024, "rank": 19800, "kind": "official_group_cutoff"},
            {"year": 2025, "rank": 20100, "kind": "official_group_cutoff"},
        ],
        data_status="OFFICIAL",
    )
    u_proxy = AdmissionUnit(
        unit_id="GD-PRX-202",
        province="广东",
        subject_group="物理",
        institution_code="10002",
        institution_name="代理基线高校",
        unit_code="202",
        target_year=2026,
        plan_quota=25,
        majors=[MajorItem(major_code="1", major_name="计算机类", plan_quota=25, is_target_match=True)],
        lineage_status="lineage_matched_recode",
        historical_cutoffs=[
            {"year": 2024, "rank": 21000, "kind": "historical_major_max"},
            {"year": 2025, "rank": 20500, "kind": "historical_major_max"},
        ],
        data_status="PROVISIONAL",
    )
    u_empty = AdmissionUnit(
        unit_id="GD-EMP-203",
        province="广东",
        subject_group="物理",
        institution_code="10003",
        institution_name="无历史高校",
        unit_code="203",
        target_year=2026,
        plan_quota=20,
        majors=[MajorItem(major_code="1", major_name="计算机应用", plan_quota=20, is_target_match=True)],
        lineage_status="new_or_unknown",
        historical_cutoffs=[],
        data_status="PROVISIONAL",
    )

    # Start with n_simulations=2000 so evaluate() must re-simulate selected choices at 10,000 and sync fields
    res = quant.evaluate(
        profile=prof,
        units=[u_official, u_proxy, u_empty],
        as_of="2026-06-25T12:00:00Z",
        n_simulations=2000,
    )
    by_uid = {c.unit.unit_id: c for c in res.choices}
    assert by_uid["GD-OFF-201"].calibration_status == "official_calibrated"
    assert by_uid["GD-PRX-202"].calibration_status == "causal_conformal_proxy"
    assert by_uid["GD-EMP-203"].calibration_status == "uncalibrated_proxy"

    for uid in ("GD-OFF-201", "GD-PRX-202"):
        ch = by_uid[uid]
        mc = ch.monte_carlo
        assert mc is not None and mc.n_simulations == 10000
        # MC and choice quantile/probability sync
        assert ch.group_admission_score == mc.admission_prob
        assert ch.group_rank_p10 == mc.min_rank_p10
        assert ch.group_rank_p50 == mc.min_rank_p50
        assert ch.group_rank_p90 == mc.min_rank_p90
        # Student-t (df=4) tail ratio (p95-p05)/(p90-p10) > Gaussian 1.283
        tail_ratio = (mc.min_rank_p95 - mc.min_rank_p05) / max(1, mc.min_rank_p90 - mc.min_rank_p10)
        assert tail_ratio > 1.33

    assert res.portfolio_metrics is not None
    assert res.portfolio_metrics.slip_risk_rate >= res.portfolio_metrics.independent_slip_risk_rate

    # stress_test_slate with default correlation parameters matches evaluate() slip risk closely
    pm_same, _ = quant.stress_test_slate(
        user_rank=20000,
        choices=res.choices,
        macro_rho=quant.macro_rho,
        sector_rho=quant.sector_rho,
        risk_aversion_lambda=quant.risk_aversion_lambda,
        n_simulations=10000,
    )
    assert pm_same is not None
    assert abs(pm_same.slip_risk_rate - res.portfolio_metrics.slip_risk_rate) <= 0.005


def test_frozen_row_to_admission_unit_aggregates_pre_2025_history() -> None:
    prof = ConcessionProfile(province="广东", subject_group="物理", rank=35000, target_year=2025, preferred_majors=["计算机"])
    row_with_hist = MajorGroupRow(
        school_code="10580",
        school_name="测试学院",
        major_group_code="207",
        admission_prob=0.5,
        min_rank_pred=90505,
        rank_ci_lower=80000,
        rank_ci_upper=99000,
        quota=20,
        strategy_tag=StrategyTag.TARGET,
        major_options=[
            MajorOption(
                major_code="1",
                major_name="计算机科学与技术",
                plan_quota=10,
                historical_min_ranks={2022: 32701, 2023: 42735, 2024: 34781, 2025: 99999},
            ),
            MajorOption(
                major_code="2",
                major_name="软件工程",
                plan_quota=10,
                historical_min_ranks={2023: 37530, 2024: 35859},
            ),
        ],
    )
    unit = _row_to_admission_unit(row_with_hist, prof)
    assert [(c["year"], c["rank"], c["kind"]) for c in unit.historical_cutoffs] == [
        (2022, 32701, "historical_major_max"),
        (2023, 42735, "historical_major_max"),
        (2024, 35859, "historical_major_max"),
    ]

    row_no_hist = MajorGroupRow(
        school_code="19999",
        school_name="无历史学院",
        major_group_code="201",
        admission_prob=0.5,
        min_rank_pred=42000,
        rank_ci_lower=35000,
        rank_ci_upper=49000,
        quota=15,
        strategy_tag=StrategyTag.TARGET,
        major_options=[MajorOption(major_code="1", major_name="人工智能", plan_quota=15)],
    )
    unit_fb = _row_to_admission_unit(row_no_hist, prof)
    assert unit_fb.historical_cutoffs == [{"year": 2024, "rank": 42000, "kind": "frozen_proxy"}]


def test_rolling_origin_baselines_contains_four_methods_and_pre2025_pairs() -> None:
    ro = evaluate_rolling_origin_baselines(
        fit_years=(2022, 2023, 2024),
        eval_years=(2022, 2023, 2024),
        n_simulations=400,
    )
    assert ro["pre_2025_fit_pairs"] > 1000
    assert ro["fit_years"] == [2022, 2023, 2024]
    expected_methods = {
        "last_year",
        "robust_multi_year_median",
        "simple_linear_trend",
        "quant_engine_calibrated",
    }
    assert set(ro["pre_2025_fit_summary"].keys()) == expected_methods
    for method in expected_methods:
        row = ro["pre_2025_fit_summary"][method]
        assert row["n"] == ro["pre_2025_fit_pairs"]
        assert row["p50_mae"] > 0
        assert 0.0 <= row["interval_coverage_80pct"] <= 1.0
        assert row["interval_coverage_90pct"] >= row["interval_coverage_80pct"]
    for sl in ("1yr", "2+yr", "regime_break", "stable"):
        assert sl in ro["by_slice"]
        assert set(ro["by_slice"][sl].keys()) == expected_methods


def test_pillar_1a_structural_forecast_and_causal_rolling_origin() -> None:
    quant = QuantEngine()
    assert quant.POLICY_VERSION == "quant-v4.0-structural-layer2-ru-cvar-45"

    # Unit-level elasticity & mean-reversion behavior
    u_sch_expand = AdmissionUnit(
        unit_id="GD-SCH-201",
        province="广东",
        subject_group="物理",
        institution_code="10001",
        institution_name="整校扩招高校",
        unit_code="201",
        target_year=2026,
        plan_quota=20,
        lineage_status="official_same",
        historical_cutoffs=[
            {"year": 2024, "rank": 20000, "kind": "official_group_cutoff"},
            {"year": 2025, "rank": 20000, "kind": "official_group_cutoff"},
        ],
        data_status="OFFICIAL",
        plan_diff=PlanDiffSummary(
            prev_year=2025,
            prev_plan_quota=20,
            plan_quota_delta=0,
            plan_change_rate=0.0,
            school_prev_plan_quota=100,
            school_curr_plan_quota=150,
            school_plan_change_rate=0.50,
        ),
    )
    b_sch, _, _, shift_sch = quant._distribution_params(20000, u_sch_expand)
    assert b_sch > 20000.0 and shift_sch > 0

    u_rebound = AdmissionUnit(
        unit_id="GD-REB-201",
        province="广东",
        subject_group="物理",
        institution_code="10002",
        institution_name="大小年波动高校",
        unit_code="201",
        target_year=2026,
        plan_quota=20,
        lineage_status="official_same",
        historical_cutoffs=[
            {"year": 2024, "rank": 15000, "kind": "official_group_cutoff"},
            {"year": 2025, "rank": 24000, "kind": "official_group_cutoff"},
        ],
        data_status="OFFICIAL",
    )
    u_stable = AdmissionUnit(
        unit_id="GD-STB-201",
        province="广东",
        subject_group="物理",
        institution_code="10003",
        institution_name="平稳基准高校",
        unit_code="201",
        target_year=2026,
        plan_quota=20,
        lineage_status="official_same",
        historical_cutoffs=[
            {"year": 2024, "rank": 24000, "kind": "official_group_cutoff"},
            {"year": 2025, "rank": 24000, "kind": "official_group_cutoff"},
        ],
        data_status="OFFICIAL",
    )
    b_reb, _, adj_std_reb, shift_reb = quant._distribution_params(20000, u_rebound)
    b_stb, _, adj_std_stb, shift_stb = quant._distribution_params(20000, u_stable)
    assert b_reb == 24000.0 and shift_reb == 0
    assert b_stb == 24000.0 and shift_stb == 0
    assert adj_std_reb > adj_std_stb

    # Causal rolling-origin verification on BOTH pre-2025 (2022-2024) and held-out 2025
    ro = evaluate_rolling_origin_baselines(
        fit_years=(2022, 2023, 2024),
        eval_years=(2022, 2023, 2024, 2025),
        n_simulations=1000,
    )
    pre_qe = ro["pre_2025_fit_summary"]["quant_engine_calibrated"]
    pre_ly = ro["pre_2025_fit_summary"]["last_year"]
    assert pre_qe["p50_mae"] < pre_ly["p50_mae"]
    assert 0.76 <= pre_qe["interval_coverage_80pct"] <= 0.85
    assert 0.86 <= pre_qe["interval_coverage_90pct"] <= 0.93

    h25_qe = ro["heldout_2025_summary"]["quant_engine_calibrated"]
    h25_ly = ro["heldout_2025_summary"]["last_year"]
    assert h25_qe["n"] == 1681
    assert h25_qe["p50_mae"] < h25_ly["p50_mae"]
    assert h25_qe["pinball_p50"] < h25_ly["pinball_p50"]
    assert h25_qe["pinball_p90"] < h25_ly["pinball_p90"]
    assert 0.78 <= h25_qe["interval_coverage_80pct"] <= 0.82
    assert 0.87 <= h25_qe["interval_coverage_90pct"] <= 0.92
    assert ro["lineage_coverage"]["heldout_2025"]["linked_evaluated_groups"] == 1681
    assert ro["lineage_coverage"]["heldout_2025"]["total_gt_groups"] == 2975
    assert ro["lineage_coverage"]["heldout_2025"]["unlinked_new_groups"] == 1294
    assert set(ro["heldout_2025_by_subject"].keys()) == {"物理", "历史"}
    assert ro["evaluation_disclosures"]["proxy_vs_official_basis"]
    assert ro["evaluation_disclosures"]["test_set_reuse_disclosure"]
    assert h25_qe["win_rate_vs_last_year"] is not None and 0.55 <= h25_qe["win_rate_vs_last_year"] <= 0.70


def test_pillar_1b_layer2_conditional_reach_and_major_order() -> None:
    adapter = GuangdongAdapter()
    quant = QuantEngine()

    prof_good = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=18888,
        target_year=2026,
        preferred_majors=["数理基础科学"],
        excluded_majors=["药学"],
    )
    units_good = adapter.recall_units(prof_good, as_of="2026-06-25T12:00:00Z")
    pj_unit = next(u for u in units_good if u.unit_id == "GD-19141-204")
    assert pj_unit.plan_diff is not None
    assert pj_unit.plan_diff.school_prev_plan_quota is not None
    assert pj_unit.plan_diff.school_curr_plan_quota is not None
    assert pj_unit.plan_diff.school_plan_change_rate != 0.0

    res_good = quant.evaluate(profile=prof_good, units=[pj_unit], as_of="2026-06-25T12:00:00Z")
    intra_good = res_good.choices[0].intra_unit
    assert intra_good.layer2_basis == "empirical_major_premium_t4"
    assert intra_good.major_anchor_coverage == 1.0
    assert intra_good.conditional_preferred_major_prob is not None and intra_good.conditional_preferred_major_prob > 0.70
    assert intra_good.conditional_excluded_tail_prob is not None
    assert 1 <= len(intra_good.recommended_major_order) <= 6
    assert intra_good.recommended_major_order[0] == "数理基础科学"
    assert "药学" not in intra_good.recommended_major_order
    anchored_cushions = [c for c in intra_good.major_rank_cushions if c.has_historical_anchor]
    assert len(anchored_cushions) == 5
    assert all(c.conditional_reach_prob is not None and c.intra_group_log_premium is not None for c in anchored_cushions)

    # Borderline rank: conditional preferred prob drops and conditional excluded tail risk rises monotonically
    prof_tight = prof_good.model_copy(update={"rank": 28500})
    res_tight = quant.evaluate(profile=prof_tight, units=[pj_unit], as_of="2026-06-25T12:00:00Z")
    intra_tight = res_tight.choices[0].intra_unit
    assert intra_tight.conditional_preferred_major_prob is not None
    assert intra_tight.conditional_excluded_tail_prob is not None
    assert intra_tight.conditional_preferred_major_prob < intra_good.conditional_preferred_major_prob
    assert intra_tight.conditional_excluded_tail_prob > intra_good.conditional_excluded_tail_prob
    assert "药学" not in intra_tight.recommended_major_order


def test_pillar_1c_45_slot_correlated_ru_cvar_optimizer_and_overrides() -> None:
    adapter = GuangdongAdapter()
    quant = QuantEngine()

    prof_45 = ConcessionProfile(
        province="广东",
        subject_group="物理",
        score=611,
        rank=18888,
        target_year=2026,
        preferred_majors=["数理基础科学"],
        max_choices=45,
    )
    units_45 = adapter.recall_units(prof_45, as_of="2026-06-25T12:00:00Z")
    t0 = time.perf_counter()
    res_45 = quant.evaluate(profile=prof_45, units=units_45, as_of="2026-06-25T12:00:00Z")
    elapsed = time.perf_counter() - t0

    assert res_45.optimizer_mode == "correlated_ru_cvar_2opt"
    assert res_45.requested_max_choices == 45
    assert len(res_45.choices) >= 35
    assert elapsed < 2.0
    assert res_45.portfolio_metrics is not None
    assert res_45.portfolio_metrics.slip_risk_rate >= res_45.portfolio_metrics.independent_slip_risk_rate
    assert any(c.unit.unit_id == "GD-19141-204" and c.order_index <= 12 for c in res_45.choices)

    # Top-rank profile (rank <= 2000) still gets rich 45-choice recall
    prof_top = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=500,
        target_year=2026,
        preferred_majors=["计算机", "电子信息"],
        max_choices=45,
    )
    units_top = adapter.recall_units(prof_top, as_of="2026-06-25T12:00:00Z")
    res_top = quant.evaluate(profile=prof_top, units=units_top, as_of="2026-06-25T12:00:00Z")
    assert len(res_top.choices) >= 35

    # Respect excluded_unit_ids, max_per_sector, min_safe_anchors, risk_aversion_lambda overrides
    excluded_uid = res_45.choices[0].unit.unit_id
    res_ovr = quant.evaluate(
        profile=prof_45,
        units=units_45,
        as_of="2026-06-25T12:00:00Z",
        max_choices=15,
        excluded_unit_ids={excluded_uid},
        min_safe_anchors=3,
        max_per_sector=4,
        risk_aversion_lambda=0.60,
    )
    assert res_ovr.requested_max_choices == 15
    assert all(c.unit.unit_id != excluded_uid for c in res_ovr.choices)
    assert res_ovr.filtered_out_summary.get("excluded_unit_id", 0) >= 1
    from collections import Counter
    sec_counts = Counter(c.unit.sector_tag for c in res_ovr.choices)
    assert all(cnt <= 4 for cnt in sec_counts.values())
    clean_safe_cnt = sum(1 for c in res_ovr.choices if c.strategy_band == "SAFE" and c.safe_anchor_eligible)
    assert clean_safe_cnt >= 3
