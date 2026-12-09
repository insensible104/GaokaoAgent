"""Event-driven Local N-Applicant Parallel-Admission Clearinghouse & Persona Sandbox."""

from __future__ import annotations

import json
import math
import time
import uuid
from collections import Counter, defaultdict
from typing import Any, Literal

import numpy as np

from gaokao_v2.core.agents import ArtifactGroundingVerifier
from gaokao_v2.core.protocols import ModelClient
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    MarketShockEvent,
    MarketSimulationResult,
    PersonaCrossExamEntry,
    PersonaCrossExamResult,
    PersonaInterviewResult,
    PersonaReaction,
    RankedChoice,
    SlateImpactSummary,
    SpilloverEdge,
    TimestepSnapshot,
    UnitClearingDelta,
)

# Fixed 5-archetype population profile (sum = 1.0)
_ARCHETYPES: list[tuple[str, str, str, float]] = [
    ("influencer", "短视频/升学大V跟风群体", "趋势追逐型", 0.18),
    ("anxious_parent", "焦虑求稳家长群", "避险跟风型", 0.25),
    ("forum_skeptic", "知乎/贴吧劝退避坑派", "舆情负向敏感型", 0.15),
    ("arbitrage_hunter", "理性捡漏/改码套利派", "折价识别套利型", 0.17),
    ("conservative_anchor", "保底优先/本地保守派", "绝对保底偏好型", 0.25),
]


def detect_critical_regime(unit: AdmissionUnit) -> tuple[bool, list[str]]:
    """Identify structural phase-transition / regime-break units where static MC alone is blind."""
    reasons: list[str] = []

    if unit.lineage_status in ("regime_break", "new_or_unknown"):
        reasons.append("跨年改码/新设专业组（历史时间序列断裂）")

    if unit.plan_diff is not None and abs(unit.plan_diff.plan_change_rate) >= 0.20:
        reasons.append(f"招生计划大幅变动（{unit.plan_diff.plan_change_rate:+.0%}）")

    valid_cutoffs = sorted(
        [
            (int(c["year"]), int(c.get("min_rank") if c.get("min_rank") is not None else c.get("rank")))
            for c in unit.historical_cutoffs
            if (c.get("min_rank") is not None or c.get("rank") is not None)
            and int(c.get("min_rank") if c.get("min_rank") is not None else c.get("rank")) > 0
        ],
        key=lambda x: x[0],
    )
    if len(valid_cutoffs) >= 2:
        prior_ranks = sorted(rk for _, rk in valid_cutoffs[:-1])
        prior_med = float(prior_ranks[len(prior_ranks) // 2])
        latest_rk = float(valid_cutoffs[-1][1])
        if prior_med > 0 and (latest_rk - prior_med) / prior_med >= 0.15:
            reasons.append("上年断档回落（大年反弹高危组）")

    if (unit.tuition_annual or 0) >= 35000 or (
        (unit.is_remote_campus or unit.is_sino_foreign) and (unit.tuition_annual or 0) >= 15000
    ):
        reasons.append("高学费/异地合作办学（套利敏感组）")

    if 0 < unit.plan_quota <= 8:
        reasons.append(f"小规模计划（{unit.plan_quota} 人，高波动易踩踏组）")

    return (len(reasons) > 0, reasons)


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def synthesize_persona_reactions(
    event: MarketShockEvent,
    target_units: list[AdmissionUnit],
    *,
    model_client: ModelClient | None = None,
    use_llm: bool = False,
    evidence_context: list[str] | None = None,
    reasoning_mode: Literal["fast", "deep"] = "fast",
) -> tuple[list[PersonaReaction], Literal["deterministic", "llm", "fallback"]]:
    """Generate structured behavioral shifts across 5 applicant archetypes (strictly bounded)."""
    intensity = float(_clamp(event.intensity, 0.0, 1.0))
    target_desc = "、".join(f"{u.institution_name}{u.unit_code}组" for u in target_units[:3]) or (
        f"{event.target_sector}板块" if event.target_sector else "重点关注专业组"
    )

    # Rules table keyed by shock_type -> per-archetype (stance, base_crowding, base_buffer, template)
    rules_by_shock: dict[str, dict[str, tuple[Literal["surge_in", "stay_neutral", "flee_out", "hedge_conservative"], float, float, str]]] = {
        "crowding_surge": {
            "influencer": ("surge_in", 0.32, -0.05, f"攻略刷屏推荐 {target_desc}，显著提高该组作为冲稳首志愿的吸引力"),
            "anxious_parent": ("surge_in", 0.20, 0.08, f"担心同分段都在抢 {target_desc}，产生从众锁定心理"),
            "forum_skeptic": ("flee_out", -0.06, 0.05, f"察觉 {target_desc} 热度异常，部分理性考生主动撤出防大小年踩踏"),
            "arbitrage_hunter": ("flee_out", -0.10, 0.00, f"{target_desc} 预期折价消失，转向未拥挤的替代改码组"),
            "conservative_anchor": ("hedge_conservative", 0.06, 0.10, f"跟进加厚保底冗余，微调中后段保底组排队顺序"),
        },
        "rebound_squeeze": {
            "influencer": ("surge_in", 0.34, -0.08, f"把去年断档的 {target_desc} 包装成“低分捡漏王”，吸引大量次优位次涌入"),
            "anxious_parent": ("surge_in", 0.22, 0.10, f"看到去年断档红利叠加反弹焦虑，把 {target_desc} 提前到靠前志愿"),
            "forum_skeptic": ("stay_neutral", 0.02, 0.05, f"发帖提醒 {target_desc} 今年大概率反弹踩踏，但少数仍尝试浅冲"),
            "arbitrage_hunter": ("flee_out", -0.12, 0.02, "确认断档已被公域曝光，提前退出“大年反弹陷阱”"),
            "conservative_anchor": ("hedge_conservative", 0.05, 0.12, "预判前排会被反弹挤出，增配稳妥保底组"),
        },
        "plan_quota_shock": {
            "influencer": ("stay_neutral", 0.05, 0.04, f"围绕 {target_desc} 计划变动做解读，整体保持观望"),
            "anxious_parent": (
                "flee_out" if event.quota_delta_pct < 0 else "surge_in",
                -0.08 if event.quota_delta_pct < 0 else 0.18,
                0.15 if event.quota_delta_pct < 0 else 0.0,
                f"因 {target_desc} 计划变动（{event.quota_delta_pct:+.0%}），恐惧缩招退档风险或追逐扩招红利",
            ),
            "forum_skeptic": ("flee_out" if event.quota_delta_pct < 0 else "stay_neutral", -0.12 if event.quota_delta_pct < 0 else 0.04, 0.08, f"拆解 {target_desc} 招生名额突变后的组内分流风险"),
            "arbitrage_hunter": ("surge_in" if event.quota_delta_pct > 0.15 else "stay_neutral", 0.16 if event.quota_delta_pct > 0.15 else 0.02, 0.0, f"量化测算 {target_desc} 计划差值对应的同位次释放名额"),
            "conservative_anchor": ("hedge_conservative", -0.04, 0.16, "担心计划变化打乱历史基准线，提高保底冗余"),
        },
        "sector_rotation": {
            "influencer": ("surge_in", 0.28, -0.02, f"就业风向切换，集中唱多 {target_desc} 所在行业赛道"),
            "anxious_parent": ("surge_in", 0.22, 0.06, f"追随行业热点，将 {target_desc} 作为家长群共识优选"),
            "forum_skeptic": ("stay_neutral", 0.04, 0.04, f"对比近三年就业质量报告，对 {target_desc} 保持局部怀疑"),
            "arbitrage_hunter": ("flee_out", -0.08, -0.04, f"避开过热赛道 {target_desc}，在冷门基础学科寻找错配溢价"),
            "conservative_anchor": ("hedge_conservative", 0.10, 0.10, "虽跟投热门赛道，但同步拉深底层兜底位次"),
        },
        "deadline_panic": {
            "influencer": ("hedge_conservative", 0.08, 0.18, "考前 24 小时制造“滑档警示”，促使跟风盘整体下沉求稳"),
            "anxious_parent": ("hedge_conservative", 0.12, 0.28, f"截止前出现集体恐慌，在 {target_desc} 附近重仓追加保守安全垫，挤占保底组"),
            "forum_skeptic": ("stay_neutral", 0.0, 0.10, "提醒不要在最后时刻盲目删去正常中位次志愿"),
            "arbitrage_hunter": ("surge_in", 0.15, -0.06, "反向利用群体恐慌导致的冲稳缺口，维持或小幅前移高性价比组"),
            "conservative_anchor": ("hedge_conservative", 0.14, 0.26, "全面收紧冲刺窗口，将传统高稳组填满前序槽位"),
        },
    }
    selected_rules = rules_by_shock.get(event.shock_type, rules_by_shock["crowding_surge"])

    reactions: list[PersonaReaction] = []
    for pid, name, archetype, share in _ARCHETYPES:
        stance, c_raw, b_raw, rationale = selected_rules[pid]
        reactions.append(
            PersonaReaction(
                persona_id=pid,
                name=name,
                archetype=archetype,
                population_share=share,
                stance=stance,
                crowding_shift=round(_clamp(c_raw * intensity, -0.35, 0.35), 4),
                safety_buffer_shift=round(_clamp(b_raw * intensity, -0.30, 0.30), 4),
                rationale=rationale,
                mode="deterministic",
            )
        )

    llm_mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
    if use_llm and model_client is not None:
        valid_stances = {"surge_in", "stay_neutral", "flee_out", "hedge_conservative"}
        unit_feature_lines: list[str] = []
        for u in target_units[:5]:
            _, crit_reasons = detect_critical_regime(u)
            diff_str = "无跨年计划变化"
            if u.plan_diff is not None:
                diff_str = (
                    f"上年计划={u.plan_diff.prev_plan_quota or '-'}, 增减={u.plan_diff.plan_quota_delta:+d}"
                    f"({u.plan_diff.plan_change_rate:+.0%}), 新增专业={u.plan_diff.added_majors[:3]}, 删减专业={u.plan_diff.removed_majors[:3]}"
                )
            unit_feature_lines.append(
                f"- {u.unit_id} ({u.institution_name}{u.unit_code}组): plan_quota={u.plan_quota}, "
                f"tuition_annual={u.tuition_annual or '未知'}, lineage_status={u.lineage_status}, "
                f"critical_reasons={crit_reasons}, plan_diff=[{diff_str}]"
            )
        units_block = "\n".join(unit_feature_lines) if unit_feature_lines else f"- 目标范围：{target_desc}"
        ev_snippets = [str(x).strip()[:220] for x in (evidence_context or []) if str(x).strip()][:6]
        ev_block = "\n".join(f"- {s}" for s in ev_snippets) if ev_snippets else "无额外证据摘录"
        effort = "low" if reasoning_mode == "deep" else "none"

        resp = model_client.complete_json(
            prompt=(
                f"突发事件：{event.title}（{event.shock_type}，强度 {intensity:.2f}，计划变动率 {event.quota_delta_pct:+.0%}）。\n"
                f"事件描述：{event.description}\n"
                f"受冲击目标组真实特征：\n{units_block}\n"
                f"关联核验/舆论证据摘要：\n{ev_block}\n"
                "请输出 JSON，键为 personas（包含 5 个对象：persona_id, "
                "stance 仅限 \"surge_in\"|\"stay_neutral\"|\"flee_out\"|\"hedge_conservative\", "
                "crowding_shift [-0.35,0.35], safety_buffer_shift [-0.30,0.30], rationale 中文一句，必须忠实依据上述事实与特征）。"
            ),
            system="你是高招市场微观行为推演助手，仅输出有界的行为偏移 JSON，严禁编造分数线或组内录取百分比。",
            schema_name="persona_market_reactions",
            temperature=0.1,
            reasoning_effort=effort,
        )
        if resp.mode == "llm" and isinstance(resp.parsed, dict) and isinstance(resp.parsed.get("personas"), list):
            by_id = {
                str(item.get("persona_id", "")): item
                for item in resp.parsed["personas"]
                if isinstance(item, dict)
            }
            updated: list[PersonaReaction] = []
            for r in reactions:
                ov = by_id.get(r.persona_id)
                if ov:
                    try:
                        c_val = _clamp(float(ov.get("crowding_shift", r.crowding_shift)), -0.35, 0.35)
                    except (TypeError, ValueError):
                        c_val = r.crowding_shift
                    try:
                        b_val = _clamp(float(ov.get("safety_buffer_shift", r.safety_buffer_shift)), -0.30, 0.30)
                    except (TypeError, ValueError):
                        b_val = r.safety_buffer_shift
                    raw_stance = str(ov.get("stance") or "").strip()
                    stance_val = raw_stance if raw_stance in valid_stances else r.stance
                    rat = str(ov.get("rationale") or r.rationale).strip()[:200]
                    if not rat or ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(rat):
                        rat = r.rationale
                    updated.append(
                        r.model_copy(
                            update={
                                "stance": stance_val,
                                "crowding_shift": round(c_val, 4),
                                "safety_buffer_shift": round(b_val, 4),
                                "rationale": rat,
                                "mode": "llm",
                            }
                        )
                    )
                else:
                    updated.append(r)
            reactions = updated
            llm_mode = "llm"
        else:
            llm_mode = "fallback"
            reactions = [r.model_copy(update={"mode": "fallback"}) for r in reactions]

    return reactions, llm_mode


def _unit_baseline_cutoff(unit: AdmissionUnit, slate_map: dict[str, RankedChoice], fallback_rank: int) -> tuple[int, float]:
    ch = slate_map.get(unit.unit_id)
    if ch is not None and ch.group_rank_p50 is not None and ch.group_rank_p50 > 0:
        base_rk = int(ch.group_rank_p50)
        if ch.group_rank_p90 and ch.group_rank_p10 and ch.group_rank_p90 > ch.group_rank_p10:
            sigma = max(900.0, (ch.group_rank_p90 - ch.group_rank_p10) / 2.56)
        else:
            sigma = max(1200.0, base_rk * 0.08)
        return base_rk, float(sigma)

    ranks = [
        int(c.get("min_rank") if c.get("min_rank") is not None else c.get("rank"))
        for c in unit.historical_cutoffs
        if (c.get("min_rank") is not None or c.get("rank") is not None)
        and int(c.get("min_rank") if c.get("min_rank") is not None else c.get("rank")) > 0
    ]
    if ranks:
        ranks_sorted = sorted(ranks)
        med = int(ranks_sorted[len(ranks_sorted) // 2])
        sigma = max(1200.0, med * (0.10 if len(ranks) == 1 else 0.08))
        return med, float(sigma)
    return int(fallback_rank), max(1500.0, fallback_rank * 0.10)


class LocalMarketClearinghouse:
    """Vectorized Local N-Applicant Parallel-Admission Clearinghouse (位次优先、遵循志愿、一轮投档)."""

    def simulate(
        self,
        *,
        user_rank: int,
        slate_choices: list[RankedChoice],
        competing_units: list[AdmissionUnit],
        event: MarketShockEvent,
        n_applicants: int = 4000,
        n_rounds: int = 12,
        n_timesteps: int = 1,
        equilibrium_damping: float = 0.45,
        enable_deadline_panic: bool = True,
        only_critical_triggers: bool = False,
        use_llm_personas: bool = False,
        model_client: ModelClient | None = None,
        seed: int = 42,
        run_id: str | None = None,
        evidence_context: list[str] | None = None,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> MarketSimulationResult:
        t0 = time.perf_counter()
        n_timesteps = max(1, int(n_timesteps))
        eta = float(_clamp(float(equilibrium_damping), 0.1, 0.9))
        slate_map: dict[str, RankedChoice] = {c.unit.unit_id: c for c in slate_choices}

        # Deduplicate competing pool: always keep ALL user slate units first, then closest local competitors up to 80
        pool_by_id: dict[str, AdmissionUnit] = {}
        ordered_pool: list[AdmissionUnit] = []
        for ch in slate_choices:
            if ch.unit.unit_id not in pool_by_id:
                pool_by_id[ch.unit.unit_id] = ch.unit
                ordered_pool.append(ch.unit)

        extras: list[tuple[float, AdmissionUnit]] = []
        for u in competing_units:
            if u.unit_id in pool_by_id:
                continue
            rk, _ = _unit_baseline_cutoff(u, slate_map, user_rank)
            extras.append((abs(rk - user_rank), u))
        extras.sort(key=lambda x: x[0])
        for _, u in extras:
            if len(ordered_pool) >= 80:
                break
            pool_by_id[u.unit_id] = u
            ordered_pool.append(u)

        m_units = len(ordered_pool)
        if m_units == 0:
            raise ValueError("No competing units available for market clearing simulation")

        unit_idx = {u.unit_id: i for i, u in enumerate(ordered_pool)}
        base_cutoffs = np.zeros(m_units, dtype=np.float64)
        sigmas = np.zeros(m_units, dtype=np.float64)
        raw_quotas = np.zeros(m_units, dtype=np.float64)
        critical_flags: list[tuple[bool, list[str]]] = []
        sector_names: list[str] = []

        for j, u in enumerate(ordered_pool):
            r0, sig = _unit_baseline_cutoff(u, slate_map, user_rank)
            base_cutoffs[j] = float(max(10, r0))
            sigmas[j] = float(sig)
            raw_quotas[j] = float(max(2, u.plan_quota or 25))
            critical_flags.append(detect_critical_regime(u))
            sector_names.append(u.sector_tag or "general")

        local_rank_min = max(1, int(min(float(user_rank) - 3500.0, float(np.min(base_cutoffs)) - 3500.0)))
        local_rank_max = int(max(float(user_rank) + 4500.0, float(np.max(base_cutoffs)) + 4500.0))
        if local_rank_max <= local_rank_min + 200:
            local_rank_max = local_rank_min + 2000

        # Scale capacities proportionally to maintain realistic ~88% clearing saturation within the local window
        total_seats = max(m_units * 2, int(round(n_applicants * 0.88)))
        cap_float = (raw_quotas / np.sum(raw_quotas)) * float(total_seats)
        base_caps = np.maximum(2, np.rint(cap_float).astype(np.int64))

        # Target unit mask
        shock_mask = np.zeros(m_units, dtype=bool)
        if event.target_unit_ids:
            for tid in event.target_unit_ids:
                if tid in unit_idx:
                    shock_mask[unit_idx[tid]] = True
        if not np.any(shock_mask) and event.target_sector:
            for j, sec in enumerate(sector_names):
                if sec == event.target_sector:
                    shock_mask[j] = True
        if not np.any(shock_mask):
            for j, (is_crit, _) in enumerate(critical_flags):
                if is_crit:
                    shock_mask[j] = True
        if not np.any(shock_mask):
            # Fallback to first 3 slate units
            for ch in slate_choices[:3]:
                shock_mask[unit_idx[ch.unit.unit_id]] = True

        if only_critical_triggers:
            crit_mask = np.array([cf[0] for cf in critical_flags], dtype=bool)
            if np.any(crit_mask & shock_mask):
                shock_mask = shock_mask & crit_mask
            elif np.any(crit_mask) and not event.target_unit_ids:
                shock_mask = crit_mask
            else:
                shock_mask = shock_mask & crit_mask

        shocked_units = [ordered_pool[j] for j in range(m_units) if shock_mask[j]]
        reactions, llm_mode = synthesize_persona_reactions(
            event,
            shocked_units,
            model_client=model_client,
            use_llm=use_llm_personas,
            evidence_context=evidence_context,
            reasoning_mode=reasoning_mode,
        )

        # Quota shock capacities
        shock_caps = base_caps.copy()
        if abs(event.quota_delta_pct) > 1e-6:
            scale = max(0.35, 1.0 + float(event.quota_delta_pct))
            for j in range(m_units):
                if shock_mask[j]:
                    shock_caps[j] = max(1, int(round(float(base_caps[j]) * scale)))

        # Aggregate weighted persona shifts per applicant archetype
        arch_probs = np.array([r.population_share for r in reactions], dtype=np.float64)
        arch_probs = arch_probs / np.sum(arch_probs)
        arch_crowd = np.array([r.crowding_shift for r in reactions], dtype=np.float64)
        arch_buf = np.array([r.safety_buffer_shift for r in reactions], dtype=np.float64)
        n_arch = len(reactions)
        id_to_arch_idx = {r.persona_id: idx for idx, r in enumerate(reactions)}

        unique_sectors = sorted(set(sector_names))
        sector_to_id = {s: idx for idx, s in enumerate(unique_sectors)}
        sector_ids = np.array([sector_to_id[s] for s in sector_names], dtype=np.int64)

        k_ballot = min(8 if n_timesteps == 1 else 14, m_units)
        top3_k = min(3, k_ballot)
        band_width = float(max(2000, local_rank_max - local_rank_min))
        tau = max(1800.0, band_width * 0.16)

        base_cutoffs_rounds = np.zeros((n_rounds, m_units), dtype=np.float64)
        shock_cutoffs_rounds = np.zeros((n_rounds, m_units), dtype=np.float64)
        base_t_rounds = np.zeros((n_timesteps, n_rounds, m_units), dtype=np.float64)
        shock_t_rounds = np.zeros((n_timesteps, n_rounds, m_units), dtype=np.float64)
        demand_ratio_t_rounds = np.zeros((n_timesteps, n_rounds, m_units), dtype=np.float64)
        shock_any_hits_t = np.zeros(n_timesteps, dtype=np.int64)

        displaced_totals = np.zeros(m_units, dtype=np.float64)
        spillover_matrix = np.zeros((m_units, m_units), dtype=np.float64)

        base_slate_admit_hits = np.zeros(len(slate_choices), dtype=np.float64)
        shock_slate_admit_hits = np.zeros(len(slate_choices), dtype=np.float64)
        base_any_hits = 0
        shock_any_hits = 0
        base_orders: list[int] = []
        shock_orders: list[int] = []

        slate_unit_indices = [unit_idx[c.unit.unit_id] for c in slate_choices]
        cap_base_list = base_caps.tolist()
        cap_shock_list = shock_caps.tolist()
        base_cutoffs_list = base_cutoffs.tolist()
        seat_probs = raw_quotas / np.sum(raw_quotas)
        intensity = float(_clamp(float(event.intensity), 0.0, 1.0))
        is_quota_cut = event.shock_type == "plan_quota_shock" and event.quota_delta_pct < 0
        has_shock_targets = bool(np.any(shock_mask))
        idx_shock = np.flatnonzero(shock_mask)
        is_surging_shock = bool(has_shock_targets and float(np.dot(arch_probs, arch_crowd)) > 0.02 and event.quota_delta_pct >= -1e-6)
        capped_sigmas = np.minimum(sigmas, 2000.0)
        shock_caps_float = np.maximum(1.0, shock_caps.astype(np.float64))
        quota_ratio = shock_caps_float / np.maximum(1.0, base_caps.astype(np.float64))

        # Precompute static prestige ranking preference term (smaller baseline cutoff = higher base prestige)
        norm_prestige = (np.max(base_cutoffs) - base_cutoffs) / max(1000.0, band_width)

        def _clear_step(
            u_mat: np.ndarray,
            p_vec: np.ndarray,
            caps_list: list[int],
            ranks_list: list[float],
            *,
            compute_demand: bool,
        ) -> tuple[list[float], list[int], np.ndarray | None]:
            part = np.argpartition(-u_mat, k_ballot - 1, axis=1)[:, :k_ballot]
            vals = np.take_along_axis(u_mat, part, axis=1)
            order = np.argsort(-vals, axis=1)
            bal_arr = np.take_along_axis(part, order, axis=1)
            dr_vec = None
            if compute_demand:
                top3_cnt = np.bincount(bal_arr[:, :top3_k].ravel(), minlength=m_units)
                dr_vec = top3_cnt.astype(np.float64) / (float(top3_k) * shock_caps_float)
            ballots = bal_arr.tolist()
            rem = list(caps_list)
            cut = list(base_cutoffs_list)
            admitted = [-1] * n_applicants
            for i in range(n_applicants):
                rk_i = ranks_list[i]
                for c in ballots[i]:
                    if rem[c] > 0:
                        rem[c] -= 1
                        admitted[i] = c
                        cut[c] = rk_i
                        break
            for j in range(m_units):
                if rem[j] == caps_list[j]:
                    cut[j] = float(p_vec[j])
                elif rem[j] > 0:
                    cut[j] = max(cut[j], float(p_vec[j]))
            return cut, admitted, dr_vec

        for r_idx in range(n_rounds):
            rng = np.random.default_rng(seed + r_idx)
            if n_timesteps == 1:
                app_ranks = np.linspace(local_rank_min, local_rank_max, n_applicants)
                # Mild jitter while keeping monotonic applicant order
                app_ranks = np.sort(app_ranks + rng.uniform(-120.0, 120.0, size=n_applicants))
            else:
                chosen_u = rng.choice(m_units, size=n_applicants, p=seat_probs)
                app_ranks = np.sort(
                    np.clip(
                        base_cutoffs[chosen_u] + rng.normal(0.0, 1.0, size=n_applicants) * capped_sigmas[chosen_u],
                        float(local_rank_min),
                        float(local_rank_max),
                    )
                )
            app_types = rng.choice(n_arch, size=n_applicants, p=arch_probs)

            # Shared correlated market realization (Common Random Numbers between Baseline & Shocked!)
            z_macro = float(rng.normal(0.0, 1.0))
            z_sec = rng.normal(0.0, 1.0, size=len(unique_sectors))
            z_idio = rng.normal(0.0, 1.0, size=m_units)
            perceived_cuts = np.maximum(
                10.0,
                base_cutoffs
                + sigmas * (math.sqrt(0.35) * z_macro + math.sqrt(0.25) * z_sec[sector_ids] + math.sqrt(0.40) * z_idio),
            )

            # Match distance u_base[i, j]: applicants target reachable schools around their rank
            diff = (app_ranks[:, None] - perceived_cuts[None, :]) / tau
            # Asymmetric penalty: schools much harder than applicant rank (diff < -0.5) are steeply penalized
            reach_pen = np.where(diff < -0.6, (diff + 0.6) ** 2 * 2.4, 0.0)
            target_prox = -0.45 * (diff ** 2) - reach_pen + 0.35 * norm_prestige[None, :]
            noise = rng.normal(0.0, 0.16, size=(n_applicants, m_units))

            app_crowd_vec = arch_crowd[app_types]  # (N,)
            app_buf_vec = arch_buf[app_types]      # (N,)
            ranks_list = app_ranks.tolist()

            if n_timesteps == 1:
                u_base = target_prox + noise

                # Apply behavioral shocks cleanly to u_shock
                u_shock = u_base.copy()

                # Positive crowding makes shocked units climb inside applicants' top-K ballots!
                if has_shock_targets:
                    crowd_boost = app_crowd_vec[:, None] * 2.2
                    # Slightly stronger pull for candidates near/above unit's baseline cutoff
                    u_shock[:, shock_mask] += crowd_boost

                # Safety buffer shift pushes applicants toward safer (larger rank) units
                safe_mask = np.maximum(0.0, diff)  # larger > 0 means safer for applicant i
                u_shock += (app_buf_vec[:, None] * 0.9) * np.minimum(1.5, safe_mask)

                if is_quota_cut and has_shock_targets:
                    # Applicants partially hedge against shrinking-quota units
                    u_shock[:, shock_mask] += app_crowd_vec[:, None] * 0.8

                # Build top-K ballots ordered by descending preference utility (rush/desired -> safe fallback)
                # argpartition + local sort is faster than full M-column argsort when M is up to 80
                part_b = np.argpartition(-u_base, k_ballot - 1, axis=1)[:, :k_ballot]
                vals_b = np.take_along_axis(u_base, part_b, axis=1)
                order_b = np.argsort(-vals_b, axis=1)
                ballots_base = np.take_along_axis(part_b, order_b, axis=1).tolist()

                part_s = np.argpartition(-u_shock, k_ballot - 1, axis=1)[:, :k_ballot]
                vals_s = np.take_along_axis(u_shock, part_s, axis=1)
                order_s = np.argsort(-vals_s, axis=1)
                bal_s_arr = np.take_along_axis(part_s, order_s, axis=1)
                ballots_shock = bal_s_arr.tolist()
                top3_cnt_1 = np.bincount(bal_s_arr[:, :top3_k].ravel(), minlength=m_units)
                demand_ratio_t_rounds[0, r_idx] = top3_cnt_1.astype(np.float64) / (float(top3_k) * shock_caps_float)

                # Exact single-pass rank-priority parallel admission clearing: Baseline
                rem_b = list(cap_base_list)
                cut_b = [float(base_cutoffs[j]) for j in range(m_units)]
                admitted_b = [-1] * n_applicants
                for i in range(n_applicants):
                    rk_i = ranks_list[i]
                    for c in ballots_base[i]:
                        if rem_b[c] > 0:
                            rem_b[c] -= 1
                            admitted_b[i] = c
                            cut_b[c] = rk_i
                            break

                # Exact single-pass rank-priority parallel admission clearing: Shocked
                rem_s = list(cap_shock_list)
                cut_s = [float(base_cutoffs[j]) for j in range(m_units)]
                admitted_s = [-1] * n_applicants
                for i in range(n_applicants):
                    rk_i = ranks_list[i]
                    for c in ballots_shock[i]:
                        if rem_s[c] > 0:
                            rem_s[c] -= 1
                            admitted_s[i] = c
                            cut_s[c] = rk_i
                            break

                # If a unit had leftover open seats at the worst applicant, relax cutoff slightly to reflect slack
                for j in range(m_units):
                    if rem_b[j] == cap_base_list[j]:
                        cut_b[j] = float(perceived_cuts[j])
                    elif rem_b[j] > 0:
                        cut_b[j] = max(cut_b[j], float(perceived_cuts[j]))
                    if rem_s[j] == cap_shock_list[j]:
                        cut_s[j] = float(perceived_cuts[j])
                    elif rem_s[j] > 0:
                        cut_s[j] = max(cut_s[j], float(perceived_cuts[j]))

                base_t_rounds[0, r_idx] = cut_b
                shock_t_rounds[0, r_idx] = cut_s
                if any(user_rank <= cut_s[uidx] for uidx in slate_unit_indices):
                    shock_any_hits_t[0] += 1
            else:
                # Multi-step vectorized Damped Fictitious Play equilibrium loop
                is_hype = (app_types == id_to_arch_idx["influencer"]) | (app_types == id_to_arch_idx["anxious_parent"])
                is_adaptive = (app_types == id_to_arch_idx["arbitrage_hunter"]) | (app_types == id_to_arch_idx["forum_skeptic"])
                is_conservative = app_types == id_to_arch_idx["conservative_anchor"]
                is_panic = (app_types == id_to_arch_idx["anxious_parent"]) | is_conservative
                is_arbitrage = app_types == id_to_arch_idx["arbitrage_hunter"]

                idx_adaptive = np.flatnonzero(is_adaptive)
                idx_panic = np.flatnonzero(is_panic)
                idx_arbitrage = np.flatnonzero(is_arbitrage)
                adap_share = max(0.05, float(len(idx_adaptive)) / float(n_applicants))

                pre_u = 0.35 * norm_prestige[None, :] + noise
                pc_lo = np.maximum(10.0, perceived_cuts - 2.0 * sigmas)
                pc_hi = perceived_cuts + 2.0 * sigmas

                def _anchored_utility(p_vec: np.ndarray) -> np.ndarray:
                    p_eff = 0.5 * perceived_cuts + 0.5 * p_vec
                    d_eff = (app_ranks[:, None] - p_eff[None, :]) / tau
                    reach = np.minimum(d_eff + 0.6, 0.0)
                    reach *= reach
                    reach *= -2.4
                    u_mat = d_eff * d_eff
                    u_mat *= -0.45
                    u_mat += reach
                    u_mat += pre_u
                    return u_mat

                pb = perceived_cuts.copy()
                pt = perceived_cuts.copy()
                dr_prev = np.ones(m_units, dtype=np.float64)
                cut_b = list(base_cutoffs_list)
                admitted_b = [-1] * n_applicants
                cut_s = list(base_cutoffs_list)
                admitted_s = [-1] * n_applicants

                for t in range(1, n_timesteps + 1):
                    # Matched counterfactual baseline clearing at timestep t
                    ub = _anchored_utility(pb)
                    cut_b_t, admitted_b_t, _ = _clear_step(ub, pb, cap_base_list, ranks_list, compute_demand=False)
                    base_t_rounds[t - 1, r_idx] = cut_b_t
                    pb = (1.0 - eta) * pb + eta * np.clip(np.asarray(cut_b_t, dtype=np.float64), pc_lo, pc_hi)
                    if t == n_timesteps:
                        cut_b = cut_b_t
                        admitted_b = admitted_b_t

                    # Belief-dependent utility for shocked market at timestep t
                    u_t = _anchored_utility(pt)
                    diff_t = (app_ranks[:, None] - pt[None, :]) / tau
                    safe_m = np.clip(diff_t, 0.0, 1.5)

                    # Staged Information Diffusion
                    crowd_t = app_crowd_vec.copy()
                    if t == 1:
                        crowd_t[is_adaptive] *= 0.35
                    else:
                        crowd_t[is_hype] *= (0.85 ** (t - 1))

                    shock_pull = crowd_t[:, None] * 2.2
                    if is_quota_cut:
                        shock_pull = shock_pull + crowd_t[:, None] * 0.8
                    if has_shock_targets:
                        u_t[:, shock_mask] += shock_pull

                    buf_t = app_buf_vec.copy()
                    if t >= 2:
                        buf_t[is_conservative] += 0.04 * intensity
                    u_t += (buf_t[:, None] * 0.9) * safe_m

                    if t >= 2:
                        dr_ref = (dr_prev * quota_ratio) if is_quota_cut else dr_prev
                        excess_crowd = np.clip(dr_ref - 1.0, 0.0, 2.5)
                        flee_pen = (0.45 * intensity) * excess_crowd
                        if is_surging_shock:
                            mean_pull = float(np.mean(shock_pull))
                            max_flee = max(0.0, (0.55 * mean_pull) / adap_share)
                            flee_pen = np.where(shock_mask, np.minimum(flee_pen, max_flee), flee_pen)
                        if len(idx_adaptive) > 0:
                            u_t[idx_adaptive, :] -= flee_pen[None, :]
                        if len(idx_arbitrage) > 0:
                            under_bonus = np.where(dr_prev < 0.85, (0.35 * intensity) * np.maximum(0.0, 0.85 - dr_prev), 0.0)
                            u_t[idx_arbitrage, :] += under_bonus[None, :]

                    if t == n_timesteps and n_timesteps >= 3 and enable_deadline_panic:
                        if len(idx_panic) > 0:
                            u_t[idx_panic, :] += (0.18 * intensity) * safe_m[idx_panic, :]
                        if has_shock_targets and len(idx_arbitrage) > 0:
                            u_t[np.ix_(idx_arbitrage, idx_shock)] += 0.12 * intensity

                    cut_t, admitted_t, dr_curr = _clear_step(u_t, pt, cap_shock_list, ranks_list, compute_demand=True)
                    assert dr_curr is not None
                    dr_prev = dr_curr
                    shock_t_rounds[t - 1, r_idx] = cut_t
                    demand_ratio_t_rounds[t - 1, r_idx] = dr_curr
                    if any(user_rank <= cut_t[uidx] for uidx in slate_unit_indices):
                        shock_any_hits_t[t - 1] += 1

                    # Damped Fictitious Play belief update
                    pt = (1.0 - eta) * pt + eta * np.clip(np.asarray(cut_t, dtype=np.float64), pc_lo, pc_hi)
                    if t == n_timesteps:
                        cut_s = cut_t
                        admitted_s = admitted_t

            # Pairwise displacement tracking: applicants bumped out of unit A in baseline -> landed in B in shocked
            for i in range(n_applicants):
                ab = admitted_b[i]
                as_ = admitted_s[i]
                if ab >= 0 and as_ != ab:
                    displaced_totals[ab] += 1.0
                    if as_ >= 0:
                        spillover_matrix[ab, as_] += 1.0

            base_cutoffs_rounds[r_idx] = cut_b
            shock_cutoffs_rounds[r_idx] = cut_s

            # Evaluate user slate first-hit admission in round r_idx
            hit_b = False
            for idx_s, uidx in enumerate(slate_unit_indices):
                if user_rank <= cut_b[uidx]:
                    base_slate_admit_hits[idx_s] += 1.0
                    if not hit_b:
                        hit_b = True
                        base_any_hits += 1
                        base_orders.append(slate_choices[idx_s].order_index)

            hit_s = False
            for idx_s, uidx in enumerate(slate_unit_indices):
                if user_rank <= cut_s[uidx]:
                    shock_slate_admit_hits[idx_s] += 1.0
                    if not hit_s:
                        hit_s = True
                        shock_any_hits += 1
                        shock_orders.append(slate_choices[idx_s].order_index)

        displaced_avg = displaced_totals / float(n_rounds)
        spillover_avg = spillover_matrix / float(n_rounds)

        unit_deltas: list[UnitClearingDelta] = []
        delta_by_idx: dict[int, UnitClearingDelta] = {}
        for j, u in enumerate(ordered_pool):
            b_arr = base_cutoffs_rounds[:, j]
            s_arr = shock_cutoffs_rounds[:, j]
            b_p50 = int(round(float(np.percentile(b_arr, 50))))
            s_p10 = int(round(float(np.percentile(s_arr, 10))))
            s_p50 = int(round(float(np.percentile(s_arr, 50))))
            s_p90 = int(round(float(np.percentile(s_arr, 90))))
            b_prob = float(np.mean(user_rank <= b_arr))
            s_prob = float(np.mean(user_rank <= s_arr))
            in_slate = u.unit_id in slate_map
            is_crit, crit_reasons = critical_flags[j]
            ud = UnitClearingDelta(
                unit_id=u.unit_id,
                institution_name=u.institution_name,
                unit_code=u.unit_code,
                sector_tag=u.sector_tag or "general",
                in_user_slate=in_slate,
                order_index=slate_map[u.unit_id].order_index if in_slate else None,
                is_critical_regime=is_crit,
                critical_reasons=crit_reasons,
                baseline_cutoff_p50=b_p50,
                shocked_cutoff_p50=s_p50,
                shocked_cutoff_p10=s_p10,
                shocked_cutoff_p90=s_p90,
                cutoff_rank_shift=int(s_p50 - b_p50),
                baseline_admit_prob=round(b_prob, 4),
                shocked_admit_prob=round(s_prob, 4),
                prob_delta=round(s_prob - b_prob, 4),
                displaced_applicants=int(round(float(displaced_avg[j]))),
            )
            delta_by_idx[j] = ud
            unit_deltas.append(ud)

        # Keep ALL slate units (in order_index order) + top 12 highest-impact competitor units
        slate_deltas = sorted([d for d in unit_deltas if d.in_user_slate], key=lambda x: x.order_index or 999)
        comp_deltas = sorted(
            [d for d in unit_deltas if not d.in_user_slate],
            key=lambda x: abs(x.cutoff_rank_shift) + x.displaced_applicants * 20,
            reverse=True,
        )[:12]
        selected_deltas = slate_deltas + comp_deltas

        # Extract top spillover cascade edges
        edge_candidates: list[tuple[float, int, int]] = []
        for a in range(m_units):
            for b in range(m_units):
                if a == b:
                    continue
                cnt = float(spillover_avg[a, b])
                if cnt >= 1.5:
                    edge_candidates.append((cnt, a, b))
        edge_candidates.sort(key=lambda x: x[0], reverse=True)

        spillover_edges: list[SpilloverEdge] = []
        for cnt, a, b in edge_candidates[:8]:
            ua = ordered_pool[a]
            ub = ordered_pool[b]
            to_shift = delta_by_idx[b].cutoff_rank_shift
            mech = (
                f"{ua.institution_name}{ua.unit_code}组受冲击挤出约 {int(round(cnt))} 人，"
                f"经平行志愿顺延流入 {ub.institution_name}{ub.unit_code}组"
                + (f"（拉高投档门槛 {abs(to_shift)} 名）" if to_shift < -50 else "")
            )
            spillover_edges.append(
                SpilloverEdge(
                    from_unit_id=ua.unit_id,
                    from_label=f"{ua.institution_name}{ua.unit_code}组",
                    to_unit_id=ub.unit_id,
                    to_label=f"{ub.institution_name}{ub.unit_code}组",
                    displaced_count=int(round(cnt)),
                    to_cutoff_shift=to_shift,
                    mechanism=mech,
                )
            )

        base_overall = base_any_hits / float(n_rounds)
        shock_overall = shock_any_hits / float(n_rounds)
        base_slip = 1.0 - base_overall
        shock_slip = 1.0 - shock_overall

        vulnerable = min(
            slate_deltas,
            key=lambda d: (d.prob_delta, d.cutoff_rank_shift),
            default=None,
        )

        slate_impact = SlateImpactSummary(
            baseline_overall_admit_prob=round(base_overall, 4),
            shocked_overall_admit_prob=round(shock_overall, 4),
            baseline_slip_risk_rate=round(base_slip, 4),
            shocked_slip_risk_rate=round(shock_slip, 4),
            slip_risk_delta=round(shock_slip - base_slip, 4),
            baseline_expected_order=round(sum(base_orders) / len(base_orders), 2) if base_orders else None,
            shocked_expected_order=round(sum(shock_orders) / len(shock_orders), 2) if shock_orders else None,
            most_vulnerable_unit_id=vulnerable.unit_id if vulnerable else None,
            most_vulnerable_label=f"{vulnerable.institution_name}{vulnerable.unit_code}组" if vulnerable else "",
            critical_trigger_count=int(np.sum(shock_mask)),
            triggered_only_on_critical=only_critical_triggers,
        )

        trajectory: list[TimestepSnapshot] = []
        prev_p50_t: np.ndarray | None = None
        for t in range(1, n_timesteps + 1):
            if t == 1:
                phase_t: Literal["initial_shock", "crowding_adaptation", "deadline_panic"] = "initial_shock"
            elif t == n_timesteps and n_timesteps >= 3 and enable_deadline_panic:
                phase_t = "deadline_panic"
            else:
                phase_t = "crowding_adaptation"

            p50_t = np.percentile(shock_t_rounds[t - 1], 50, axis=0)
            base_p50_t = np.percentile(base_t_rounds[t - 1], 50, axis=0)
            if n_timesteps == 1:
                linf_delta = 0.0
            elif t == 1:
                linf_delta = float(np.max(np.abs(p50_t - base_p50_t)))
            else:
                assert prev_p50_t is not None
                linf_delta = float(np.max(np.abs(p50_t - prev_p50_t)))
            prev_p50_t = p50_t

            mean_shift_t = float(np.mean(p50_t - base_p50_t))
            slip_t = 1.0 - (float(shock_any_hits_t[t - 1]) / float(n_rounds))
            dr_mean = np.mean(demand_ratio_t_rounds[t - 1], axis=0)
            top_indices = sorted(range(m_units), key=lambda j: (-float(dr_mean[j]), j))[:5]
            top_crowded = [
                {
                    "unit_id": ordered_pool[j].unit_id,
                    "label": f"{ordered_pool[j].institution_name}{ordered_pool[j].unit_code}组",
                    "demand_ratio": round(float(dr_mean[j]), 3),
                    "cutoff_p50": int(round(float(p50_t[j]))),
                    "shift_vs_base": int(round(float(p50_t[j] - base_p50_t[j]))),
                }
                for j in top_indices
            ]
            trajectory.append(
                TimestepSnapshot(
                    timestep=t,
                    phase=phase_t,
                    cutoff_l_inf_delta=round(linf_delta, 2),
                    mean_cutoff_shift=round(mean_shift_t, 2),
                    slip_risk_t=round(slip_t, 4),
                    top_crowded_units=top_crowded,
                )
            )

        final_l_inf = round(float(trajectory[-1].cutoff_l_inf_delta), 2) if trajectory else 0.0
        conv_thresh = max(150.0, 0.015 * band_width)
        converged = True if n_timesteps == 1 else bool(final_l_inf <= conv_thresh)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return MarketSimulationResult(
            simulation_id=f"sim_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            n_applicants=n_applicants,
            n_rounds=n_rounds,
            n_timesteps=n_timesteps,
            equilibrium_damping=round(eta, 4),
            converged=converged,
            final_cutoff_l_inf_delta=final_l_inf,
            local_rank_min=local_rank_min,
            local_rank_max=local_rank_max,
            competing_units_count=m_units,
            event=event,
            persona_reactions=reactions,
            slate_impact=slate_impact,
            unit_deltas=selected_deltas,
            spillover_edges=spillover_edges,
            trajectory=trajectory,
            elapsed_ms=elapsed_ms,
            llm_mode=llm_mode,
            claim_boundary=(
                f"本沙盘仅基于考生局部同分段（{local_rank_min}–{local_rank_max} 名，{n_applicants} 名参数化数字考生 × "
                f"{m_units} 个竞争专业组"
                + (f"，{n_timesteps} 轮阻尼虚拟对弈均衡迭代 η={eta:.2f}" if n_timesteps >= 2 else "")
                + "）执行平行志愿集中撮合反事实压力测试，用于识别拥挤反弹与跨组溢出踩踏链条，不构成官方未来投档线预测保证。"
            ),
        )

    def interview_persona(
        self,
        *,
        sim_result: MarketSimulationResult,
        persona_id: str,
        question: str,
        model_client: ModelClient | None = None,
        use_llm: bool = False,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> PersonaInterviewResult:
        persona = next((p for p in sim_result.persona_reactions if p.persona_id == persona_id), None)
        if persona is None:
            persona = sim_result.persona_reactions[0]

        hardest = sorted(sim_result.unit_deltas, key=lambda d: d.cutoff_rank_shift)[:3]
        ref_ids = [d.unit_id for d in hardest]
        hardest_str = "；".join(
            f"{d.institution_name}{d.unit_code}组（{d.baseline_cutoff_p50}→{d.shocked_cutoff_p50}名，变化 {d.cutoff_rank_shift:+d}）"
            for d in hardest
        )
        edge_str = (
            sim_result.spillover_edges[0].mechanism
            if sim_result.spillover_edges
            else "本次冲击下未观察到跨组大规模集中挤出。"
        )
        imp = sim_result.slate_impact
        impact_str = (
            f"方案总体录取率 {imp.baseline_overall_admit_prob:.1%}→{imp.shocked_overall_admit_prob:.1%}，"
            f"滑档风险变化 {imp.slip_risk_delta:+.1%}，最脆弱单元为 {imp.most_vulnerable_label or '无'}"
        )
        beh_summary = (
            f"立场={persona.stance} | 拥挤偏好偏移={persona.crowding_shift:+.2f} | "
            f"安全冗余偏移={persona.safety_buffer_shift:+.2f}"
        )

        mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
        answer = (
            f"【{persona.name}视角回应】针对你的问题「{question}」：\n"
            f"在「{sim_result.event.title}」冲击下，我们这一类群体（占同分段约 {persona.population_share:.0%}）"
            f"的核心反应是：{persona.rationale}（拥挤度修正 {persona.crowding_shift:+.2f}，保底冗余 {persona.safety_buffer_shift:+.2f}）。\n"
            f"从本轮 {sim_result.n_applicants} 人并行撮合的结果看，门槛收紧最明显的是：{hardest_str or '暂无显著漂移'}。\n"
            f"方案影响上：{impact_str}。\n"
            f"传导链上：{edge_str}"
        )

        if use_llm and model_client is not None:
            effort = "low" if reasoning_mode == "deep" else "none"
            resp = model_client.complete_json(
                prompt=(
                    f"你正在扮演高招沙盘中的群体代表「{persona.name}（{persona.archetype}）」。\n"
                    f"事件：{sim_result.event.title}（{sim_result.event.description}）\n"
                    f"你的行为参数：{beh_summary}\n"
                    f"你的决策动机：{persona.rationale}\n"
                    f"撮合事实结果：{hardest_str}；{edge_str}\n"
                    f"志愿方案整体冲击：{json.dumps(imp.model_dump(mode='json'), ensure_ascii=False)}\n"
                    f"用户追问：{question}\n"
                    "请输出 JSON：{\"answer\": \"第一人称中文回答，严禁编造上述事实之外的分数线或组内专业精确概率\"}"
                ),
                system="你是沙盘内群体代表，只能引用给定撮合结果中的校组与位次数据进行第一人称回应。",
                schema_name="persona_interview_answer",
                temperature=0.2,
                reasoning_effort=effort,
            )
            if resp.mode == "llm" and isinstance(resp.parsed, dict) and resp.parsed.get("answer"):
                cand_answer = str(resp.parsed["answer"]).strip()
                if cand_answer and not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(cand_answer):
                    answer = cand_answer
                    mode = "llm"
                else:
                    mode = "fallback"
            else:
                mode = "fallback"

        return PersonaInterviewResult(
            persona_id=persona.persona_id,
            persona_name=persona.name,
            question=question,
            answer=answer,
            referenced_unit_ids=ref_ids,
            behavioral_summary=beh_summary,
            mode=mode,
        )

    def cross_examine_personas(
        self,
        *,
        sim_result: MarketSimulationResult,
        question: str,
        persona_ids: list[str] | None = None,
        model_client: ModelClient | None = None,
        use_llm: bool = False,
        reasoning_mode: Literal["fast", "deep"] = "fast",
    ) -> PersonaCrossExamResult:
        reactions = list(sim_result.persona_reactions)
        by_pid = {p.persona_id: p for p in reactions}

        selected: list[PersonaReaction] = []
        if persona_ids:
            for pid in persona_ids:
                p = by_pid.get(pid)
                if p is not None and p not in selected:
                    selected.append(p)
                    if len(selected) >= 4:
                        break
            if len(selected) < 2:
                for p in reactions:
                    if p not in selected:
                        selected.append(p)
                        if len(selected) >= 2:
                            break
        else:
            # Auto-pick 2-4 personas representing opposing stances
            surging = sorted(
                [p for p in reactions if p.stance == "surge_in"],
                key=lambda x: abs(x.crowding_shift),
                reverse=True,
            )
            fleeing = sorted(
                [p for p in reactions if p.stance == "flee_out"],
                key=lambda x: abs(x.crowding_shift),
                reverse=True,
            )
            hedging = sorted(
                [p for p in reactions if p.stance in ("hedge_conservative", "stay_neutral")],
                key=lambda x: abs(x.safety_buffer_shift) + abs(x.crowding_shift),
                reverse=True,
            )
            for bucket in (surging[:2], fleeing[:1], hedging[:1]):
                for p in bucket:
                    if p not in selected and len(selected) < 4:
                        selected.append(p)
            if len(selected) < 2:
                for p in reactions:
                    if p not in selected:
                        selected.append(p)
                        if len(selected) >= min(3, len(reactions)):
                            break

        valid_unit_ids = {d.unit_id for d in sim_result.unit_deltas}
        imp = sim_result.slate_impact
        vuln_candidates: list[str] = []
        if imp.most_vulnerable_unit_id and imp.most_vulnerable_unit_id in valid_unit_ids:
            vuln_candidates.append(imp.most_vulnerable_unit_id)
        for d in sorted(
            [x for x in sim_result.unit_deltas if x.in_user_slate and (x.prob_delta < -0.01 or x.cutoff_rank_shift < -50)],
            key=lambda x: (x.prob_delta, x.cutoff_rank_shift),
        ):
            if d.unit_id not in vuln_candidates:
                vuln_candidates.append(d.unit_id)
        if not vuln_candidates:
            for d in sorted(sim_result.unit_deltas, key=lambda x: x.cutoff_rank_shift)[:2]:
                if d.unit_id not in vuln_candidates:
                    vuln_candidates.append(d.unit_id)
        vuln_unit_ids = vuln_candidates[:4]

        hardest = sorted(sim_result.unit_deltas, key=lambda d: d.cutoff_rank_shift)[:3]
        hardest_ids = [d.unit_id for d in hardest if d.unit_id in valid_unit_ids]
        top_hard = hardest[0] if hardest else None
        top_edge = sim_result.spillover_edges[0] if sim_result.spillover_edges else None

        surge_peer = next((p for p in selected if p.stance == "surge_in"), None)
        flee_peer = next((p for p in selected if p.stance in ("flee_out", "hedge_conservative")), None)

        det_entries: list[PersonaCrossExamEntry] = []
        for p in selected:
            beh_sum = (
                f"立场={p.stance} | 拥挤偏好偏移={p.crowding_shift:+.2f} | "
                f"安全冗余偏移={p.safety_buffer_shift:+.2f}"
            )
            refs = list(dict.fromkeys([uid for uid in (vuln_unit_ids[:2] + hardest_ids[:2]) if uid in valid_unit_ids]))[:3]
            counter_target = ""
            if p.stance == "surge_in":
                counter_target = flee_peer.name if flee_peer else ""
                unit_note = (
                    f"{top_hard.institution_name}{top_hard.unit_code}组（{top_hard.baseline_cutoff_p50}→{top_hard.shocked_cutoff_p50}名）"
                    if top_hard
                    else "目标冲击组"
                )
                arg = (
                    f"围绕「{question}」，我方({p.name})倾向于{p.rationale}，"
                    f"即使{unit_note}门槛收紧，同分段从众与冲刺窗口仍推高前序志愿需求。"
                )
            elif p.stance == "flee_out":
                counter_target = surge_peer.name if surge_peer else ""
                edge_note = top_edge.mechanism if top_edge else "拥挤踩踏与名额挤压已明显放大滑档尾部风险"
                arg = (
                    f"反驳{counter_target or '盲目冲刺派'}：针对「{question}」，{p.rationale}；"
                    f"本轮撮合显示{edge_note}，盲目追高反而触发挤出踩踏。"
                )
            else:
                counter_target = surge_peer.name if surge_peer else ""
                arg = (
                    f"针对「{question}」，我方({p.name})选择{p.rationale}；"
                    f"组合滑档率由 {imp.baseline_slip_risk_rate:.1%} 变为 {imp.shocked_slip_risk_rate:.1%}（{imp.slip_risk_delta:+.1%}），"
                    f"须重点护住 {imp.most_vulnerable_label or '中后段保底组'}。"
                )
            det_entries.append(
                PersonaCrossExamEntry(
                    persona_id=p.persona_id,
                    persona_name=p.name,
                    archetype=p.archetype,
                    stance=p.stance,
                    argument=arg,
                    counterpoint_to=counter_target,
                    referenced_unit_ids=refs,
                    behavioral_summary=beh_sum,
                    mode="deterministic",
                )
            )

        surge_cnt = sum(1 for p in selected if p.stance == "surge_in")
        def_cnt = sum(1 for p in selected if p.stance in ("flee_out", "hedge_conservative"))
        det_divergence = (
            f"共 {len(selected)} 类群体围绕「{question}」完成对质：{surge_cnt} 派看多涌入、{def_cnt} 派撤出或加厚保底；"
            f"在 {sim_result.n_applicants} 人撮合下，方案整体滑档率变化 {imp.slip_risk_delta:+.1%}，"
            f"重点脆弱点为 {imp.most_vulnerable_label or '暂无'}。"
        )

        mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
        final_entries = det_entries
        final_divergence = det_divergence
        final_vuln = vuln_unit_ids

        if use_llm and model_client is not None and det_entries:
            effort = "low" if reasoning_mode == "deep" else "none"
            deltas_ctx = [
                {
                    "unit_id": d.unit_id,
                    "label": f"{d.institution_name}{d.unit_code}组",
                    "in_user_slate": d.in_user_slate,
                    "baseline_cutoff_p50": d.baseline_cutoff_p50,
                    "shocked_cutoff_p50": d.shocked_cutoff_p50,
                    "cutoff_rank_shift": d.cutoff_rank_shift,
                    "prob_delta": d.prob_delta,
                    "displaced_applicants": d.displaced_applicants,
                }
                for d in sim_result.unit_deltas[:10]
            ]
            edges_ctx = [e.model_dump(mode="json") for e in sim_result.spillover_edges[:5]]
            personas_ctx = [
                {
                    "persona_id": p.persona_id,
                    "name": p.name,
                    "archetype": p.archetype,
                    "stance": p.stance,
                    "crowding_shift": p.crowding_shift,
                    "safety_buffer_shift": p.safety_buffer_shift,
                    "rationale": p.rationale,
                }
                for p in selected
            ]
            resp = model_client.complete_json(
                prompt=json.dumps(
                    {
                        "question": question,
                        "event": sim_result.event.model_dump(mode="json"),
                        "slate_impact": imp.model_dump(mode="json"),
                        "selected_personas": personas_ctx,
                        "unit_deltas": deltas_ctx,
                        "spillover_edges": edges_ctx,
                    },
                    ensure_ascii=False,
                ),
                system=(
                    "你是高招多群体博弈对质主持人。请严格依据给定撮合数据生成对立群体的正面交锋论点与分歧总结，"
                    "输出 JSON：{\"entries\": [{\"persona_id\": str, \"argument\": str, \"counterpoint_to\": str, "
                    "\"referenced_unit_ids\": [str]}], \"divergence_summary\": str, \"vulnerable_unit_ids\": [str]}。"
                    "严禁编造 unit_id 或分数线，严禁输出进组后精确百分比概率。"
                ),
                schema_name="persona_cross_exam_v1",
                temperature=0.2,
                reasoning_effort=effort,
            )
            if resp.mode == "llm" and isinstance(resp.parsed, dict):
                raw_entries = resp.parsed.get("entries")
                by_entry_id = (
                    {
                        str(item.get("persona_id") or ""): item
                        for item in raw_entries
                        if isinstance(item, dict)
                    }
                    if isinstance(raw_entries, list)
                    else {}
                )
                updated_entries: list[PersonaCrossExamEntry] = []
                llm_entry_hits = 0
                for de in det_entries:
                    ov = by_entry_id.get(de.persona_id)
                    if ov:
                        arg_txt = str(ov.get("argument") or "").strip()
                        cp_txt = str(ov.get("counterpoint_to") or de.counterpoint_to).strip()[:60]
                        raw_refs = ov.get("referenced_unit_ids")
                        filtered_refs = (
                            [str(u).strip() for u in raw_refs if str(u).strip() in valid_unit_ids]
                            if isinstance(raw_refs, list)
                            else []
                        )
                        if (
                            arg_txt
                            and not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(arg_txt)
                            and not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(cp_txt)
                        ):
                            llm_entry_hits += 1
                            updated_entries.append(
                                de.model_copy(
                                    update={
                                        "argument": arg_txt[:320],
                                        "counterpoint_to": cp_txt,
                                        "referenced_unit_ids": filtered_refs or de.referenced_unit_ids,
                                        "mode": "llm",
                                    }
                                )
                            )
                            continue
                    updated_entries.append(de.model_copy(update={"mode": "fallback"}))

                if llm_entry_hits > 0:
                    mode = "llm"
                    final_entries = updated_entries
                    cand_div = str(resp.parsed.get("divergence_summary") or "").strip()
                    if cand_div and not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(cand_div):
                        final_divergence = cand_div[:360]
                    raw_vuln = resp.parsed.get("vulnerable_unit_ids")
                    if isinstance(raw_vuln, list):
                        filtered_vuln = [str(u).strip() for u in raw_vuln if str(u).strip() in valid_unit_ids]
                        if filtered_vuln:
                            final_vuln = list(dict.fromkeys(filtered_vuln))[:4]
                else:
                    mode = "fallback"
                    final_entries = [de.model_copy(update={"mode": "fallback"}) for de in det_entries]
            else:
                mode = "fallback"
                final_entries = [de.model_copy(update={"mode": "fallback"}) for de in det_entries]

        return PersonaCrossExamResult(
            simulation_id=sim_result.simulation_id,
            question=question,
            entries=final_entries,
            divergence_summary=final_divergence,
            vulnerable_unit_ids=final_vuln,
            mode=mode,
        )
