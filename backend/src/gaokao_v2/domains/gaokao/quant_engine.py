"""Full Quantitative Engine: Structural Supply-Demand Log-Elasticity, Layer-2 Conditional Major Assignment, and Shared 2-Factor Student-t RU-CVaR + 2-Opt Portfolio (1..45 slots)."""

from __future__ import annotations

import hashlib
import math
import statistics
from collections import Counter
from typing import Any

import numpy as np

from gaokao_v2.core.protocols import OpportunityFactor
from gaokao_v2.core.reducer import canonical_json
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ArbitrageBreakdown,
    ConcessionProfile,
    EvidenceCard,
    EvidenceGap,
    FactorContribution,
    HonestIntraUnitMetrics,
    MajorRankCushion,
    MonteCarloStats,
    PortfolioSimulationMetrics,
    QuantSlateResult,
    RankedChoice,
    SameRankBaseline,
)
from gaokao_v2.domains.gaokao.factors import DEFAULT_OPPORTUNITY_FACTORS


def _clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, val))


def _deterministic_seed(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(raw).digest()[:8], "big")


class QuantEngine:
    """Deterministic quantitative engine combining pre-2025 structural forecast, Layer-2 conditional reachability, and 2-factor RU-CVaR portfolio optimization."""

    POLICY_VERSION = "quant-v4.0-structural-layer2-ru-cvar-45"
    STUDENT_T_DF = 4

    # 3-parameter zero-intercept supply-demand log-elasticity coefficients fitted STRICTLY on 2022-2024 causal folds
    # (prior-year jump hinge is kept at 0.0 in the directional mean to avoid 2025 rebound-vs-trend overfit;
    #  it remains active exclusively in the heteroskedastic scale via SCALE_HINGE_COEFF).
    COEFF_LPR_POS = 0.0468
    COEFF_LPR_NEG = 0.0744
    COEFF_SCH_PLAN = 0.0735
    COEFF_JUMP_HINGE = 0.0

    # Heteroskedastic Student-t (df=4) scale parameters calibrated STRICTLY on 2022-2024 causal folds
    SCALE_ALPHA = 1.08
    SCALE_EB_K = 8.0
    SCALE_FLOOR_RATIO = 0.55
    SCALE_LPR_COEFF = 0.25
    SCALE_HINGE_COEFF = 0.30
    SCALE_QUOTA_COEFF = 0.80
    SCALE_REGIME_COEFF = 0.15

    # Pre-2025 empirical intra-group major log-premium innovation scale (df=4)
    MAJOR_INTRA_SPREAD_T4 = 0.0506

    def __init__(
        self,
        *,
        factors: list[OpportunityFactor] | None = None,
        macro_rho: float = 0.40,
        sector_rho: float = 0.30,
        risk_aversion_lambda: float = 0.35,
    ) -> None:
        self.factors = list(factors) if factors is not None else list(DEFAULT_OPPORTUNITY_FACTORS)
        self.macro_rho = macro_rho
        self.sector_rho = sector_rho
        self.risk_aversion_lambda = risk_aversion_lambda

    def _apply_evidence_effects(
        self,
        units: list[AdmissionUnit],
        admitted_evidence: list[EvidenceCard],
    ) -> list[AdmissionUnit]:
        by_unit: dict[str, list[EvidenceCard]] = {}
        for card in admitted_evidence:
            if card.status == "admitted":
                by_unit.setdefault(card.unit_id, []).append(card)
        updated: list[AdmissionUnit] = []
        for u in units:
            cards = by_unit.get(u.unit_id, [])
            if not cards:
                updated.append(u)
                continue
            u2 = u.model_copy(deep=True)
            for c in cards:
                eff = c.effect_payload or {}
                if "tuition_annual" in eff and eff["tuition_annual"] is not None:
                    u2.tuition_annual = int(eff["tuition_annual"])
                if "is_sino_foreign" in eff:
                    u2.is_sino_foreign = bool(eff["is_sino_foreign"])
                if "is_remote_campus" in eff:
                    u2.is_remote_campus = bool(eff["is_remote_campus"])
                if eff.get("regime_break") is True:
                    u2.lineage_status = "regime_break"
                if isinstance(eff.get("single_subject_requirements"), dict):
                    merged_subjs = dict(u2.single_subject_requirements or {})
                    for sk, sv in eff["single_subject_requirements"].items():
                        try:
                            merged_subjs[str(sk)] = max(merged_subjs.get(str(sk), 0), int(sv))
                        except (TypeError, ValueError):
                            pass
                    u2.single_subject_requirements = merged_subjs
                if eff.get("foreign_language_req"):
                    u2.foreign_language_req = str(eff["foreign_language_req"])
                if eff.get("transfer_policy"):
                    u2.transfer_policy = str(eff["transfer_policy"])
                if eff.get("postgrad_rate_pct") is not None:
                    try:
                        u2.postgrad_rate_pct = float(eff["postgrad_rate_pct"])
                    except (TypeError, ValueError):
                        pass
                if isinstance(eff.get("charter_restrictions"), list) and u2.majors:
                    rest_txt = ", ".join(str(x) for x in eff["charter_restrictions"])
                    if rest_txt and rest_txt not in u2.majors[0].notes:
                        u2.majors[0].notes = f"{u2.majors[0].notes} {rest_txt}".strip()
                if c.gap_id:
                    for g in u2.evidence_gaps:
                        if g.gap_id == c.gap_id:
                            g.resolved = True
            updated.append(u2)
        return updated

    def _hard_filter_reason(self, profile: ConcessionProfile, unit: AdmissionUnit) -> str | None:
        if profile.excluded_cities and unit.city:
            if any(ec in unit.city for ec in profile.excluded_cities):
                return "excluded_city"
        if profile.max_annual_tuition is not None and unit.tuition_annual is not None:
            if unit.tuition_annual > profile.max_annual_tuition:
                return "tuition_over_cap"
        if profile.accept_remote_campus is False and unit.is_remote_campus:
            return "remote_campus_excluded"
        if profile.accept_sino_foreign is False and unit.is_sino_foreign:
            return "sino_foreign_excluded"
        if unit.single_subject_requirements and profile.subject_scores:
            for subj, min_req in unit.single_subject_requirements.items():
                user_subj = profile.subject_scores.get(subj)
                if user_subj is not None and int(user_subj) < int(min_req):
                    return "single_subject_below_charter"
        if unit.foreign_language_req and "仅限英语" in unit.foreign_language_req:
            if profile.foreign_language and "英语" not in profile.foreign_language:
                return "foreign_language_mismatch"
        if unit.majors and all(m.is_excluded for m in unit.majors):
            return "all_majors_excluded"
        if unit.data_status == "BLOCKED":
            return "tier1_blocked"
        return None

    def _school_platform_score(self, unit: AdmissionUnit) -> float:
        tags = " ".join(unit.school_tags)
        if "985" in tags:
            return 0.92
        if "211" in tags or "双一流" in tags:
            return 0.78
        return 0.55

    def _calibration_status(self, unit: AdmissionUnit) -> str:
        if not unit.historical_cutoffs:
            return "uncalibrated_proxy"
        if unit.data_status == "OFFICIAL" and all(
            h.get("kind", "official_group_cutoff") == "official_group_cutoff"
            for h in unit.historical_cutoffs
        ):
            return "official_calibrated"
        return "causal_conformal_proxy"

    def _distribution_params(self, user_rank: int, unit: AdmissionUnit) -> tuple[float, float, float, int]:
        """3-parameter zero-intercept structural supply-demand log-elasticity forecast + heteroskedastic t_4 scale."""
        by_yr: dict[int, float] = {}
        for h in unit.historical_cutoffs:
            rk = h.get("rank")
            if rk and float(rk) > 0:
                yr = int(h.get("year") or 0)
                by_yr[yr] = max(by_yr.get(yr, 0.0), float(rk))
        ordered_pairs = sorted(by_yr.items(), key=lambda x: x[0])
        ranks = [rk for _, rk in ordered_pairs]
        if not ranks:
            base = float(max(1, user_rank))
            prior_std = max(500.0, self.SCALE_ALPHA * (base ** 0.75))
            return base, prior_std, prior_std * 1.25, 0

        r_prev = ranks[-1]
        r_prev2 = ranks[-2] if len(ranks) >= 2 else None

        log_plan_ratio = 0.0
        log_sch_plan_ratio = 0.0
        if unit.plan_diff is not None:
            prev_q = unit.plan_diff.prev_plan_quota
            if prev_q is not None and prev_q > 0:
                curr_q = unit.plan_quota if (unit.plan_quota and unit.plan_quota > 0) else (prev_q + unit.plan_diff.plan_quota_delta)
                if curr_q > 0:
                    log_plan_ratio = max(-1.5, min(1.5, math.log(curr_q / prev_q)))
            elif math.isfinite(unit.plan_diff.plan_change_rate) and (1.0 + unit.plan_diff.plan_change_rate) > 0.0:
                log_plan_ratio = max(-1.5, min(1.5, math.log(1.0 + unit.plan_diff.plan_change_rate)))

            sch_prev = unit.plan_diff.school_prev_plan_quota
            sch_curr = unit.plan_diff.school_curr_plan_quota
            if sch_prev is not None and sch_curr is not None and sch_prev > 0 and sch_curr > 0:
                sch_ratio = sch_curr / sch_prev
            else:
                sch_ratio = 1.0 + float(unit.plan_diff.school_plan_change_rate or 0.0)
            log_sch_plan_ratio = math.log(max(0.2, min(5.0, sch_ratio)))

        lpr_pos = max(0.0, log_plan_ratio)
        lpr_neg = min(0.0, log_plan_ratio)

        if r_prev2 is not None and r_prev2 > 0:
            j = math.log(r_prev / r_prev2)
            prev_log_jump_hinge = math.copysign(max(0.0, abs(j) - 0.10), j)
        else:
            prev_log_jump_hinge = 0.0

        log_shift = max(
            -0.55,
            min(
                0.55,
                self.COEFF_LPR_POS * lpr_pos
                + self.COEFF_LPR_NEG * lpr_neg
                + self.COEFF_SCH_PLAN * log_sch_plan_ratio
                + self.COEFF_JUMP_HINGE * prev_log_jump_hinge,
            ),
        )
        base_rank = max(1.0, r_prev * math.exp(log_shift))
        plan_shift = int(round(base_rank - r_prev))
        if unit.plan_diff is not None:
            unit.plan_diff.plan_rank_shift = plan_shift

        prior_std = max(300.0, self.SCALE_ALPHA * (base_rank ** 0.75))
        n_years = len(ranks)
        if n_years >= 2:
            med = float(statistics.median(ranks))
            abs_dev = [abs(r - med) for r in ranks]
            mad_std = max(300.0, float(statistics.median(abs_dev)) * 1.4826)
            eb_weight = n_years / (n_years + self.SCALE_EB_K)
            raw_std = math.sqrt(eb_weight * (mad_std ** 2) + (1.0 - eb_weight) * (prior_std ** 2))
            raw_std = max(raw_std, self.SCALE_FLOOR_RATIO * prior_std)
        else:
            raw_std = prior_std

        quota = max(1, int(unit.plan_quota or 10))
        vol_mult = (
            1.0
            + self.SCALE_LPR_COEFF * abs(log_plan_ratio)
            + self.SCALE_HINGE_COEFF * abs(prev_log_jump_hinge)
            + min(0.50, self.SCALE_QUOTA_COEFF / math.sqrt(quota))
        )
        adj_std = raw_std * vol_mult
        if unit.lineage_status in ("regime_break", "new_or_unknown"):
            adj_std *= 1.0 + self.SCALE_REGIME_COEFF
        return base_rank, raw_std, adj_std, plan_shift

    def _simulate_unit_draws(
        self,
        user_rank: int,
        unit: AdmissionUnit,
        *,
        n_simulations: int = 10000,
    ) -> tuple[MonteCarloStats | None, float, float, np.ndarray | None, float]:
        ranks = [int(h["rank"]) for h in unit.historical_cutoffs if h.get("rank")]
        if not ranks:
            return None, 0.35, 1800.0, None, float(user_rank)

        base_rank, raw_std, adj_std, _ = self._distribution_params(user_rank, unit)
        seed = _deterministic_seed(
            user_rank, round(base_rank, 1), round(adj_std, 1), unit.lineage_status, self.STUDENT_T_DF
        )
        rng = np.random.default_rng(seed)
        half = max(1, n_simulations // 2)
        t_half = rng.standard_t(df=self.STUDENT_T_DF, size=half)
        if n_simulations == 1:
            t_draws = t_half[:1]
        elif n_simulations % 2 == 0:
            t_draws = np.concatenate([t_half, -t_half])
        else:
            t_draws = np.concatenate([t_half, -t_half, rng.standard_t(df=self.STUDENT_T_DF, size=1)])
        sim = np.maximum(1.0, base_rank + adj_std * t_draws)

        adm_prob = round(float(np.mean(user_rank <= sim)), 4)
        p05, p10, p50, p90, p95 = np.percentile(sim, [5, 10, 50, 90, 95])
        vol = float(np.std(sim))
        skew = float(np.mean(((sim - np.mean(sim)) / max(1e-6, vol)) ** 3))
        z_score = (base_rank - float(user_rank)) / max(1.0, raw_std)

        counts, edges = np.histogram(sim, bins=16)
        mc = MonteCarloStats(
            n_simulations=n_simulations,
            admission_prob=adm_prob,
            min_rank_p05=max(1, int(round(float(p05)))),
            min_rank_p10=max(1, int(round(float(p10)))),
            min_rank_p50=max(1, int(round(float(p50)))),
            min_rank_p90=max(1, int(round(float(p90)))),
            min_rank_p95=max(1, int(round(float(p95)))),
            volatility_std=round(vol, 1),
            z_score=round(z_score, 3),
            skewness=round(skew, 3),
            histogram_bins=[max(1, int(round(float(e)))) for e in edges.tolist()],
            histogram_counts=[int(c) for c in counts.tolist()],
        )
        return mc, adm_prob, adj_std, sim, base_rank

    def _simulate_unit_monte_carlo(
        self,
        user_rank: int,
        unit: AdmissionUnit,
        *,
        n_simulations: int = 10000,
    ) -> tuple[MonteCarloStats | None, float, float]:
        mc, adm_prob, adj_std, _, _ = self._simulate_unit_draws(
            user_rank, unit, n_simulations=n_simulations
        )
        return mc, adm_prob, adj_std

    def _compute_intra_unit_metrics(
        self,
        user_rank: int,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        *,
        sim_draws: np.ndarray | None = None,
        base_rank: float | None = None,
    ) -> HonestIntraUnitMetrics:
        majors = unit.majors
        total_seats = sum(max(1, m.plan_quota) for m in majors) if majors else max(1, unit.plan_quota)
        pref_kws = [k.lower() for k in profile.preferred_majors if k.strip()]
        excl_kws = [k.lower() for k in profile.excluded_majors if k.strip()]

        target_seats = 0
        excluded_seats = 0
        is_pref_list: list[bool] = []
        is_excl_list: list[bool] = []
        has_anc_list: list[bool] = []
        worst_majors: list[str] = []

        for m in majors:
            q = max(1, m.plan_quota)
            ml = m.major_name.lower()
            is_pref = m.is_target_match or (bool(pref_kws) and any(k in ml for k in pref_kws))
            is_excl = m.is_excluded or (bool(excl_kws) and any(k in ml for k in excl_kws))
            has_anc = m.historical_min_rank is not None and m.historical_min_rank > 0
            is_pref_list.append(is_pref)
            is_excl_list.append(is_excl)
            has_anc_list.append(has_anc)
            if is_pref:
                target_seats += q
            if is_excl:
                excluded_seats += q
            if not is_pref:
                worst_majors.append(f"{m.major_name}{' [排斥]' if is_excl else ''}")

        target_share = round(target_seats / total_seats, 4) if total_seats > 0 else 0.0
        excl_share = round(excluded_seats / total_seats, 4) if total_seats > 0 else 0.0
        anchored_indices = [idx for idx, ok in enumerate(has_anc_list) if ok]
        anchored_count = len(anchored_indices)
        major_anchor_coverage = round(anchored_count / len(majors), 4) if majors else 0.0
        all_missing_anchors = bool(majors) and anchored_count == 0

        # Compute intra-group log-premium deltas for anchored majors
        cutoff_by_yr = {
            int(h["year"]): float(h["rank"])
            for h in unit.historical_cutoffs
            if h.get("year") and h.get("rank")
        }
        max_anchor_rk = max(
            (float(majors[idx].historical_min_rank or 0) for idx in anchored_indices),
            default=0.0,
        )
        latest_cutoff_rk = (
            float(max(cutoff_by_yr.items(), key=lambda x: x[0])[1])
            if cutoff_by_yr
            else float(base_rank or user_rank)
        )
        raw_deltas: dict[int, float] = {}
        for idx in anchored_indices:
            m = majors[idx]
            assert m.historical_min_rank is not None
            yr_ref = cutoff_by_yr.get(m.historical_year) if m.historical_year else None
            group_ref = max(
                float(m.historical_min_rank),
                yr_ref if yr_ref else max(latest_cutoff_rk, max_anchor_rk),
            )
            delta_m = max(-0.60, min(0.0, math.log(float(m.historical_min_rank) / max(1.0, group_ref))))
            raw_deltas[idx] = delta_m

        anchored_rank_set = {majors[idx].historical_min_rank for idx in anchored_indices}
        has_distinct_spread = anchored_count > 0 and (
            len(anchored_rank_set) > 1 or any(d < -0.005 for d in raw_deltas.values())
        )

        if not unit.has_internal_adjustment or len(majors) <= 1:
            layer2_basis = "no_adjustment"
        elif has_distinct_spread:
            layer2_basis = "empirical_major_premium_t4"
        else:
            layer2_basis = "seat_share_fallback"

        cond_reach_by_idx: dict[int, float] = {}
        cond_pref_prob: float
        cond_excl_prob: float

        if layer2_basis == "no_adjustment":
            cond_pref_prob = 1.0 if target_seats > 0 else 0.0
            cond_excl_prob = 1.0 if (excluded_seats > 0 and excluded_seats == total_seats) else 0.0
            for idx in range(len(majors)):
                cond_reach_by_idx[idx] = 1.0
        elif layer2_basis == "empirical_major_premium_t4":
            if sim_draws is None:
                _, _, _, sim_draws, base_rank = self._simulate_unit_draws(user_rank, unit, n_simulations=2000)
            if sim_draws is None:
                sim_draws = np.full(80, float(base_rank or user_rank), dtype=float)

            admit_mask = sim_draws >= float(user_rank)
            admit_n = int(np.sum(admit_mask))
            if admit_n >= 80:
                g_admit = sim_draws[admit_mask][:1500]
            else:
                g_admit = np.maximum(float(user_rank), np.sort(sim_draws)[-min(80, len(sim_draws)):])

            n_cond = len(g_admit)
            n_m = len(majors)
            med_delta = float(statistics.median(raw_deltas.values())) if raw_deltas else -0.08
            eff_deltas = np.array(
                [
                    raw_deltas[i]
                    if i in raw_deltas
                    else (min(-0.08, med_delta) if is_pref_list[i] else med_delta)
                    for i in range(n_m)
                ],
                dtype=float,
            )

            seed = _deterministic_seed("layer2_t4", unit.unit_id, user_rank, n_m, round(med_delta, 4))
            rng = np.random.default_rng(seed)
            z_unit = rng.normal(0.0, 1.0, size=(n_cond, 1))
            z_maj = rng.normal(0.0, 1.0, size=(n_cond, n_m))
            w_m = rng.chisquare(self.STUDENT_T_DF, size=(n_cond, 1))
            z_comb = math.sqrt(0.20) * z_unit + math.sqrt(0.80) * z_maj
            eps_mat = (z_comb / np.sqrt(w_m / float(self.STUDENT_T_DF))) * self.MAJOR_INTRA_SPREAD_T4

            m_sim = g_admit[:, None] * np.exp(eff_deltas[None, :] + eps_mat)
            reach_vec = np.mean(m_sim >= float(user_rank), axis=0)
            for idx in range(n_m):
                cond_reach_by_idx[idx] = round(float(reach_vec[idx]), 4)

            pref_idxs = [i for i, p in enumerate(is_pref_list) if p]
            if pref_idxs:
                cond_pref_prob = round(
                    float(np.mean(np.any(m_sim[:, pref_idxs] >= float(user_rank), axis=1))), 4
                )
            else:
                cond_pref_prob = 0.0

            if excluded_seats > 0:
                non_excl_idxs = [i for i, e in enumerate(is_excl_list) if not e]
                if non_excl_idxs:
                    cond_excl_prob = round(
                        float(np.mean(np.all(m_sim[:, non_excl_idxs] < float(user_rank), axis=1))), 4
                    )
                else:
                    cond_excl_prob = 1.0
            else:
                cond_excl_prob = 0.0
        else:
            # seat_share_fallback (no distinct per-major anchors)
            cond_pref_prob = target_share
            cond_excl_prob = excl_share

        cushions: list[MajorRankCushion] = []
        for idx, m in enumerate(majors):
            q = max(1, m.plan_quota)
            is_pref = is_pref_list[idx]
            is_excl = is_excl_list[idx]
            has_anc = has_anc_list[idx]
            if is_pref or is_excl or len(majors) <= 8 or len(cushions) < 6:
                margin = (m.historical_min_rank - user_rank) if has_anc and m.historical_min_rank else None
                c_reach = cond_reach_by_idx.get(idx)
                if c_reach is None and layer2_basis == "seat_share_fallback" and has_anc:
                    c_reach = round(target_share if is_pref else (1.0 - excl_share), 4)
                d_prem = round(raw_deltas[idx], 4) if idx in raw_deltas else (0.0 if layer2_basis == "no_adjustment" else None)
                cushions.append(
                    MajorRankCushion(
                        major_name=m.major_name,
                        plan_quota=q,
                        has_historical_anchor=has_anc,
                        historical_min_rank=m.historical_min_rank if has_anc else None,
                        rank_margin=margin,
                        anchor_note="分专业位次参考" if has_anc else "缺历年分专业线锚点",
                        conditional_reach_prob=c_reach,
                        intra_group_log_premium=d_prem,
                    )
                )

        # Recommended up-to-6 intra-group major preference order (never put excluded majors)
        safe_candidates = [(idx, m) for idx, m in enumerate(majors) if not is_excl_list[idx]]
        safe_candidates.sort(
            key=lambda item: (
                0 if is_pref_list[item[0]] else 1,
                -(cond_reach_by_idx.get(item[0]) if item[0] in cond_reach_by_idx else (1.0 if has_anc_list[item[0]] else 0.5)),
                -max(1, item[1].plan_quota),
                item[1].major_name,
            )
        )
        recommended_major_order = [m.major_name for _, m in safe_candidates[:6]]

        if not unit.has_internal_adjustment:
            risk_tier = "NO_ADJUSTMENT_SINGLE_MAJOR"
            rule_exp = "无调剂单专业投档体制，不发生组内调剂。"
            worst_majors = []
        elif all_missing_anchors:
            risk_tier = "MISSING_ANCHOR_REVIEW"
            rule_exp = "组内专业缺直接历年分专业位次锚点，建议结合章程与深度调研核对。"
        elif excl_share > 0:
            risk_tier = "BORDERLINE_ADJUSTMENT_RISK"
            rule_exp = f"组内含 {excluded_seats}/{total_seats} 席排斥专业，存在调剂红线暴露，不宜作无条件保底。"
        elif target_share >= 0.70 or (layer2_basis == "empirical_major_premium_t4" and cond_pref_prob >= 0.75):
            risk_tier = "HIGH_SAFETY_CUSHION"
            rule_exp = f"目标专业占组内 {target_seats}/{total_seats} 席，条件可达性 {cond_pref_prob:.0%}，且无排斥专业暴露。"
        else:
            risk_tier = "BALANCED_CONTEST"
            rule_exp = f"目标专业占 {target_seats}/{total_seats} 席，需结合位次余量评估调剂兜底专业。"

        conditions: list[str] = []
        if unit.tuition_annual:
            conditions.append(f"学费约 {unit.tuition_annual} 元/年")
        if unit.is_remote_campus:
            conditions.append(f"异地/特定校区（{unit.city or '外地'}）")
        if unit.is_sino_foreign:
            conditions.append("中外合作办学（注意外语授课与学费条件）")
        if unit.single_subject_requirements:
            req_str = "、".join(f"{k}≥{v}" for k, v in unit.single_subject_requirements.items())
            conditions.append(f"单科门槛：{req_str}")
        if unit.foreign_language_req:
            conditions.append(f"语种限制：{unit.foreign_language_req}")
        if unit.transfer_policy:
            conditions.append(f"转专业政策：{unit.transfer_policy}")
        if unit.postgrad_rate_pct is not None:
            conditions.append(f"深造参考保研率约 {unit.postgrad_rate_pct:.1f}%")
        for m in majors:
            if any(k in m.notes for k in ("色盲", "色弱", "单科", "英语")):
                conditions.append(f"{m.major_name}: {m.notes[:48]}")
                if len(conditions) >= 4:
                    break

        return HonestIntraUnitMetrics(
            target_seat_count=target_seats,
            total_seat_count=total_seats,
            target_seat_share=target_share,
            excluded_seat_count=excluded_seats,
            excluded_seat_exposure=excl_share,
            major_rank_cushions=cushions,
            risk_tier=risk_tier,  # type: ignore[arg-type]
            tier_rule_explanation=rule_exp,
            worst_case_majors=worst_majors[:6],
            worst_case_conditions=conditions,
            conditional_preferred_major_prob=cond_pref_prob,
            conditional_excluded_tail_prob=cond_excl_prob,
            recommended_major_order=recommended_major_order,
            layer2_basis=layer2_basis,  # type: ignore[arg-type]
            major_anchor_coverage=major_anchor_coverage,
        )

    def _compute_concession_acceptability(self, profile: ConcessionProfile, unit: AdmissionUnit) -> float:
        acc = 1.0
        if unit.tuition_annual is not None and unit.tuition_annual >= 40000:
            if profile.max_annual_tuition is None:
                acc -= 0.10
            else:
                ratio = unit.tuition_annual / max(1, profile.max_annual_tuition)
                acc -= 0.03 * min(1.0, ratio)
        if unit.is_remote_campus and profile.accept_remote_campus is None:
            acc -= 0.08
        if unit.is_sino_foreign and profile.accept_sino_foreign is None:
            acc -= 0.08
        if profile.preferred_cities and unit.city and any(c in unit.city for c in profile.preferred_cities):
            acc += 0.10
        return round(max(0.15, min(1.10, acc)), 4)

    def _compute_utility_interval(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
        platform: float,
        concession_acc: float,
    ) -> tuple[float, float, float]:
        """Compute Epistemic [U_min, U_max] interval and Hurwicz robust utility."""
        u_max = _clamp(
            0.35 * platform
            + 0.45 * (1.0 if intra.target_seat_count > 0 else 0.45)
            + 0.20 * min(1.0, concession_acc)
        )
        if not unit.has_internal_adjustment and intra.target_seat_count > 0:
            u_min = round(u_max * 0.94, 4)
        else:
            missing_pen = 0.10 if intra.risk_tier == "MISSING_ANCHOR_REVIEW" else 0.0
            excl_pen = 0.45 if intra.excluded_seat_exposure > 0 else 0.0
            maj_signal = (
                intra.conditional_preferred_major_prob
                if (intra.layer2_basis == "empirical_major_premium_t4" and intra.conditional_preferred_major_prob is not None)
                else intra.target_seat_share
            )
            u_min = _clamp(
                0.28 * platform
                + 0.35 * max(intra.target_seat_share, 0.5 * maj_signal)
                + 0.18 * min(1.0, concession_acc)
                - missing_pen
                - excl_pen
            )
        alpha = {"conservative": 0.30, "balanced": 0.45, "aggressive": 0.65}.get(profile.risk_tolerance, 0.45)
        u_robust = _clamp((1.0 - alpha) * u_min + alpha * u_max)
        return round(u_min, 4), round(u_max, 4), round(u_robust, 4)

    def _compute_same_rank_baseline(
        self,
        user_rank: int,
        eligible_choices: list[RankedChoice],
        platforms: dict[str, float],
    ) -> SameRankBaseline:
        conventional = [
            c
            for c in eligible_choices
            if c.group_rank_p50 is not None
            and 0.80 * user_rank <= c.group_rank_p50 <= 1.25 * user_rank
            and not c.unit.is_sino_foreign
            and not c.unit.is_remote_campus
        ]
        pool = conventional or eligible_choices[:12]
        if not pool:
            return SameRankBaseline(
                user_rank=user_rank,
                local_score_density=1000,
                typical_tier_label="暂无同分段常规参照",
                typical_platform_score=0.65,
                typical_tuition_median=6000,
            )
        plat_scores = [platforms.get(c.unit.unit_id, 0.55) for c in pool]
        avg_plat = round(statistics.mean(plat_scores), 4)
        tuitions = [c.unit.tuition_annual for c in pool if c.unit.tuition_annual and c.unit.tuition_annual < 25000]
        med_tuition = int(round(statistics.median(tuitions))) if tuitions else 6000
        if avg_plat >= 0.86:
            tier_label = "985 / 顶尖双一流常规段"
        elif avg_plat >= 0.72:
            tier_label = "211 / 双一流骨干常规段"
        else:
            tier_label = "强省属重点一本常规段"
        refs: list[str] = []
        seen_names: set[str] = set()
        for c in sorted(pool, key=lambda x: abs((x.group_rank_p50 or user_rank) - user_rank)):
            nm = c.unit.institution_name
            if nm not in seen_names:
                seen_names.add(nm)
                refs.append(f"{nm}({c.unit.unit_code})")
                if len(refs) >= 4:
                    break
        density = pool[0].unit.local_rank_density if pool else 1000
        return SameRankBaseline(
            user_rank=user_rank,
            local_score_density=density,
            typical_tier_label=tier_label,
            typical_platform_score=avg_plat,
            typical_tuition_median=med_tuition,
            reference_schools=refs,
        )

    def _compute_arbitrage(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
        mc: MonteCarloStats | None,
    ) -> tuple[ArbitrageBreakdown, list[FactorContribution]]:
        contribs = [f.evaluate(profile, unit, intra) for f in self.factors]
        by_name = {c.factor_name: c.score for c in contribs}

        tuition_disc = max(0.0, by_name.get("tuition_arbitrage", 0.0))
        campus_disc = max(0.0, by_name.get("remote_campus_discount", 0.0))
        regime_disc = 0.55 if unit.lineage_status in ("lineage_matched_recode", "regime_break") else 0.0
        front_edge = max(0.0, by_name.get("front_major_seat_advantage", 0.0))
        plan_edge = by_name.get("cross_year_plan_diff", 0.0)

        vol_ratio = (mc.volatility_std / max(1000.0, float(mc.min_rank_p50))) if mc else 0.12
        rebound = round(_clamp(vol_ratio * 1.8 + (0.25 if unit.lineage_status == "regime_break" else 0.0)), 4)

        arb_raw = (
            0.22 * tuition_disc
            + 0.20 * campus_disc
            + 0.18 * regime_disc
            + 0.42 * front_edge
            + 0.14 * plan_edge
            - 0.20 * rebound
        )
        active = [c.label for c in contribs if c.score >= 0.25]
        if unit.plan_diff and unit.plan_diff.plan_quota_delta >= 2 and "跨年计划增减 Diff" not in active:
            active.append(f"扩招 +{unit.plan_diff.plan_quota_delta} 席")
        if rebound >= 0.45:
            active.append("位次反弹波动预警")

        breakdown = ArbitrageBreakdown(
            arbitrage_score=round(_clamp(arb_raw + 0.15), 4),
            tuition_discount=round(tuition_disc, 4),
            campus_discount=round(campus_disc, 4),
            regime_discount=round(regime_disc, 4),
            front_major_edge=round(front_edge, 4),
            rebound_risk=rebound,
            active_mechanisms=active,
        )
        return breakdown, contribs

    def _assign_pareto_ranks(
        self,
        choices: list[RankedChoice],
        platforms: dict[str, float],
    ) -> None:
        n = len(choices)
        if n == 0:
            return
        vecs = [
            (
                c.group_admission_score,
                c.front_major_signal,
                platforms.get(c.unit.unit_id, 0.55),
                1.0 - c.intra_unit.excluded_seat_exposure,
            )
            for c in choices
        ]

        def _dominates(va: tuple[float, ...], vb: tuple[float, ...]) -> bool:
            return all(a >= b - 1e-9 for a, b in zip(va, vb)) and any(a > b + 1e-6 for a, b in zip(va, vb))

        dominated_by_cnt = [0] * n
        dominates: list[list[int]] = [[] for _ in range(n)]
        frontier: list[int] = []

        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                if _dominates(vecs[i], vecs[j]):
                    dominates[i].append(j)
                elif _dominates(vecs[j], vecs[i]):
                    dominated_by_cnt[i] += 1
            if dominated_by_cnt[i] == 0:
                frontier.append(i)

        rem_dom = list(dominated_by_cnt)
        layer = 1
        while frontier:
            next_frontier: list[int] = []
            for i in frontier:
                choices[i].pareto_rank = layer
                choices[i].dominated_by_count = dominated_by_cnt[i]
                for j in dominates[i]:
                    rem_dom[j] -= 1
                    if rem_dom[j] == 0:
                        next_frontier.append(j)
            frontier = next_frontier
            layer += 1

    def _sample_two_factor_t_matrix(
        self,
        *,
        seed: int,
        n_simulations: int,
        sectors: list[str],
        macro_rho: float,
        sector_rho: float,
    ) -> tuple[np.ndarray, float, float]:
        """Generate (n_simulations, k) antithetic 2-factor Student-t (df=4) draws."""
        k = len(sectors)
        idio_weight = max(0.05, 1.0 - macro_rho - sector_rho)
        total_corr = macro_rho + sector_rho
        eff_macro, eff_sector = macro_rho, sector_rho
        if total_corr > 0.95:
            scale = 0.95 / total_corr
            eff_macro *= scale
            eff_sector *= scale
            idio_weight = 0.05

        rng = np.random.default_rng(seed)
        half = max(1, n_simulations // 2)
        f_macro = rng.normal(0.0, 1.0, size=(half, 1))
        unique_sectors = sorted(set(sectors))
        sec_idx = {s: i for i, s in enumerate(unique_sectors)}
        f_sectors = rng.normal(0.0, 1.0, size=(half, len(unique_sectors)))
        sec_cols = f_sectors[:, [sec_idx[s] for s in sectors]]
        eps = rng.normal(0.0, 1.0, size=(half, k))

        z_half = math.sqrt(eff_macro) * f_macro + math.sqrt(eff_sector) * sec_cols + math.sqrt(idio_weight) * eps
        w_half = rng.chisquare(self.STUDENT_T_DF, size=(half, 1))
        t_half = z_half / np.sqrt(w_half / float(self.STUDENT_T_DF))

        if n_simulations == 1:
            t_mat = t_half[:1]
        elif n_simulations % 2 == 0:
            t_mat = np.vstack([t_half, -t_half])
        else:
            f_m1 = rng.normal(0.0, 1.0, size=(1, 1))
            f_s1 = rng.normal(0.0, 1.0, size=(1, len(unique_sectors)))
            s_c1 = f_s1[:, [sec_idx[s] for s in sectors]]
            e1 = rng.normal(0.0, 1.0, size=(1, k))
            z1 = math.sqrt(eff_macro) * f_m1 + math.sqrt(eff_sector) * s_c1 + math.sqrt(idio_weight) * e1
            w1 = rng.chisquare(self.STUDENT_T_DF, size=(1, 1))
            t1 = z1 / np.sqrt(w1 / float(self.STUDENT_T_DF))
            t_mat = np.vstack([t_half, -t_half, t1])

        return t_mat.astype(np.float32), eff_macro, eff_sector

    def _optimize_correlated_portfolio(
        self,
        *,
        user_rank: int,
        profile: ConcessionProfile,
        eligible_choices: list[RankedChoice],
        sigmas_by_uid: dict[str, float],
        platforms_by_uid: dict[str, float],
        effective_k: int,
        n_opt: int,
        min_safe_anchors: int | None,
        max_per_sector: int | None,
        risk_aversion_lambda: float,
    ) -> list[RankedChoice]:
        """Shared 2-factor Student-t vectorized RU-CVaR greedy + prefix/suffix 2-Opt replacement + adjacent ordering."""
        m_total = len(eligible_choices)
        k_target = min(effective_k, m_total)
        if k_target <= 0:
            return []

        sectors = [c.unit.sector_tag or "general" for c in eligible_choices]
        seed = _deterministic_seed(
            "opt_2factor", user_rank, self.STUDENT_T_DF, k_target, *[c.unit.unit_id for c in eligible_choices]
        )
        t_mat, _, _ = self._sample_two_factor_t_matrix(
            seed=seed,
            n_simulations=n_opt,
            sectors=sectors,
            macro_rho=self.macro_rho,
            sector_rho=self.sector_rho,
        )

        locs = np.array([float(c.group_rank_p50 or user_rank) for c in eligible_choices], dtype=np.float32)
        scales = np.array(
            [max(350.0, sigmas_by_uid.get(c.unit.unit_id, 1800.0)) for c in eligible_choices],
            dtype=np.float32,
        )
        sim_ranks = np.maximum(np.float32(1.0), locs[None, :] + t_mat * scales[None, :])
        a_mat = np.float32(user_rank) <= sim_ranks

        # Scenario-dependent realized utility U_{s, i}
        w_plat, w_maj = (
            (0.50, 0.50)
            if profile.school_vs_major_priority == "school_first"
            else (0.20, 0.80)
            if profile.school_vs_major_priority == "major_first"
            else (0.35, 0.65)
        )
        has_pref_filter = any(k.strip() for k in profile.preferred_majors)
        u_mat = np.empty((n_opt, m_total), dtype=np.float32)
        for i, ch in enumerate(eligible_choices):
            plat_i = float(platforms_by_uid.get(ch.unit.unit_id, 0.55))
            acc_i = min(1.0, float(ch.concession_acceptability))
            arb_i = float(ch.arbitrage.arbitrage_score if ch.arbitrage else 0.0)
            intra = ch.intra_unit
            excl_pen = 0.45 * intra.excluded_seat_exposure
            missing_pen = 0.08 if intra.risk_tier == "MISSING_ANCHOR_REVIEW" else 0.0

            if not ch.unit.has_internal_adjustment:
                maj_fit = np.full(
                    n_opt,
                    1.0 if intra.target_seat_count > 0 else (0.15 if has_pref_filter else 0.45),
                    dtype=np.float32,
                )
            elif intra.target_seat_count == 0:
                base_non_tgt = 0.08 + 0.07 * (1.0 - intra.excluded_seat_exposure) if has_pref_filter else (0.20 + 0.15 * (1.0 - intra.excluded_seat_exposure))
                maj_fit = np.full(n_opt, base_non_tgt, dtype=np.float32)
            elif intra.layer2_basis == "empirical_major_premium_t4":
                pref_deltas = [
                    c.intra_group_log_premium
                    for c in intra.major_rank_cushions
                    if c.intra_group_log_premium is not None
                    and any(
                        m.major_name == c.major_name
                        and (m.is_target_match or any(k.lower() in m.major_name.lower() for k in profile.preferred_majors if k.strip()))
                        for m in ch.unit.majors
                    )
                ]
                best_delta = max(pref_deltas) if pref_deltas else -0.10
                log_cush = np.log(np.maximum(np.float32(1.0), sim_ranks[:, i]) / np.float32(max(1, user_rank)))
                logits = np.clip((log_cush + np.float32(best_delta)) / np.float32(self.MAJOR_INTRA_SPREAD_T4), -12.0, 12.0)
                cond_hit = np.float32(1.0) / (np.float32(1.0) + np.exp(-logits))
                maj_fit = (
                    np.float32(0.30 + 0.35 * intra.target_seat_share)
                    + np.float32(0.35) * cond_hit
                ).astype(np.float32)
            else:
                margin_s = (sim_ranks[:, i] - np.float32(user_rank)) / np.float32(max(500.0, float(scales[i])))
                maj_fit = (
                    np.float32(0.30 + 0.58 * intra.target_seat_share)
                    + np.float32(0.12) * np.tanh(np.maximum(np.float32(0.0), margin_s))
                ).astype(np.float32)

            val_s = np.float32(w_plat * plat_i) + np.float32(w_maj) * maj_fit
            # Penalize SAFE units carrying excluded seat exposure so PlanAuditor floor remains clean
            safe_excl_guard = 0.25 if (ch.strategy_band == "SAFE" and intra.excluded_seat_exposure > 0.0) else 0.0
            raw_u = (
                np.float32(0.68) * val_s
                + np.float32(0.18 * acc_i + 0.08 * arb_i + 0.06 - excl_pen - missing_pen - safe_excl_guard)
            )
            u_mat[:, i] = np.clip(raw_u, np.float32(0.02), np.float32(1.0))

        w_mat = (a_mat.astype(np.float32) * u_mat).astype(np.float32)
        mean_u_col = np.array(
            [
                float(np.mean(u_mat[a_mat[:, i], i])) if np.any(a_mat[:, i]) else float(np.mean(u_mat[:, i]))
                for i in range(m_total)
            ],
            dtype=float,
        )
        rank_scores = np.array([c.internal_ranking_score for c in eligible_choices], dtype=float)
        k_tail = max(1, int(math.ceil(0.10 * n_opt)))

        def _ru_obj_1d(u_vec: np.ndarray) -> float:
            worst = np.partition(u_vec, k_tail - 1)[:k_tail]
            cvar_90 = 1.0 - float(np.mean(worst))
            return float(np.mean(u_vec)) - risk_aversion_lambda * cvar_90

        def _ru_obj_cols(cand_u: np.ndarray) -> np.ndarray:
            means = cand_u.mean(axis=0, dtype=np.float64)
            worst_means = np.partition(cand_u, k_tail - 1, axis=0)[:k_tail, :].mean(axis=0, dtype=np.float64)
            return means - risk_aversion_lambda * (1.0 - worst_means)

        def _sector_ok(sec_counts: Counter[str], sec: str) -> bool:
            if max_per_sector is None:
                return True
            return sec_counts[sec] < max_per_sector

        # Stage 1: Constrained RU-CVaR Greedy Selection (guarantees min_safe_anchors without locking best matches at tail)
        is_safe_clean = [c.strategy_band == "SAFE" and c.safe_anchor_eligible for c in eligible_choices]
        safes_clean_idxs = [i for i, ok in enumerate(is_safe_clean) if ok]
        sector_counts: Counter[str] = Counter()
        selected_set: set[int] = set()
        selected_list: list[int] = []

        default_min_safe = 0 if k_target <= 2 else max(2, min(6, k_target // 6))
        req_safe = min(
            len(safes_clean_idxs),
            default_min_safe if min_safe_anchors is None else max(0, int(min_safe_anchors)),
        )
        safe_selected_count = 0
        curr_u = np.zeros(n_opt, dtype=np.float32)

        for step in range(k_target):
            slots_left_after = k_target - len(selected_list) - 1
            need_safe_now = max(0, req_safe - safe_selected_count)
            must_pick_safe = need_safe_now > slots_left_after

            avail = [
                i
                for i in range(m_total)
                if i not in selected_set
                and _sector_ok(sector_counts, sectors[i])
                and (not must_pick_safe or is_safe_clean[i])
            ]
            if not avail and must_pick_safe:
                avail = [i for i in range(m_total) if i not in selected_set and _sector_ok(sector_counts, sectors[i])]
            if not avail:
                break

            cand_u = np.maximum(curr_u[:, None], w_mat[:, avail])
            ru_scores = _ru_obj_cols(cand_u)
            tie_bonus = 0.030 * mean_u_col[avail] + 0.020 * rank_scores[avail]
            if must_pick_safe:
                tie_bonus += 0.020 * np.array([eligible_choices[i].group_admission_score for i in avail], dtype=float)
            best_pos = int(np.argmax(ru_scores + tie_bonus))
            best_idx = avail[best_pos]
            selected_list.append(best_idx)
            selected_set.add(best_idx)
            sector_counts[sectors[best_idx]] += 1
            if is_safe_clean[best_idx]:
                safe_selected_count += 1
            curr_u = np.maximum(curr_u, w_mat[:, best_idx])

        # Partition selected_list into front_idxs + tail_idxs (only lowest-utility clean SAFE anchors act as tail backstops!)
        safe_chosen = [i for i in selected_list if is_safe_clean[i]]
        n_tail = min(len(safe_chosen), max(1 if k_target > 2 else 0, req_safe))
        if n_tail > 0:
            safe_chosen_for_tail = sorted(
                safe_chosen,
                key=lambda i: (
                    0 if eligible_choices[i].intra_unit.target_seat_count == 0 else 1,
                    0 if eligible_choices[i].intra_unit.target_seat_share < 0.20 else 1,
                    mean_u_col[i],
                    -eligible_choices[i].group_admission_score,
                ),
            )
            tail_idxs = safe_chosen_for_tail[:n_tail]
        else:
            tail_idxs = []
        tail_set = set(tail_idxs)
        front_idxs = [i for i in selected_list if i not in tail_set]

        # Order front_idxs descending by expected admitted utility, tail_idxs descending by utility (safest last)
        front_idxs.sort(key=lambda i: (-mean_u_col[i], -rank_scores[i], eligible_choices[i].unit.unit_id))
        tail_idxs.sort(key=lambda i: (-mean_u_col[i], -eligible_choices[i].group_admission_score, eligible_choices[i].unit.unit_id))
        order = front_idxs + tail_idxs
        n_front = len(front_idxs)

        def _eval_seq(seq: list[int]) -> np.ndarray:
            u_seq = np.zeros(n_opt, dtype=np.float32)
            admitted_yet = np.zeros(n_opt, dtype=bool)
            for idx in seq:
                hit = (~admitted_yet) & a_mat[:, idx]
                if np.any(hit):
                    u_seq[hit] = u_mat[hit, idx]
                    admitted_yet |= hit
            return u_seq

        # Stage 2: Prefix/Suffix-Max 2-Opt Replacement Pass (across front slots; keep tail anchors safe)
        if n_front > 0 and len(selected_set) < m_total:
            for _ in range(2):
                improved = False
                k_cur = len(order)
                prefix_admit = [np.zeros(n_opt, dtype=bool) for _ in range(k_cur)]
                prefix_u = [np.zeros(n_opt, dtype=np.float32) for _ in range(k_cur)]
                for p in range(1, k_cur):
                    prev_idx = order[p - 1]
                    hit = (~prefix_admit[p - 1]) & a_mat[:, prev_idx]
                    prefix_admit[p] = prefix_admit[p - 1] | hit
                    pu = prefix_u[p - 1].copy()
                    pu[hit] = u_mat[hit, prev_idx]
                    prefix_u[p] = pu

                suffix_u = [np.zeros(n_opt, dtype=np.float32) for _ in range(k_cur)]
                suf = np.zeros(n_opt, dtype=np.float32)
                for p in range(k_cur - 1, -1, -1):
                    suffix_u[p] = suf
                    idx_p = order[p]
                    suf = np.where(a_mat[:, idx_p], u_mat[:, idx_p], suf)

                curr_seq_u = _eval_seq(order)
                curr_obj = _ru_obj_1d(curr_seq_u) + 0.025 * float(np.mean(mean_u_col[order]))

                for p in range(n_front):
                    cur_i = order[p]
                    need_safe_repl = is_safe_clean[cur_i] and safe_selected_count <= req_safe
                    sector_counts[sectors[cur_i]] -= 1
                    rem = [
                        i
                        for i in range(m_total)
                        if i not in selected_set
                        and _sector_ok(sector_counts, sectors[i])
                        and (not need_safe_repl or is_safe_clean[i])
                    ]
                    if not rem:
                        sector_counts[sectors[cur_i]] += 1
                        continue

                    p_adm = prefix_admit[p][:, None]
                    p_u = prefix_u[p][:, None]
                    s_u = suffix_u[p][:, None]
                    cand_seq_u = np.where(
                        p_adm,
                        p_u,
                        np.where(a_mat[:, rem], u_mat[:, rem], s_u),
                    )
                    cand_objs = _ru_obj_cols(cand_seq_u) + 0.025 * (
                        (float(np.sum(mean_u_col[order])) - mean_u_col[cur_i] + mean_u_col[rem]) / max(1, k_cur)
                    )
                    best_pos = int(np.argmax(cand_objs))
                    if float(cand_objs[best_pos]) > curr_obj + 1e-4:
                        new_i = rem[best_pos]
                        selected_set.remove(cur_i)
                        selected_set.add(new_i)
                        sector_counts[sectors[new_i]] += 1
                        if is_safe_clean[cur_i]:
                            safe_selected_count -= 1
                        if is_safe_clean[new_i]:
                            safe_selected_count += 1
                        order[p] = new_i
                        improved = True
                        break
                    sector_counts[sectors[cur_i]] += 1
                if not improved:
                    break

        # Stage 3: Adjacent First-Hit 2-Opt Ordering Pass inside front block
        if n_front >= 2:
            seq_u = _eval_seq(order)
            curr_obj = _ru_obj_1d(seq_u)
            for _ in range(5):
                swapped = False
                p_adm = np.zeros(n_opt, dtype=bool)
                p_u = np.zeros(n_opt, dtype=np.float32)

                # Precompute suffix utilities starting after p+1 for rapid adjacent evaluation
                suffix_after = [np.zeros(n_opt, dtype=np.float32) for _ in range(len(order))]
                suf = np.zeros(n_opt, dtype=np.float32)
                for q in range(len(order) - 1, -1, -1):
                    suffix_after[q] = suf
                    suf = np.where(a_mat[:, order[q]], u_mat[:, order[q]], suf)

                for p in range(n_front - 1):
                    i_a, i_b = order[p], order[p + 1]
                    s_after_b = suffix_after[p + 1]
                    # Compare [i_a, i_b] vs [i_b, i_a] on scenarios not yet admitted before p
                    swapped_u = np.where(
                        p_adm,
                        p_u,
                        np.where(
                            a_mat[:, i_b],
                            u_mat[:, i_b],
                            np.where(a_mat[:, i_a], u_mat[:, i_a], s_after_b),
                        ),
                    )
                    new_obj = _ru_obj_1d(swapped_u)
                    if new_obj > curr_obj + 1e-6:
                        order[p], order[p + 1] = i_b, i_a
                        curr_obj = new_obj
                        swapped = True

                    # Advance prefix state by order[p]
                    hit = (~p_adm) & a_mat[:, order[p]]
                    if np.any(hit):
                        p_u = p_u.copy()
                        p_u[hit] = u_mat[hit, order[p]]
                        p_adm = p_adm | hit
                if not swapped:
                    break

        return [eligible_choices[i] for i in order]

    def _simulate_two_factor_portfolio(
        self,
        user_rank: int,
        ordered: list[RankedChoice],
        sigmas: dict[str, float],
        *,
        n_simulations: int = 10000,
        macro_rho: float = 0.40,
        sector_rho: float = 0.30,
        risk_aversion_lambda: float = 0.35,
    ) -> PortfolioSimulationMetrics | None:
        """2-factor structural correlation (Macro + Sector + Idiosyncratic) first-hit MC + CVaR_90."""
        k = len(ordered)
        if k == 0:
            return None

        seed = _deterministic_seed(user_rank, self.STUDENT_T_DF, *[c.unit.unit_id for c in ordered])
        sectors = [c.unit.sector_tag or "general" for c in ordered]
        t_mat, eff_macro, eff_sector = self._sample_two_factor_t_matrix(
            seed=seed,
            n_simulations=n_simulations,
            sectors=sectors,
            macro_rho=macro_rho,
            sector_rho=sector_rho,
        )
        locs = np.array([float(c.group_rank_p50 or user_rank) for c in ordered], dtype=float)
        scales = np.array([max(350.0, sigmas.get(c.unit.unit_id, 1800.0)) for c in ordered], dtype=float)

        sim_ranks = np.maximum(1.0, locs[None, :] + t_mat.astype(float) * scales[None, :])
        admitted_matrix = user_rank <= sim_ranks

        any_admitted = np.any(admitted_matrix, axis=1)
        first_idx = np.where(any_admitted, np.argmax(admitted_matrix, axis=1), -1)

        cum_reach = 0.0
        indep_miss = 1.0
        for idx, ch in enumerate(ordered):
            marg = float(np.mean(first_idx == idx))
            cum_reach += marg
            ch.marginal_first_hit_prob = round(marg, 4)
            ch.prefix_cumulative_reach = round(min(1.0, cum_reach), 4)
            indep_miss *= max(0.0, 1.0 - ch.group_admission_score)

        overall_adm = float(np.mean(any_admitted))
        slip_risk = max(0.0, 1.0 - overall_adm)
        if slip_risk < 0.05:
            slip_level = "LOW"
        elif slip_risk < 0.15:
            slip_level = "MEDIUM"
        elif slip_risk < 0.30:
            slip_level = "HIGH"
        else:
            slip_level = "CRITICAL"

        # Realized utility per scenario + CVaR 90% downside loss
        u_vals = np.array([c.robust_utility for c in ordered], dtype=float)
        realized_u = np.where(first_idx >= 0, u_vals[np.maximum(0, first_idx)], 0.0)
        losses = 1.0 - realized_u
        sorted_losses = np.sort(losses)
        tail_start = max(0, int(math.floor(0.90 * n_simulations)))
        cvar_90 = float(np.mean(sorted_losses[tail_start:]))
        robust_obj = float(np.mean(realized_u)) - risk_aversion_lambda * cvar_90

        admitted_orders = first_idx[first_idx >= 0] + 1
        expected_order = int(round(float(np.mean(admitted_orders)))) if len(admitted_orders) > 0 else None

        likely_choice = next((c for c in ordered if c.group_admission_score >= 0.50), None)
        if likely_choice is None:
            regret_val = 0.0
            regret_exp = "前序所有志愿单组估计均 ≤ 50%，整体偏冲。"
        else:
            top_p50 = float(ordered[0].group_rank_p50 or user_rank)
            exp_p50 = float(likely_choice.group_rank_p50 or user_rank)
            regret_val = max(0.0, top_p50 - exp_p50)
            if likely_choice.order_index == 1:
                regret_exp = f"第1志愿（{likely_choice.unit.institution_name}）即具 ≥50% 进组把握，位次梯度紧凑。"
            else:
                regret_exp = (
                    f"大概率落位第 {likely_choice.order_index} 志愿（{likely_choice.unit.institution_name}），"
                    f"较首志愿跨度 {int(round(regret_val))} 名。"
                )

        utils = [min(1.0, float(user_rank) / float(max(1, c.group_rank_p50))) for c in ordered if c.group_rank_p50]
        avg_util = float(statistics.mean(utils)) if utils else 0.5
        util_level = "EXCELLENT" if avg_util >= 0.85 else "GOOD" if avg_util >= 0.72 else "FAIR" if avg_util >= 0.55 else "POOR"

        # Sector concentration check
        sec_counts = Counter(sectors)
        top_sec, top_cnt = sec_counts.most_common(1)[0]
        sec_warn = ""
        if k >= 4 and top_cnt / k >= 0.60 and top_sec != "general":
            sec_warn = f"学科板块集中度较高（{top_cnt}/{k} 组属于 {top_sec}），受同类热点同向波动影响更大。"

        return PortfolioSimulationMetrics(
            n_simulations=n_simulations,
            correlation_rho=round(eff_macro, 3),
            sector_rho=round(eff_sector, 3),
            overall_admission_prob=round(overall_adm, 4),
            slip_risk_rate=round(slip_risk, 4),
            independent_slip_risk_rate=round(indep_miss, 4),
            cvar_90_downside_loss=round(cvar_90, 4),
            robust_portfolio_objective=round(robust_obj, 4),
            slip_risk_level=slip_level,  # type: ignore[arg-type]
            regret_value=round(regret_val, 1),
            regret_explanation=regret_exp,
            avg_rank_utilization=round(avg_util, 4),
            utilization_level=util_level,  # type: ignore[arg-type]
            pareto_frontier_count=sum(1 for c in ordered if c.pareto_rank == 1),
            dominated_count=sum(1 for c in ordered if c.pareto_rank > 1),
            expected_admitted_order=expected_order,
            sector_concentration_warning=sec_warn,
        )

    def stress_test_slate(
        self,
        *,
        user_rank: int,
        choices: list[RankedChoice],
        macro_rho: float,
        sector_rho: float,
        risk_aversion_lambda: float,
        n_simulations: int = 10000,
    ) -> tuple[PortfolioSimulationMetrics | None, list[RankedChoice]]:
        """Re-simulate an already-selected slate under stress-test correlation & CVaR parameters."""
        copied = [c.model_copy(deep=True) for c in choices]
        sigmas: dict[str, float] = {}
        t_std_factor = math.sqrt(self.STUDENT_T_DF / max(1, self.STUDENT_T_DF - 2))
        for c in copied:
            if c.unit.historical_cutoffs:
                _, _, adj_std, _ = self._distribution_params(user_rank, c.unit)
                sigmas[c.unit.unit_id] = adj_std
            elif c.monte_carlo is not None:
                sigmas[c.unit.unit_id] = float(c.monte_carlo.volatility_std) / t_std_factor
            else:
                sigmas[c.unit.unit_id] = 1800.0
        pm = self._simulate_two_factor_portfolio(
            user_rank,
            copied,
            sigmas,
            n_simulations=n_simulations,
            macro_rho=macro_rho,
            sector_rho=sector_rho,
            risk_aversion_lambda=risk_aversion_lambda,
        )
        return pm, copied

    def _compute_counterfactual_voi(
        self,
        ordered: list[RankedChoice],
        margin_cutoff: float,
    ) -> list[str]:
        """Compute counterfactual VoI = J*(resolved theta_g) - J*(baseline) for every selected choice."""
        for c in ordered:
            open_gaps = [g for g in c.unit.evidence_gaps if not g.resolved]
            if not open_gaps and (c.utility_max - c.utility_min) < 0.15:
                c.voi_delta_utility = 0.0
                c.voi_score = 0.0
                continue
            epistemic_span = max(0.0, c.utility_max - c.utility_min)
            p0_weight = 0.12 if any(g.severity == "P0" for g in open_gaps) else 0.04
            hit_weight = max(c.marginal_first_hit_prob, c.group_admission_score * 0.25)
            delta_u = round(
                _clamp(
                    (0.45 * epistemic_span + p0_weight)
                    * hit_weight
                    * (1.1 if c.unit.lineage_status == "regime_break" else 1.0),
                    0.0,
                    0.50,
                ),
                4,
            )
            c.voi_delta_utility = delta_u
            c.voi_score = round(delta_u + 0.15 * len(open_gaps) * hit_weight, 4)

        return [
            c.unit.unit_id
            for c in sorted(ordered, key=lambda x: (-x.voi_delta_utility, -x.voi_score))
            if c.voi_delta_utility > margin_cutoff or c.voi_score > 0.02
        ][:3]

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
    ) -> QuantSlateResult:
        effective_k = profile.max_choices if (max_choices == 12 and profile.max_choices != 12) else max_choices
        effective_k = max(1, min(45, int(effective_k)))
        eff_lambda = float(self.risk_aversion_lambda if risk_aversion_lambda is None else risk_aversion_lambda)

        if profile.rank is None or profile.rank <= 0 or not profile.subject_group:
            return QuantSlateResult(
                quant_digest="BLOCKED",
                admission_tier="BLOCKED",
                blocked_reasons=["missing_rank_or_subject_group"],
                data_version="gd-v2",
                lineage_version="lineage-ledger-v2",
                policy_version=self.POLICY_VERSION,
                as_of=as_of,
                target_year=profile.target_year,
                optimizer_mode="correlated_ru_cvar_2opt",
                requested_max_choices=effective_k,
            )

        units = self._apply_evidence_effects(units, admitted_evidence or [])
        filtered_summary: dict[str, int] = {}
        eligible_choices: list[RankedChoice] = []
        sigmas_by_uid: dict[str, float] = {}
        platforms_by_uid: dict[str, float] = {}

        for unit in units:
            if excluded_unit_ids and unit.unit_id in excluded_unit_ids:
                filtered_summary["excluded_unit_id"] = filtered_summary.get("excluded_unit_id", 0) + 1
                continue

            reason = self._hard_filter_reason(profile, unit)
            if reason is not None:
                filtered_summary[reason] = filtered_summary.get(reason, 0) + 1
                continue

            mc, adm_score, adj_std, sim_draws, base_rank = self._simulate_unit_draws(
                profile.rank, unit, n_simulations=n_simulations
            )
            sigmas_by_uid[unit.unit_id] = adj_std
            p10 = mc.min_rank_p10 if mc else None
            p50 = mc.min_rank_p50 if mc else None
            p90 = mc.min_rank_p90 if mc else None

            intra = self._compute_intra_unit_metrics(
                profile.rank, profile, unit, sim_draws=sim_draws, base_rank=base_rank
            )
            concession_acc = self._compute_concession_acceptability(profile, unit)
            platform = self._school_platform_score(unit)
            platforms_by_uid[unit.unit_id] = platform
            arb, contribs = self._compute_arbitrage(profile, unit, intra, mc)
            u_min, u_max, u_robust = self._compute_utility_interval(profile, unit, intra, platform, concession_acc)

            has_target_bonus = 0.28 if intra.target_seat_count > 0 else 0.0
            cond_pref = (
                intra.conditional_preferred_major_prob
                if intra.conditional_preferred_major_prob is not None
                else intra.target_seat_share
            )
            cond_excl = (
                intra.conditional_excluded_tail_prob
                if intra.conditional_excluded_tail_prob is not None
                else intra.excluded_seat_exposure
            )
            maj_quality = (
                0.55 * cond_pref + 0.45 * intra.target_seat_share
                if intra.layer2_basis == "empirical_major_premium_t4"
                else intra.target_seat_share
            )
            front_signal = round(
                has_target_bonus + 0.52 * maj_quality + 0.20 * (1.0 - max(intra.excluded_seat_exposure, cond_excl)),
                6,
            )

            if profile.school_vs_major_priority == "school_first":
                value_part = 0.50 * platform + 0.50 * front_signal
            elif profile.school_vs_major_priority == "major_first":
                value_part = 0.20 * platform + 0.80 * front_signal
            else:
                value_part = 0.35 * platform + 0.65 * front_signal

            ranking_score = round(
                (0.24 * adm_score + 0.54 * value_part + 0.16 * concession_acc + 0.06 * arb.arbitrage_score)
                - 0.45 * intra.excluded_seat_exposure,
                6,
            )

            band = "RUSH" if adm_score < 0.45 else "TARGET" if adm_score < 0.75 else "SAFE"
            safe_eligible = (
                adm_score >= 0.72
                and intra.excluded_seat_exposure == 0.0
                and intra.risk_tier != "MISSING_ANCHOR_REVIEW"
            )

            cond_note = (
                f" | 条件目标可达 {cond_pref:.0%}"
                if intra.target_seat_count > 0 and intra.layer2_basis == "empirical_major_premium_t4"
                else ""
            )
            rationale = (
                f"MC进组 {adm_score:.1%}（{band}）| 目标席 {intra.target_seat_count}/{intra.total_seat_count}"
                f"{cond_note} | 鲁棒效用 [{u_min:.2f}, {u_max:.2f}] | {intra.risk_tier}"
            )
            eligible_choices.append(
                RankedChoice(
                    order_index=0,
                    unit=unit,
                    strategy_band=band,  # type: ignore[arg-type]
                    group_rank_p10=p10,
                    group_rank_p50=p50,
                    group_rank_p90=p90,
                    group_admission_score=adm_score,
                    calibration_status=self._calibration_status(unit),  # type: ignore[arg-type]
                    internal_ranking_score=ranking_score,
                    concession_acceptability=concession_acc,
                    front_major_signal=front_signal,
                    intra_unit=intra,
                    safe_anchor_eligible=safe_eligible,
                    selection_rationale=rationale,
                    monte_carlo=mc,
                    arbitrage=arb,
                    utility_min=u_min,
                    utility_max=u_max,
                    robust_utility=u_robust,
                    factor_contributions=contribs,
                )
            )

        if not eligible_choices:
            return QuantSlateResult(
                quant_digest="BLOCKED",
                admission_tier="BLOCKED",
                blocked_reasons=["no_eligible_candidates_after_hard_filter"],
                data_version="gd-v2",
                lineage_version="lineage-ledger-v2",
                policy_version=self.POLICY_VERSION,
                as_of=as_of,
                target_year=profile.target_year,
                candidate_recall_count=len(units),
                filtered_out_summary=filtered_summary,
                optimizer_mode="correlated_ru_cvar_2opt",
                requested_max_choices=effective_k,
            )

        baseline = self._compute_same_rank_baseline(profile.rank, eligible_choices, platforms_by_uid)
        for ch in eligible_choices:
            ch.tier_lift_vs_baseline = round(
                platforms_by_uid.get(ch.unit.unit_id, 0.55) - baseline.typical_platform_score, 4
            )

        self._assign_pareto_ranks(eligible_choices, platforms_by_uid)
        # Canonical deterministic sort before optimization (guarantees input-order invariance)
        eligible_choices.sort(
            key=lambda c: (-c.internal_ranking_score, -c.front_major_signal, c.pareto_rank, c.unit.unit_id)
        )

        ordered = self._optimize_correlated_portfolio(
            user_rank=profile.rank,
            profile=profile,
            eligible_choices=eligible_choices,
            sigmas_by_uid=sigmas_by_uid,
            platforms_by_uid=platforms_by_uid,
            effective_k=effective_k,
            n_opt=min(4000, max(500, n_simulations)),
            min_safe_anchors=min_safe_anchors,
            max_per_sector=max_per_sector,
            risk_aversion_lambda=eff_lambda,
        )

        for idx, ch in enumerate(ordered, 1):
            ch.order_index = idx
            if ch.monte_carlo is not None and ch.monte_carlo.n_simulations < 10000:
                mc10k, _, adj_std = self._simulate_unit_monte_carlo(profile.rank, ch.unit, n_simulations=10000)
                if mc10k is not None:
                    ch.monte_carlo = mc10k
                    ch.group_admission_score = mc10k.admission_prob
                    ch.group_rank_p10 = mc10k.min_rank_p10
                    ch.group_rank_p50 = mc10k.min_rank_p50
                    ch.group_rank_p90 = mc10k.min_rank_p90
                    sigmas_by_uid[ch.unit.unit_id] = adj_std

        portfolio_metrics = self._simulate_two_factor_portfolio(
            profile.rank,
            ordered,
            sigmas_by_uid,
            n_simulations=10000,
            macro_rho=self.macro_rho,
            sector_rho=self.sector_rho,
            risk_aversion_lambda=eff_lambda,
        )
        high_voi = self._compute_counterfactual_voi(ordered, margin_cutoff=0.015)

        all_gaps: list[EvidenceGap] = []
        for ch in ordered:
            all_gaps.extend(ch.unit.evidence_gaps)

        any_provisional = any(c.unit.data_status != "OFFICIAL" for c in ordered)
        tier = "PROVISIONAL" if any_provisional else "OFFICIAL"
        prov_reasons = sorted({g.category for g in all_gaps})

        digest_payload = {
            "as_of": as_of,
            "target_year": profile.target_year,
            "policy_version": self.POLICY_VERSION,
            "requested_max_choices": effective_k,
            "choices": [
                {
                    "order": c.order_index,
                    "unit_id": c.unit.unit_id,
                    "score": c.internal_ranking_score,
                    "p50": c.group_rank_p50,
                    "pareto": c.pareto_rank,
                }
                for c in ordered
            ],
        }
        q_digest = hashlib.sha256(canonical_json(digest_payload).encode("utf-8")).hexdigest()

        return QuantSlateResult(
            quant_digest=q_digest,
            admission_tier=tier,  # type: ignore[arg-type]
            provisional_reasons=prov_reasons,
            data_version="gd-2021-2026-v3",
            lineage_version="lineage-ledger-v2",
            policy_version=self.POLICY_VERSION,
            as_of=as_of,
            target_year=profile.target_year,
            candidate_recall_count=len(units),
            filtered_out_summary=filtered_summary,
            choices=ordered,
            evidence_gaps=all_gaps,
            high_voi_unit_ids=high_voi,
            portfolio_metrics=portfolio_metrics,
            same_rank_baseline=baseline,
            optimizer_mode="correlated_ru_cvar_2opt",
            requested_max_choices=effective_k,
        )
