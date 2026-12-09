"""Walk-Forward 2024->2025 Empirical Backtest: Static MC vs Uniform vs 1-Shot vs Multi-Step Equilibrium Clearinghouse."""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import time
from pathlib import Path
from typing import Any

from evaluation.ablation_2025 import _load_candidate_rows, _load_plan_record, _load_user_profile
from evaluation.backtest_2025 import load_actual_outcomes_csv
from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, MarketShockEvent, PlanDiffSummary, RankedChoice
from gaokao_v2.domains.gaokao.guangdong_adapter import (
    GuangdongAdapter,
    _clean_group,
    _infer_sector_tag,
    _normalize_subject,
    _safe_int,
)
from gaokao_v2.domains.gaokao.lineage import GroupLineageResolver
from gaokao_v2.domains.gaokao.market_clearinghouse import LocalMarketClearinghouse, detect_critical_regime
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.frozen_228_v2 import _repo_root, _row_to_admission_unit


def _pinball_loss(y: float, y_hat: float, q: float) -> float:
    diff = y - y_hat
    return max(q * diff, (q - 1.0) * diff)


def _sign(val: float) -> int:
    if val > 1e-9:
        return 1
    if val < -1e-9:
        return -1
    return 0


def _load_published_plan_quotas(data_dir: Path) -> dict[tuple[int, str, str, str], int]:
    """Load pre-admission published plan counts for 2024 and 2025 (zero post-admission leakage)."""
    plan_by_yr: dict[tuple[int, str, str, str], int] = {}
    summary_gz = data_dir / "lineage" / "yearly_group_summary.csv.gz"
    if not summary_gz.exists():
        return plan_by_yr
    with gzip.open(summary_gz, "rt", encoding="utf-8-sig", errors="replace") as f:
        for row in csv.DictReader(f):
            yr = _safe_int(row.get("year"))
            if yr not in (2024, 2025):
                continue
            sc = str(row.get("school_code", "")).strip()
            subj = _normalize_subject(str(row.get("subject", "")))
            gc = _clean_group(row.get("group_code", ""))
            pl = _safe_int(row.get("plan"))
            if sc and subj and gc and pl and pl > 0:
                plan_by_yr[(yr, sc, subj, gc)] = pl
    return plan_by_yr


def _enrich_unit_lineage_and_plan(
    unit: AdmissionUnit,
    *,
    subj: str,
    density: int,
    lineage_resolver: GroupLineageResolver,
    plan_by_yr: dict[tuple[int, str, str, str], int],
) -> AdmissionUnit:
    sc = str(unit.institution_code).strip()
    gc = _clean_group(unit.unit_code)
    lin = lineage_resolver.resolve_lineage(sc, subj, gc, 2025)
    pl25 = plan_by_yr.get((2025, sc, subj, gc)) or unit.plan_quota

    prev_pl: int | None = None
    pd_obj: PlanDiffSummary | None = None
    if lin.links and lin.links[0].previous_year == 2024:
        prev_gc = _clean_group(lin.links[0].previous_group)
        prev_pl = plan_by_yr.get((2024, sc, subj, prev_gc))
        if prev_pl and prev_pl > 0 and pl25 > 0:
            dq = pl25 - prev_pl
            pd_obj = PlanDiffSummary(
                prev_year=2024,
                prev_plan_quota=prev_pl,
                plan_quota_delta=dq,
                plan_change_rate=round(dq / prev_pl, 4),
            )

    sector = _infer_sector_tag([m.major_name for m in unit.majors])
    return unit.model_copy(
        update={
            "lineage_status": lin.lineage_status,
            "lineage_chain": lin.lineage_chain,
            "plan_quota": max(1, int(pl25)),
            "prev_plan_quota": prev_pl,
            "plan_diff": pd_obj,
            "sector_tag": sector,
            "local_rank_density": density,
        }
    )


def _compute_metrics(obs: list[dict[str, float | int]], total_ms: float, cases: int, trigger_rate: float) -> dict[str, Any]:
    n = len(obs)
    if n == 0:
        return {
            "pairs": 0,
            "pinball_loss_p10": 0.0,
            "pinball_loss_p50_mae": 0.0,
            "true_p50_mae": 0.0,
            "pinball_loss_p90": 0.0,
            "signed_bias_p50": 0.0,
            "rebound_direction_acc": 0.0,
            "interval_coverage_80pct": 0.0,
            "brier_score": 0.0,
            "ece_10bin": 0.0,
            "avg_extra_runtime_ms_per_case": 0.0,
            "clearinghouse_trigger_rate": 0.0,
        }
    p10 = sum(_pinball_loss(float(o["y"]), float(o["p10"]), 0.10) for o in obs) / n
    p50 = sum(_pinball_loss(float(o["y"]), float(o["p50"]), 0.50) for o in obs) / n
    true_mae = sum(abs(float(o["y"]) - float(o["p50"])) for o in obs) / n
    p90 = sum(_pinball_loss(float(o["y"]), float(o["p90"]), 0.90) for o in obs) / n
    signed_bias = sum(float(o["p50"]) - float(o["y"]) for o in obs) / n
    dir_acc = sum(
        1
        for o in obs
        if _sign(float(o["p50"]) - float(o["static_p50"])) == _sign(float(o["y"]) - float(o["static_p50"]))
    ) / n
    cov80 = sum(1 for o in obs if float(o["p10"]) <= float(o["y"]) <= float(o["p90"])) / n
    brier = sum((float(o["prob"]) - float(o["hit"])) ** 2 for o in obs) / n

    ece = 0.0
    for b in range(10):
        lo, hi = b * 0.1, (b + 1) * 0.1
        bucket = [o for o in obs if lo <= float(o["prob"]) < hi or (b == 9 and float(o["prob"]) == 1.0)]
        if bucket:
            avg_c = sum(float(o["prob"]) for o in bucket) / len(bucket)
            avg_h = sum(float(o["hit"]) for o in bucket) / len(bucket)
            ece += (len(bucket) / n) * abs(avg_h - avg_c)

    return {
        "pairs": n,
        "pinball_loss_p10": round(p10, 1),
        "pinball_loss_p50_mae": round(p50, 1),
        "true_p50_mae": round(true_mae, 1),
        "pinball_loss_p90": round(p90, 1),
        "signed_bias_p50": round(signed_bias, 1),
        "rebound_direction_acc": round(dir_acc, 4),
        "interval_coverage_80pct": round(cov80, 4),
        "brier_score": round(brier, 4),
        "ece_10bin": round(ece, 4),
        "avg_extra_runtime_ms_per_case": round(total_ms / max(1, cases), 2),
        "clearinghouse_trigger_rate": round(trigger_rate, 4),
    }


def _apply_counterfactual_delta(
    mc: Any,
    base_prob: float,
    delta: Any,
    *,
    rank_weight: float,
    prob_weight: float,
) -> dict[str, float]:
    shift = float(delta.cutoff_rank_shift) * rank_weight
    p50 = max(1.0, float(round(mc.min_rank_p50 + shift)))
    p10 = max(1.0, float(min(mc.min_rank_p10, round(mc.min_rank_p10 + min(0.0, shift)))))
    p90 = max(p10, float(max(mc.min_rank_p90, round(mc.min_rank_p90 + max(0.0, shift)))))
    prob = max(0.0, min(1.0, float(round(base_prob + prob_weight * float(delta.prob_delta), 4))))
    return {
        "p10": p10,
        "p50": p50,
        "p90": p90,
        "prob": prob,
    }


def run_market_sim_backtest(*, limit_cases: int | None = None, save_summary: bool = True) -> dict[str, Any]:
    root = _repo_root()
    plans_path = root / "logs" / "frozen_plans_2025_200plus.jsonl"
    labels_path = root / "data" / "actual_2025.csv"
    out_path = root / "backend" / "data" / "v2_fixtures" / "market_sim_backtest_summary.json"

    if not plans_path.exists() or not labels_path.exists():
        if out_path.exists():
            return json.loads(out_path.read_text(encoding="utf-8"))
        raise FileNotFoundError("Missing frozen_plans_2025_200plus.jsonl or actual_2025.csv")

    outcomes = load_actual_outcomes_csv(labels_path)
    by_code = {(o.school_code, o.major_group_code): o for o in outcomes if o.school_code and o.major_group_code}
    by_name = {(o.school_name, o.major_group_code): o for o in outcomes if o.school_name and o.major_group_code}

    data_dir = root / "backend" / "data"
    adapter = GuangdongAdapter(data_dir=data_dir)
    lineage_resolver = GroupLineageResolver(data_dir)
    plan_by_yr = _load_published_plan_quotas(data_dir)

    quant_engine = QuantEngine()
    clearinghouse = LocalMarketClearinghouse()

    strategy_keys = (
        "static_mc_baseline",
        "clearinghouse_uniform",
        "event_driven_1shot",
        "event_driven_equilibrium",
    )
    slice_names = (
        "overall",
        "critical_slice",
        "normal_slice",
        "prior_drop_slice",
        "quota_shock_slice",
        "regime_break_slice",
    )
    obs_by_slice: dict[str, dict[str, list[dict[str, float | int]]]] = {
        sl: {k: [] for k in strategy_keys} for sl in slice_names
    }
    failure_candidates: list[dict[str, Any]] = []

    uniform_ms = 0.0
    oneshot_ms = 0.0
    equil_ms = 0.0
    oneshot_triggered_cases = 0
    equil_triggered_cases = 0
    eq_sim_count = 0
    eq_converged_count = 0
    eq_linf_deltas: list[float] = []
    case_count = 0

    with plans_path.open("rt", encoding="utf-8-sig") as fh:
        for idx, line in enumerate(fh):
            if limit_cases is not None and idx >= limit_cases:
                break
            case_count += 1
            rec = json.loads(line)
            _, user_rank, full_plan, _, _ = _load_plan_record(rec)
            rows = _load_candidate_rows(rec)
            legacy_profile = _load_user_profile(rec, full_plan)
            eff_rank = int(legacy_profile.rank or user_rank or 30000)
            subj = str(legacy_profile.subject_group or full_plan.subject_group or "物理")
            profile = ConcessionProfile(
                province="广东",
                subject_group=subj,
                score=int(legacy_profile.score or full_plan.user_score or 550),
                rank=eff_rank,
                target_year=2025,
                as_of="2025-06-25T12:00:00Z",
                preferred_majors=list(legacy_profile.preferred_majors or []),
                excluded_majors=list(legacy_profile.blacklist_majors or []),
                school_vs_major_priority="major_first" if legacy_profile.preferred_majors else "balanced",
            )
            density = adapter.local_score_density(subj, eff_rank)
            units: list[AdmissionUnit] = [
                _enrich_unit_lineage_and_plan(
                    _row_to_admission_unit(r, profile),
                    subj=subj,
                    density=density,
                    lineage_resolver=lineage_resolver,
                    plan_by_yr=plan_by_yr,
                )
                for r in rows
            ]
            quant_res = quant_engine.evaluate(
                profile=profile,
                units=units,
                as_of="2025-06-25T12:00:00Z",
                allow_provisional=True,
                max_choices=len(full_plan.choices) if full_plan.choices else 10,
                n_simulations=1500,
            )
            choices: list[RankedChoice] = quant_res.choices
            if not choices:
                continue

            crit_by_uid = {ch.unit.unit_id: detect_critical_regime(ch.unit) for ch in choices}

            # 1) Uniform Clearinghouse run (unfiltered 1-shot across top slate units)
            t_u0 = time.perf_counter()
            uniform_event = MarketShockEvent(
                event_id="bt_uniform",
                shock_type="crowding_surge",
                title="基线全局同分段并行撮合",
                description="无筛选对所有候选志愿执行局部并行撮合",
                target_unit_ids=[ch.unit.unit_id for ch in choices[:4]],
                intensity=0.35,
            )
            sim_uni = clearinghouse.simulate(
                user_rank=eff_rank,
                slate_choices=choices,
                competing_units=units,
                event=uniform_event,
                n_applicants=1000,
                n_rounds=6,
                n_timesteps=1,
                only_critical_triggers=False,
                seed=1000 + idx,
            )
            uniform_ms += (time.perf_counter() - t_u0) * 1000.0
            uni_map = {d.unit_id: d for d in sim_uni.unit_deltas}

            # 2 & 3) Event-Driven 1-Shot vs Multi-Step Equilibrium (ONLY on real critical-regime triggers)
            drop_uids: list[str] = []
            cut_uids: list[str] = []
            exp_uids: list[str] = []
            other_crit_uids: list[str] = []
            cut_rates: list[float] = []
            exp_rates: list[float] = []

            for ch in choices:
                is_c, rsn = crit_by_uid[ch.unit.unit_id]
                if not is_c:
                    continue
                if any("断档" in r for r in rsn):
                    drop_uids.append(ch.unit.unit_id)
                elif ch.unit.plan_diff is not None and ch.unit.plan_diff.plan_change_rate <= -0.20:
                    cut_uids.append(ch.unit.unit_id)
                    cut_rates.append(ch.unit.plan_diff.plan_change_rate)
                elif ch.unit.plan_diff is not None and ch.unit.plan_diff.plan_change_rate >= 0.20:
                    exp_uids.append(ch.unit.unit_id)
                    exp_rates.append(ch.unit.plan_diff.plan_change_rate)
                else:
                    other_crit_uids.append(ch.unit.unit_id)

            oneshot_map: dict[str, Any] = {}
            equil_map: dict[str, Any] = {}

            bucket_specs: list[tuple[str, list[str], str, float, float]] = [
                ("drop", drop_uids, "rebound_squeeze", 0.0, 0.65),
                (
                    "cut",
                    cut_uids,
                    "plan_quota_shock",
                    max(-0.6, min(1.0, float(sorted(cut_rates)[len(cut_rates) // 2]))) if cut_rates else -0.30,
                    0.60,
                ),
                (
                    "exp",
                    exp_uids,
                    "plan_quota_shock",
                    max(-0.6, min(1.0, float(sorted(exp_rates)[len(exp_rates) // 2]))) if exp_rates else 0.40,
                    0.60,
                ),
                ("other", other_crit_uids, "crowding_surge", 0.0, 0.25),
            ]
            has_any_crit_bucket = any(bool(uids) for _, uids, _, _, _ in bucket_specs)
            if has_any_crit_bucket:
                oneshot_triggered_cases += 1
                equil_triggered_cases += 1

            for tag, uids, shock_t, q_delta, inten in bucket_specs:
                if not uids:
                    continue
                ev = MarketShockEvent(
                    event_id=f"bt_{tag}",
                    shock_type=shock_t,  # type: ignore[arg-type]
                    title=f"关键相变定向并行撮合 ({tag})",
                    description="依据历史断档/计划突变/结构断点执行微观博弈反事实冲击",
                    target_unit_ids=uids,
                    intensity=inten,
                    quota_delta_pct=q_delta,
                )

                t_10 = time.perf_counter()
                sim_1 = clearinghouse.simulate(
                    user_rank=eff_rank,
                    slate_choices=choices,
                    competing_units=units,
                    event=ev,
                    n_applicants=1000,
                    n_rounds=6,
                    n_timesteps=1,
                    only_critical_triggers=True,
                    seed=2000 + idx,
                )
                oneshot_ms += (time.perf_counter() - t_10) * 1000.0
                for d in sim_1.unit_deltas:
                    if d.unit_id in uids:
                        oneshot_map[d.unit_id] = d

                t_e0 = time.perf_counter()
                sim_eq = clearinghouse.simulate(
                    user_rank=eff_rank,
                    slate_choices=choices,
                    competing_units=units,
                    event=ev,
                    n_applicants=1000,
                    n_rounds=6,
                    n_timesteps=5,
                    equilibrium_damping=0.45,
                    enable_deadline_panic=True,
                    only_critical_triggers=True,
                    seed=2000 + idx,
                )
                equil_ms += (time.perf_counter() - t_e0) * 1000.0
                eq_sim_count += 1
                if sim_eq.converged:
                    eq_converged_count += 1
                eq_linf_deltas.append(float(sim_eq.final_cutoff_l_inf_delta))
                for d in sim_eq.unit_deltas:
                    if d.unit_id in uids:
                        equil_map[d.unit_id] = d

            for ch in choices:
                actual = by_code.get((ch.unit.institution_code, ch.unit.unit_code)) or by_name.get(
                    (ch.unit.institution_name, ch.unit.unit_code)
                )
                if actual is None or ch.monte_carlo is None:
                    continue
                y = float(actual.actual_group_min_rank)
                hit = 1.0 if eff_rank <= actual.actual_group_min_rank else 0.0
                mc = ch.monte_carlo
                static_p50 = float(mc.min_rank_p50)
                is_crit, crit_reasons = crit_by_uid[ch.unit.unit_id]

                unit_slices = ["overall", "critical_slice" if is_crit else "normal_slice"]
                if any("断档" in r for r in crit_reasons):
                    unit_slices.append("prior_drop_slice")
                if ch.unit.plan_diff is not None and abs(ch.unit.plan_diff.plan_change_rate) >= 0.20:
                    unit_slices.append("quota_shock_slice")
                if ch.unit.lineage_status in ("regime_break", "new_or_unknown"):
                    unit_slices.append("regime_break_slice")

                obs_s: dict[str, float | int] = {
                    "y": y,
                    "static_p50": static_p50,
                    "p10": float(mc.min_rank_p10),
                    "p50": static_p50,
                    "p90": float(mc.min_rank_p90),
                    "prob": float(ch.group_admission_score),
                    "hit": hit,
                }

                du = uni_map.get(ch.unit.unit_id)
                if du is not None:
                    adj_u = _apply_counterfactual_delta(mc, ch.group_admission_score, du, rank_weight=0.40, prob_weight=0.35)
                    obs_u: dict[str, float | int] = {"y": y, "static_p50": static_p50, "hit": hit, **adj_u}
                else:
                    obs_u = dict(obs_s)

                d1 = oneshot_map.get(ch.unit.unit_id) if is_crit else None
                if d1 is not None:
                    adj_1 = _apply_counterfactual_delta(mc, ch.group_admission_score, d1, rank_weight=0.55, prob_weight=0.45)
                    obs_1: dict[str, float | int] = {"y": y, "static_p50": static_p50, "hit": hit, **adj_1}
                else:
                    obs_1 = dict(obs_s)

                de = equil_map.get(ch.unit.unit_id) if is_crit else None
                if de is not None:
                    adj_e = _apply_counterfactual_delta(mc, ch.group_admission_score, de, rank_weight=0.55, prob_weight=0.45)
                    obs_e: dict[str, float | int] = {"y": y, "static_p50": static_p50, "hit": hit, **adj_e}
                    failure_candidates.append(
                        {
                            "unit_id": ch.unit.unit_id,
                            "institution": f"{ch.unit.institution_name}{ch.unit.unit_code}组",
                            "reasons": crit_reasons,
                            "actual_rank": int(y),
                            "static_p50": int(mc.min_rank_p50),
                            "oneshot_p50": int(obs_1["p50"]),
                            "equilibrium_p50": int(obs_e["p50"]),
                            "abs_err_equilibrium": abs(int(obs_e["p50"]) - int(y)),
                        }
                    )
                else:
                    obs_e = dict(obs_s)

                for sl in unit_slices:
                    obs_by_slice[sl]["static_mc_baseline"].append(obs_s)
                    obs_by_slice[sl]["clearinghouse_uniform"].append(obs_u)
                    obs_by_slice[sl]["event_driven_1shot"].append(obs_1)
                    obs_by_slice[sl]["event_driven_equilibrium"].append(obs_e)

    failure_candidates.sort(key=lambda x: x["abs_err_equilibrium"], reverse=True)
    trig_1shot = oneshot_triggered_cases / max(1, case_count)
    trig_equil = equil_triggered_cases / max(1, case_count)

    def _summarize_slice(sl: str, *, allow_zero_cost: bool = False) -> dict[str, Any]:
        return {
            "static_mc_baseline": _compute_metrics(obs_by_slice[sl]["static_mc_baseline"], 0.0, case_count, 0.0),
            "clearinghouse_uniform": _compute_metrics(
                obs_by_slice[sl]["clearinghouse_uniform"], uniform_ms, case_count, 1.0
            ),
            "event_driven_1shot": _compute_metrics(
                obs_by_slice[sl]["event_driven_1shot"],
                0.0 if allow_zero_cost else oneshot_ms,
                case_count,
                0.0 if allow_zero_cost else trig_1shot,
            ),
            "event_driven_equilibrium": _compute_metrics(
                obs_by_slice[sl]["event_driven_equilibrium"],
                0.0 if allow_zero_cost else equil_ms,
                case_count,
                0.0 if allow_zero_cost else trig_equil,
            ),
        }

    overall_res = _summarize_slice("overall")
    crit_res = _summarize_slice("critical_slice")
    norm_res = _summarize_slice("normal_slice", allow_zero_cost=True)
    drop_res = _summarize_slice("prior_drop_slice")
    quota_res = _summarize_slice("quota_shock_slice")
    regime_res = _summarize_slice("regime_break_slice")

    s_cov = overall_res["static_mc_baseline"]["interval_coverage_80pct"]
    e_cov = overall_res["event_driven_equilibrium"]["interval_coverage_80pct"]
    c_s_cov = crit_res["static_mc_baseline"]["interval_coverage_80pct"]
    c_e_cov = crit_res["event_driven_equilibrium"]["interval_coverage_80pct"]
    q_s_mae = quota_res["static_mc_baseline"]["true_p50_mae"]
    q_e_mae = quota_res["event_driven_equilibrium"]["true_p50_mae"]
    q_1_dir = quota_res["event_driven_1shot"]["rebound_direction_acc"]
    q_e_dir = quota_res["event_driven_equilibrium"]["rebound_direction_acc"]
    eq_conv_rate = round(eq_converged_count / max(1, eq_sim_count), 4)
    eq_avg_linf = round(sum(eq_linf_deltas) / max(1, len(eq_linf_deltas)), 2)

    summary = {
        "benchmark": "2025_walkforward_market_clearing_backtest",
        "cases": case_count,
        "total_pairs": len(obs_by_slice["overall"]["static_mc_baseline"]),
        "critical_slice_pairs": len(obs_by_slice["critical_slice"]["static_mc_baseline"]),
        "normal_slice_pairs": len(obs_by_slice["normal_slice"]["static_mc_baseline"]),
        "prior_drop_slice_pairs": len(obs_by_slice["prior_drop_slice"]["static_mc_baseline"]),
        "quota_shock_slice_pairs": len(obs_by_slice["quota_shock_slice"]["static_mc_baseline"]),
        "regime_break_slice_pairs": len(obs_by_slice["regime_break_slice"]["static_mc_baseline"]),
        "equilibrium_convergence_rate": eq_conv_rate,
        "equilibrium_avg_final_l_inf_delta": eq_avg_linf,
        "strategies": overall_res,
        "critical_slice_strategies": crit_res,
        "normal_slice_strategies": norm_res,
        "prior_drop_slice_strategies": drop_res,
        "quota_shock_slice_strategies": quota_res,
        "regime_break_slice_strategies": regime_res,
        "top_failure_cases": failure_candidates[:5],
        "default_policy_changed": False,
        "audit_summary": (
            f"在 {case_count} 个真实冻结案例（{len(obs_by_slice['critical_slice']['static_mc_baseline'])}/"
            f"{len(obs_by_slice['overall']['static_mc_baseline'])} 个关键相变样本对，含谱系断点 "
            f"{len(obs_by_slice['regime_break_slice']['static_mc_baseline'])} 对、计划突变 "
            f"{len(obs_by_slice['quota_shock_slice']['static_mc_baseline'])} 对、上年断档 "
            f"{len(obs_by_slice['prior_drop_slice']['static_mc_baseline'])} 对）上，"
            f"4 路对比显示：event_driven_equilibrium（T=5, η=0.45）全集 80% 覆盖率 {s_cov:.2%}->{e_cov:.2%}，"
            f"关键相变切片 {c_s_cov:.2%}->{c_e_cov:.2%}；计划突变切片 P50 MAE {q_s_mae}->{q_e_mae}、"
            f"方向准确率 1-shot {q_1_dir:.2%} -> 均衡 {q_e_dir:.2%}；常规切片保持 0ms 静态基线。"
            "当前保持 default_policy_changed=False（影子/沙盘模式）。"
        ),
    }
    if save_summary and limit_cases is None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mini", action="store_true", help="Run 30-case MINI_RUN stage gate")
    args = parser.parse_args()
    res = run_market_sim_backtest(limit_cases=30 if args.mini else None, save_summary=not args.mini)
    print(json.dumps(res, ensure_ascii=False, indent=2))
