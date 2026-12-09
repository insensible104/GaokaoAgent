"""End-to-End 2025 Guangdong Full-Catalog Evaluation: Layer-2 Major Calibration, 45-Slot Blind Replay, and Unlinked Group Audit."""

from __future__ import annotations

import csv
import json
import math
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile
from gaokao_v2.domains.gaokao.guangdong_adapter import (
    GuangdongAdapter,
    _clean_group,
    _norm_major_name,
    _normalize_subject,
    _safe_int,
)
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import _repo_root


def _load_actual_2025_group_gt(root: Path) -> dict[tuple[str, str, str], int]:
    """Load held-out 2025 official group minimum ranks (post-hoc eval only)."""
    out: dict[tuple[str, str, str], int] = {}
    fp = root / "data" / "actual_2025_group_admissions.csv"
    if not fp.exists():
        raise FileNotFoundError(f"Missing 2025 group ground truth: {fp}")
    with fp.open("rt", encoding="utf-8-sig", errors="replace") as fh:
        for row in csv.DictReader(fh):
            sc = str(row.get("school_code", "")).strip()
            subj = _normalize_subject(row.get("subject_group", ""))
            gc = _clean_group(row.get("major_group_code", ""))
            rk = _safe_int(row.get("actual_group_min_rank"))
            if sc and subj and gc and rk and rk > 0:
                out[(sc, subj, gc)] = rk
    return out


def _load_actual_2025_major_gt(root: Path) -> dict[tuple[str, str, str], list[dict[str, Any]]]:
    """Load held-out 2025 official per-major minimum ranks (post-hoc eval only)."""
    out: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    fp = root / "data" / "actual_2025_major_admissions.csv"
    if not fp.exists():
        raise FileNotFoundError(f"Missing 2025 major ground truth: {fp}")
    with fp.open("rt", encoding="utf-8-sig", errors="replace") as fh:
        for row in csv.DictReader(fh):
            sc = str(row.get("school_code", "")).strip()
            subj = _normalize_subject(row.get("subject_group", ""))
            gc = _clean_group(row.get("major_group_code", ""))
            mname = str(row.get("major_name", "")).strip()
            rk = _safe_int(row.get("actual_major_min_rank"))
            if sc and subj and gc and mname and rk and rk > 0:
                out[(sc, subj, gc)].append(
                    {
                        "major_name": mname,
                        "norm_name": _norm_major_name(mname),
                        "min_rank": rk,
                    }
                )
    return dict(out)


def _match_major_actual_rank(major_name: str, actual_rows: list[dict[str, Any]]) -> int | None:
    """Match a catalog major name to its 2025 actual major cutoff without ambiguous collisions."""
    raw = str(major_name or "").strip()
    if not raw or not actual_rows:
        return None
    exact = [int(r["min_rank"]) for r in actual_rows if r["major_name"] == raw]
    if exact:
        return max(exact)
    norm_t = _norm_major_name(raw)
    if norm_t:
        norm_hits = [int(r["min_rank"]) for r in actual_rows if r["norm_name"] == norm_t]
        if norm_hits:
            return max(norm_hits)
        if len(norm_t) >= 4:
            sub_hits = [
                int(r["min_rank"])
                for r in actual_rows
                if r["norm_name"] and (norm_t in r["norm_name"] or r["norm_name"] in norm_t)
            ]
            if len(sub_hits) == 1:
                return sub_hits[0]
    return None


def _compute_10bin_ece(probs: list[float], ys: list[float]) -> float:
    n = len(probs)
    if n == 0:
        return 0.0
    ece = 0.0
    for b in range(10):
        lo, hi = b * 0.1, (b + 1) * 0.1
        idxs = [i for i, p in enumerate(probs) if (lo <= p < hi or (b == 9 and p >= 1.0 - 1e-12))]
        if idxs:
            avg_conf = sum(probs[i] for i in idxs) / len(idxs)
            avg_acc = sum(ys[i] for i in idxs) / len(idxs)
            ece += (len(idxs) / n) * abs(avg_acc - avg_conf)
    return round(ece, 4)


def _brier(probs: list[float], ys: list[float]) -> float:
    if not probs:
        return 0.0
    return round(sum((p - y) ** 2 for p, y in zip(probs, ys)) / len(probs), 4)


def _summarize_layer2_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(records)
    if n == 0:
        return {
            "n_obs": 0,
            "groups_evaluated": 0,
            "empirical_hit_rate": None,
            "layer2_model": {"mean_pred_prob": None, "calibration_bias": None, "brier_score": None, "ece_10bin": None},
            "naive_seat_share_baseline": {"mean_pred_prob": None, "brier_score": None, "ece_10bin": None},
            "naive_always_admit_baseline": {"brier_score": None},
            "excluded_tail": {
                "empirical_tail_rate": None,
                "model_mean_prob": None,
                "model_brier": None,
                "model_ece_10bin": None,
                "seat_share_brier": None,
            },
            "major_order_audit": {
                "excluded_leaked_into_top6_count": 0,
                "naive_plan_top6_contains_excluded_rate": None,
                "recommended_top1_preferred_hit_rate": None,
                "naive_plan_top1_preferred_hit_rate": None,
            },
        }

    p_model = [r["p_model"] for r in records]
    p_share = [r["p_share"] for r in records]
    p_one = [1.0] * n
    y_pref = [r["y_pref"] for r in records]

    p_excl = [r["p_excl_model"] for r in records]
    p_excl_share = [r["p_excl_share"] for r in records]
    y_excl = [r["y_excl"] for r in records]

    mean_p = sum(p_model) / n
    emp_hit = sum(y_pref) / n
    return {
        "n_obs": n,
        "groups_evaluated": len({r["group_key"] for r in records}),
        "empirical_hit_rate": round(emp_hit, 4),
        "layer2_model": {
            "mean_pred_prob": round(mean_p, 4),
            "calibration_bias": round(mean_p - emp_hit, 4),
            "brier_score": _brier(p_model, y_pref),
            "ece_10bin": _compute_10bin_ece(p_model, y_pref),
        },
        "naive_seat_share_baseline": {
            "mean_pred_prob": round(sum(p_share) / n, 4),
            "brier_score": _brier(p_share, y_pref),
            "ece_10bin": _compute_10bin_ece(p_share, y_pref),
        },
        "naive_always_admit_baseline": {
            "brier_score": _brier(p_one, y_pref),
        },
        "excluded_tail": {
            "empirical_tail_rate": round(sum(y_excl) / n, 4),
            "model_mean_prob": round(sum(p_excl) / n, 4),
            "model_brier": _brier(p_excl, y_excl),
            "model_ece_10bin": _compute_10bin_ece(p_excl, y_excl),
            "seat_share_brier": _brier(p_excl_share, y_excl),
        },
        "major_order_audit": {
            "excluded_leaked_into_top6_count": sum(r["excl_leaked_rec"] for r in records),
            "naive_plan_top6_contains_excluded_rate": round(
                sum(r["excl_in_naive_top6"] for r in records) / n, 4
            ),
            "recommended_top1_preferred_hit_rate": round(
                sum(r["rec_top1_hit"] for r in records) / n, 4
            ),
            "naive_plan_top1_preferred_hit_rate": round(
                sum(r["naive_top1_hit"] for r in records) / n, 4
            ),
        },
    }


def evaluate_layer2_major_calibration(
    adapter: GuangdongAdapter,
    engine: QuantEngine,
    group_gt: dict[tuple[str, str, str], int],
    major_gt: dict[tuple[str, str, str], list[dict[str, Any]]],
    *,
    max_groups: int | None = None,
    n_simulations: int = 800,
) -> dict[str, Any]:
    """Evaluate Layer-2 conditional major probabilities against real 2025 per-major admissions."""
    adapter._ensure_loaded()
    t0 = time.perf_counter()
    records: list[dict[str, Any]] = []
    cushion_bands = ((0.75, "comfortable_0.75"), (0.90, "mid_0.90"), (0.98, "borderline_0.98"))

    seed_profile = ConcessionProfile(
        province="广东",
        subject_group="物理",
        rank=10000,
        target_year=2025,
        as_of="2025-06-25T12:00:00Z",
    )

    candidate_keys = sorted(
        k
        for k, rows in adapter._plan_2025_by_key.items()
        if len(rows) >= 2 and k in group_gt and k in major_gt
    )
    groups_used = 0
    for key in candidate_keys:
        if max_groups is not None and groups_used >= max_groups:
            break
        sc, subj, gc = key
        plan_rows = adapter._plan_2025_by_key[key]
        act_rows = major_gt[key]
        group_act_rk = group_gt[key]

        base_prof = seed_profile.model_copy(update={"subject_group": subj})
        unit = adapter._build_unit_for_2025(
            sc,
            subj,
            gc,
            plan_rows,
            base_prof,
            as_of="2025-06-25T12:00:00Z",
            allow_provisional=True,
        )
        if unit is None or len(unit.majors) < 2:
            continue

        matched_pairs: list[tuple[int, str, int]] = []
        for idx, m in enumerate(unit.majors):
            rk = _match_major_actual_rank(m.major_name, act_rows)
            if rk is not None and rk > 0:
                matched_pairs.append((idx, m.major_name, rk))
        if len(matched_pairs) < 2:
            continue

        distinct_names = {mname for _, mname, _ in matched_pairs}
        if len(distinct_names) < 2:
            continue

        groups_used += 1
        strictly_harder = [p for p in matched_pairs if p[2] < group_act_rk]
        if strictly_harder:
            strictly_harder.sort(key=lambda x: (x[2], x[0]))
            target_idx, target_name, target_act_rk = strictly_harder[0]
        else:
            sorted_all = sorted(matched_pairs, key=lambda x: (x[2], x[0]))
            target_idx, target_name, target_act_rk = sorted_all[0]

        excl_candidates = [p for p in matched_pairs if p[1] != target_name]
        excl_candidates.sort(key=lambda x: (-x[2], -x[0]))
        excl_idx, excl_name, _ = excl_candidates[0]

        non_excl_actual_rks = [rk for _, mname, rk in matched_pairs if mname != excl_name]
        plan_names = [m.major_name for m in unit.majors]

        # Flag target & excluded majors cleanly on unit copy without leaking 2025 cutoffs
        majors_flagged = [
            m.model_copy(
                update={
                    "is_target_match": (i == target_idx),
                    "is_excluded": (i == excl_idx),
                }
            )
            for i, m in enumerate(unit.majors)
        ]
        eval_unit = unit.model_copy(update={"majors": majors_flagged})

        for frac, band_name in cushion_bands:
            u_rank = max(1, int(round(group_act_rk * frac)))
            prof = ConcessionProfile(
                province="广东",
                subject_group=subj,
                rank=u_rank,
                target_year=2025,
                as_of="2025-06-25T12:00:00Z",
                preferred_majors=[target_name],
                excluded_majors=[excl_name],
            )
            _, _, _, sim_draws, base_rk = engine._simulate_unit_draws(
                u_rank, eval_unit, n_simulations=n_simulations
            )
            intra = engine._compute_intra_unit_metrics(
                u_rank, prof, eval_unit, sim_draws=sim_draws, base_rank=base_rk
            )

            y_pref = 1.0 if u_rank <= target_act_rk else 0.0
            y_excl = 1.0 if (non_excl_actual_rks and all(u_rank > rk for rk in non_excl_actual_rks)) else 0.0
            p_model = float(
                intra.conditional_preferred_major_prob
                if intra.conditional_preferred_major_prob is not None
                else intra.target_seat_share
            )
            p_excl_model = float(
                intra.conditional_excluded_tail_prob
                if intra.conditional_excluded_tail_prob is not None
                else intra.excluded_seat_exposure
            )
            rec_top6 = intra.recommended_major_order[:6]
            naive_top6 = plan_names[:6]

            records.append(
                {
                    "group_key": f"{sc}:{subj}:{gc}",
                    "subject_group": subj,
                    "basis": intra.layer2_basis,
                    "cushion_band": band_name,
                    "p_model": min(1.0, max(0.0, p_model)),
                    "p_share": min(1.0, max(0.0, float(intra.target_seat_share))),
                    "y_pref": y_pref,
                    "p_excl_model": min(1.0, max(0.0, p_excl_model)),
                    "p_excl_share": min(1.0, max(0.0, float(intra.excluded_seat_exposure))),
                    "y_excl": y_excl,
                    "excl_leaked_rec": 1 if excl_name in rec_top6 else 0,
                    "excl_in_naive_top6": 1 if excl_name in naive_top6 else 0,
                    "rec_top1_hit": 1 if (rec_top6 and rec_top6[0] == target_name and y_pref > 0.5) else 0,
                    "naive_top1_hit": 1 if (naive_top6 and naive_top6[0] == target_name and y_pref > 0.5) else 0,
                }
            )

    return {
        "benchmark": "2025_layer2_conditional_major_calibration",
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "n_simulations_per_unit": n_simulations,
        "groups_evaluated": groups_used,
        "overall": _summarize_layer2_records(records),
        "by_basis": {
            basis: _summarize_layer2_records([r for r in records if r["basis"] == basis])
            for basis in ("empirical_major_premium_t4", "seat_share_fallback", "no_adjustment")
        },
        "by_cushion_band": {
            band: _summarize_layer2_records([r for r in records if r["cushion_band"] == band])
            for _, band in cushion_bands
        },
        "by_subject": {
            subj: _summarize_layer2_records([r for r in records if r["subject_group"] == subj])
            for subj in ("物理", "历史")
        },
    }


def _build_stratified_48_profiles() -> list[tuple[str, ConcessionProfile]]:
    """Build 48 deterministic realistic profiles covering Physics (32) and History (16)."""
    physics_archetypes = (
        ("cs_strict", ["计算机", "软件", "人工智能"], ["土木", "建筑", "护理"], None, None, None, "major_first", "balanced"),
        ("ee_budget20k", ["电子", "通信", "自动化"], ["化工", "环境", "材料"], 20000, None, False, "balanced", "balanced"),
        ("med_cons", ["临床医学", "口腔", "数学"], ["护理", "药学"], None, None, None, "major_first", "conservative"),
        ("fin_no_remote", ["金融", "法学", "会计"], ["哲学", "公共管理", "历史"], None, False, None, "school_first", "balanced"),
    )
    history_archetypes = (
        ("law_strict", ["法学", "汉语言", "审计"], ["哲学", "护理", "市场营销"], None, None, None, "major_first", "balanced"),
        ("acct_budget20k", ["会计", "英语", "新闻"], ["公共管理", "社会学"], 20000, None, False, "balanced", "balanced"),
        ("edu_cons", ["汉语言文学", "历史学", "思想政治"], ["工商管理", "旅游管理"], None, None, None, "major_first", "conservative"),
        ("econ_no_remote", ["经济学", "国际经济", "汉语言"], ["物业", "行政管理"], None, False, None, "school_first", "balanced"),
    )

    profiles: list[tuple[str, ConcessionProfile]] = []
    for rk in (4000, 10000, 18000, 30000, 50000, 80000, 120000, 160000):
        for arch_name, pref, excl, max_t, acc_rem, acc_sino, prio, risk in physics_archetypes:
            pid = f"phy_{rk}_{arch_name}"
            profiles.append(
                (
                    pid,
                    ConcessionProfile(
                        province="广东",
                        subject_group="物理",
                        rank=rk,
                        target_year=2025,
                        as_of="2025-06-25T12:00:00Z",
                        preferred_majors=pref,
                        excluded_majors=excl,
                        max_annual_tuition=max_t,
                        accept_remote_campus=acc_rem,
                        accept_sino_foreign=acc_sino,
                        school_vs_major_priority=prio,  # type: ignore[arg-type]
                        risk_tolerance=risk,  # type: ignore[arg-type]
                        max_choices=45,
                        delivery_mode="self_service_draft",
                    ),
                )
            )
    for rk in (2500, 8000, 18000, 35000):
        for arch_name, pref, excl, max_t, acc_rem, acc_sino, prio, risk in history_archetypes:
            pid = f"his_{rk}_{arch_name}"
            profiles.append(
                (
                    pid,
                    ConcessionProfile(
                        province="广东",
                        subject_group="历史",
                        rank=rk,
                        target_year=2025,
                        as_of="2025-06-25T12:00:00Z",
                        preferred_majors=pref,
                        excluded_majors=excl,
                        max_annual_tuition=max_t,
                        accept_remote_campus=acc_rem,
                        accept_sino_foreign=acc_sino,
                        school_vs_major_priority=prio,  # type: ignore[arg-type]
                        risk_tolerance=risk,  # type: ignore[arg-type]
                        max_choices=45,
                        delivery_mode="self_service_draft",
                    ),
                )
            )
    return profiles


def _last_year_greedy_45_slate(
    profile: ConcessionProfile,
    eligible_units: list[AdmissionUnit],
    *,
    max_choices: int = 45,
) -> list[AdmissionUnit]:
    """Select up to 45 legal units using latest pre-2025 rank only, stratified rush/target/safe."""
    user_rank = int(profile.rank or 1)
    with_prev: list[tuple[int, AdmissionUnit]] = []
    for u in eligible_units:
        prev_pts = [
            (int(h["year"]), int(h["rank"]))
            for h in u.historical_cutoffs
            if h.get("year") and int(h["year"]) < 2025 and h.get("rank") and int(h["rank"]) > 0
        ]
        if not prev_pts:
            continue
        prev_pts.sort(key=lambda x: x[0])
        with_prev.append((prev_pts[-1][1], u))

    if not with_prev:
        return []

    lo_w, hi_w = 0.70 * user_rank, 2.0 * user_rank
    rush = sorted([(r, u) for r, u in with_prev if lo_w <= r < 0.95 * user_rank], key=lambda x: -x[0])[:10]
    target = sorted(
        [(r, u) for r, u in with_prev if 0.95 * user_rank <= r <= 1.20 * user_rank],
        key=lambda x: abs(x[0] - user_rank),
    )[:20]
    safe = sorted([(r, u) for r, u in with_prev if 1.20 * user_rank < r <= hi_w], key=lambda x: x[0])[:15]

    chosen_map: dict[str, tuple[int, AdmissionUnit]] = {}
    for r, u in rush + target + safe:
        if u.unit_id not in chosen_map and len(chosen_map) < max_choices:
            chosen_map[u.unit_id] = (r, u)

    if len(chosen_map) < max_choices:
        rem = sorted(with_prev, key=lambda x: (abs(x[0] - user_rank), x[0]))
        for r, u in rem:
            if u.unit_id not in chosen_map:
                chosen_map[u.unit_id] = (r, u)
                if len(chosen_map) >= max_choices:
                    break

    ordered = sorted(chosen_map.values(), key=lambda x: (x[0], x[1].unit_id))
    return [u for _, u in ordered[:max_choices]]


def _replay_slate_against_2025(
    *,
    profile: ConcessionProfile,
    slate_units: list[AdmissionUnit],
    group_gt: dict[tuple[str, str, str], int],
    major_gt: dict[tuple[str, str, str], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Simulate first-hit parallel admission and major assignment against 2025 official truth."""
    user_rank = int(profile.rank or 1)
    subj = _normalize_subject(profile.subject_group)
    pref_kws = [k.lower() for k in profile.preferred_majors if k.strip()]
    excl_kws = [k.lower() for k in profile.excluded_majors if k.strip()]

    for idx, unit in enumerate(slate_units, 1):
        key = (unit.institution_code, subj, unit.unit_code)
        g_act = group_gt.get(key)
        if g_act is None or user_rank > g_act:
            continue

        waste = float(g_act - user_rank)
        rel_waste = waste / max(1, user_rank)
        act_majors = major_gt.get(key, [])

        matched_actual: list[tuple[str, int]] = []
        for m in unit.majors:
            m_rk = _match_major_actual_rank(m.major_name, act_majors)
            if m_rk is not None:
                matched_actual.append((m.major_name, m_rk))

        if not matched_actual:
            return {
                "admitted": True,
                "admitted_slot": idx,
                "admitted_unit_id": unit.unit_id,
                "admitted_label": f"{unit.institution_name}({unit.unit_code})",
                "rank_waste": waste,
                "rel_rank_waste": rel_waste,
                "major_resolved": False,
                "pref_hit": False,
                "excl_tail": False,
            }

        admissible = [(mname, rk) for mname, rk in matched_actual if user_rank <= rk]
        if pref_kws:
            pref_hit = any(any(k in mname.lower() for k in pref_kws) for mname, _ in admissible)
        else:
            pref_hit = False

        excl_tail = False
        if excl_kws:
            if admissible:
                excl_tail = all(any(k in mname.lower() for k in excl_kws) for mname, _ in admissible)
            else:
                easiest_name = max(matched_actual, key=lambda x: x[1])[0].lower()
                excl_tail = any(k in easiest_name for k in excl_kws)

        return {
            "admitted": True,
            "admitted_slot": idx,
            "admitted_unit_id": unit.unit_id,
            "admitted_label": f"{unit.institution_name}({unit.unit_code})",
            "rank_waste": waste,
            "rel_rank_waste": rel_waste,
            "major_resolved": True,
            "pref_hit": pref_hit,
            "excl_tail": excl_tail,
        }

    return {
        "admitted": False,
        "admitted_slot": None,
        "admitted_unit_id": None,
        "admitted_label": None,
        "rank_waste": None,
        "rel_rank_waste": None,
        "major_resolved": False,
        "pref_hit": False,
        "excl_tail": False,
    }


def _summarize_replay_cases(cases: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(cases)
    if n == 0:
        return {
            "cases": 0,
            "mean_recalled_units": None,
            "mean_slate_len": None,
            "admitted_count": 0,
            "slip_count": 0,
            "slip_rate": None,
            "major_resolved_count": 0,
            "major_unknown_count": 0,
            "resolved_preferred_major_hits": 0,
            "resolved_preferred_major_hit_rate": None,
            "resolved_excluded_tail_count": 0,
            "resolved_excluded_tail_rate": None,
            "mean_admitted_slot": None,
            "median_rank_waste": None,
            "mean_rel_rank_waste": None,
        }

    admitted = [c for c in cases if c["admitted"]]
    resolved = [c for c in admitted if c["major_resolved"]]
    n_adm = len(admitted)
    n_res = len(resolved)
    wastes = [c["rank_waste"] for c in admitted if c["rank_waste"] is not None]
    rel_wastes = [c["rel_rank_waste"] for c in admitted if c["rel_rank_waste"] is not None]
    slots = [c["admitted_slot"] for c in admitted if c["admitted_slot"] is not None]
    pref_hits = sum(1 for c in resolved if c["pref_hit"])
    excl_hits = sum(1 for c in resolved if c["excl_tail"])

    return {
        "cases": n,
        "mean_recalled_units": round(sum(c["recalled_count"] for c in cases) / n, 1),
        "mean_slate_len": round(sum(c["slate_len"] for c in cases) / n, 1),
        "admitted_count": n_adm,
        "slip_count": n - n_adm,
        "slip_rate": round((n - n_adm) / n, 4),
        "major_resolved_count": n_res,
        "major_unknown_count": n_adm - n_res,
        "resolved_preferred_major_hits": pref_hits,
        "resolved_preferred_major_hit_rate": round(pref_hits / n_res, 4) if n_res > 0 else None,
        "resolved_excluded_tail_count": excl_hits,
        "resolved_excluded_tail_rate": round(excl_hits / n_res, 4) if n_res > 0 else None,
        "mean_admitted_slot": round(sum(slots) / len(slots), 2) if slots else None,
        "median_rank_waste": round(float(statistics.median(wastes)), 1) if wastes else None,
        "mean_rel_rank_waste": round(sum(rel_wastes) / len(rel_wastes), 4) if rel_wastes else None,
    }


def evaluate_full_catalog_45_slot_replay(
    adapter: GuangdongAdapter,
    engine: QuantEngine,
    group_gt: dict[tuple[str, str, str], int],
    major_gt: dict[tuple[str, str, str], list[dict[str, Any]]],
    *,
    max_profiles: int | None = None,
    n_simulations: int = 1500,
) -> dict[str, Any]:
    """Replay 45-slot portfolios from the full 2025 Guangdong catalog against official outcomes."""
    adapter._ensure_loaded()
    t0 = time.perf_counter()
    profiles = _build_stratified_48_profiles()
    if max_profiles is not None:
        profiles = profiles[:max_profiles]

    strategies = ("last_year_greedy_45", "v2_layer1_only_45", "v2_ru_cvar_45")
    per_strategy_cases: dict[str, list[dict[str, Any]]] = {s: [] for s in strategies}
    failure_cases: list[dict[str, Any]] = []

    for pid, profile in profiles:
        recalled = adapter.recall_units(profile, as_of="2025-06-25T12:00:00Z", allow_provisional=True)
        eligible = [u for u in recalled if engine._hard_filter_reason(profile, u) is None]

        # 1. Naive last-year 45 greedy baseline
        slate_ly = _last_year_greedy_45_slate(profile, eligible, max_choices=45)

        # 2. v2 Layer-1 + RU-CVaR WITHOUT Layer-2 target/excluded major knowledge
        stripped_profile = profile.model_copy(update={"preferred_majors": [], "excluded_majors": []})
        stripped_units = [
            u.model_copy(
                update={
                    "majors": [
                        m.model_copy(update={"is_target_match": False, "is_excluded": False})
                        for m in u.majors
                    ]
                }
            )
            for u in eligible
        ]
        res_l1 = engine.evaluate(
            profile=stripped_profile,
            units=stripped_units,
            as_of="2025-06-25T12:00:00Z",
            allow_provisional=True,
            max_choices=45,
            n_simulations=n_simulations,
        )
        slate_l1 = [ch.unit for ch in res_l1.choices]

        # 3. Full v2 QuantEngine (Layer-1 + Layer-2 + 2-factor Student-t RU-CVaR-90)
        res_full = engine.evaluate(
            profile=profile,
            units=eligible,
            as_of="2025-06-25T12:00:00Z",
            allow_provisional=True,
            max_choices=45,
            n_simulations=n_simulations,
        )
        slate_full = [ch.unit for ch in res_full.choices]

        for strat_name, slate in (
            ("last_year_greedy_45", slate_ly),
            ("v2_layer1_only_45", slate_l1),
            ("v2_ru_cvar_45", slate_full),
        ):
            outcome = _replay_slate_against_2025(
                profile=profile,
                slate_units=slate,
                group_gt=group_gt,
                major_gt=major_gt,
            )
            rec_item = {
                "profile_id": pid,
                "subject_group": profile.subject_group,
                "rank": profile.rank,
                "recalled_count": len(eligible),
                "slate_len": len(slate),
                **outcome,
            }
            per_strategy_cases[strat_name].append(rec_item)

            if strat_name == "v2_ru_cvar_45" and (not outcome["admitted"] or outcome["excl_tail"]):
                if len(failure_cases) < 10:
                    failure_cases.append(
                        {
                            "profile_id": pid,
                            "subject_group": profile.subject_group,
                            "rank": profile.rank,
                            "outcome": "SLIPPED" if not outcome["admitted"] else "EXCLUDED_MAJOR_TAIL",
                            "admitted_unit": outcome["admitted_label"],
                            "admitted_slot": outcome["admitted_slot"],
                            "slate_len": len(slate),
                        }
                    )

    return {
        "benchmark": "2025_full_catalog_45_slot_blind_replay",
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "cases": len(profiles),
        "n_simulations_per_eval": n_simulations,
        "overall": {s: _summarize_replay_cases(per_strategy_cases[s]) for s in strategies},
        "by_subject": {
            subj: {
                s: _summarize_replay_cases(
                    [c for c in per_strategy_cases[s] if c["subject_group"] == subj]
                )
                for s in strategies
            }
            for subj in ("物理", "历史")
        },
        "v2_failure_cases": failure_cases,
    }


def _summarize_unlinked_errors(errs: list[tuple[float, float]]) -> dict[str, Any]:
    n = len(errs)
    if n == 0:
        return {"n": 0, "p50_mae": None, "mdae": None, "mape": None, "within_20pct_rate": None}
    aes = [abs(y - p) for y, p in errs]
    mapes = [abs(y - p) / y for y, p in errs if y > 0]
    w20 = sum(1 for y, p in errs if y > 0 and abs(y - p) / y <= 0.20)
    return {
        "n": n,
        "p50_mae": round(sum(aes) / n, 1),
        "mdae": round(float(statistics.median(aes)), 1),
        "mape": round(sum(mapes) / max(1, len(mapes)), 4),
        "within_20pct_rate": round(w20 / n, 4),
    }


def evaluate_unlinked_groups_baseline_audit(
    adapter: GuangdongAdapter,
    group_gt: dict[tuple[str, str, str], int],
) -> dict[str, Any]:
    """Audit the 1,294 unlinked 2025 groups for recall gaps and same-school <2025 median anchor accuracy."""
    adapter._ensure_loaded()
    gt_pre: dict[int, dict[tuple[str, str, str], int]] = defaultdict(dict)
    school_year_ranks: dict[tuple[str, str, int], list[int]] = defaultdict(list)

    for (sc, subj, gc), recs in adapter._history_by_key.items():
        by_yr: dict[int, list[int]] = defaultdict(list)
        for r in recs:
            yr = r.get("year")
            rk = r.get("min_rank")
            if yr and int(yr) < 2025 and rk and int(rk) > 0:
                by_yr[int(yr)].append(int(rk))
        for yr, rks in by_yr.items():
            g_rk = max(rks)
            gt_pre[yr][(sc, subj, gc)] = g_rk
            school_year_ranks[(sc, subj, yr)].append(g_rk)

    school_latest_med: dict[tuple[str, str], float] = {}
    school_latest_yr: dict[tuple[str, str], int] = {}
    for (sc, subj, yr), rks in sorted(school_year_ranks.items()):
        if rks and yr >= school_latest_yr.get((sc, subj), 0):
            school_latest_yr[(sc, subj)] = yr
            school_latest_med[(sc, subj)] = float(statistics.median(rks))

    linked_n = 0
    unlinked_n = 0
    unlinked_in_2025_plan = 0
    unlinked_missing_2024_col_in_plan = 0
    anchored_errs: dict[str, list[tuple[float, float]]] = {"all": [], "物理": [], "历史": []}

    for (sc, subj, gc), actual_rk in sorted(group_gt.items()):
        lin = adapter.lineage_resolver.resolve_lineage(sc, subj, gc, 2025)
        has_linked_hist = any(
            hyr < 2025 and (sc, subj, lgc) in gt_pre[hyr]
            for hyr, lgc in lin.linked_group_years
        )
        if has_linked_hist:
            linked_n += 1
            continue

        unlinked_n += 1
        plan_rows = adapter._plan_2025_by_key.get((sc, subj, gc), [])
        if plan_rows:
            unlinked_in_2025_plan += 1
            vals_24 = [_safe_int(r.get("2024_最低位次")) for r in plan_rows]
            if not any(v is not None and v > 0 for v in vals_24):
                unlinked_missing_2024_col_in_plan += 1

        sch_med = school_latest_med.get((sc, subj))
        if sch_med is not None:
            pair = (float(actual_rk), sch_med)
            anchored_errs["all"].append(pair)
            if subj in anchored_errs:
                anchored_errs[subj].append(pair)

    total_gt = linked_n + unlinked_n
    return {
        "benchmark": "2025_unlinked_new_split_groups_audit",
        "total_2025_gt_groups": total_gt,
        "linked_groups": linked_n,
        "unlinked_groups": unlinked_n,
        "unlinked_rate": round(unlinked_n / max(1, total_gt), 4),
        "unlinked_in_2025_plan": unlinked_in_2025_plan,
        "unlinked_missing_2024_col_dropped_by_path_b": unlinked_missing_2024_col_in_plan,
        "unlinked_missing_2024_col_rate_in_plan": round(
            unlinked_missing_2024_col_in_plan / max(1, unlinked_in_2025_plan), 4
        ),
        "school_has_pre2025_history_count": len(anchored_errs["all"]),
        "school_history_coverage_rate": round(len(anchored_errs["all"]) / max(1, unlinked_n), 4),
        "zero_fit_school_median_proxy": {
            "overall": _summarize_unlinked_errors(anchored_errs["all"]),
            "物理": _summarize_unlinked_errors(anchored_errs["物理"]),
            "历史": _summarize_unlinked_errors(anchored_errs["历史"]),
        },
    }


def run_full_catalog_2025_eval(*, save_summary: bool = True) -> dict[str, Any]:
    """Run all three end-to-end 2025 full-catalog benchmarks and optionally persist JSON fixture."""
    root = _repo_root()
    adapter = GuangdongAdapter()
    adapter._ensure_loaded()
    engine = QuantEngine()
    group_gt = _load_actual_2025_group_gt(root)
    major_gt = _load_actual_2025_major_gt(root)

    layer2_cal = evaluate_layer2_major_calibration(adapter, engine, group_gt, major_gt)
    replay_45 = evaluate_full_catalog_45_slot_replay(adapter, engine, group_gt, major_gt)
    unlinked_audit = evaluate_unlinked_groups_baseline_audit(adapter, group_gt)

    summary = {
        "benchmark": "2025_guangdong_full_catalog_e2e_eval",
        "policy_version": engine.POLICY_VERSION,
        "layer2_major_calibration": layer2_cal,
        "full_catalog_45_slot_replay": replay_45,
        "unlinked_groups_audit": unlinked_audit,
        "evaluation_disclosures": {
            "replay_profile_basis": (
                "48 stratified deterministic profiles (32 Physics + 16 History across 8/4 rank bands x 4 preference/constraint "
                "archetypes), evaluated on full 2025 catalog recall as_of 2025-06-25. Synthetic stress profiles are diagnostic "
                "replay benchmarks, not real student survey ground truth."
            ),
            "layer2_eval_basis": (
                "Conditional major admission probabilities P(M >= r_u | G >= r_u) evaluated at {0.75, 0.90, 0.98} x actual group "
                "cutoff on multi-major groups matched to 10,980 official 2025 major cutoffs; target is set to the hardest major "
                "below group cutoff and excluded major to the easiest alternative so adjustment tail risk is directly tested."
            ),
            "zero_parameter_tuning_note": (
                "Zero forecast coefficients, recall thresholds, or portfolio weights were tuned in this Slice 1 measurement harness; "
                "all metrics reflect untouched v2 production defaults."
            ),
        },
    }
    if save_summary:
        out_path = root / "backend" / "data" / "v2_fixtures" / "full_catalog_2025_eval_summary.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_full_catalog_2025_eval(save_summary=True)
    print(json.dumps(res, indent=2, ensure_ascii=False))
