"""Tests for Event-Driven Local Parallel-Admission Clearinghouse, Spillover Cascades, and Persona Interview."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from gaokao_v2.api.app import create_app
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ConcessionProfile,
    MajorItem,
    MarketShockEvent,
    ModelResponse,
)
from gaokao_v2.domains.gaokao.market_clearinghouse import LocalMarketClearinghouse, detect_critical_regime
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


def _make_sample_pool() -> tuple[ConcessionProfile, list[AdmissionUnit]]:
    profile = ConcessionProfile(
        province="广东",
        subject_group="物理",
        score=611,
        rank=18888,
        target_year=2026,
        as_of="2026-06-25T12:00:00Z",
        preferred_majors=["计算机", "数理基础科学"],
        delivery_mode="self_service_draft",
    )
    units: list[AdmissionUnit] = []
    # Mix of critical (regime_break / small quota / dip) and normal competing groups around 15k-28k
    specs = [
        ("GD-10141-204", "大连理工大学(盘锦校区)", "204", 19500, 18, "regime_break", False, None, [{"year": 2024, "min_rank": 16000}, {"year": 2025, "min_rank": 19500}]),
        ("GD-10001-201", "华南示例大学A", "201", 17200, 35, "official_same", False, 6000, [{"year": 2024, "min_rank": 17000}, {"year": 2025, "min_rank": 17200}]),
        ("GD-10002-202", "理工示例大学B", "202", 18400, 40, "official_same", False, 6000, [{"year": 2024, "min_rank": 18200}, {"year": 2025, "min_rank": 18400}]),
        ("GD-10003-203", "电子示例大学C", "203", 19200, 6, "official_same", False, 6000, [{"year": 2024, "min_rank": 19100}, {"year": 2025, "min_rank": 19200}]),
        ("GD-10004-205", "安全示例大学D", "205", 21500, 45, "official_same", False, 6000, [{"year": 2024, "min_rank": 21300}, {"year": 2025, "min_rank": 21500}]),
        ("GD-10005-206", "保底示例大学E", "206", 24000, 50, "official_same", False, 6000, [{"year": 2024, "min_rank": 23800}, {"year": 2025, "min_rank": 24000}]),
        ("GD-10006-207", "高收费合作学院F", "207", 20500, 30, "official_same", True, 65000, [{"year": 2024, "min_rank": 20200}, {"year": 2025, "min_rank": 20500}]),
    ]
    for uid, name, code, rk, quota, lin, sino, tuition, hist in specs:
        units.append(
            AdmissionUnit(
                unit_id=uid,
                province="广东",
                subject_group="物理",
                institution_code=uid.split("-")[1],
                institution_name=name,
                unit_code=code,
                target_year=2026,
                plan_quota=quota,
                is_sino_foreign=sino,
                tuition_annual=tuition,
                lineage_status=lin,  # type: ignore[arg-type]
                historical_cutoffs=hist,
                annual_bucket_count=len(hist),
                official_observation_count=len(hist),
                data_status="OFFICIAL" if lin == "official_same" else "PROVISIONAL",
                majors=[
                    MajorItem(major_code="01", major_name="数理基础科学", plan_quota=max(1, quota // 2), is_target_match=True),
                    MajorItem(major_code="02", major_name="应用化学", plan_quota=max(1, quota - quota // 2), is_target_match=False),
                ],
            )
        )
    return profile, units


def test_clearinghouse_crowding_monotonicity_and_spillover_cascade() -> None:
    profile, units = _make_sample_pool()
    quant = QuantEngine()
    q_res = quant.evaluate(
        profile=profile,
        units=units,
        as_of="2026-06-25T12:00:00Z",
        allow_provisional=True,
        max_choices=7,
        n_simulations=1000,
    )
    ch = LocalMarketClearinghouse()
    target_id = "GD-10141-204"
    event = MarketShockEvent(
        event_id="ev_crowd",
        shock_type="rebound_squeeze",
        title="盘锦 204 攻略爆火拥挤反弹",
        description="全网攻略推荐导致同分段高分涌入",
        target_unit_ids=[target_id],
        intensity=0.85,
    )
    res = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=event,
        n_applicants=2500,
        n_rounds=10,
        only_critical_triggers=False,
        seed=123,
    )
    assert res.competing_units_count == 7
    target_delta = next(d for d in res.unit_deltas if d.unit_id == target_id)
    # Crowding surge MUST make the target unit harder (smaller cutoff rank -> negative cutoff_rank_shift)
    assert target_delta.cutoff_rank_shift < 0
    assert target_delta.shocked_admit_prob <= target_delta.baseline_admit_prob + 1e-6
    assert target_delta.displaced_applicants > 0 or len(res.spillover_edges) > 0

    # When targeting a non-critical normal unit with only_critical_triggers=True, shock triggers 0 units!
    normal_unit = units[1]  # GD-10001-201 official_same, quota 35
    is_crit, _ = detect_critical_regime(normal_unit)
    assert is_crit is False
    res_gated = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=MarketShockEvent(
            event_id="ev_norm_gated",
            shock_type="crowding_surge",
            title="常规组不触发",
            description="only_critical_triggers=True test",
            target_unit_ids=[normal_unit.unit_id],
            intensity=0.80,
        ),
        n_applicants=2000,
        n_rounds=6,
        only_critical_triggers=True,
        seed=123,
    )
    assert res_gated.slate_impact.critical_trigger_count == 0


def test_clearinghouse_quota_cut_and_deterministic_replay() -> None:
    profile, units = _make_sample_pool()
    quant = QuantEngine()
    q_res = quant.evaluate(
        profile=profile,
        units=units,
        as_of="2026-06-25T12:00:00Z",
        allow_provisional=True,
        max_choices=7,
        n_simulations=1000,
    )
    ch = LocalMarketClearinghouse()
    target_id = "GD-10002-202"
    ev = MarketShockEvent(
        event_id="ev_quota",
        shock_type="plan_quota_shock",
        title="缩招 40% 冲击",
        description="供给突然收缩",
        target_unit_ids=[target_id],
        intensity=0.80,
        quota_delta_pct=-0.40,
    )
    r1 = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2000,
        n_rounds=8,
        seed=77,
    )
    r2 = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2000,
        n_rounds=8,
        seed=77,
    )
    d1 = next(d for d in r1.unit_deltas if d.unit_id == target_id)
    d2 = next(d for d in r2.unit_deltas if d.unit_id == target_id)
    assert d1.cutoff_rank_shift < 0
    assert d1.shocked_cutoff_p50 == d2.shocked_cutoff_p50
    assert r1.slate_impact.shocked_slip_risk_rate == r2.slate_impact.shocked_slip_risk_rate


def test_market_sim_and_persona_interview_fastapi_e2e(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "sim_api.db", load_env=False)
    client = TestClient(app)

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

    r_sim = client.post(
        f"/api/runs/{rid}/market_sim",
        json={
            "shock_type": "rebound_squeeze",
            "title": "盘锦攻略刷屏反弹拥挤",
            "target_unit_ids": [uid],
            "intensity": 0.75,
            "n_applicants": 2500,
            "n_rounds": 8,
            "only_critical_triggers": False,
            "use_llm_personas": False,
        },
    )
    assert r_sim.status_code == 200, r_sim.text
    sim_body = r_sim.json()
    assert len(sim_body["persona_reactions"]) == 5
    assert sim_body["competing_units_count"] >= 1
    sim_id = sim_body["simulation_id"]

    r_iv = client.post(
        f"/api/runs/{rid}/market_sim/interview",
        json={
            "simulation_id": sim_id,
            "persona_id": "anxious_parent",
            "question": "为什么你们会把热门保底组挤爆？",
            "use_llm": False,
        },
    )
    assert r_iv.status_code == 200, r_iv.text
    iv_body = r_iv.json()
    assert iv_body["persona_id"] == "anxious_parent"
    assert len(iv_body["answer"]) > 20

    r_eval = client.get("/api/eval/summary")
    assert r_eval.status_code == 200
    assert r_eval.json()["market_sim_backtest"] is not None


def test_cross_examine_personas_and_evidence_context_api(tmp_path: Path) -> None:
    calls: list[dict] = []

    class _StubSandboxClient:
        def configured_provider(self):  # type: ignore[no-untyped-def]
            return ("local", "ollama", "http://127.0.0.1:11434/v1", "qwen4")

        def configured_vision_model(self):  # type: ignore[no-untyped-def]
            return "local:qwen4"

        def check_ollama_warm(self, timeout_seconds: float = 0.8) -> bool:
            return True

        @property
        def vcr_mode(self) -> str:
            return "off"

        def complete_json(self, *, prompt: str, system: str, schema_name: str, temperature: float = 0.0, reasoning_effort: str | None = None) -> ModelResponse:
            calls.append({"schema_name": schema_name, "reasoning_effort": reasoning_effort, "prompt": prompt})
            if schema_name == "persona_market_reactions":
                return ModelResponse(
                    mode="llm",
                    model_name="local:qwen4",
                    parsed={
                        "personas": [
                            {
                                "persona_id": "anxious_parent",
                                "stance": "surge_in",
                                "crowding_shift": 0.28,
                                "safety_buffer_shift": 0.22,
                                "rationale": "结合目标院校章程特征，家长群体担忧滑档而集中提前填报。",
                            }
                        ]
                    },
                )
            if schema_name == "persona_cross_exam_v1":
                return ModelResponse(
                    mode="llm",
                    model_name="local:qwen4",
                    parsed={
                        "entries": [
                            {
                                "persona_id": "anxious_parent",
                                "argument": "保底组因前排挤出而顺延承压。",
                                "counterpoint_to": "反驳捡漏套利盘的乐观判断",
                                "referenced_unit_ids": ["GD-10141-204", "FAKE-UNIT-999"],
                            },
                            {
                                "persona_id": "arbitrage_hunter",
                                "argument": "进组后有92%的概率录取到目标专业",
                                "counterpoint_to": "应被过滤的违规话术",
                                "referenced_unit_ids": [],
                            },
                        ],
                        "divergence_summary": "求稳踩踏派与套利分流派对保底安全垫厚度存在明显分歧。",
                        "vulnerable_unit_ids": ["GD-10141-204", "FAKE-UNIT-999"],
                    },
                )
            return ModelResponse(mode="fallback")

        def complete_vision_json(self, **kwargs):  # type: ignore[no-untyped-def]
            return ModelResponse(mode="fallback")

    app = create_app(db_path=tmp_path / "cross_api.db", model_client=_StubSandboxClient(), load_env=False)  # type: ignore[arg-type]
    client = TestClient(app)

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

    r_sim = client.post(
        f"/api/runs/{rid}/market_sim",
        json={
            "shock_type": "rebound_squeeze",
            "title": "盘锦攻略反弹拥挤",
            "target_unit_ids": [uid],
            "intensity": 0.75,
            "n_applicants": 2500,
            "n_rounds": 8,
            "use_llm_personas": True,
            "reasoning_mode": "deep",
        },
    )
    assert r_sim.status_code == 200, r_sim.text
    sim_id = r_sim.json()["simulation_id"]
    assert any(c["schema_name"] == "persona_market_reactions" and c["reasoning_effort"] == "low" for c in calls)

    # Deterministic cross-examination
    r_ce_det = client.post(
        f"/api/runs/{rid}/market_sim/cross_examine",
        json={"simulation_id": sim_id, "question": "前排拥挤为何会击穿保底组？", "use_llm": False},
    )
    assert r_ce_det.status_code == 200, r_ce_det.text
    ce_det = r_ce_det.json()
    assert ce_det["mode"] == "deterministic"
    assert len(ce_det["entries"]) >= 2

    # LLM cross-examination filters fake unit_ids and illegal intra-group probabilities
    r_ce_llm = client.post(
        f"/api/runs/{rid}/market_sim/cross_examine",
        json={"simulation_id": sim_id, "question": "前排拥挤为何会击穿保底组？", "use_llm": True, "reasoning_mode": "deep"},
    )
    assert r_ce_llm.status_code == 200, r_ce_llm.text
    ce_llm = r_ce_llm.json()
    assert ce_llm["mode"] == "llm"
    assert "FAKE-UNIT-999" not in ce_llm["vulnerable_unit_ids"]
    for entry in ce_llm["entries"]:
        assert "FAKE-UNIT-999" not in entry["referenced_unit_ids"]
        assert "92%的概率录取" not in entry["argument"]


def test_equilibrium_trajectory_phases_replay_and_performance() -> None:
    profile, units = _make_sample_pool()
    quant = QuantEngine()
    q_res = quant.evaluate(
        profile=profile,
        units=units,
        as_of="2026-06-25T12:00:00Z",
        allow_provisional=True,
        max_choices=7,
        n_simulations=800,
    )
    ch = LocalMarketClearinghouse()
    ev = MarketShockEvent(
        event_id="ev_eq_phases",
        shock_type="rebound_squeeze",
        title="多步虚拟对弈相变验证",
        description="检验 1-shot 向后兼容、阶段演化、零冲击不动点与确定性重放",
        target_unit_ids=["GD-10141-204"],
        intensity=0.80,
    )

    # 1. Backward compatibility: default & explicit n_timesteps=1 emit bit-identical results
    r_default = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=1500,
        n_rounds=6,
        seed=42,
    )
    r_1shot = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=1500,
        n_rounds=6,
        n_timesteps=1,
        seed=42,
    )
    assert r_1shot.n_timesteps == 1
    assert r_1shot.converged is True
    assert r_1shot.final_cutoff_l_inf_delta == 0.0
    assert len(r_1shot.trajectory) == 1
    assert r_1shot.trajectory[0].timestep == 1
    assert r_1shot.trajectory[0].phase == "initial_shock"
    assert [d.shocked_cutoff_p50 for d in r_default.unit_deltas] == [d.shocked_cutoff_p50 for d in r_1shot.unit_deltas]

    # 2. Multi-step trajectory phases & deterministic replay
    r_eq_a = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2000,
        n_rounds=8,
        n_timesteps=5,
        equilibrium_damping=0.45,
        enable_deadline_panic=True,
        seed=99,
    )
    r_eq_b = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2000,
        n_rounds=8,
        n_timesteps=5,
        equilibrium_damping=0.45,
        enable_deadline_panic=True,
        seed=99,
    )
    assert r_eq_a.n_timesteps == 5
    assert [s.timestep for s in r_eq_a.trajectory] == [1, 2, 3, 4, 5]
    assert [s.phase for s in r_eq_a.trajectory] == [
        "initial_shock",
        "crowding_adaptation",
        "crowding_adaptation",
        "crowding_adaptation",
        "deadline_panic",
    ]
    assert r_eq_a.trajectory == r_eq_b.trajectory
    assert [d.shocked_cutoff_p50 for d in r_eq_a.unit_deltas] == [d.shocked_cutoff_p50 for d in r_eq_b.unit_deltas]
    for snap in r_eq_a.trajectory:
        assert 1 <= len(snap.top_crowded_units) <= 5
        for item in snap.top_crowded_units:
            assert {"unit_id", "label", "demand_ratio", "cutoff_p50", "shift_vs_base"} <= set(item.keys())

    # 3. enable_deadline_panic=False stays in crowding_adaptation
    r_no_panic = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=1500,
        n_rounds=6,
        n_timesteps=5,
        enable_deadline_panic=False,
        seed=99,
    )
    assert [s.phase for s in r_no_panic.trajectory] == [
        "initial_shock",
        "crowding_adaptation",
        "crowding_adaptation",
        "crowding_adaptation",
        "crowding_adaptation",
    ]

    # 4. Zero-shock counterfactual invariant
    ev_zero = MarketShockEvent(
        event_id="ev_zero",
        shock_type="crowding_surge",
        title="零冲击对照",
        description="无外生冲击下基线均衡与反事实均衡完全一致",
        target_unit_ids=["GD-10141-204"],
        intensity=0.0,
        quota_delta_pct=0.0,
    )
    r_zero = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev_zero,
        n_applicants=1500,
        n_rounds=6,
        n_timesteps=5,
        seed=77,
    )
    assert all(d.cutoff_rank_shift == 0 and d.prob_delta == 0.0 for d in r_zero.unit_deltas)

    # 5. Fast vectorized wall-clock performance at N=4000, R=12, T=5, M=80 (< 2.0s)
    large_pool = list(units)
    for k in range(len(large_pool), 80):
        rk_k = 15000 + k * 140
        large_pool.append(
            AdmissionUnit(
                unit_id=f"GD-9{k:04d}-201",
                province="广东",
                subject_group="物理",
                institution_code=f"9{k:04d}",
                institution_name=f"竞争院校{k}",
                unit_code="201",
                target_year=2026,
                plan_quota=20 + (k % 30),
                lineage_status="official_same",
                historical_cutoffs=[{"year": 2024, "min_rank": rk_k - 200}, {"year": 2025, "min_rank": rk_k}],
                annual_bucket_count=2,
                official_observation_count=2,
                data_status="OFFICIAL",
                majors=[MajorItem(major_code="01", major_name="计算机科学与技术", plan_quota=20)],
            )
        )
    r_fast = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=large_pool,
        event=ev,
        n_applicants=4000,
        n_rounds=12,
        n_timesteps=5,
        equilibrium_damping=0.45,
        seed=42,
    )
    assert r_fast.competing_units_count == 80
    assert len(r_fast.trajectory) == 5
    assert r_fast.elapsed_ms < 2000.0


def test_equilibrium_moderates_oneshot_overshoot_with_monotonicity() -> None:
    profile, units = _make_sample_pool()
    quant = QuantEngine()
    q_res = quant.evaluate(
        profile=profile,
        units=units,
        as_of="2026-06-25T12:00:00Z",
        allow_provisional=True,
        max_choices=7,
        n_simulations=1000,
    )
    ch = LocalMarketClearinghouse()
    target_id = "GD-10141-204"
    ev = MarketShockEvent(
        event_id="ev_overshoot",
        shock_type="rebound_squeeze",
        title="盘锦 204 拥挤反弹与套利逃离均衡",
        description="检验 5 步适应性均衡对 1-shot 过度冲击的收敛修正",
        target_unit_ids=[target_id],
        intensity=0.85,
    )
    r1 = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2500,
        n_rounds=10,
        n_timesteps=1,
        seed=123,
    )
    r5 = ch.simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=units,
        event=ev,
        n_applicants=2500,
        n_rounds=10,
        n_timesteps=5,
        equilibrium_damping=0.45,
        seed=123,
    )
    d1 = next(d for d in r1.unit_deltas if d.unit_id == target_id)
    d5 = next(d for d in r5.unit_deltas if d.unit_id == target_id)

    # Surging target MUST still shift harder (cutoff_rank_shift < 0)
    assert d1.cutoff_rank_shift < 0
    assert d5.cutoff_rank_shift < 0
    # Multi-step adaptive fleeing moderates unrealistic 1-shot overshoot
    assert abs(d5.cutoff_rank_shift) < abs(d1.cutoff_rank_shift)
    assert r5.converged is True
    band_width = float(max(2000, r5.local_rank_max - r5.local_rank_min))
    assert r5.final_cutoff_l_inf_delta <= max(150.0, 0.015 * band_width)
