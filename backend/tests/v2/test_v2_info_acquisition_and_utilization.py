"""Tests for Tiered Source Routing, Conflict Arbitration, Entity Fact Cache, and Seed-to-Sandbox."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gaokao_v2.core.deep_research import DeepResearchEngine
from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.fact_compiler import compile_and_resolve_facts
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ConcessionProfile,
    EvidenceCard,
    MajorItem,
    ModelResponse,
    WebSearchHit,
)
from gaokao_v2.domains.gaokao.market_clearinghouse import LocalMarketClearinghouse
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.domains.gaokao.web_research import (
    MARKETING_EXCLUDE_DOMAINS,
    OFFICIAL_HARD_DOMAINS,
    _classify_source_tier,
)


class _RoutedMockSearchClient:
    provider_name = "mock_tavily"

    def __init__(self, responses_by_route: dict[str, list[WebSearchHit]]) -> None:
        self.responses_by_route = responses_by_route
        self.calls: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return True

    def search(
        self,
        query: str,
        *,
        max_results: int = 4,
        search_depth: str = "basic",
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
    ) -> list[WebSearchHit]:
        self.calls.append(
            {
                "query": query,
                "include_domains": include_domains,
                "exclude_domains": exclude_domains,
            }
        )
        if include_domains:
            return list(self.responses_by_route.get("official", []))[:max_results]
        if exclude_domains:
            return list(self.responses_by_route.get("balanced", []))[:max_results]
        return list(self.responses_by_route.get("community", []))[:max_results]

    def fetch_document(self, url: str, *, keywords: list[str] | None = None) -> str:
        return "2026年官方招生章程规定：中外合作办学学费 68000 元/学年，英语单科不低于115分，仅限英语语种，转专业零门槛。"


def test_tiered_source_routing_blocks_marketing_pollution() -> None:
    assert _classify_source_tier("https://zsb.dlut.edu.cn/2026/charter.pdf") == "official_edu"
    assert _classify_source_tier("https://gaokao.chsi.com.cn/zsgs/") == "semi_official"
    assert _classify_source_tier("https://m.zhaosheng.com/381136.html") == "social_media"
    assert _classify_source_tier("https://www.sohu.com/a/12345") == "social_media"
    assert _classify_source_tier("https://www.zhihu.com/question/999") == "social_media"

    # Low-authority social/marketing sources MUST NOT emit hard-constraint effect payloads!
    low_hits = [
        WebSearchHit(
            title="某自媒体瞎编学费",
            url="https://m.zhaosheng.com/999.html",
            snippet="学费 5000 元/学年，英语不低于90分。",
            source_tier=_classify_source_tier("https://m.zhaosheng.com/999.html"),  # type: ignore[arg-type]
        )
    ]
    facts, conflicts, eff, _ = compile_and_resolve_facts(
        low_hits,
        entity_key="GD-10141-204",
        target_year=2026,
        unit_id="GD-10141-204",
        institution_name="大连理工大学(盘锦校区)",
    )
    assert "tuition_annual" not in eff
    assert "single_subject_requirements" not in eff
    assert not any(f.dimension == "charter_hard_rules" for f in facts)
    assert len(conflicts) == 0


def test_temporal_authority_conflict_resolution_and_quant_writeback() -> None:
    hits = [
        WebSearchHit(
            title="2024 往年汇编帖子",
            url="https://zhihu.com/question/old-2024",
            snippet="2024年听说学费 6000 元/学年，英语不低于90分。",
            source_tier="social_media",
            score=0.9,
        ),
        WebSearchHit(
            title="2024 普通资讯站汇总",
            url="https://gaokao.eol.cn/2024/info.html",
            snippet="2024年招生章程学费 50000 元/学年，英语不低于105分。",
            source_tier="semi_official",
            score=0.8,
        ),
        WebSearchHit(
            title="2026年学校官方本科招生章程",
            url="https://zsb.example.edu.cn/2026/charter.pdf",
            snippet="2026年学费 65000 元/学年，外语单科不低于120分，仅限英语，转专业零门槛，保研率 32.5%。",
            source_tier="official_edu",
            score=0.95,
        ),
    ]
    facts, conflicts, eff, _ = compile_and_resolve_facts(
        hits,
        entity_key="GD-99999-201",
        target_year=2026,
        unit_id="GD-99999-201",
        institution_name="示例高校",
    )
    assert eff["tuition_annual"] == 65000
    assert eff["single_subject_requirements"]["英语"] == 120
    assert eff["foreign_language_req"] == "仅限英语"
    assert eff["transfer_policy"] == "宽松/零门槛"
    assert eff["postgrad_rate_pct"] == 32.5
    assert any(c.field_name == "tuition_annual" and c.winning_value == 65000 and c.overridden_value == 6000 for c in conflicts)

    # QuantEngine writes back typed facts and hard-filters unqualified applicant profiles!
    unit = AdmissionUnit(
        unit_id="GD-99999-201",
        province="广东",
        subject_group="物理",
        institution_code="99999",
        institution_name="示例高校",
        unit_code="201",
        target_year=2026,
        plan_quota=30,
        lineage_status="official_same",
        historical_cutoffs=[{"year": 2024, "rank": 18000}, {"year": 2025, "rank": 18500}],
        annual_bucket_count=2,
        official_observation_count=2,
        data_status="OFFICIAL",
        majors=[MajorItem(major_code="01", major_name="计算机", plan_quota=30, is_target_match=True)],
    )
    card = EvidenceCard(
        card_id="c_auth_1",
        unit_id=unit.unit_id,
        kind="hard_constraint",
        claim="官方章程硬性条件",
        source_title="2026招生章程",
        source_url="https://zsb.example.edu.cn/2026/charter.pdf",
        source_type="official_pdf",
        status="admitted",
        effect_payload=eff,
    )
    qe = QuantEngine()

    # English 110 < 120 -> MUST be filtered out as single_subject_below_charter!
    prof_low_eng = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=17000,
        target_year=2026,
        preferred_majors=["计算机"],
        subject_scores={"英语": 110},
    )
    res_low = qe.evaluate(profile=prof_low_eng, units=[unit], admitted_evidence=[card], n_simulations=500)
    assert res_low.filtered_out_summary.get("single_subject_below_charter") == 1
    assert len(res_low.choices) == 0

    # Japanese applicant -> MUST be filtered out as foreign_language_mismatch!
    prof_jp = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=17000,
        target_year=2026,
        preferred_majors=["计算机"],
        foreign_language="日语",
    )
    res_jp = qe.evaluate(profile=prof_jp, units=[unit], admitted_evidence=[card], n_simulations=500)
    assert res_jp.filtered_out_summary.get("foreign_language_mismatch") == 1
    assert len(res_jp.choices) == 0

    # Qualified English 130 applicant -> passes filter and shows transfer policy & postgrad rate
    prof_ok = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=17000,
        target_year=2026,
        preferred_majors=["计算机"],
        subject_scores={"英语": 130},
        foreign_language="英语",
    )
    res_ok = qe.evaluate(profile=prof_ok, units=[unit], admitted_evidence=[card], n_simulations=500)
    assert len(res_ok.choices) == 1
    conds_joined = " ".join(res_ok.choices[0].intra_unit.worst_case_conditions)
    assert "32.5%" in conds_joined
    assert "零门槛" in conds_joined


def test_entity_fact_store_cross_user_reuse_and_seed_to_sandbox(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "facts.db")
    mock = _RoutedMockSearchClient(
        {
            "official": [
                WebSearchHit(
                    title="2026 官方章程",
                    url="https://zsb.dlut.edu.cn/2026/pj.pdf",
                    snippet="学费 85000 元/学年，拆组单列，英语不低于115分。",
                    source_tier="official_edu",
                    score=0.95,
                )
            ],
            "balanced": [
                WebSearchHit(
                    title="培养方案与保研公示",
                    url="https://pj.dlut.edu.cn/peiyang.html",
                    snippet="保研率 24.5%，大一下可申请转专业，转专业考核。",
                    source_tier="official_edu",
                    score=0.88,
                )
            ],
            "community": [
                WebSearchHit(
                    title="2025 盘锦断档攻略全网疯抢大年挤爆讨论",
                    url="https://www.zhihu.com/question/panjin204",
                    snippet="去年断档今年攻略刷屏，同分段考生疯抢挤爆。",
                    source_tier="social_media",
                    score=0.82,
                )
            ],
        }
    )
    engine = DeepResearchEngine(search_client=mock, store=store, max_rounds=1)
    persp_1 = [
        ("charter_hard_rules", "official", "盘锦校区 2026 招生章程"),
        ("program_quality", "balanced", "盘锦校区 转专业 保研"),
        ("market_crowding_signal", "community", "盘锦校区 断档 避坑 挤爆"),
    ]
    r1 = engine.research(
        "用户A提问：盘锦204招生章程",
        unit_id="GD-10141-204",
        entity_key="GD-10141-204",
        target_year=2026,
        official_domains=OFFICIAL_HARD_DOMAINS,
        exclude_domains=MARKETING_EXCLUDE_DOMAINS,
        perspective_queries=persp_1,
        institution_name="大连理工大学(盘锦校区)",
    )
    assert r1.cache_hits == 0
    assert r1.cache_misses == 3
    assert len(mock.calls) == 3
    # Official route passed whitelist + blacklist (thread-order independent under parallel ToolScheduler)
    official_call = next(c for c in mock.calls if "招生章程" in c["query"])
    assert official_call["include_domains"] == OFFICIAL_HARD_DOMAINS
    assert official_call["exclude_domains"] == MARKETING_EXCLUDE_DOMAINS
    assert len(r1.suggested_market_shocks) >= 1
    assert r1.suggested_market_shocks[0].shock_type == "rebound_squeeze"

    # Second student asks completely different wording for the SAME entity -> hits EntityFactStore with 0 extra network calls!
    calls_before = len(mock.calls)
    persp_2 = [
        ("charter_hard_rules", "official", "大工盘锦204 学费 英语单科"),
        ("program_quality", "balanced", "大工盘锦 培养质量 深造"),
        ("market_crowding_signal", "community", "大工盘锦 攻略热度"),
    ]
    r2 = engine.research(
        "用户B换了个问法：大工盘锦204贵不贵能不能保研",
        unit_id="GD-10141-204",
        entity_key="GD-10141-204",
        target_year=2026,
        official_domains=OFFICIAL_HARD_DOMAINS,
        exclude_domains=MARKETING_EXCLUDE_DOMAINS,
        perspective_queries=persp_2,
        institution_name="大连理工大学(盘锦校区)",
    )
    assert len(mock.calls) == calls_before
    assert r2.cache_hits == 3
    assert r2.cache_misses == 0
    assert any(cf.cached for cf in r2.compiled_facts)

    # force_refresh=True bypasses cache and re-fetches!
    r3 = engine.research(
        "用户C强制刷新",
        unit_id="GD-10141-204",
        entity_key="GD-10141-204",
        target_year=2026,
        force_refresh=True,
        official_domains=OFFICIAL_HARD_DOMAINS,
        exclude_domains=MARKETING_EXCLUDE_DOMAINS,
        perspective_queries=persp_2,
        institution_name="大连理工大学(盘锦校区)",
    )
    assert len(mock.calls) > calls_before
    assert r3.cache_hits == 0

    # Feed compiled MarketShockEvent directly into LocalMarketClearinghouse with competing neighbors (Seed-to-Sandbox)!
    unit = AdmissionUnit(
        unit_id="GD-10141-204",
        province="广东",
        subject_group="物理",
        institution_code="10141",
        institution_name="大连理工大学(盘锦校区)",
        unit_code="204",
        target_year=2026,
        plan_quota=20,
        lineage_status="regime_break",
        historical_cutoffs=[{"year": 2024, "rank": 16000}, {"year": 2025, "rank": 19200}],
        majors=[MajorItem(major_code="01", major_name="数理基础科学", plan_quota=20, is_target_match=True)],
    )
    competitors = [
        AdmissionUnit(
            unit_id=f"GD-1090{i}-20{i}",
            province="广东",
            subject_group="物理",
            institution_code=f"1090{i}",
            institution_name=f"邻近竞争高校{i}",
            unit_code=f"20{i}",
            target_year=2026,
            plan_quota=35,
            lineage_status="official_same",
            historical_cutoffs=[{"year": 2024, "rank": rk - 200}, {"year": 2025, "rank": rk}],
            majors=[MajorItem(major_code="01", major_name="数理基础科学", plan_quota=35, is_target_match=True)],
        )
        for i, rk in enumerate((17400, 18800, 21200), 1)
    ]
    pool = [unit, *competitors]
    profile = ConcessionProfile(province="广东", subject_group="物理", rank=18888, preferred_majors=["数理基础科学"])
    q_res = QuantEngine().evaluate(profile=profile, units=pool, n_simulations=500)
    sim_res = LocalMarketClearinghouse().simulate(
        user_rank=18888,
        slate_choices=q_res.choices,
        competing_units=pool,
        event=r2.suggested_market_shocks[0],
        n_applicants=2500,
        n_rounds=8,
    )
    pj_delta = next(d for d in sim_res.unit_deltas if d.unit_id == "GD-10141-204")
    assert pj_delta.cutoff_rank_shift < 0


def test_fact_compiler_llm_quote_verification_and_authority_gate() -> None:
    calls: list[dict[str, Any]] = []

    class _StubCompilerClient:
        def complete_json(
            self,
            *,
            prompt: str,
            system: str,
            schema_name: str,
            temperature: float = 0.0,
            reasoning_effort: str | None = None,
        ) -> ModelResponse:
            calls.append({"schema_name": schema_name, "reasoning_effort": reasoning_effort, "prompt": prompt})
            if "贴吧" in prompt:
                return ModelResponse(
                    mode="llm",
                    model_name="local:qwen4",
                    parsed={"facts": [{"field_name": "tuition_annual", "value": 99999, "quote": "学费99999元"}]},
                )
            return ModelResponse(
                mode="llm",
                model_name="local:qwen4",
                parsed={
                    "facts": [
                        {
                            "field_name": "tuition_annual",
                            "value": 68000,
                            "quote": "合作办学专业每生每学年 6.8 万元",
                        },
                        {
                            "field_name": "foreign_language_req",
                            "value": "仅限英语考生报考",
                            "quote": "这条原文中根本不存在的虚假引文",
                        },
                    ]
                },
            )

        def complete_vision_json(self, **kwargs: Any) -> ModelResponse:  # pragma: no cover - unused here
            return ModelResponse(mode="fallback")

    hits = [
        WebSearchHit(
            title="2026年官方招生章程（正式版）",
            url="https://zsb.example.edu.cn/charter_2026.pdf",
            snippet="合作办学专业每生每学年 6.8 万元，学生须身心健康。",
            fetched_excerpt="依据2026年招生章程，部分中外合作办学专业每生每学年 6.8 万元，其他专业按物价局核定标准执行。",
            source_tier="official_edu",
            score=0.95,
        ),
        WebSearchHit(
            title="某论坛贴吧传闻",
            url="https://tieba.baidu.com/p/99999",
            snippet="贴吧里听说这个专业学费99999元而且今年肯定扩招。",
            fetched_excerpt="贴吧里听说这个专业学费99999元而且今年肯定扩招。",
            source_tier="social_media",
            score=0.40,
        ),
    ]

    facts, _, eff, _ = compile_and_resolve_facts(
        hits,
        entity_key="GD-99999-201",
        target_year=2026,
        unit_id="GD-99999-201",
        institution_name="示例大学",
        model_client=_StubCompilerClient(),
        reasoning_effort="none",
    )
    assert len(calls) == 1  # social_media hit never invokes LLM hard-constraint extraction
    assert calls[0]["reasoning_effort"] == "none"
    tuition_facts = [f for f in facts if f.field_name == "tuition_annual"]
    assert len(tuition_facts) == 1
    assert tuition_facts[0].value == 68000
    assert tuition_facts[0].extraction_method == "llm_verified"
    assert eff["tuition_annual"] == 68000
    # Hallucinated quote is rejected
    assert not any(f.field_name == "foreign_language_req" for f in facts)
