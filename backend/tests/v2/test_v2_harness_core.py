"""Tests for domain-agnostic Agent Harness core invariants."""

from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from gaokao_v2.core.agents import ActionMask, ArtifactGroundingVerifier
from gaokao_v2.core.event_store import EventStore, RunNotFoundError, VersionConflictError
from gaokao_v2.core.harness import AgentHarness, DeliveryBlockedError
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ConcessionProfile,
    EventType,
    EvidenceCard,
    EvidenceGap,
    MajorItem,
    ModelResponse,
    RunStatus,
    WhatIfPatch,
)
from gaokao_v2.core.tool_scheduler import ToolCallRequest, ToolScheduler, ToolSpec
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.market_clearinghouse import LocalMarketClearinghouse
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.domains.gaokao.what_if import parse_what_if_patch, run_what_if


def test_core_has_zero_province_specific_hardcoding() -> None:
    core_dir = Path(__file__).resolve().parents[2] / "src" / "gaokao_v2" / "core"
    forbidden = ["guangdong", "广东", "专业组", "一分一段"]
    hits: list[tuple[str, str]] = []
    for py_file in core_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        low = text.lower()
        for token in forbidden:
            if token in low or token in text:
                hits.append((py_file.name, token))
    assert hits == [], f"Domain leak detected in core/: {hits}"


def test_event_store_wal_cas_and_replay_tamper_detection(tmp_path: Path) -> None:
    db_path = tmp_path / "core_test.db"
    store = EventStore(db_path)
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    state = harness.start_run(
        ConcessionProfile(
            province="广东",
            subject_group="物理",
            score=611,
            rank=18888,
            target_year=2026,
            preferred_majors=["数理基础科学"],
            delivery_mode="counselor_signoff",
        ),
        run_id="t_cas_1",
    )
    assert state.status == RunStatus.WAITING_REVIEW
    assert harness.replay("t_cas_1").verified is True

    # Wrong expected_version raises VersionConflictError
    with pytest.raises(VersionConflictError):
        harness.resume(
            "t_cas_1",
            action="counselor_signoff",
            expected_version=max(0, state.version - 1),
            payload={"decision": "approved", "note": "bad version"},
            actor="tester",
        )

    # Unsigned export is blocked
    with pytest.raises(DeliveryBlockedError):
        harness.export_deliverable("t_cas_1")

    # Tampering runs.status breaks chained SHA256 replay verification
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE runs SET status = 'FAILED' WHERE run_id = 't_cas_1'")
    conn.commit()
    conn.close()
    tampered = harness.replay("t_cas_1")
    assert tampered.verified is False
    assert len(tampered.mismatches) >= 1

    with pytest.raises(RunNotFoundError):
        store.get_state("does_not_exist")


def test_two_phase_intent_recovery_and_signoff_invalidation(tmp_path: Path) -> None:
    db_path = tmp_path / "recover.db"
    store = EventStore(db_path)
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    s_wait = harness.start_run(
        ConcessionProfile(province="广东", subject_group="物理", rank=None, delivery_mode="counselor_signoff"),
        run_id="t_recover_1",
    )
    assert s_wait.status == RunStatus.WAITING_USER_INPUT
    wt = s_wait.pending_wait.wait_token if s_wait.pending_wait else ""

    # Resume with missing rank -> WAITING_REVIEW
    s_rev = harness.resume(
        "t_recover_1",
        action="user_input",
        expected_version=s_wait.version,
        wait_token=wt,
        payload={"rank": 12000},
    )
    assert s_rev.status == RunStatus.WAITING_REVIEW

    # Inject an unsettled two-phase intent simulating mid-flight crash
    _, s_mid, _ = store.append_event(
        run_id="t_recover_1",
        event_type=EventType.INTENT_RECORDED,
        payload={"intent_id": "crash_intent_1", "action": "quant_recall_and_evaluate", "args_hash": "abc", "attempt": s_rev.attempt},
        expected_version=s_rev.version,
        idempotency_key="crash_intent_rec",
        intent_id="crash_intent_1",
    )
    assert "crash_intent_1" in s_mid.pending_intents
    recovered = harness.recover_unsettled_intents("t_recover_1")
    assert recovered.status == RunStatus.WAITING_REVIEW

    # Signoff -> evidence invalidates signoff -> re-signoff -> export works
    s_signed = harness.resume(
        "t_recover_1",
        action="counselor_signoff",
        expected_version=recovered.version,
        payload={"decision": "approved", "note": "首签"},
        actor="张老师",
    )
    assert "export_deliverable" in ActionMask.allowed_actions(s_signed)
    assert s_signed.quant_result is not None
    first_uid = s_signed.quant_result.choices[0].unit.unit_id

    s_inv = harness.resume(
        "t_recover_1",
        action="counselor_evidence",
        expected_version=s_signed.version,
        payload={
            "card_id": "ev_manual_1",
            "unit_id": first_uid,
            "kind": "hard_constraint",
            "claim": "补充复核单科成绩要求",
            "source_title": "招生章程人工核对",
            "source_type": "counselor_entry",
            "verified_by": "张老师",
            "status": "admitted",
        },
        actor="张老师",
    )
    assert s_inv.requires_resignoff is True
    assert "export_deliverable" not in ActionMask.allowed_actions(s_inv)
    with pytest.raises(DeliveryBlockedError):
        harness.export_deliverable("t_recover_1")


def test_tool_scheduler_read_parallel_write_serial() -> None:
    write_log: list[str] = []
    lock = threading.Lock()

    def slow_read(args: dict) -> str:
        time.sleep(0.05)
        return f"r:{args['k']}"

    def serial_write(args: dict) -> str:
        with lock:
            write_log.append(args["k"])
        return f"w:{args['k']}"

    sched = ToolScheduler(
        specs=[
            ToolSpec(name="read_info", description="ro", read_only=True, handler=slow_read),
            ToolSpec(name="write_log", description="rw", read_only=False, handler=serial_write),
        ],
        max_workers=4,
    )
    t0 = time.perf_counter()
    results, parallel_batches = sched.execute_batch(
        [
            ToolCallRequest(call_id="1", tool_name="read_info", args={"k": "a"}),
            ToolCallRequest(call_id="2", tool_name="read_info", args={"k": "b"}),
            ToolCallRequest(call_id="3", tool_name="read_info", args={"k": "c"}),
            ToolCallRequest(call_id="4", tool_name="write_log", args={"k": "w1"}),
            ToolCallRequest(call_id="5", tool_name="write_log", args={"k": "w2"}),
        ]
    )
    elapsed = time.perf_counter() - t0
    assert [r.output for r in results] == ["r:a", "r:b", "r:c", "w:w1", "w:w2"]
    assert write_log == ["w1", "w2"]
    assert parallel_batches == 1
    assert elapsed < 0.25


def _build_synthetic_unit(
    uid: str,
    name: str,
    rank24: int,
    rank25: int,
    quota: int,
    *,
    lin: str = "official_same",
    tags: list[str] | None = None,
    t_share: float = 0.85,
    sector: str = "computing_ee",
    gaps: list[EvidenceGap] | None = None,
) -> AdmissionUnit:
    t_q = max(0, int(round(quota * t_share)))
    o_q = max(0, quota - t_q)
    majs: list[MajorItem] = []
    if t_q > 0:
        majs.append(
            MajorItem(
                major_code="01",
                major_name="计算机科学",
                plan_quota=t_q,
                historical_min_rank=rank25,
                historical_year=2025,
                is_target_match=True,
            )
        )
    if o_q > 0:
        majs.append(
            MajorItem(
                major_code="02",
                major_name="应用数学",
                plan_quota=o_q,
                historical_min_rank=rank25,
                historical_year=2025,
            )
        )
    return AdmissionUnit(
        unit_id=uid,
        province="模拟省",
        subject_group="物理",
        institution_code=uid.split("-")[1],
        institution_name=name,
        unit_code=uid.split("-")[2],
        target_year=2026,
        plan_quota=quota,
        school_tags=tags or [],
        majors=majs,
        lineage_status=lin,  # type: ignore[arg-type]
        sector_tag=sector,
        historical_cutoffs=[{"year": 2024, "rank": rank24}, {"year": 2025, "rank": rank25}],
        annual_bucket_count=2,
        official_observation_count=2,
        data_status="OFFICIAL" if lin == "official_same" else "PROVISIONAL",
        evidence_gaps=gaps or [],
    )


def test_autonomous_repair_loop_commits_pareto_slate_on_slip_spike_and_invalidates_signoff(tmp_path: Path) -> None:
    # 1. Clearinghouse slip-risk spike case: injected vulnerable SAFE anchor spikes shocked_slip_risk >= 0.20,
    #    autonomous Critique-Repair-Verify proposes, verifies, and commits a strictly safer slate with verified replay.
    class _SlipSpikeAdapter:
        province_name = "模拟省"

        def normalize_profile(self, profile: ConcessionProfile) -> ConcessionProfile:
            return profile

        def score_to_rank(self, subject_group: str, score: int) -> int | None:
            return 18888

        def rank_to_score(self, subject_group: str, rank: int) -> int | None:
            return 611

        def recall_units(self, profile: ConcessionProfile, *, as_of: str, allow_provisional: bool = True) -> list[AdmissionUnit]:
            return [
                _build_synthetic_unit("SM-91001-201", "冲刺甲校", 16500, 16800, 25, tags=["985"], t_share=0.9),
                _build_synthetic_unit("SM-91002-201", "稳妥乙校", 18900, 19100, 30, tags=["985"], t_share=0.9),
                _build_synthetic_unit(
                    "SM-91003-201", "脆弱保底丙校", 19900, 20200, 4, lin="regime_break", tags=["985"], t_share=1.0
                ),
                _build_synthetic_unit("SM-91004-201", "稳健保底丁校", 27000, 27500, 60, tags=["985"], t_share=0.92, sector="engineering_sci"),
                _build_synthetic_unit("SM-91005-201", "稳健保底戊校", 29000, 29500, 65, tags=["985"], t_share=0.90, sector="finance_law"),
            ]

    class _VulnerableInitialQuant(QuantEngine):
        def evaluate(
            self,
            *,
            profile: ConcessionProfile,
            units: list[AdmissionUnit],
            admitted_evidence: list[EvidenceCard] | None = None,
            as_of: str = "2026-06-25T12:00:00Z",
            allow_provisional: bool = True,
            max_choices: int = 12,
            n_simulations: int = 4000,
            excluded_unit_ids: set[str] | None = None,
            min_safe_anchors: int | None = None,
            max_per_sector: int | None = None,
            risk_aversion_lambda: float | None = None,
        ) -> Any:
            excluded = excluded_unit_ids or set()
            if "SM-91003-201" not in excluded and len(units) >= 5:
                sub_units = [u for u in units if u.unit_id in ("SM-91001-201", "SM-91002-201", "SM-91003-201")]
                sub_units.append(
                    _build_synthetic_unit("SM-91000-201", "偏冲校", 15800, 16000, 20, tags=["985"], t_share=0.95)
                )
                return super().evaluate(
                    profile=profile,
                    units=sub_units,
                    admitted_evidence=admitted_evidence,
                    as_of=as_of,
                    allow_provisional=allow_provisional,
                    max_choices=max_choices,
                    n_simulations=n_simulations,
                    excluded_unit_ids=excluded_unit_ids,
                    min_safe_anchors=min_safe_anchors,
                    max_per_sector=max_per_sector,
                    risk_aversion_lambda=risk_aversion_lambda,
                )
            return super().evaluate(
                profile=profile,
                units=units,
                admitted_evidence=admitted_evidence,
                as_of=as_of,
                allow_provisional=allow_provisional,
                max_choices=max_choices,
                n_simulations=n_simulations,
                excluded_unit_ids=excluded_unit_ids,
                min_safe_anchors=min_safe_anchors,
                max_per_sector=max_per_sector,
                risk_aversion_lambda=risk_aversion_lambda,
            )

    class _EmptyConnector:
        def lookup_unit_evidence(self, unit_id: str, institution_name: str, unit_code: str, gaps: list[EvidenceGap]) -> list[EvidenceCard]:
            return []

        def lookup_charter_rules(self, institution_name: str, unit_code: str) -> dict[str, Any]:
            return {}

    class _SpikeClearinghouse(LocalMarketClearinghouse):
        def simulate(
            self,
            *,
            user_rank: int,
            slate_choices: list[Any],
            competing_units: list[AdmissionUnit],
            event: Any,
            n_applicants: int = 4000,
            n_rounds: int = 12,
            only_critical_triggers: bool = False,
            use_llm_personas: bool = False,
            model_client: Any = None,
            seed: int = 42,
            run_id: str | None = None,
            evidence_context: list[str] | None = None,
            reasoning_mode: Any = "fast",
        ) -> Any:
            res = super().simulate(
                user_rank=user_rank,
                slate_choices=slate_choices,
                competing_units=competing_units,
                event=event,
                n_applicants=n_applicants,
                n_rounds=n_rounds,
                only_critical_triggers=only_critical_triggers,
                use_llm_personas=use_llm_personas,
                model_client=model_client,
                seed=seed,
                run_id=run_id,
                evidence_context=evidence_context,
                reasoning_mode=reasoning_mode,
            )
            in_slate = {c.unit.unit_id for c in slate_choices}
            if "SM-91003-201" in in_slate:
                # Inject deterministic severe crowding spike on the fragile SAFE unit
                impact = res.slate_impact.model_copy(
                    update={
                        "baseline_overall_admit_prob": 0.90,
                        "shocked_overall_admit_prob": 0.60,
                        "baseline_slip_risk_rate": 0.10,
                        "shocked_slip_risk_rate": 0.40,
                        "slip_risk_delta": 0.30,
                        "most_vulnerable_unit_id": "SM-91003-201",
                        "most_vulnerable_label": "脆弱保底丙校201组",
                    }
                )
                return res.model_copy(update={"slate_impact": impact})
            impact = res.slate_impact.model_copy(
                update={
                    "baseline_overall_admit_prob": 1.0,
                    "shocked_overall_admit_prob": 1.0,
                    "baseline_slip_risk_rate": 0.0,
                    "shocked_slip_risk_rate": 0.0,
                    "slip_risk_delta": 0.0,
                }
            )
            return res.model_copy(update={"slate_impact": impact})

    store_slip = EventStore(tmp_path / "auto_slip.db")
    harness_slip = AgentHarness(
        store=store_slip,
        province_adapter=_SlipSpikeAdapter(),
        quant_engine=_VulnerableInitialQuant(),
        evidence_connector=_EmptyConnector(),
        clearinghouse=_SpikeClearinghouse(),
    )
    st_slip = harness_slip.start_run(
        ConcessionProfile(
            province="模拟省",
            subject_group="物理",
            rank=18888,
            score=611,
            target_year=2026,
            max_choices=4,
            preferred_majors=["计算机"],
            delivery_mode="self_service_draft",
        ),
        run_id="t_auto_slip",
        enable_autonomous_repair=True,
        max_repair_rounds=2,
    )
    assert st_slip.status == RunStatus.COMPLETED_DRAFT
    assert st_slip.autonomous_stress_summary is not None
    assert st_slip.autonomous_stress_summary["most_vulnerable_unit_id"] == "SM-91003-201"
    assert st_slip.autonomous_stress_summary["shocked_slip_risk"] == 0.40
    assert any(r.committed and r.strategy == "exclude_vulnerable_unit" for r in st_slip.repair_history)
    assert st_slip.quant_result is not None
    assert all(c.unit.unit_id != "SM-91003-201" for c in st_slip.quant_result.choices)
    assert "## 自主攻防修复与帕累托验收记录" in st_slip.draft_report
    rep_slip = harness_slip.replay("t_auto_slip")
    assert rep_slip.verified is True
    assert rep_slip.chain_valid is True

    # 2. Charter warning case with real QuantEngine + active COUNSELOR_SIGNOFF invalidation
    class _CharterAdapter:
        province_name = "模拟省"

        def normalize_profile(self, profile: ConcessionProfile) -> ConcessionProfile:
            return profile

        def score_to_rank(self, subject_group: str, score: int) -> int | None:
            return 18888

        def rank_to_score(self, subject_group: str, rank: int) -> int | None:
            return 611

        def recall_units(self, profile: ConcessionProfile, *, as_of: str, allow_provisional: bool = True) -> list[AdmissionUnit]:
            return [
                _build_synthetic_unit("SM-93001-201", "冲刺甲", 16500, 16800, 25, tags=["985"], t_share=0.9),
                _build_synthetic_unit("SM-93002-201", "稳妥乙", 18900, 19100, 30, tags=["985"], t_share=0.9),
                _build_synthetic_unit(
                    "SM-93003-201",
                    "预警丙",
                    21800,
                    22200,
                    20,
                    lin="regime_break",
                    tags=["985"],
                    t_share=1.0,
                    gaps=[EvidenceGap(gap_id="g1", unit_id="SM-93003-201", category="charter_restriction", severity="P0", question="核查单科限制")],
                ),
                _build_synthetic_unit("SM-93004-201", "稳健丁", 22200, 22600, 45, tags=["985"], t_share=1.0),
                _build_synthetic_unit("SM-93005-201", "稳健戊", 22400, 22800, 50, tags=["985"], t_share=0.95, sector="engineering_sci"),
                _build_synthetic_unit("SM-93006-201", "稳健己", 22600, 23000, 55, tags=["985"], t_share=0.95, sector="finance_law"),
                _build_synthetic_unit("SM-93007-201", "深度保底庚", 36000, 37000, 70, tags=["211"], t_share=0.80, sector="engineering_sci"),
            ]

    class _CharterEv:
        def lookup_unit_evidence(self, unit_id: str, institution_name: str, unit_code: str, gaps: list[EvidenceGap]) -> list[EvidenceCard]:
            if unit_id == "SM-93003-201":
                return [
                    EvidenceCard(
                        card_id="ev_93003_subj",
                        unit_id=unit_id,
                        kind="hard_constraint",
                        claim="招生章程明确要求英语单科不低于130分",
                        source_title="招生章程",
                        source_type="official_pdf",
                        status="admitted",
                    )
                ]
            return []

        def lookup_charter_rules(self, institution_name: str, unit_code: str) -> dict[str, Any]:
            return {}

    store_ch = EventStore(tmp_path / "auto_charter.db")
    harness_ch = AgentHarness(
        store=store_ch,
        province_adapter=_CharterAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=_CharterEv(),
        clearinghouse=LocalMarketClearinghouse(),
    )
    s_wait = harness_ch.start_run(
        ConcessionProfile(
            province="模拟省",
            subject_group="物理",
            rank=18888,
            score=611,
            target_year=2026,
            max_choices=4,
            preferred_majors=["计算机"],
            subject_scores={"英语": 108},
            delivery_mode="counselor_signoff",
        ),
        run_id="t_auto_signoff",
        enable_autonomous_repair=False,
    )
    assert s_wait.status == RunStatus.WAITING_REVIEW
    s_signed = harness_ch.resume(
        "t_auto_signoff",
        action="counselor_signoff",
        expected_version=s_wait.version,
        payload={"decision": "approved", "note": "首签通过"},
        actor="张顾问",
    )
    assert s_signed.status == RunStatus.COMPLETED_SIGNED
    assert s_signed.signoff is not None and s_signed.signoff.valid is True

    s_repaired, did_repair = harness_ch.run_autonomous_repair("t_auto_signoff", max_repair_rounds=2)
    assert did_repair is True
    assert s_repaired.requires_resignoff is True
    assert s_repaired.signoff is not None and s_repaired.signoff.valid is False
    assert s_repaired.status == RunStatus.WAITING_REVIEW
    assert "export_deliverable" not in ActionMask.allowed_actions(s_repaired)
    assert s_repaired.quant_result is not None
    assert all(c.unit.unit_id != "SM-93003-201" for c in s_repaired.quant_result.choices)
    assert "## 自主攻防修复与帕累托验收记录" in s_repaired.draft_report
    with pytest.raises(DeliveryBlockedError):
        harness_ch.export_deliverable("t_auto_signoff")
    rep_ch = harness_ch.replay("t_auto_signoff")
    assert rep_ch.verified is True
    assert rep_ch.chain_valid is True


def test_45_slot_report_rendering_and_what_if_counterfactual_engine(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "whatif.db")
    adapter = GuangdongAdapter()
    quant = QuantEngine()
    harness = AgentHarness(
        store=store,
        province_adapter=adapter,
        quant_engine=quant,
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    st = harness.start_run(
        ConcessionProfile(
            province="广东",
            subject_group="物理",
            score=611,
            rank=18888,
            target_year=2026,
            max_choices=45,
            max_annual_tuition=20000,
            preferred_majors=["数理基础科学", "计算机"],
            delivery_mode="self_service_draft",
        ),
        run_id="t_45_whatif",
    )
    assert st.quant_result is not None
    assert len(st.quant_result.choices) > 12
    assert f"完整有序志愿汇总表（共 {len(st.quant_result.choices)} 席）" in st.draft_report
    assert ArtifactGroundingVerifier.verify(draft_text=st.draft_report, quant_result=st.quant_result, state=st) == []

    # 1. Deterministic regex parsing covers Chinese NL counterfactual queries
    p_regex, pm_regex = parse_what_if_patch(
        "如果多考10分且放宽学费上限到8.5万，志愿增加到45席，不接受异地，接受中外合作，院校优先，更保守，不去盘锦",
        state=st,
        use_llm=False,
    )
    assert pm_regex == "deterministic_regex"
    assert p_regex.score_delta == 10
    assert p_regex.max_annual_tuition == 85000
    assert p_regex.max_choices == 45
    assert p_regex.accept_remote_campus is False
    assert p_regex.accept_sino_foreign is True
    assert p_regex.school_vs_major_priority == "school_first"
    assert p_regex.risk_tolerance == "conservative"
    assert "盘锦" in p_regex.add_excluded_cities

    # 2. LLM parsing filters unknown exclude_unit_ids
    class _StubWhatIfLLM:
        def complete_json(self, **kwargs: Any) -> ModelResponse:
            real_uid = st.quant_result.choices[0].unit.unit_id if st.quant_result else ""
            return ModelResponse(
                mode="llm",
                model_name="local:qwen4",
                parsed={
                    "score_delta": 8,
                    "exclude_unit_ids": [real_uid, "FAKE-99999-999"],
                },
            )

        def complete_vision_json(self, **kwargs: Any) -> ModelResponse:
            return ModelResponse(mode="fallback")

    p_llm, pm_llm = parse_what_if_patch(
        "多考8分并排除第1志愿",
        state=st,
        model_client=_StubWhatIfLLM(),
        use_llm=True,
        reasoning_mode="fast",
    )
    assert pm_llm == "llm"
    assert p_llm.score_delta == 8
    assert p_llm.exclude_unit_ids == [st.quant_result.choices[0].unit.unit_id]

    # 3. Non-mutating run_what_if synchronizes score <-> rank and leaves EventStore & RunState untouched
    before_version = st.version
    before_hash = st.state_hash
    before_rank = st.profile.rank if st.profile else None
    wi_res = run_what_if(
        state=st,
        adapter=adapter,
        quant_engine=quant,
        question="如果多考10分且放宽学费上限到9万",
        use_llm=False,
    )
    assert wi_res.parse_mode == "deterministic_regex"
    assert wi_res.after_profile_summary["score"] == 621
    assert wi_res.after_profile_summary["rank"] is not None and before_rank is not None
    assert wi_res.after_profile_summary["rank"] < before_rank
    assert wi_res.after_profile_summary["max_annual_tuition"] == 90000
    assert len(wi_res.metric_diffs) >= 5
    assert wi_res.explanation
    assert not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(wi_res.explanation)
    # Strictly read-only on original RunState and EventStore
    st_after = store.get_state("t_45_whatif")
    assert st_after.version == before_version
    assert st_after.state_hash == before_hash
    assert st_after.profile is not None and st_after.profile.score == 611 and st_after.profile.rank == before_rank

    # Structured patch check with macro_rho/risk_aversion_lambda
    wi_struct = run_what_if(
        state=st,
        adapter=adapter,
        quant_engine=quant,
        patch=WhatIfPatch(clear_tuition_cap=True, macro_rho=0.60, risk_aversion_lambda=0.80, max_choices=20),
    )
    assert wi_struct.parse_mode == "structured"
    assert wi_struct.after_profile_summary["max_annual_tuition"] is None
    assert len(wi_struct.after_choices) <= 20
