"""Automated 4-Gate Outer-Loop Promotion Verification Suite for GaokaoAgent v2."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from gaokao_v2.core.event_store import EventStore, VersionConflictError
from gaokao_v2.core.harness import AgentHarness, DeliveryBlockedError
from gaokao_v2.core.model_client import OpenAICompatibleModelClient
from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, MajorItem
from gaokao_v2.domains.gaokao.admission_gate import evaluate_two_tier_admission
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import run_228_v2_benchmark
from gaokao_v2.eval.harness_benchmark import run_harness_benchmark
from gaokao_v2.eval.walkforward_eval import run_walkforward_calibration


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _make_harness(db_path: Path) -> tuple[EventStore, AgentHarness]:
    store = EventStore(db_path)
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
        model_client=OpenAICompatibleModelClient(store=store, vcr_mode="off"),
    )
    return store, harness


def run_promotion_gates(*, save_summary: bool = True) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "gates.db"
        store, harness = _make_harness(db)
        quant = QuantEngine()

        # --- Gate 1: Real Student Scenarios ---
        s_panjin = harness.start_run(
            ConcessionProfile(
                province="广东",
                subject_group="物理",
                score=611,
                rank=18888,
                target_year=2026,
                preferred_majors=["数理基础科学"],
                delivery_mode="self_service_draft",
            ),
            run_id="gate1_panjin",
        )
        panjin_choice = next(
            (c for c in (s_panjin.quant_result.choices if s_panjin.quant_result else []) if c.unit.unit_id == "GD-19141-204"),
            None,
        )
        panjin_ok = bool(
            panjin_choice is not None
            and any("2025-207→2026-204" in ln for ln in panjin_choice.unit.lineage_chain)
            and panjin_choice.intra_unit.target_seat_count == 2
        )

        t0 = time.perf_counter()
        s_cs = harness.start_run(
            ConcessionProfile(
                province="广东",
                subject_group="物理",
                score=620,
                rank=12000,
                target_year=2026,
                preferred_majors=["计算机"],
                excluded_cities=["广州"],
                delivery_mode="self_service_draft",
            ),
            run_id="gate1_cs",
        )
        cs_elapsed = round(time.perf_counter() - t0, 3)
        cs_choices = s_cs.quant_result.choices if s_cs.quant_result else []
        cs_ok = bool(cs_choices) and all("广州" not in c.unit.city for c in cs_choices) and cs_elapsed < 5.0

        gate1 = {
            "passed": panjin_ok and cs_ok,
            "panjin_hit": panjin_ok,
            "panjin_rank_order": panjin_choice.order_index if panjin_choice else None,
            "panjin_lineage": panjin_choice.unit.lineage_chain if panjin_choice else [],
            "cs_choice_count": len(cs_choices),
            "cs_zero_guangzhou": all("广州" not in c.unit.city for c in cs_choices),
            "cs_elapsed_s": cs_elapsed,
        }

        # --- Gate 2: Monotonicity & Decision Quality ---
        def _synth_unit(uid: str, target_seats: int, total_seats: int) -> AdmissionUnit:
            majors = [MajorItem(major_code="1", major_name="电子信息工程", plan_quota=target_seats, is_target_match=True)]
            if total_seats > target_seats:
                majors.append(MajorItem(major_code="2", major_name="材料物理", plan_quota=total_seats - target_seats))
            return AdmissionUnit(
                unit_id=uid,
                province="广东",
                subject_group="物理",
                institution_code=uid,
                institution_name=f"测试高校{uid}",
                unit_code="201",
                target_year=2026,
                plan_quota=total_seats,
                majors=majors,
                lineage_status="lineage_matched_recode",
                historical_cutoffs=[{"year": 2024, "rank": 20000}, {"year": 2025, "rank": 20000}],
                annual_bucket_count=2,
                official_observation_count=2,
                data_status="OFFICIAL",
            )

        prof_mono = ConcessionProfile(
            province="广东", subject_group="物理", rank=18500, target_year=2026, preferred_majors=["电子信息"]
        )
        u_17 = _synth_unit("U17", 17, 20)
        u_1 = _synth_unit("U01", 1, 20)
        res_ab = quant.evaluate(profile=prof_mono, units=[u_17, u_1], as_of="2026-06-25T00:00:00Z")
        res_ba = quant.evaluate(profile=prof_mono, units=[u_1, u_17], as_of="2026-06-25T00:00:00Z")
        mono_ok = (
            len(res_ab.choices) == 2
            and res_ab.choices[0].unit.unit_id == "U17"
            and res_ba.choices[0].unit.unit_id == "U17"
        )

        # Budget sensitivity: low budget filters out 85k tuition GD-19141-204; high budget keeps it
        adapter = GuangdongAdapter()
        low_b_prof = ConcessionProfile(
            province="广东", subject_group="物理", score=611, rank=18888, target_year=2026,
            preferred_majors=["数理基础科学"], max_annual_tuition=20000,
        )
        high_b_prof = low_b_prof.model_copy(update={"max_annual_tuition": 100000})
        units_panjin = adapter.recall_units(low_b_prof, as_of="2026-06-25T00:00:00Z")
        res_low = quant.evaluate(profile=low_b_prof, units=units_panjin, as_of="2026-06-25T00:00:00Z")
        res_high = quant.evaluate(profile=high_b_prof, units=units_panjin, as_of="2026-06-25T00:00:00Z")
        budget_ok = (
            all(c.unit.unit_id != "GD-19141-204" for c in res_low.choices)
            and any(c.unit.unit_id == "GD-19141-204" for c in res_high.choices)
        )

        # Known low-rank check (6,903 -> UESTC Shahe) runs cleanly & surfaces official charter evidence
        prof_6903 = ConcessionProfile(
            province="广东", subject_group="物理", rank=6903, target_year=2025,
            as_of="2025-06-25T12:00:00Z",
            preferred_majors=["电子信息"], delivery_mode="self_service_draft",
        )
        s_6903 = harness.start_run(prof_6903, run_id="gate2_6903")
        shahe_present = any(
            "19614" in c.unit.unit_id
            for c in (s_6903.quant_result.choices if s_6903.quant_result else [])
        )

        gate2 = {
            "passed": mono_ok and budget_ok and shahe_present,
            "seat_17_vs_1_both_orders": mono_ok,
            "tuition_budget_reversal": budget_ok,
            "rank_6903_uestc_shahe_guarded": shahe_present,
        }

        # --- Gate 3: 228-Case Frozen Benchmark + Walk-Forward Calibration + Harness Microbench ---
        eval_228 = run_228_v2_benchmark(save_summary=save_summary)
        walkforward_cal = run_walkforward_calibration(save_summary=save_summary)
        v2_row = next(s for s in eval_228["strategies"] if s["variant"] == "v2_native_quant")
        full_row = next(s for s in eval_228["strategies"] if s["variant"] == "full")
        bench_harness = run_harness_benchmark()
        gate3 = {
            "passed": (
                v2_row["resolved_preferred_major_hit_rate"] >= full_row["resolved_preferred_major_hit_rate"]
                and bench_harness["passed"]
                and walkforward_cal["interval_coverage_80pct"] >= 0.40
                and walkforward_cal["brier_score"] < 0.35
            ),
            "v2_resolved_pref_rate": v2_row["resolved_preferred_major_hit_rate"],
            "may_full_resolved_pref_rate": full_row["resolved_preferred_major_hit_rate"],
            "harness_microbench_passed": bench_harness["passed"],
            "walkforward_brier": walkforward_cal["brier_score"],
            "walkforward_ece": walkforward_cal["ece_10bin"],
            "walkforward_coverage_80pct": walkforward_cal["interval_coverage_80pct"],
            "walkforward_oracle_regret": walkforward_cal["oracle_regret_mean"],
        }

        # --- Gate 4: Engineering & Harness Invariants ---
        # 4a. Changsha 51-row single-year bucket invariance
        import pandas as pd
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
        gate_prov = evaluate_two_tier_admission(
            same_year_df,
            unit_id="GD-10533-201",
            target_year=2025,
            as_of="2025-06-25T00:00:00Z",
            allow_provisional=True,
        )
        gate_off = evaluate_two_tier_admission(
            same_year_df,
            unit_id="GD-10533-201",
            target_year=2025,
            as_of="2025-06-25T00:00:00Z",
            allow_provisional=False,
        )
        changsha_ok = (
            gate_prov.annual_bucket_count == 1
            and gate_prov.tier == "PROVISIONAL"
            and gate_off.tier == "BLOCKED"
        )

        # 4b. HITL suspend -> cross-instance resume (no repeated prompt) + CAS conflict check
        s_wait = harness.start_run(
            ConcessionProfile(province="广东", subject_group="物理", rank=None, delivery_mode="counselor_signoff"),
            run_id="gate4_hitl",
        )
        wait_ok_1 = s_wait.status.value == "WAITING_USER_INPUT" and s_wait.pending_wait is not None
        wt = s_wait.pending_wait.wait_token if s_wait.pending_wait else ""
        # Cross-instance resume with brand new EventStore + AgentHarness
        _, harness2 = _make_harness(db)
        s_resumed = harness2.resume(
            "gate4_hitl",
            action="user_input",
            expected_version=s_wait.version,
            wait_token=wt,
            payload={"rank": 12000},
        )
        cas_blocked = False
        try:
            harness2.resume("gate4_hitl", action="user_input", expected_version=s_wait.version, payload={"rank": 13000})
        except VersionConflictError:
            cas_blocked = True
        hitl_ok = wait_ok_1 and s_resumed.status.value == "WAITING_REVIEW" and cas_blocked

        # 4c. Unsigned export 403 -> counselor signoff -> signoff invalidation on new evidence -> re-signoff -> export 200
        unsigned_blocked = False
        try:
            harness2.export_deliverable("gate4_hitl")
        except DeliveryBlockedError:
            unsigned_blocked = True

        s_signed = harness2.resume(
            "gate4_hitl",
            action="counselor_signoff",
            expected_version=s_resumed.version,
            payload={"decision": "approved", "note": "复核无误"},
            actor="张老师",
        )
        # Adding new evidence auto-invalidates prior signoff
        s_invalidated = harness2.resume(
            "gate4_hitl",
            action="counselor_evidence",
            expected_version=s_signed.version,
            payload={
                "card_id": "ev_counselor_gate4_1",
                "unit_id": s_signed.quant_result.choices[0].unit.unit_id,  # type: ignore[union-attr]
                "kind": "hard_constraint",
                "claim": "新增补充条款：需复核单科与体检要求",
                "source_title": "咨询师人工录入核验",
                "source_type": "counselor_entry",
                "verified_by": "张老师",
                "status": "admitted",
            },
            actor="张老师",
        )
        stale_blocked = False
        try:
            harness2.export_deliverable("gate4_hitl")
        except DeliveryBlockedError:
            stale_blocked = True

        s_resigned = harness2.resume(
            "gate4_hitl",
            action="counselor_signoff",
            expected_version=s_invalidated.version,
            payload={"decision": "approved", "note": "二次复核签署"},
            actor="张老师",
        )
        export_ok = harness2.export_deliverable("gate4_hitl").get("allowed") is True
        signoff_gate_ok = unsigned_blocked and s_invalidated.requires_resignoff and stale_blocked and s_resigned.status.value == "COMPLETED_SIGNED" and export_ok

        # 4d. Tampered DB caught by chained SHA256 verify_replay
        conn = sqlite3.connect(db)
        conn.execute("UPDATE runs SET status = 'FAILED' WHERE run_id = 'gate4_hitl'")
        conn.commit()
        conn.close()
        tampered_replay = harness2.replay("gate4_hitl")
        tamper_caught = (not tampered_replay.verified) and len(tampered_replay.mismatches) >= 1

        # 4e. Province mismatch blocked cleanly (never crash / never return GD units for 北京)
        s_mismatch = harness.start_run(
            ConcessionProfile(province="北京", subject_group="物理", rank=5000, delivery_mode="self_service_draft"),
            run_id="gate4_mismatch",
        )
        mismatch_ok = s_mismatch.status.value == "BLOCKED" and "province_mismatch" in s_mismatch.blocked_reasons

        # 4f. Missing LLM key falls back honestly without uncaught error
        old_key = os.environ.pop("DEEPSEEK_API_KEY", None)
        old_prov = os.environ.pop("LLM_PROVIDER", None)
        try:
            fb_client = OpenAICompatibleModelClient(store=store, vcr_mode="off")
            fb_resp = fb_client.complete_json(prompt="hi", system="sys", schema_name="test")
            fallback_ok = fb_resp.mode == "fallback" and fb_resp.fallback_reason == "api_key_not_configured_or_disabled"
        finally:
            if old_key is not None:
                os.environ["DEEPSEEK_API_KEY"] = old_key
            if old_prov is not None:
                os.environ["LLM_PROVIDER"] = old_prov

        gate4 = {
            "passed": changsha_ok and hitl_ok and signoff_gate_ok and tamper_caught and mismatch_ok and fallback_ok,
            "changsha_51_rows_same_year_blocked": changsha_ok,
            "hitl_cross_instance_and_cas": hitl_ok,
            "signoff_gate_and_invalidation": signoff_gate_ok,
            "sha256_tamper_detected": tamper_caught,
            "province_mismatch_blocked": mismatch_ok,
            "no_key_honest_fallback": fallback_ok,
        }

    overall = {
        "all_gates_passed": bool(gate1["passed"] and gate2["passed"] and gate3["passed"] and gate4["passed"]),
        "gate1_real_student_scenarios": gate1,
        "gate2_monotonicity_and_quality": gate2,
        "gate3_228_and_harness_benchmark": gate3,
        "gate4_engineering_and_safety_invariants": gate4,
        "eval_228_v2_summary": eval_228,
        "walkforward_calibration": walkforward_cal,
        "harness_microbench": bench_harness,
    }
    if save_summary:
        out_path = _repo_root() / "backend" / "data" / "v2_fixtures" / "promotion_gate_summary.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(overall, indent=2, ensure_ascii=False), encoding="utf-8")
    return overall


if __name__ == "__main__":
    summary = run_promotion_gates(save_summary=True)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if not summary["all_gates_passed"]:
        raise SystemExit(1)
