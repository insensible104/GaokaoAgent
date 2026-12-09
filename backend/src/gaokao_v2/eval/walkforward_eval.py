"""Point-in-Time Walk-Forward Calibration Evaluation: Pinball Loss, 80/90% Coverage, Brier, ECE, and Oracle Regret."""

from __future__ import annotations

import csv
import gzip
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from evaluation.ablation_2025 import _load_candidate_rows, _load_plan_record, _load_user_profile
from evaluation.backtest_2025 import load_actual_outcomes_csv
from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, PlanDiffSummary
from gaokao_v2.domains.gaokao.guangdong_adapter import (
    GuangdongAdapter,
    _clean_group,
    _normalize_subject,
    _safe_int,
)
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import _repo_root, _row_to_admission_unit


def _pinball_loss(y: float, y_hat: float, q: float) -> float:
    diff = y - y_hat
    return max(q * diff, (q - 1.0) * diff)


def _load_yifenyiduan_tables(data_dir: Path, years: tuple[int, ...]) -> dict[tuple[int, str], list[tuple[int, int]]]:
    tables: dict[tuple[int, str], list[tuple[int, int]]] = {}
    for yr in years:
        for subj in ("物理", "历史"):
            fp = data_dir / f"{yr}_{subj}_yifenyiduan.csv"
            if not fp.exists():
                continue
            pairs: list[tuple[int, int]] = []
            with fp.open("rt", encoding="utf-8-sig", errors="replace") as f:
                for row in csv.DictReader(f):
                    sc = _safe_int(row.get("score"))
                    rk = _safe_int(row.get("rank")) or _safe_int(row.get("cumulative_count"))
                    if sc is not None and rk is not None and rk > 0:
                        pairs.append((sc, rk))
            pairs.sort(key=lambda x: -x[0])
            tables[(yr, subj)] = pairs
    return tables


def _density_from_tables(
    tables: dict[tuple[int, str], list[tuple[int, int]]],
    year: int,
    subj: str,
    rank: int,
    fallback_adapter: GuangdongAdapter,
) -> int:
    pairs = tables.get((year, subj)) or tables.get((year - 1, subj))
    if not pairs or rank <= 0:
        return fallback_adapter.local_score_density(subj, rank)
    for i in range(1, len(pairs)):
        sc_hi, rk_hi = pairs[i - 1]
        sc_lo, rk_lo = pairs[i]
        if rk_lo >= rank:
            score_gap = max(1, sc_hi - sc_lo)
            return max(10, int((rk_lo - rk_hi) // score_gap))
    return 1000


def _summarize_baseline_records(records: list[dict[str, Any]], methods: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for method in methods:
        if not records:
            out[method] = {
                "n": 0,
                "p50_mae": None,
                "pinball_p10": None,
                "pinball_p50": None,
                "pinball_p90": None,
                "interval_coverage_80pct": None,
                "interval_coverage_90pct": None,
                "mean_interval_width_80pct": None,
                "win_rate_vs_last_year": None,
                "active_vs_last_year_n": 0,
            }
            continue
        p50_ae: list[float] = []
        pb10: list[float] = []
        pb50: list[float] = []
        pb90: list[float] = []
        c80: list[int] = []
        c90: list[int] = []
        w80: list[float] = []
        wins_vs_ly = 0
        losses_vs_ly = 0
        for rec in records:
            y = rec["y"]
            pred = rec["preds"][method]
            p05, p10, p50, p90, p95 = pred
            ae = abs(y - p50)
            p50_ae.append(ae)
            pb10.append(_pinball_loss(y, p10, 0.10))
            pb50.append(_pinball_loss(y, p50, 0.50))
            pb90.append(_pinball_loss(y, p90, 0.90))
            c80.append(1 if p10 <= y <= p90 else 0)
            c90.append(1 if p05 <= y <= p95 else 0)
            w80.append(max(0.0, p90 - p10))
            if method != "last_year":
                ly_ae = abs(y - rec["preds"]["last_year"][2])
                if ae < ly_ae - 1e-9:
                    wins_vs_ly += 1
                elif ae > ly_ae + 1e-9:
                    losses_vs_ly += 1
        n = len(records)
        active_vs_ly = wins_vs_ly + losses_vs_ly
        out[method] = {
            "n": n,
            "p50_mae": round(sum(p50_ae) / n, 1),
            "pinball_p10": round(sum(pb10) / n, 1),
            "pinball_p50": round(sum(pb50) / n, 1),
            "pinball_p90": round(sum(pb90) / n, 1),
            "interval_coverage_80pct": round(sum(c80) / n, 4),
            "interval_coverage_90pct": round(sum(c90) / n, 4),
            "mean_interval_width_80pct": round(sum(w80) / n, 1),
            "win_rate_vs_last_year": (
                round(wins_vs_ly / active_vs_ly, 4) if (method != "last_year" and active_vs_ly > 0) else None
            ),
            "active_vs_last_year_n": active_vs_ly if method != "last_year" else 0,
        }
    return out


def evaluate_rolling_origin_baselines(
    *,
    fit_years: tuple[int, ...] = (2022, 2023, 2024),
    eval_years: tuple[int, ...] = (2022, 2023, 2024, 2025),
    n_simulations: int = 2000,
) -> dict[str, Any]:
    """Causal rolling-origin panel evaluation comparing 4 required baselines with zero future leakage."""
    root = _repo_root()
    adapter = GuangdongAdapter()
    adapter._ensure_loaded()
    engine = QuantEngine()

    # Group-year ground truth for 2021..2024 from pre-2025 CSVs (major max proxy)
    gt_by_year: dict[int, dict[tuple[str, str, str], int]] = defaultdict(dict)
    quota_by_year: dict[int, dict[tuple[str, str, str], int]] = defaultdict(dict)
    for (sc, subj, gc), recs in adapter._history_by_key.items():
        by_yr: dict[int, list[int]] = defaultdict(list)
        q_by_yr: dict[int, int] = defaultdict(int)
        for r in recs:
            rk = r.get("min_rank")
            yr = r.get("year")
            if yr and rk and int(rk) > 0:
                by_yr[int(yr)].append(int(rk))
                q_by_yr[int(yr)] += int(r.get("quota") or 0)
        for yr, rks in by_yr.items():
            gt_by_year[yr][(sc, subj, gc)] = max(rks)
            if q_by_yr[yr] > 0:
                quota_by_year[yr][(sc, subj, gc)] = q_by_yr[yr]

    # Held-out 2025 group-level actuals (ONLY used as post-hoc evaluation ground truth)
    actual_2025_path = root / "data" / "actual_2025_group_admissions.csv"
    if actual_2025_path.exists():
        with actual_2025_path.open("rt", encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f):
                sc = str(row.get("school_code", "")).strip()
                subj = _normalize_subject(row.get("subject_group", ""))
                gc = _clean_group(row.get("major_group_code", ""))
                rk = _safe_int(row.get("actual_group_min_rank"))
                if sc and subj and gc and rk and rk > 0:
                    gt_by_year[2025][(sc, subj, gc)] = rk

    # Pre-admission enrollment plan counts (contains NO rank/cutoff fields)
    max_eval_yr = max(eval_years) if eval_years else 2025
    plan_by_year: dict[int, dict[tuple[str, str, str], int]] = defaultdict(dict)
    school_plan_by_year: dict[tuple[int, str, str], int] = defaultdict(int)
    summary_gz = adapter.data_dir / "lineage" / "yearly_group_summary.csv.gz"
    if summary_gz.exists():
        with gzip.open(summary_gz, "rt", encoding="utf-8-sig", errors="replace") as f:
            for row in csv.DictReader(f):
                yr = _safe_int(row.get("year"))
                if yr is None or yr > max_eval_yr:
                    continue
                sc = str(row.get("school_code", "")).strip()
                subj = _normalize_subject(row.get("subject", ""))
                gc = _clean_group(row.get("group_code", ""))
                pl = _safe_int(row.get("plan"))
                if sc and subj and gc and pl and pl > 0:
                    plan_by_year[yr][(sc, subj, gc)] = pl
                    school_plan_by_year[(yr, subj, sc)] += pl

    yifenyiduan_tables = _load_yifenyiduan_tables(
        adapter.data_dir, tuple(sorted(set(eval_years) | {2021, 2022, 2023, 2024}))
    )

    methods = ("last_year", "robust_multi_year_median", "simple_linear_trend", "quant_engine_calibrated")
    z80 = 1.28155
    z90 = 1.64485

    all_records: list[dict[str, Any]] = []
    by_year_records: dict[int, list[dict[str, Any]]] = defaultdict(list)

    for target_year in sorted(eval_years):
        if target_year not in gt_by_year:
            continue
        as_of = f"{target_year}-06-25T12:00:00Z"
        for (sc, subj, gc), actual_rk in sorted(gt_by_year[target_year].items()):
            lin = adapter.lineage_resolver.resolve_lineage(sc, subj, gc, target_year)
            hist_by_yr: dict[int, int] = {}
            for hyr, lgc in lin.linked_group_years:
                if hyr < target_year and (sc, subj, lgc) in gt_by_year[hyr]:
                    hist_by_yr[hyr] = gt_by_year[hyr][(sc, subj, lgc)]
            if not hist_by_yr:
                continue

            yrs = sorted(hist_by_yr)
            ranks = [float(hist_by_yr[yr]) for yr in yrs]
            n_years = len(ranks)
            last_rk = ranks[-1]

            # Build causal AdmissionUnit with history strictly < target_year
            pl = plan_by_year[target_year].get((sc, subj, gc)) or quota_by_year[target_year].get((sc, subj, gc)) or 20
            prev_pl = None
            prev_yr = None
            if lin.links:
                prev_yr, prev_gc = lin.links[0].previous_year, lin.links[0].previous_group
                if prev_yr < target_year:
                    prev_pl = plan_by_year[prev_yr].get((sc, subj, prev_gc)) or quota_by_year[prev_yr].get((sc, subj, prev_gc))
            sch_curr = school_plan_by_year.get((target_year, subj, sc))
            sch_prev_yr = prev_yr if prev_yr is not None else (target_year - 1)
            sch_prev = school_plan_by_year.get((sch_prev_yr, subj, sc))
            sch_rate = round((sch_curr - sch_prev) / sch_prev, 4) if (sch_prev and sch_curr and sch_prev > 0) else 0.0

            pd_obj = None
            if (prev_pl and prev_pl > 0 and pl > 0) or (sch_prev and sch_curr):
                dq = (pl - prev_pl) if (prev_pl and prev_pl > 0 and pl > 0) else 0
                p_rate = round(dq / prev_pl, 4) if (prev_pl and prev_pl > 0 and pl > 0) else 0.0
                pd_obj = PlanDiffSummary(
                    prev_year=prev_yr or (target_year - 1),
                    prev_plan_quota=prev_pl,
                    plan_quota_delta=dq,
                    plan_change_rate=p_rate,
                    school_prev_plan_quota=sch_prev,
                    school_curr_plan_quota=sch_curr,
                    school_plan_change_rate=sch_rate,
                )

            cutoffs = [{"year": yr, "rank": hist_by_yr[yr], "kind": "historical_major_max"} for yr in yrs]
            unit = AdmissionUnit(
                unit_id=f"GD-{sc}-{gc}",
                province="广东",
                subject_group=subj,
                institution_code=sc,
                institution_name=sc,
                unit_code=gc,
                target_year=target_year,
                plan_quota=max(1, int(pl)),
                lineage_status=lin.lineage_status,
                lineage_chain=lin.lineage_chain,
                historical_cutoffs=cutoffs,
                annual_bucket_count=len(cutoffs),
                official_observation_count=0,
                data_status="PROVISIONAL",
                plan_diff=pd_obj,
                local_rank_density=_density_from_tables(
                    yifenyiduan_tables, target_year, subj, int(round(last_rk)), adapter
                ),
            )

            # 1. last_year (r[-1]) with naive 8% Gaussian band
            s_last = max(350.0, 0.08 * last_rk)
            pred_last = (
                max(1.0, last_rk - z90 * s_last),
                max(1.0, last_rk - z80 * s_last),
                last_rk,
                last_rk + z80 * s_last,
                last_rk + z90 * s_last,
            )

            # 2. robust_multi_year_median with naive MAD Gaussian band
            med_rk = float(statistics.median(ranks))
            if n_years >= 2:
                mad_s = max(350.0, float(statistics.median([abs(r - med_rk) for r in ranks])) * 1.4826)
            else:
                mad_s = max(350.0, 0.08 * med_rk)
            pred_med = (
                max(1.0, med_rk - z90 * mad_s),
                max(1.0, med_rk - z80 * mad_s),
                med_rk,
                med_rk + z80 * mad_s,
                med_rk + z90 * mad_s,
            )

            # 3. simple_linear_trend (clamped 2-3yr linear trend)
            if n_years >= 2:
                rec = ranks[-3:]
                k = len(rec)
                xm = 0.5 * (k - 1)
                ym = sum(rec) / k
                denom = sum((i - xm) ** 2 for i in range(k))
                slope = sum((i - xm) * (rec[i] - ym) for i in range(k)) / denom if denom > 0 else 0.0
                raw_trend = rec[-1] + slope
                trend_rk = max(1.0, min(last_rk * 1.25, max(last_rk * 0.75, raw_trend)))
            else:
                trend_rk = last_rk
            pred_trend = (
                max(1.0, trend_rk - z90 * mad_s),
                max(1.0, trend_rk - z80 * mad_s),
                trend_rk,
                trend_rk + z80 * mad_s,
                trend_rk + z90 * mad_s,
            )

            # 4. quant_engine_calibrated (pre-2025 calibrated Student-t EB model)
            mc, _, _ = engine._simulate_unit_monte_carlo(int(round(last_rk)), unit, n_simulations=n_simulations)
            if mc is not None:
                pred_qe = (
                    float(mc.min_rank_p05),
                    float(mc.min_rank_p10),
                    float(mc.min_rank_p50),
                    float(mc.min_rank_p90),
                    float(mc.min_rank_p95),
                )
            else:
                pred_qe = pred_last

            item = {
                "target_year": target_year,
                "subject_group": subj,
                "as_of": as_of,
                "n_years": n_years,
                "regime_break": lin.regime_break,
                "y": float(actual_rk),
                "preds": {
                    "last_year": pred_last,
                    "robust_multi_year_median": pred_med,
                    "simple_linear_trend": pred_trend,
                    "quant_engine_calibrated": pred_qe,
                },
            }
            all_records.append(item)
            by_year_records[target_year].append(item)

    fit_set = set(fit_years)
    pre_2025_records = [r for r in all_records if r["target_year"] in fit_set]
    heldout_2025_records = [r for r in all_records if r["target_year"] == 2025]

    def _slice_map(recs: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "1yr": _summarize_baseline_records([r for r in recs if r["n_years"] == 1], methods),
            "2+yr": _summarize_baseline_records([r for r in recs if r["n_years"] >= 2], methods),
            "regime_break": _summarize_baseline_records([r for r in recs if r["regime_break"]], methods),
            "stable": _summarize_baseline_records([r for r in recs if not r["regime_break"]], methods),
        }

    def _subject_map(recs: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "物理": _summarize_baseline_records([r for r in recs if r["subject_group"] == "物理"], methods),
            "历史": _summarize_baseline_records([r for r in recs if r["subject_group"] == "历史"], methods),
        }

    coverage_by_year: dict[str, dict[str, Any]] = {}
    total_gt_all = 0
    total_linked_all = 0
    for yr in sorted(eval_years):
        if yr not in gt_by_year:
            continue
        tot = len(gt_by_year[yr])
        lnk = len(by_year_records[yr])
        unlnk = max(0, tot - lnk)
        total_gt_all += tot
        total_linked_all += lnk
        coverage_by_year[str(yr)] = {
            "total_gt_groups": tot,
            "linked_evaluated_groups": lnk,
            "unlinked_new_groups": unlnk,
            "coverage_rate": round(lnk / max(1, tot), 4),
        }

    return {
        "fit_years": list(fit_years),
        "eval_years": list(eval_years),
        "lineage_policy": "GroupLineageResolver strict pre-target linkage (zero future leakage)",
        "as_of_policy": "{target_year}-06-25T12:00:00Z with historical years strictly < target_year",
        "baseline_interval_note": (
            "last_year uses +/- 0.08*r[-1] Gaussian band; robust_multi_year_median and simple_linear_trend "
            "use +/- MAD Gaussian band (0.08 fallback when 1yr); quant_engine_calibrated uses 3-param supply-demand mean "
            "+ Student-t (df=4) heteroskedastic EB MC scale."
        ),
        "total_pairs": len(all_records),
        "pre_2025_fit_pairs": len(pre_2025_records),
        "heldout_2025_pairs": len(heldout_2025_records),
        "overall": _summarize_baseline_records(all_records, methods),
        "pre_2025_fit_summary": _summarize_baseline_records(pre_2025_records, methods),
        "heldout_2025_summary": _summarize_baseline_records(heldout_2025_records, methods),
        "by_year": {str(yr): _summarize_baseline_records(by_year_records[yr], methods) for yr in sorted(by_year_records)},
        "by_slice": _slice_map(all_records),
        "by_eval_split_and_slice": {
            "pre_2025_fit": _slice_map(pre_2025_records),
            "heldout_2025": _slice_map(heldout_2025_records),
        },
        "by_subject": _subject_map(all_records),
        "heldout_2025_by_subject": _subject_map(heldout_2025_records),
        "lineage_coverage": {
            "by_year": coverage_by_year,
            "heldout_2025": coverage_by_year.get("2025"),
            "overall": {
                "total_gt_groups": total_gt_all,
                "linked_evaluated_groups": total_linked_all,
                "unlinked_new_groups": max(0, total_gt_all - total_linked_all),
                "coverage_rate": round(total_linked_all / max(1, total_gt_all), 4),
            },
        },
        "evaluation_disclosures": {
            "point_forecast_spec": (
                "3-parameter zero-intercept supply-demand log-elasticity "
                "(group plan expand/shrink + school total plan shift); "
                "prior-year jump hinge widens uncertainty scale only (COEFF_JUMP_HINGE=0.0)."
            ),
            "proxy_vs_official_basis": (
                "2021-2024 historical group labels use historical_major_max proxy (max admitted rank across majors in the group); "
                "2025 held-out ground truth uses official group cutoffs (actual_group_min_rank)."
            ),
            "unlinked_groups_policy": (
                "Groups without traceable pre-target lineage (new/split/unmatched codes) are excluded from rolling-origin "
                "backtest comparisons and use conservative widened prior uncertainty (PROVISIONAL) in production."
            ),
            "test_set_reuse_disclosure": (
                "All 3 point-forecast coefficients were fitted strictly on 2022-2024 causal folds (zero 2025 regression fitting); "
                "however, model-family selection and pruning COEFF_JUMP_HINGE observed 2025 summary ablation metrics. "
                "True zero-contact out-of-sample validation requires 2026 official cutoffs or an unseen province."
            ),
        },
    }


def run_walkforward_calibration(*, save_summary: bool = True) -> dict[str, Any]:
    root = _repo_root()
    plans_path = root / "logs" / "frozen_plans_2025_200plus.jsonl"
    labels_path = root / "data" / "actual_2025.csv"
    out_path = root / "backend" / "data" / "v2_fixtures" / "walkforward_calibration_summary.json"

    if not plans_path.exists() or not labels_path.exists():
        if out_path.exists():
            return json.loads(out_path.read_text(encoding="utf-8"))
        raise FileNotFoundError("Missing frozen_plans_2025_200plus.jsonl or actual_2025.csv")

    outcomes = load_actual_outcomes_csv(labels_path)
    by_code = {(o.school_code, o.major_group_code): o for o in outcomes if o.school_code and o.major_group_code}
    by_name = {(o.school_name, o.major_group_code): o for o in outcomes if o.school_name and o.major_group_code}

    engine = QuantEngine()
    pinball_10: list[float] = []
    pinball_50: list[float] = []
    pinball_90: list[float] = []
    true_mae_terms: list[float] = []
    width_80_terms: list[float] = []
    cov_80: list[int] = []
    cov_90: list[int] = []
    brier_terms: list[float] = []
    probs: list[float] = []
    hits: list[float] = []
    oracle_regrets: list[float] = []
    case_count = 0

    with plans_path.open("rt", encoding="utf-8-sig") as fh:
        for line in fh:
            case_count += 1
            rec = json.loads(line)
            _, user_rank, full_plan, preferred, _ = _load_plan_record(rec)
            rows = _load_candidate_rows(rec)
            legacy_profile = _load_user_profile(rec, full_plan)
            profile = ConcessionProfile(
                province="广东",
                subject_group=str(legacy_profile.subject_group or full_plan.subject_group or "物理"),
                score=int(legacy_profile.score or full_plan.user_score or 550),
                rank=int(legacy_profile.rank or user_rank or 30000),
                target_year=2025,
                as_of="2025-06-25T12:00:00Z",
                preferred_majors=list(legacy_profile.preferred_majors or []),
                excluded_majors=list(legacy_profile.blacklist_majors or []),
                school_vs_major_priority="major_first" if legacy_profile.preferred_majors else "balanced",
            )
            units = [_row_to_admission_unit(r, profile) for r in rows]
            quant_res = engine.evaluate(
                profile=profile,
                units=units,
                as_of="2025-06-25T12:00:00Z",
                allow_provisional=True,
                max_choices=len(full_plan.choices) if full_plan.choices else 10,
                n_simulations=2000,
            )

            # Evaluate choice-level rank interval & Brier calibration
            realized_choice_utility = 0.0
            first_hit_found = False
            for ch in quant_res.choices:
                actual = by_code.get((ch.unit.institution_code, ch.unit.unit_code)) or by_name.get(
                    (ch.unit.institution_name, ch.unit.unit_code)
                )
                if actual is None:
                    continue
                y = float(actual.actual_group_min_rank)
                admitted = user_rank <= actual.actual_group_min_rank
                brier_terms.append((ch.group_admission_score - (1.0 if admitted else 0.0)) ** 2)
                probs.append(ch.group_admission_score)
                hits.append(1.0 if admitted else 0.0)

                mc = ch.monte_carlo
                if mc is not None:
                    pinball_10.append(_pinball_loss(y, float(mc.min_rank_p10), 0.10))
                    pinball_50.append(_pinball_loss(y, float(mc.min_rank_p50), 0.50))
                    pinball_90.append(_pinball_loss(y, float(mc.min_rank_p90), 0.90))
                    true_mae_terms.append(abs(y - float(mc.min_rank_p50)))
                    width_80_terms.append(float(mc.min_rank_p90 - mc.min_rank_p10))
                    cov_80.append(1 if mc.min_rank_p10 <= y <= mc.min_rank_p90 else 0)
                    cov_90.append(1 if mc.min_rank_p05 <= y <= mc.min_rank_p95 else 0)

                if admitted and not first_hit_found:
                    first_hit_found = True
                    # Realized utility: preferred match if actual major ranks let user in or preferred seat ratio high
                    pref_kws = [k.lower() for k in preferred]
                    major_hit = any(
                        user_rank <= rk
                        and any(k in mname.lower() for k in pref_kws)
                        for mname, rk in (actual.major_min_ranks or {}).items()
                    ) if pref_kws else (ch.intra_unit.target_seat_count > 0)
                    realized_choice_utility = 1.0 if major_hit else max(0.25, ch.intra_unit.target_seat_share)

            # Oracle hindsight best over all candidate units
            oracle_best = realized_choice_utility
            pref_kws = [k.lower() for k in preferred]
            for r in rows:
                actual = by_code.get((str(r.school_code), str(r.major_group_code))) or by_name.get(
                    (str(r.school_name), str(r.major_group_code))
                )
                if actual is not None and user_rank <= actual.actual_group_min_rank:
                    hit_pref = any(
                        user_rank <= rk
                        and any(k in mname.lower() for k in pref_kws)
                        for mname, rk in (actual.major_min_ranks or {}).items()
                    ) if pref_kws else True
                    u_cand = 1.0 if hit_pref else 0.45
                    if u_cand > oracle_best:
                        oracle_best = u_cand
            oracle_regrets.append(max(0.0, oracle_best - realized_choice_utility))

    # 10-bin ECE
    ece = 0.0
    total_obs = len(probs)
    if total_obs > 0:
        for b in range(10):
            lo, hi = b * 0.1, (b + 1) * 0.1
            idxs = [i for i, p in enumerate(probs) if (lo <= p < hi or (b == 9 and p == 1.0))]
            if idxs:
                avg_conf = sum(probs[i] for i in idxs) / len(idxs)
                avg_acc = sum(hits[i] for i in idxs) / len(idxs)
                ece += (len(idxs) / total_obs) * abs(avg_acc - avg_conf)

    oracle_regret_mean = round(sum(oracle_regrets) / max(1, len(oracle_regrets)), 4)
    rolling_baselines = evaluate_rolling_origin_baselines(
        fit_years=(2022, 2023, 2024),
        eval_years=(2022, 2023, 2024, 2025),
    )

    summary = {
        "benchmark": "2025_walkforward_point_in_time_calibration",
        "cases": case_count,
        "evaluated_group_pairs": total_obs,
        "pinball_loss_p10": round(sum(pinball_10) / max(1, len(pinball_10)), 1),
        "pinball_loss_p50_mae": round(sum(pinball_50) / max(1, len(pinball_50)), 1),
        "pinball_loss_p90": round(sum(pinball_90) / max(1, len(pinball_90)), 1),
        "true_p50_mae": round(sum(true_mae_terms) / max(1, len(true_mae_terms)), 1),
        "mean_interval_width_80pct": round(sum(width_80_terms) / max(1, len(width_80_terms)), 1),
        "interval_coverage_80pct": round(sum(cov_80) / max(1, len(cov_80)), 4),
        "interval_coverage_90pct": round(sum(cov_90) / max(1, len(cov_90)), 4),
        "brier_score": round(sum(brier_terms) / max(1, len(brier_terms)), 4),
        "ece_10bin": round(ece, 4),
        "oracle_regret_mean": oracle_regret_mean,
        "mean_oracle_regret": oracle_regret_mean,
        "calibration_fit_years": [2022, 2023, 2024],
        "rolling_origin_baselines": rolling_baselines,
    }
    if save_summary:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_walkforward_calibration(save_summary=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))
