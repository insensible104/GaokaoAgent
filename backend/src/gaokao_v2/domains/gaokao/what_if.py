"""Non-mutating Counterfactual What-If Engine (NL + structured patch) for GaokaoAgent v2."""

from __future__ import annotations

import inspect
import re
import time
import uuid
from typing import Any, Literal

from pydantic import ValidationError

from gaokao_v2.core.agents import ArtifactGroundingVerifier
from gaokao_v2.core.protocols import ModelClient, ProvinceAdapter
from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ChoiceDiffEntry,
    ConcessionProfile,
    MetricDelta,
    PortfolioSimulationMetrics,
    QuantSlateResult,
    RankedChoice,
    RunState,
    WhatIfPatch,
    WhatIfResult,
    utc_now_iso,
)
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine

_KNOWN_CITIES: tuple[str, ...] = (
    "广州",
    "深圳",
    "珠海",
    "盘锦",
    "成都",
    "重庆",
    "北京",
    "上海",
    "杭州",
    "南京",
    "武汉",
    "西安",
    "哈尔滨",
    "大连",
    "威海",
    "厦门",
    "汕头",
    "佛山",
    "东莞",
    "长沙",
    "合肥",
    "天津",
    "苏州",
    "青岛",
    "济南",
    "沈阳",
    "长春",
    "福州",
    "昆明",
    "贵阳",
    "南宁",
    "海口",
    "兰州",
    "乌鲁木齐",
    "呼和浩特",
    "太原",
    "石家庄",
    "郑州",
    "南昌",
    "湛江",
    "惠州",
    "肇庆",
    "宁波",
    "温州",
    "无锡",
    "常州",
    "徐州",
    "扬州",
    "桂林",
    "绵阳",
    "湘潭",
    "烟台",
    "保定",
    "秦皇岛",
    "宣城",
    "海拉尔",
    "海南",
)

_SCORE_DELTA_POS_RE = re.compile(
    r"(?:多考|多拿|加了?|上浮|(?:提高|上涨?|高出?)(?!到|至|为))\s*(\d{1,3})\s*分"
)
_SCORE_DELTA_NEG_RE = re.compile(
    r"(?:少考|少拿|扣了?|下浮|(?:降低?|下跌?|减少?|减|低了?)(?!到|至|为))\s*(\d{1,3})\s*分"
)
_SCORE_ABS_RE = re.compile(
    r"(?:分数|总分|考到|考了|提高到|提升到|提高至|提升至|涨到|涨至|降到|降至|设为|改为|变成|调整为|调整到|按)\s*(\d{3})\s*分"
)
_SCORE_BARE_RE = re.compile(r"(?<![+-])\b(\d{3})\s*分")

_RANK_DELTA_BETTER_RE = re.compile(
    r"(?:位次|排位|排名)(?:提前|前移|上升|(?:提高|升)(?!到|至|为))\s*(\d{1,5})\s*名?"
)
_RANK_DELTA_WORSE_RE = re.compile(
    r"(?:位次|排位|排名)(?:后退|延后|掉|(?:下降|降)(?!到|至|为))\s*(\d{1,5})\s*名?"
)
_RANK_ABS_RE = re.compile(
    r"(?:位次|排位|排名)(?:提高|提升|前移|提前|降低|下降|调整|变|改|设|到|至|为|在|:|：|\s){0,4}(\d{1,6})\s*名?"
)

_CLEAR_TUITION_RE = re.compile(
    r"(?:不限学费|不限制学费|放开学费|取消学费上限|预算不限|学费不限|不设学费上限)"
)
_TUITION_DELTA_WAN_RE = re.compile(
    r"(?:预算|学费)(?:[+＋]|(?:多|增加|上调|放宽|提高)了?)\s*(\d+(?:\.\d+)?)\s*万(?:元)?(?:/年|每年)?"
)
_TUITION_WAN_RE = re.compile(
    r"(?:预算|学费)(?:上限|标准|门槛|线|放宽|提升|提高|降低|降|升|调整|调|控制|设|改|不?超过|不?高于|到|至|为|在|:|：|\s){0,8}(\d+(?:\.\d+)?)\s*万(?:元)?(?:/年|每年)?"
)
_TUITION_YUAN_RE = re.compile(
    r"(?:预算|学费)(?:上限|标准|门槛|线|放宽|提升|提高|降低|降|升|调整|调|控制|设|改|不?超过|不?高于|到|至|为|在|:|：|\s){0,8}(\d{4,6})\s*元(?:/年|每年)?"
)

_REMOTE_NO_RE = re.compile(r"(?:不接受|不去|排除|拒绝|取消|不考虑|不报)异地(?:校区)?")
_REMOTE_YES_RE = re.compile(r"(?:接受|允许|可去|可以去|不排斥|同意|开放)异地(?:校区)?")
_SINO_NO_RE = re.compile(r"(?:不接受|不去|排除|拒绝|取消|不考虑|不报)中外合作(?:办学)?")
_SINO_YES_RE = re.compile(r"(?:接受|允许|可报|可以报|不排斥|同意|开放)中外合作(?:办学)?")

_MAX_CHOICES_RE = re.compile(
    r"(?<!第)(?:志愿(?:数|数量|席位)?|填报|扩充到|扩展到|扩容到|扩至|改成|改为|设为|增加到|增至|调整到|调整为)?\s*(\d{1,2})\s*(?:个志愿|个专业组|个招生单元|志愿席|席位|席)"
)
_UNIT_ID_RE = re.compile(r"\b([A-Z]{2}-\d{3,6}-\d{2,4})\b")
_ORDINAL_DROP_RE = re.compile(r"(?:去掉|删除|删掉|排除|取消|不要)\s*第\s*(\d{1,2})\s*(?:志愿|个|席)")
_DROP_CLAUSE_RE = re.compile(r"(?:去掉|删除|删掉|排除|取消|不要|不去|避开|不考虑|不报|屏蔽)([^，。；,.;\n]{1,36})")
_ALLOW_CITY_CLAUSE_RE = re.compile(r"(?:接受|允许|放开|不再避开|解除|可去)([^，。；,.;\n]{1,24})")
_ADD_MAJOR_RE = re.compile(r"(?:加上|增加偏好|想学|偏好|添加)(?:专业)?[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9]{2,16})")
_EXCL_MAJOR_RE = re.compile(r"(?:排除专业|不想学|不学|避开专业)[:：]?\s*([\u4e00-\u9fa5A-Za-z0-9]{2,16})")
_MIN_SAFE_RE = re.compile(r"保底(?:至少|不少于|加到|增至)?\s*(\d{1,2})\s*(?:个|席)")
_MAX_SECTOR_RE = re.compile(r"同(?:学科)?板块最多\s*(\d{1,2})\s*(?:个|席)?")


def _extract_profile_summary(profile: ConcessionProfile) -> dict[str, Any]:
    return {
        "province": profile.province,
        "subject_group": profile.subject_group,
        "score": profile.score,
        "rank": profile.rank,
        "target_year": profile.target_year,
        "max_annual_tuition": profile.max_annual_tuition,
        "accept_remote_campus": profile.accept_remote_campus,
        "accept_sino_foreign": profile.accept_sino_foreign,
        "school_vs_major_priority": profile.school_vs_major_priority,
        "risk_tolerance": profile.risk_tolerance,
        "max_choices": profile.max_choices,
        "preferred_majors": list(profile.preferred_majors),
        "excluded_majors": list(profile.excluded_majors),
        "excluded_cities": list(profile.excluded_cities),
    }


def _parse_what_if_regex(question: str, state: RunState | None = None) -> WhatIfPatch:
    text = (question or "").strip()
    if not text:
        return WhatIfPatch()

    updates: dict[str, Any] = {}

    # 1. Score delta & absolute score
    m_pos = _SCORE_DELTA_POS_RE.search(text)
    m_neg = _SCORE_DELTA_NEG_RE.search(text)
    if m_pos:
        val = int(m_pos.group(1))
        if 1 <= val <= 100:
            updates["score_delta"] = val
    elif m_neg:
        val = int(m_neg.group(1))
        if 1 <= val <= 100:
            updates["score_delta"] = -val
    else:
        m_abs_sc = _SCORE_ABS_RE.search(text)
        if m_abs_sc:
            val = int(m_abs_sc.group(1))
            if 100 <= val <= 750:
                updates["score"] = val
        else:
            m_bare_sc = _SCORE_BARE_RE.search(text)
            if m_bare_sc:
                val = int(m_bare_sc.group(1))
                if 100 <= val <= 750:
                    updates["score"] = val

    # 2. Rank delta & absolute rank
    m_rk_better = _RANK_DELTA_BETTER_RE.search(text)
    m_rk_worse = _RANK_DELTA_WORSE_RE.search(text)
    if m_rk_better:
        val = int(m_rk_better.group(1))
        if 1 <= val <= 100000:
            updates["rank_delta"] = -val
    elif m_rk_worse:
        val = int(m_rk_worse.group(1))
        if 1 <= val <= 100000:
            updates["rank_delta"] = val
    else:
        m_rk_abs = _RANK_ABS_RE.search(text)
        if m_rk_abs:
            val = int(m_rk_abs.group(1))
            if val >= 1:
                updates["rank"] = val

    # 3. Tuition cap
    if _CLEAR_TUITION_RE.search(text):
        updates["clear_tuition_cap"] = True
    else:
        m_td = _TUITION_DELTA_WAN_RE.search(text)
        if m_td:
            delta_yuan = int(round(float(m_td.group(1)) * 10000))
            base_cap = (
                state.profile.max_annual_tuition
                if state is not None and state.profile is not None and state.profile.max_annual_tuition is not None
                else 45000
            )
            updates["max_annual_tuition"] = max(2000, base_cap + delta_yuan)
        else:
            m_tw = _TUITION_WAN_RE.search(text)
            if m_tw:
                updates["max_annual_tuition"] = int(round(float(m_tw.group(1)) * 10000))
            else:
                m_ty = _TUITION_YUAN_RE.search(text)
                if m_ty:
                    updates["max_annual_tuition"] = int(m_ty.group(1))

    # 4. Remote campus & Sino-foreign
    if _REMOTE_NO_RE.search(text):
        updates["accept_remote_campus"] = False
    elif _REMOTE_YES_RE.search(text):
        updates["accept_remote_campus"] = True

    if _SINO_NO_RE.search(text):
        updates["accept_sino_foreign"] = False
    elif _SINO_YES_RE.search(text):
        updates["accept_sino_foreign"] = True

    # 5. Priority & risk tolerance
    if any(k in text for k in ("院校优先", "学校优先", "保学校", "偏院校")):
        updates["school_vs_major_priority"] = "school_first"
    elif any(k in text for k in ("专业优先", "保专业", "偏专业")):
        updates["school_vs_major_priority"] = "major_first"
    elif any(k in text for k in ("校专均衡", "均衡优先")):
        updates["school_vs_major_priority"] = "balanced"

    if any(k in text for k in ("更保守", "保守一点", "求稳", "保守型", "稳妥一点", "降低风险")):
        updates["risk_tolerance"] = "conservative"
    elif any(k in text for k in ("更激进", "激进一点", "激进型", "多冲一下")):
        updates["risk_tolerance"] = "aggressive"
    elif "风险均衡" in text:
        updates["risk_tolerance"] = "balanced"

    # 6. Slot count (max_choices)
    m_mc = _MAX_CHOICES_RE.search(text)
    if m_mc:
        n_choices = max(1, min(45, int(m_mc.group(1))))
        updates["max_choices"] = n_choices

    # 7. Safe anchors & sector cap
    m_ms = _MIN_SAFE_RE.search(text)
    if m_ms:
        updates["min_safe_anchors"] = max(1, min(12, int(m_ms.group(1))))
    m_sec = _MAX_SECTOR_RE.search(text)
    if m_sec:
        updates["max_per_sector"] = max(1, min(20, int(m_sec.group(1))))

    # 8. Unit exclusions, city exclusions, and major adjustments
    exclude_unit_ids: list[str] = []
    add_excluded_cities: list[str] = []
    remove_excluded_cities: list[str] = []
    add_preferred_majors: list[str] = []
    add_excluded_majors: list[str] = []

    choices = state.quant_result.choices if state is not None and state.quant_result is not None else []
    known_cities = set(_KNOWN_CITIES)
    for ch in choices:
        if ch.unit.city:
            known_cities.add(ch.unit.city)
    if state is not None and state.profile is not None:
        known_cities.update(c for c in state.profile.excluded_cities if c)

    for m_uid in _UNIT_ID_RE.finditer(text):
        uid = m_uid.group(1)
        if uid not in exclude_unit_ids:
            exclude_unit_ids.append(uid)

    for m_ord in _ORDINAL_DROP_RE.finditer(text):
        ord_idx = int(m_ord.group(1))
        matched_ch = next((c for c in choices if c.order_index == ord_idx), None)
        if matched_ch is not None and matched_ch.unit.unit_id not in exclude_unit_ids:
            exclude_unit_ids.append(matched_ch.unit.unit_id)

    for m_drop in _DROP_CLAUSE_RE.finditer(text):
        seg = m_drop.group(1).strip()
        if not seg or seg.startswith(("异地", "中外合作")):
            continue
        matched_city = False
        for city in sorted(known_cities, key=len, reverse=True):
            if city in seg:
                if city not in add_excluded_cities:
                    add_excluded_cities.append(city)
                matched_city = True
        for ch in choices:
            inst = ch.unit.institution_name
            base_inst = re.sub(r"[（(].*?[）)]", "", inst).strip()
            if (inst and inst in seg) or (len(base_inst) >= 2 and base_inst in seg):
                if ch.unit.unit_id not in exclude_unit_ids:
                    exclude_unit_ids.append(ch.unit.unit_id)
                matched_city = True
        if not matched_city and "校区" not in seg and "专业" not in seg and "大学" not in seg and "学院" not in seg:
            m_city_tok = re.match(r"^([\u4e00-\u9fa5]{2,4}?)市?(?:$|与|和|、)", seg)
            if m_city_tok:
                cand_city = m_city_tok.group(1)
                if cand_city not in ("志愿", "专业组", "单元", "学校", "院校", "学费", "高学费") and cand_city not in add_excluded_cities:
                    add_excluded_cities.append(cand_city)

    for m_allow in _ALLOW_CITY_CLAUSE_RE.finditer(text):
        seg = m_allow.group(1)
        for city in sorted(known_cities, key=len, reverse=True):
            if city in seg and city not in remove_excluded_cities:
                remove_excluded_cities.append(city)

    for m_add_maj in _ADD_MAJOR_RE.finditer(text):
        tok = m_add_maj.group(1).strip()
        if tok not in ("志愿", "专业", "名额", "学费", "异地") and tok not in add_preferred_majors:
            add_preferred_majors.append(tok)

    for m_ex_maj in _EXCL_MAJOR_RE.finditer(text):
        tok = m_ex_maj.group(1).strip()
        if tok not in ("志愿", "专业", "名额", "学费", "异地") and tok not in add_excluded_majors:
            add_excluded_majors.append(tok)

    if exclude_unit_ids:
        updates["exclude_unit_ids"] = exclude_unit_ids
    if add_excluded_cities:
        updates["add_excluded_cities"] = add_excluded_cities
    if remove_excluded_cities:
        updates["remove_excluded_cities"] = remove_excluded_cities
    if add_preferred_majors:
        updates["add_preferred_majors"] = add_preferred_majors
    if add_excluded_majors:
        updates["add_excluded_majors"] = add_excluded_majors

    try:
        return WhatIfPatch.model_validate(updates)
    except ValidationError:
        return WhatIfPatch()


def parse_what_if_patch(
    question: str = "",
    *,
    state: RunState | None = None,
    patch: WhatIfPatch | None = None,
    model_client: ModelClient | None = None,
    use_llm: bool = True,
    reasoning_mode: Literal["fast", "deep"] = "fast",
    known_unit_ids: set[str] | None = None,
) -> tuple[WhatIfPatch, Literal["structured", "llm", "deterministic_regex", "fallback"]]:
    if patch is not None:
        return patch, "structured"

    q_txt = (question or "").strip()
    if not q_txt:
        return WhatIfPatch(), "deterministic_regex"

    valid_unit_ids: set[str] = set(known_unit_ids or ())
    if state is not None and state.quant_result is not None:
        valid_unit_ids.update(c.unit.unit_id for c in state.quant_result.choices)

    llm_attempted = False
    if use_llm and model_client is not None:
        llm_attempted = True
        profile_info = _extract_profile_summary(state.profile) if (state and state.profile) else {}
        choices_info = [
            {
                "order": c.order_index,
                "unit_id": c.unit.unit_id,
                "institution_name": c.unit.institution_name,
                "unit_code": c.unit.unit_code,
                "city": c.unit.city,
                "strategy_band": c.strategy_band,
            }
            for c in (state.quant_result.choices[:20] if (state and state.quant_result) else [])
        ]
        effort = "none" if reasoning_mode == "fast" else "low"
        resp = model_client.complete_json(
            prompt=(
                f"当前考生画像：{profile_info}\n"
                f"当前候选志愿：{choices_info}\n"
                f"用户反事实推演问题：{q_txt}\n"
                "请将用户问题解析为 WhatIfPatch JSON（仅包含问题实际要求变动的字段），可用字段："
                "score, score_delta, rank, rank_delta, max_annual_tuition, clear_tuition_cap, "
                "accept_remote_campus, accept_sino_foreign, school_vs_major_priority('school_first'|'balanced'|'major_first'), "
                "risk_tolerance('conservative'|'balanced'|'aggressive'), max_choices(1-45), "
                "add_preferred_majors, remove_preferred_majors, add_excluded_majors, "
                "add_excluded_cities, remove_excluded_cities, exclude_unit_ids, "
                "min_safe_anchors, max_per_sector, macro_rho, sector_rho, risk_aversion_lambda。"
            ),
            system=(
                "你是高考志愿反事实推演参数解析器，只返回严格 JSON 对象。"
                "exclude_unit_ids 只能填写上述候选志愿中真实存在的 unit_id，禁止臆造未知 ID。"
            ),
            schema_name="what_if_patch_v1",
            temperature=0.0,
            reasoning_effort=effort,
        )
        if resp.mode == "llm" and isinstance(resp.parsed, dict):
            raw_dict = dict(resp.parsed)
            if "exclude_unit_ids" in raw_dict and isinstance(raw_dict["exclude_unit_ids"], list):
                cleaned_uids: list[str] = []
                for raw_uid in raw_dict["exclude_unit_ids"]:
                    uid_str = str(raw_uid).strip()
                    if not uid_str:
                        continue
                    if valid_unit_ids:
                        if uid_str in valid_unit_ids:
                            cleaned_uids.append(uid_str)
                    elif uid_str in q_txt:
                        cleaned_uids.append(uid_str)
                raw_dict["exclude_unit_ids"] = cleaned_uids
            try:
                allowed_fields = set(WhatIfPatch.model_fields.keys())
                filtered_dict = {k: v for k, v in raw_dict.items() if k in allowed_fields}
                parsed_patch = WhatIfPatch.model_validate(filtered_dict)
                if parsed_patch != WhatIfPatch():
                    return parsed_patch, "llm"
            except ValidationError:
                pass

    regex_patch = _parse_what_if_regex(q_txt, state=state)
    return regex_patch, ("fallback" if llm_attempted else "deterministic_regex")


def _apply_patch_to_profile(
    base_profile: ConcessionProfile,
    patch: WhatIfPatch,
    adapter: ProvinceAdapter,
    *,
    as_of: str,
) -> ConcessionProfile:
    prof = base_profile.model_copy(deep=True)
    if not prof.as_of:
        prof.as_of = as_of

    # Synchronize score <-> rank cleanly via adapter.normalize_profile
    if patch.rank is not None:
        prof.rank = max(1, int(patch.rank))
        prof.score = None
        prof = adapter.normalize_profile(prof)
    elif patch.rank_delta is not None:
        base_rank = prof.rank
        if base_rank is None and prof.score is not None and prof.subject_group:
            base_rank = adapter.score_to_rank(prof.subject_group, prof.score)
        if base_rank is not None:
            prof.rank = max(1, int(base_rank) + int(patch.rank_delta))
            prof.score = None
            prof = adapter.normalize_profile(prof)
    elif patch.score is not None:
        prev_rank = prof.rank
        prof.score = int(patch.score)
        prof.rank = None
        prof = adapter.normalize_profile(prof)
        if prof.rank is None:
            prof.rank = prev_rank
    elif patch.score_delta is not None:
        base_score = prof.score
        if base_score is None and prof.rank is not None and prof.subject_group:
            base_score = adapter.rank_to_score(prof.subject_group, prof.rank)
        if base_score is not None:
            prev_rank = prof.rank
            prof.score = max(0, int(base_score) + int(patch.score_delta))
            prof.rank = None
            prof = adapter.normalize_profile(prof)
            if prof.rank is None:
                prof.rank = prev_rank
    else:
        prof = adapter.normalize_profile(prof)

    if patch.clear_tuition_cap:
        prof.max_annual_tuition = None
    elif patch.max_annual_tuition is not None:
        prof.max_annual_tuition = int(patch.max_annual_tuition)

    if patch.accept_remote_campus is not None:
        prof.accept_remote_campus = patch.accept_remote_campus
    if patch.accept_sino_foreign is not None:
        prof.accept_sino_foreign = patch.accept_sino_foreign
    if patch.school_vs_major_priority is not None:
        prof.school_vs_major_priority = patch.school_vs_major_priority
    if patch.risk_tolerance is not None:
        prof.risk_tolerance = patch.risk_tolerance
    if patch.max_choices is not None:
        prof.max_choices = int(patch.max_choices)

    if patch.add_preferred_majors:
        prefs = list(prof.preferred_majors)
        for m in patch.add_preferred_majors:
            if m and m not in prefs:
                prefs.append(m)
        prof.preferred_majors = prefs
    if patch.remove_preferred_majors:
        rem = set(patch.remove_preferred_majors)
        prof.preferred_majors = [m for m in prof.preferred_majors if m not in rem]

    if patch.add_excluded_majors:
        excls = list(prof.excluded_majors)
        for m in patch.add_excluded_majors:
            if m and m not in excls:
                excls.append(m)
        prof.excluded_majors = excls

    if patch.add_excluded_cities:
        cities = list(prof.excluded_cities)
        for c in patch.add_excluded_cities:
            if c and c not in cities:
                cities.append(c)
        prof.excluded_cities = cities
    if patch.remove_excluded_cities:
        rem_c = set(patch.remove_excluded_cities)
        prof.excluded_cities = [c for c in prof.excluded_cities if c not in rem_c]

    return prof


def _evaluate_what_if_quant(
    *,
    quant_engine: Any,
    after_profile: ConcessionProfile,
    units: list[AdmissionUnit],
    admitted_evidence: list[Any],
    as_of: str,
    patch: WhatIfPatch,
) -> QuantSlateResult:
    engine = quant_engine
    if (
        patch.macro_rho is not None
        or patch.sector_rho is not None
        or patch.risk_aversion_lambda is not None
    ) and isinstance(quant_engine, QuantEngine):
        engine = QuantEngine(
            factors=list(quant_engine.factors),
            macro_rho=patch.macro_rho if patch.macro_rho is not None else quant_engine.macro_rho,
            sector_rho=patch.sector_rho if patch.sector_rho is not None else quant_engine.sector_rho,
            risk_aversion_lambda=(
                patch.risk_aversion_lambda
                if patch.risk_aversion_lambda is not None
                else quant_engine.risk_aversion_lambda
            ),
        )

    params = inspect.signature(engine.evaluate).parameters
    eval_units = list(units)
    kwargs: dict[str, Any] = {
        "profile": after_profile,
        "units": eval_units,
        "admitted_evidence": admitted_evidence,
        "as_of": as_of,
        "allow_provisional": True,
    }
    if "max_choices" in params:
        kwargs["max_choices"] = after_profile.max_choices
    if patch.exclude_unit_ids:
        if "excluded_unit_ids" in params:
            kwargs["excluded_unit_ids"] = set(patch.exclude_unit_ids)
        else:
            excl_set = set(patch.exclude_unit_ids)
            kwargs["units"] = [u for u in eval_units if u.unit_id not in excl_set]
    if patch.min_safe_anchors is not None and "min_safe_anchors" in params:
        kwargs["min_safe_anchors"] = patch.min_safe_anchors
    if patch.max_per_sector is not None and "max_per_sector" in params:
        kwargs["max_per_sector"] = patch.max_per_sector
    if patch.risk_aversion_lambda is not None and "risk_aversion_lambda" in params:
        kwargs["risk_aversion_lambda"] = patch.risk_aversion_lambda

    return engine.evaluate(**kwargs)


def _compute_metric_diffs(
    before_q: QuantSlateResult | None,
    after_q: QuantSlateResult,
) -> list[MetricDelta]:
    before_choices = before_q.choices if before_q else []
    after_choices = after_q.choices
    before_pm: PortfolioSimulationMetrics | None = before_q.portfolio_metrics if before_q else None
    after_pm: PortfolioSimulationMetrics | None = after_q.portfolio_metrics

    diffs: list[MetricDelta] = [
        MetricDelta(
            metric="choice_count",
            before=len(before_choices),
            after=len(after_choices),
            delta=len(after_choices) - len(before_choices),
        )
    ]
    float_metrics = (
        "overall_admission_prob",
        "slip_risk_rate",
        "cvar_90_downside_loss",
        "robust_portfolio_objective",
        "avg_rank_utilization",
        "regret_value",
    )
    for field in float_metrics:
        b_val = getattr(before_pm, field, None) if before_pm is not None else None
        a_val = getattr(after_pm, field, None) if after_pm is not None else None
        d_val: float | None = None
        if isinstance(b_val, (int, float)) and isinstance(a_val, (int, float)):
            d_val = round(float(a_val) - float(b_val), 4)
        diffs.append(MetricDelta(metric=field, before=b_val, after=a_val, delta=d_val))

    b_ord = before_pm.expected_admitted_order if before_pm is not None else None
    a_ord = after_pm.expected_admitted_order if after_pm is not None else None
    d_ord = (int(a_ord) - int(b_ord)) if (b_ord is not None and a_ord is not None) else None
    diffs.append(MetricDelta(metric="expected_admitted_order", before=b_ord, after=a_ord, delta=d_ord))
    return diffs


def _compute_choice_diffs(
    before_choices: list[RankedChoice],
    after_choices: list[RankedChoice],
) -> tuple[list[ChoiceDiffEntry], list[ChoiceDiffEntry], list[ChoiceDiffEntry]]:
    before_map = {c.unit.unit_id: c for c in before_choices}
    after_map = {c.unit.unit_id: c for c in after_choices}

    added: list[ChoiceDiffEntry] = []
    removed: list[ChoiceDiffEntry] = []
    moved: list[ChoiceDiffEntry] = []

    for ac in after_choices:
        uid = ac.unit.unit_id
        bc = before_map.get(uid)
        if bc is None:
            added.append(
                ChoiceDiffEntry(
                    unit_id=uid,
                    institution_name=ac.unit.institution_name,
                    unit_code=ac.unit.unit_code,
                    change_type="added",
                    after_order=ac.order_index,
                    after_band=ac.strategy_band,
                    after_prob=ac.group_admission_score,
                )
            )
        elif bc.order_index != ac.order_index or bc.strategy_band != ac.strategy_band:
            moved.append(
                ChoiceDiffEntry(
                    unit_id=uid,
                    institution_name=ac.unit.institution_name,
                    unit_code=ac.unit.unit_code,
                    change_type="moved",
                    before_order=bc.order_index,
                    after_order=ac.order_index,
                    order_delta=ac.order_index - bc.order_index,
                    before_band=bc.strategy_band,
                    after_band=ac.strategy_band,
                    before_prob=bc.group_admission_score,
                    after_prob=ac.group_admission_score,
                    prob_delta=round(ac.group_admission_score - bc.group_admission_score, 4),
                )
            )

    for bc in before_choices:
        uid = bc.unit.unit_id
        if uid not in after_map:
            removed.append(
                ChoiceDiffEntry(
                    unit_id=uid,
                    institution_name=bc.unit.institution_name,
                    unit_code=bc.unit.unit_code,
                    change_type="removed",
                    before_order=bc.order_index,
                    before_band=bc.strategy_band,
                    before_prob=bc.group_admission_score,
                )
            )

    return added, removed, moved


def _build_grounded_explanation(
    *,
    before_profile: ConcessionProfile,
    after_profile: ConcessionProfile,
    before_q: QuantSlateResult | None,
    after_q: QuantSlateResult,
    added_units: list[ChoiceDiffEntry],
    removed_units: list[ChoiceDiffEntry],
    moved_units: list[ChoiceDiffEntry],
    patch: WhatIfPatch,
) -> str:
    parts: list[str] = []
    change_notes: list[str] = []
    if before_profile.score != after_profile.score or before_profile.rank != after_profile.rank:
        change_notes.append(
            f"分数/位次由 {before_profile.score or '-'}分(第{before_profile.rank or '-'}名) "
            f"同步调整为 {after_profile.score or '-'}分(第{after_profile.rank or '-'}名)"
        )
    if before_profile.max_annual_tuition != after_profile.max_annual_tuition:
        cap_str = "不限" if after_profile.max_annual_tuition is None else f"{after_profile.max_annual_tuition}元/年"
        change_notes.append(f"学费上限更新为 {cap_str}")
    if before_profile.max_choices != after_profile.max_choices:
        change_notes.append(f"志愿席位上限调整为 {after_profile.max_choices} 席")
    if before_profile.excluded_cities != after_profile.excluded_cities:
        change_notes.append(f"回避城市更新为 {after_profile.excluded_cities or ['无']}")
    if before_profile.accept_remote_campus != after_profile.accept_remote_campus:
        change_notes.append(f"异地校区接受度更新为 {after_profile.accept_remote_campus}")
    if before_profile.accept_sino_foreign != after_profile.accept_sino_foreign:
        change_notes.append(f"中外合作接受度更新为 {after_profile.accept_sino_foreign}")
    if patch.exclude_unit_ids:
        change_notes.append(f"手动排除单元 {', '.join(patch.exclude_unit_ids)}")
    if not change_notes:
        change_notes.append("按给定反事实参数重新计算组合方案")

    parts.append("假设变动：" + "；".join(change_notes) + "。")

    if after_q.admission_tier == "BLOCKED":
        parts.append(
            f"推演结果触发硬拦截（BLOCKED）：{', '.join(after_q.blocked_reasons) or '无满足全部约束的候选单元'}。"
        )
    else:
        b_pm = before_q.portfolio_metrics if before_q else None
        a_pm = after_q.portfolio_metrics
        if b_pm and a_pm:
            parts.append(
                f"组合指标对比：总录取概率 {b_pm.overall_admission_prob:.1%} -> {a_pm.overall_admission_prob:.1%}，"
                f"滑档风险 {b_pm.slip_risk_rate:.1%} -> {a_pm.slip_risk_rate:.1%}，"
                f"CVaR90下行损失 {b_pm.cvar_90_downside_loss:.3f} -> {a_pm.cvar_90_downside_loss:.3f}，"
                f"入围志愿数 {len(before_q.choices if before_q else [])} -> {len(after_q.choices)}。"
            )
        else:
            parts.append(f"重算后共生成 {len(after_q.choices)} 席候选志愿（数据状态 {after_q.admission_tier}）。")

        diff_bits: list[str] = []
        if added_units:
            top_add = "、".join(f"{u.institution_name}{u.unit_code}(#{u.after_order})" for u in added_units[:3])
            diff_bits.append(f"新增 {len(added_units)} 席（{top_add}）")
        if removed_units:
            top_rem = "、".join(f"{u.institution_name}{u.unit_code}" for u in removed_units[:3])
            diff_bits.append(f"移出 {len(removed_units)} 席（{top_rem}）")
        if moved_units:
            top_mov = "、".join(
                f"{u.institution_name}{u.unit_code}({u.before_order}->{u.after_order})"
                for u in moved_units[:3]
            )
            diff_bits.append(f"位序调整 {len(moved_units)} 席（{top_mov}）")
        if diff_bits:
            parts.append("志愿表结构变化：" + "；".join(diff_bits) + "。")
        else:
            parts.append("志愿表入选单元与排序位置未发生变化。")

    explanation = "".join(parts)
    if ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(explanation):
        explanation = "反事实推演已完成，请直接核对指标与志愿变更明细。"
    return explanation


def run_what_if(
    *,
    state: RunState,
    adapter: ProvinceAdapter,
    quant_engine: Any,
    question: str | None = None,
    patch: WhatIfPatch | None = None,
    model_client: ModelClient | None = None,
    use_llm: bool = True,
    reasoning_mode: Literal["fast", "deep"] = "fast",
) -> WhatIfResult:
    """Strictly non-mutating counterfactual re-evaluation on in-memory copies of RunState."""
    t0 = time.perf_counter()
    if state.profile is None:
        raise ValueError("RunState has no profile for what-if simulation")

    base_profile = adapter.normalize_profile(state.profile.model_copy(deep=True))
    as_of = (
        state.quant_result.as_of
        if state.quant_result is not None and state.quant_result.as_of
        else (base_profile.as_of or utc_now_iso())
    )

    applied_patch, parse_mode = parse_what_if_patch(
        question or "",
        state=state,
        patch=patch,
        model_client=model_client,
        use_llm=use_llm,
        reasoning_mode=reasoning_mode,
    )

    after_profile = _apply_patch_to_profile(base_profile, applied_patch, adapter, as_of=as_of)
    recalled_units = adapter.recall_units(after_profile, as_of=as_of, allow_provisional=True)
    admitted_cards = [c.model_copy(deep=True) for c in state.evidence_cards if c.status == "admitted"]

    after_q = _evaluate_what_if_quant(
        quant_engine=quant_engine,
        after_profile=after_profile,
        units=recalled_units,
        admitted_evidence=admitted_cards,
        as_of=as_of,
        patch=applied_patch,
    )

    before_q = state.quant_result
    before_choices = before_q.choices if before_q else []
    metric_diffs = _compute_metric_diffs(before_q, after_q)
    added_units, removed_units, moved_units = _compute_choice_diffs(before_choices, after_q.choices)

    explanation = _build_grounded_explanation(
        before_profile=base_profile,
        after_profile=after_profile,
        before_q=before_q,
        after_q=after_q,
        added_units=added_units,
        removed_units=removed_units,
        moved_units=moved_units,
        patch=applied_patch,
    )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return WhatIfResult(
        what_if_id=f"wi_{uuid.uuid4().hex[:10]}",
        run_id=state.run_id,
        question=question or "",
        applied_patch=applied_patch,
        parse_mode=parse_mode,
        before_profile_summary=_extract_profile_summary(base_profile),
        after_profile_summary=_extract_profile_summary(after_profile),
        before_admission_tier=before_q.admission_tier if before_q else "PENDING",
        after_admission_tier=after_q.admission_tier,
        blocked_reasons=list(after_q.blocked_reasons),
        metric_diffs=metric_diffs,
        added_units=added_units,
        removed_units=removed_units,
        moved_units=moved_units,
        after_choices=after_q.choices,
        after_portfolio_metrics=after_q.portfolio_metrics,
        explanation=explanation,
        elapsed_ms=elapsed_ms,
    )
