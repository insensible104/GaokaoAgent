"""228-case v2 frozen replay benchmark comparing v2_native_quant vs archived May baselines."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evaluation.ablation_2025 import _build_variant_plan, _load_candidate_rows, _load_plan_record, _load_user_profile
from evaluation.backtest_2025 import load_actual_outcomes_csv, run_plan_backtest
from evaluation.metrics import assignment_observability
from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, MajorItem, PlanDiffSummary
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter, _clean_group, _normalize_subject
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from models.game_matrix import MajorGroupRow, VolunteerPlan
from recommendation.major_choice_planner import build_volunteer_plan


_PRE_2025_ADAPTER_CACHE: GuangdongAdapter | None = None


def _get_pre2025_adapter() -> GuangdongAdapter:
    global _PRE_2025_ADAPTER_CACHE
    if _PRE_2025_ADAPTER_CACHE is None:
        ad = GuangdongAdapter()
        ad._ensure_loaded()
        _PRE_2025_ADAPTER_CACHE = ad
    return _PRE_2025_ADAPTER_CACHE


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _row_to_admission_unit(row: MajorGroupRow, profile: ConcessionProfile) -> AdmissionUnit:
    pref_kws = [k.lower() for k in profile.preferred_majors if k.strip()]
    excl_kws = [k.lower() for k in profile.excluded_majors if k.strip()]
    majors: list[MajorItem] = []
    tuitions: list[int] = []

    ad = _get_pre2025_adapter()
    sc = str(row.school_code).strip()
    subj = _normalize_subject(profile.subject_group or "物理")
    gc = _clean_group(row.major_group_code)
    lin = ad.lineage_resolver.resolve_lineage(sc, subj, gc, 2025)

    # Check if major_options' pre-2025 anchors are missing or degenerate (copied group cutoff)
    latest_ranks_per_opt: list[int] = []
    for opt in row.major_options or []:
        rks = [
            int(rk)
            for yr_raw, rk in (opt.historical_min_ranks or {}).items()
            if str(yr_raw).isdigit() and int(yr_raw) < 2025 and rk and int(rk) > 0
        ]
        if rks:
            latest_ranks_per_opt.append(rks[-1])
    degen_opts = len(row.major_options or []) > 1 and len(set(latest_ranks_per_opt)) <= 1

    hist_by_year: dict[int, int] = {}
    for idx, opt in enumerate(row.major_options or [], 1):
        valid_by_yr: dict[int, int] = {}
        for yr_raw, rk_raw in (opt.historical_min_ranks or {}).items():
            try:
                yr = int(yr_raw)
                rk = int(rk_raw) if rk_raw is not None else 0
            except (TypeError, ValueError):
                continue
            if yr < 2025 and rk > 0:
                valid_by_yr[yr] = rk
                if yr not in hist_by_year or rk > hist_by_year[yr]:
                    hist_by_year[yr] = rk
        latest_opt_yr = max(valid_by_yr) if valid_by_yr else None
        hist_rk = valid_by_yr[latest_opt_yr] if latest_opt_yr is not None else None
        mname = opt.major_name or f"专业{idx}"

        # Backfill strictly <2025 per-major ranks from 2021-2024 CSVs when missing or copied group cutoff
        if hist_rk is None or degen_opts:
            bf_rk, bf_yr = ad._lookup_pre_2025_major_rank(sc, subj, gc, mname, lin.linked_group_years)
            if bf_rk is not None and bf_yr is not None and bf_yr < 2025:
                hist_rk = bf_rk
                latest_opt_yr = bf_yr

        t = int(round(opt.tuition)) if opt.tuition and opt.tuition > 0 else None
        if t:
            tuitions.append(t)
        ml = mname.lower()
        is_pref = bool(opt.is_preferred) or (bool(pref_kws) and any(k in ml for k in pref_kws))
        is_excl = bool(opt.is_blacklisted) or (bool(excl_kws) and any(k in ml for k in excl_kws))
        majors.append(
            MajorItem(
                major_code=str(opt.major_code or idx),
                major_name=mname,
                plan_quota=max(1, int(opt.plan_quota or 1)),
                tuition_annual=t,
                subject_requirement=str(opt.subject_requirement or ""),
                notes=str(opt.remarks or ""),
                historical_min_rank=hist_rk,
                historical_year=latest_opt_yr,
                is_target_match=is_pref,
                is_excluded=is_excl,
            )
        )

    if not majors:
        for idx, mname in enumerate(row.major_list or [], 1):
            ml = mname.lower()
            bf_rk, bf_yr = ad._lookup_pre_2025_major_rank(sc, subj, gc, mname, lin.linked_group_years)
            majors.append(
                MajorItem(
                    major_code=str(idx),
                    major_name=mname,
                    plan_quota=max(1, int(row.quota or 1) // max(1, len(row.major_list))),
                    historical_min_rank=bf_rk if (bf_yr and bf_yr < 2025) else None,
                    historical_year=bf_yr if (bf_yr and bf_yr < 2025) else None,
                    is_target_match=bool(pref_kws) and any(k in ml for k in pref_kws),
                    is_excluded=bool(excl_kws) and any(k in ml for k in excl_kws),
                )
            )

    cutoffs: list[dict[str, Any]] = [
        {"year": yr, "rank": hist_by_year[yr], "kind": "historical_major_max"}
        for yr in sorted(hist_by_year)
    ]
    if not cutoffs and row.min_rank_pred and row.min_rank_pred > 0:
        cutoffs.append({"year": 2024, "rank": int(row.min_rank_pred), "kind": "frozen_proxy"})

    plan_q = int(row.quota or sum(m.plan_quota for m in majors) or 1)
    prev_yr = lin.links[0].previous_year if (lin.links and lin.links[0].previous_year < 2025) else 2024
    prev_gc = lin.links[0].previous_group if (lin.links and lin.links[0].previous_year < 2025) else gc
    prev_q = ad._group_plan_by_year.get((prev_yr, subj, sc, prev_gc))
    sch_prev = ad._school_plan_by_year.get((2024, subj, sc))
    sch_curr = ad._school_plan_by_year.get((2025, subj, sc))
    sch_rate = round((sch_curr - sch_prev) / sch_prev, 4) if (sch_prev and sch_curr and sch_prev > 0) else 0.0
    plan_diff_obj: PlanDiffSummary | None = None
    if (prev_q and prev_q > 0) or (sch_prev and sch_curr):
        dq = (plan_q - prev_q) if (prev_q and prev_q > 0) else 0
        p_rate = round(dq / prev_q, 4) if (prev_q and prev_q > 0) else 0.0
        plan_diff_obj = PlanDiffSummary(
            prev_year=prev_yr,
            prev_plan_quota=prev_q,
            plan_quota_delta=dq,
            plan_change_rate=p_rate,
            school_prev_plan_quota=sch_prev,
            school_curr_plan_quota=sch_curr,
            school_plan_change_rate=sch_rate,
        )

    return AdmissionUnit(
        unit_id=f"GD-{row.school_code}-{row.major_group_code}",
        province="广东",
        subject_group=profile.subject_group,
        institution_code=str(row.school_code),
        institution_name=str(row.school_name),
        unit_code=str(row.major_group_code),
        target_year=2025,
        plan_quota=plan_q,
        has_internal_adjustment=len(majors) > 1,
        tuition_annual=max(tuitions) if tuitions else None,
        majors=majors,
        lineage_status=lin.lineage_status if lin.links else "lineage_matched_recode",
        lineage_chain=lin.lineage_chain,
        historical_cutoffs=cutoffs,
        annual_bucket_count=max(1, len(cutoffs)),
        official_observation_count=0,
        data_status="PROVISIONAL",
        prev_plan_quota=prev_q,
        plan_diff=plan_diff_obj,
        local_rank_density=ad.local_score_density(subj, profile.rank),
    )


def _v2_plan_from_rows(
    *,
    rows: list[MajorGroupRow],
    legacy_profile: Any,
    full_plan: VolunteerPlan,
    max_choices: int,
    engine: QuantEngine,
) -> VolunteerPlan:
    profile = ConcessionProfile(
        province="广东",
        subject_group=str(legacy_profile.subject_group or full_plan.subject_group or "物理"),
        score=int(legacy_profile.score or full_plan.user_score or 550),
        rank=int(legacy_profile.rank or full_plan.user_rank or 1),
        target_year=2025,
        as_of="2025-06-25T12:00:00Z",
        preferred_majors=list(legacy_profile.preferred_majors or []),
        excluded_majors=list(legacy_profile.blacklist_majors or []),
        excluded_cities=[],
        school_vs_major_priority="major_first" if legacy_profile.preferred_majors else "balanced",
    )
    row_by_unit_id = {f"GD-{r.school_code}-{r.major_group_code}": r for r in rows}
    units = [_row_to_admission_unit(r, profile) for r in rows]
    res = engine.evaluate(
        profile=profile,
        units=units,
        as_of="2025-06-25T12:00:00Z",
        allow_provisional=True,
        max_choices=max_choices,
    )
    ordered_rows = [row_by_unit_id[ch.unit.unit_id] for ch in res.choices[:max_choices]]
    return build_volunteer_plan(ordered_rows, legacy_profile, max_choices=max_choices, optimize_prefix=False)


def run_228_v2_benchmark(*, save_summary: bool = True) -> dict[str, Any]:
    root = _repo_root()
    plans_path = root / "logs" / "frozen_plans_2025_200plus.jsonl"
    labels_path = root / "data" / "actual_2025.csv"
    summary_out = root / "backend" / "data" / "v2_fixtures" / "eval_228_v2_summary.json"

    if not plans_path.exists() or not labels_path.exists():
        if summary_out.exists():
            return json.loads(summary_out.read_text(encoding="utf-8"))
        raise FileNotFoundError("Missing frozen_plans_2025_200plus.jsonl or actual_2025.csv")

    outcomes = load_actual_outcomes_csv(labels_path)
    engine = QuantEngine()
    variants = ["probability_only", "full", "front_major_boost", "v2_native_quant"]
    grouped: dict[str, list[dict[str, Any]]] = {v: [] for v in variants}

    with plans_path.open("rt", encoding="utf-8-sig") as fh:
        for line in fh:
            rec = json.loads(line)
            case_id, user_rank, full_plan, preferred, excluded = _load_plan_record(rec)
            rows = _load_candidate_rows(rec)
            legacy_profile = _load_user_profile(rec, full_plan)
            max_choices = len(full_plan.choices) if full_plan.choices else 10

            for v in variants:
                if v == "v2_native_quant":
                    plan = _v2_plan_from_rows(
                        rows=rows,
                        legacy_profile=legacy_profile,
                        full_plan=full_plan,
                        max_choices=max_choices,
                        engine=engine,
                    )
                else:
                    plan = _build_variant_plan(variant=v, record=rec, full_plan=full_plan)
                res = run_plan_backtest(
                    plan=plan,
                    actual_outcomes=outcomes,
                    user_rank=user_rank,
                    preferred_majors=preferred,
                    blacklist_majors=excluded,
                    case_id=case_id,
                )
                grouped[v].append(res.model_dump(exclude={"choice_outcomes"}))

    table: list[dict[str, Any]] = []
    for v in variants:
        rlist = grouped[v]
        obs = assignment_observability(rlist)
        resolved = int(obs["major_assignment_resolved_count"])
        unknown = int(obs["major_assignment_unknown_count"])
        pref_hits = sum(int(r["preferred_major_hit"]) for r in rlist if r["major_assignment_status"] == "resolved")
        tail_hits = int(obs["tail_assignment_count"])
        group_hits = int(obs["group_admitted_count"])
        table.append(
            {
                "variant": v,
                "cases": len(rlist),
                "group_admitted_count": group_hits,
                "group_admitted_rate": round(group_hits / max(1, len(rlist)), 4),
                "major_resolved_count": resolved,
                "major_unknown_count": unknown,
                "resolved_preferred_major_hits": pref_hits,
                "resolved_preferred_major_hit_rate": round(pref_hits / max(1, resolved), 4),
                "resolved_tail_assignment_count": tail_hits,
                "resolved_tail_assignment_rate": round(tail_hits / max(1, resolved), 4),
                "metrics_comparable": bool(obs["major_assignment_metrics_comparable"]),
            }
        )

    payload = {
        "benchmark": "2025_frozen_228_v2_rescore",
        "metric_basis": "resolved-assignment-v2 (unknown major separated from tail; actual_2025 cutoff_replay_proxy)",
        "strategies": table,
    }
    if save_summary:
        summary_out.parent.mkdir(parents=True, exist_ok=True)
        summary_out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


if __name__ == "__main__":
    res = run_228_v2_benchmark(save_summary=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))
