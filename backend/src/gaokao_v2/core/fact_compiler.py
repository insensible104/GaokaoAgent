"""Domain-agnostic Schema-First Fact Compiler & Temporal/Authority Conflict Resolver."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from .protocols import ModelClient
from .schemas import CompiledFact, FactConflict, MarketShockEvent, WebSearchHit

AUTHORITY_RANK: dict[str, int] = {
    "official_pdf": 5,
    "official_edu": 4,
    "semi_official": 3,
    "web_search": 2,
    "social_media": 1,
}

DIMENSION_TTL_SECONDS: dict[str, int] = {
    "charter_hard_rules": 30 * 86400,
    "program_quality": 30 * 86400,
    "market_crowding_signal": 72 * 3600,
}

HARD_CONSTRAINT_FIELDS = {
    "tuition_annual",
    "single_subject_requirements",
    "foreign_language_req",
    "charter_restrictions",
    "regime_break",
    "is_sino_foreign",
    "is_remote_campus",
}

_TUITION_PATS = (
    re.compile(r"(\d{4,6})\s*元\s*/\s*(?:学)?年"),
    re.compile(r"学费[^\d\n]{0,12}(\d{4,6})\s*元"),
)
_SINGLE_SUBJ_PAT = re.compile(
    r"(英语|外语|数学|语文|物理|化学)[^\d\n]{0,12}(?:不低于|>=|≥|须达|需达|要求|达到)\s*(\d{2,3})\s*分?"
)
_FOREIGN_LANG_PAT = re.compile(r"(?:仅限英语|仅招英语|外语语种为英语|非英语语种慎报|外语语种要求为英语)")
_RESTRICTION_WORDS = ("色盲", "色弱", "单科", "视力", "体检受限", "身高")
_POSTGRAD_PAT = re.compile(r"(?:保研率|推免率|免试攻读研究生比例)[^\d\n]{0,10}(\d{1,2}(?:\.\d+)?)\s*%")
_YEAR_PAT = re.compile(r"(202[0-7])")
_WAN_PAT = re.compile(r"(\d+(?:\.\d+)?)\s*万")
_NUM_PAT = re.compile(r"\d+(?:\.\d+)?")
_LLM_EXTRACT_FIELDS = HARD_CONSTRAINT_FIELDS | {"transfer_policy", "postgrad_rate_pct"}

_CROWD_REBOUND_WORDS = ("断档", "捡漏")
_CROWD_SURGE_WORDS = ("爆火", "大年", "挤爆", "涨分", "攻略", "扎堆", "疯抢")
_QUOTA_SHRINK_WORDS = ("缩招", "计划减少", "名额缩水")
_QUOTA_EXPAND_WORDS = ("扩招", "大幅增招")
_COOLING_WORDS = ("劝退", "避坑", "遇冷", "慎报")


def _effective_source_tier(
    hit: WebSearchHit,
) -> Literal["official_pdf", "official_edu", "semi_official", "web_search", "social_media"]:
    if ".pdf" in hit.url.lower() and hit.source_tier in ("official_edu", "semi_official"):
        return "official_pdf"
    if ".pdf" in hit.url.lower() and hit.source_tier == "web_search" and ".edu." in hit.url.lower():
        return "official_pdf"
    return hit.source_tier  # type: ignore[return-value]


def _extract_fact_year(text: str, url: str) -> int | None:
    years = [int(y) for y in _YEAR_PAT.findall(f"{url} {text[:350]}")]
    return max(years) if years else None


def _short_quote(text: str, needle: str = "") -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if needle and needle in clean:
        pos = clean.find(needle)
        start = max(0, pos - 40)
        return clean[start : start + 140].strip()
    return clean[:140]


def _extract_candidates_from_hit(
    hit: WebSearchHit,
    *,
    entity_key: str,
    target_year: int,
) -> tuple[list[CompiledFact], list[tuple[str, Any, str, str, int | None]]]:
    """Return (authoritative/program/market CompiledFacts, low_authority_hard_claims)."""
    combined = f"{hit.title}\n{hit.snippet}\n{hit.fetched_excerpt}".strip()
    eff_tier = _effective_source_tier(hit)
    auth_rank = AUTHORITY_RANK.get(eff_tier, 2)
    fact_year = _extract_fact_year(combined, hit.url)
    base_conf = min(0.98, 0.45 + 0.10 * auth_rank + (0.05 if fact_year and fact_year >= target_year - 1 else 0.0))

    facts: list[CompiledFact] = []
    low_auth_hard: list[tuple[str, Any, str, str, int | None]] = []

    def _add_hard(field_name: str, val: Any, quote: str) -> None:
        if auth_rank >= 3:
            facts.append(
                CompiledFact(
                    entity_key=entity_key,
                    target_year=target_year,
                    dimension="charter_hard_rules",
                    field_name=field_name,
                    value=val,
                    fact_year=fact_year,
                    source_tier=eff_tier,
                    source_url=hit.url,
                    source_title=hit.title[:120],
                    quote=quote,
                    confidence=round(base_conf, 3),
                    ttl_seconds=DIMENSION_TTL_SECONDS["charter_hard_rules"],
                )
            )
        else:
            low_auth_hard.append((field_name, val, eff_tier, hit.url, fact_year))

    # 1. Hard constraints (official_pdf / official_edu / semi_official ONLY!)
    for pat in _TUITION_PATS:
        m = pat.search(combined)
        if m:
            val = int(m.group(1))
            if 2000 <= val <= 250000:
                _add_hard("tuition_annual", val, _short_quote(combined, m.group(0)))
                break

    subj_reqs: dict[str, int] = {}
    for m in _SINGLE_SUBJ_PAT.finditer(combined):
        subj = "英语" if m.group(1) == "外语" else m.group(1)
        score = int(m.group(2))
        if 60 <= score <= 150:
            subj_reqs[subj] = max(subj_reqs.get(subj, 0), score)
    if subj_reqs:
        _add_hard("single_subject_requirements", subj_reqs, _short_quote(combined, "分"))

    fl_m = _FOREIGN_LANG_PAT.search(combined)
    if fl_m:
        _add_hard("foreign_language_req", "仅限英语", _short_quote(combined, fl_m.group(0)))

    found_rest = [w for w in _RESTRICTION_WORDS if w in combined]
    if found_rest:
        _add_hard("charter_restrictions", found_rest, _short_quote(combined, found_rest[0]))

    if any(w in combined for w in ("拆组", "拆分", "单列", "新设", "改码")):
        _add_hard("regime_break", True, _short_quote(combined))
    if "中外合作" in combined:
        _add_hard("is_sino_foreign", True, _short_quote(combined, "中外合作"))
    if any(w in combined for w in ("异地校区", "分校区", "盘锦校区", "沙河校区", "深圳校区", "威海校区", "珠海校区")):
        _add_hard("is_remote_campus", True, _short_quote(combined, "校区"))

    # 2. Program quality dimension (transfer policy, postgrad rate)
    transfer_val: str | None = None
    if any(w in combined for w in ("转专业零门槛", "自由转专业", "转出无门槛", "不设转出门槛")):
        transfer_val = "宽松/零门槛"
    elif any(w in combined for w in ("不得转专业", "禁止转专业", "限制转专业")):
        transfer_val = "严格受限"
    elif "转专业" in combined and any(w in combined for w in ("前10%", "前20%", "绩点", "考核")):
        transfer_val = "常规竞争（绩点/考核）"
    if transfer_val:
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="program_quality",
                field_name="transfer_policy",
                value=transfer_val,
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined, "转专业"),
                confidence=round(base_conf, 3),
                ttl_seconds=DIMENSION_TTL_SECONDS["program_quality"],
            )
        )

    pg_m = _POSTGRAD_PAT.search(combined)
    if pg_m:
        pct = float(pg_m.group(1))
        if 1.0 <= pct <= 95.0:
            facts.append(
                CompiledFact(
                    entity_key=entity_key,
                    target_year=target_year,
                    dimension="program_quality",
                    field_name="postgrad_rate_pct",
                    value=round(pct, 1),
                    fact_year=fact_year,
                    source_tier=eff_tier,
                    source_url=hit.url,
                    source_title=hit.title[:120],
                    quote=_short_quote(combined, pg_m.group(0)),
                    confidence=round(base_conf, 3),
                    ttl_seconds=DIMENSION_TTL_SECONDS["program_quality"],
                )
            )

    # 3. Market crowding / sentiment / quota signal (all sources valid, short TTL)
    if any(w in combined for w in _CROWD_REBOUND_WORDS):
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="market_crowding_signal",
                field_name="market_crowding_signal",
                value="rebound_squeeze",
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined),
                confidence=0.72,
                ttl_seconds=DIMENSION_TTL_SECONDS["market_crowding_signal"],
            )
        )
    elif any(w in combined for w in _CROWD_SURGE_WORDS):
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="market_crowding_signal",
                field_name="market_crowding_signal",
                value="crowding_surge",
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined),
                confidence=0.68,
                ttl_seconds=DIMENSION_TTL_SECONDS["market_crowding_signal"],
            )
        )
    elif any(w in combined for w in _QUOTA_SHRINK_WORDS):
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="market_crowding_signal",
                field_name="market_quota_signal",
                value="shrink",
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined),
                confidence=0.70,
                ttl_seconds=DIMENSION_TTL_SECONDS["market_crowding_signal"],
            )
        )
    elif any(w in combined for w in _QUOTA_EXPAND_WORDS):
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="market_crowding_signal",
                field_name="market_quota_signal",
                value="expand",
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined),
                confidence=0.70,
                ttl_seconds=DIMENSION_TTL_SECONDS["market_crowding_signal"],
            )
        )
    elif any(w in combined for w in _COOLING_WORDS):
        facts.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension="market_crowding_signal",
                field_name="market_cooling_signal",
                value="cooling_warning",
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=_short_quote(combined),
                confidence=0.65,
                ttl_seconds=DIMENSION_TTL_SECONDS["market_crowding_signal"],
            )
        )

    return facts, low_auth_hard


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _validate_llm_fact(field_name: str, raw_value: Any, norm_quote: str) -> tuple[bool, Any]:
    """Deterministically validate LLM fact value types, bounds, and numeric anchors in quote."""
    if field_name not in _LLM_EXTRACT_FIELDS:
        return False, None

    if field_name == "tuition_annual":
        if isinstance(raw_value, bool):
            return False, None
        val_int: int | None = None
        if isinstance(raw_value, (int, float)):
            val_int = int(round(float(raw_value)))
        elif isinstance(raw_value, str):
            s = raw_value.strip().replace(",", "")
            m_wan = re.match(r"^(\d+(?:\.\d+)?)\s*万", s)
            if m_wan:
                val_int = int(round(float(m_wan.group(1)) * 10000))
            else:
                m_num = re.match(r"^(\d+)(?:\.0+)?\s*(?:元.*)?$", s)
                if m_num:
                    val_int = int(m_num.group(1))
        if val_int is None or not (2000 <= val_int <= 250000):
            return False, None
        norm_no_comma = norm_quote.replace(",", "")
        anchored = str(val_int) in norm_no_comma or any(
            int(round(float(m.group(1)) * 10000)) == val_int for m in _WAN_PAT.finditer(norm_no_comma)
        )
        return (True, val_int) if anchored else (False, None)

    if field_name == "single_subject_requirements":
        if isinstance(raw_value, dict):
            cleaned: dict[str, int] = {}
            pct_notes: list[str] = []
            for sk, sv in raw_value.items():
                if isinstance(sv, bool):
                    continue
                subj = str(sk).strip()
                if not subj or len(subj) > 16:
                    continue
                if subj == "外语":
                    subj = "英语"
                if isinstance(sv, str) and ("%" in sv or "百分" in sv):
                    sv_txt = sv.strip()
                    nums = _NUM_PAT.findall(sv_txt)
                    if nums and all(tok in norm_quote for tok in nums):
                        pct_notes.append(f"{subj}须达{sv_txt}")
                    continue
                try:
                    sc = int(round(float(sv)))
                except (TypeError, ValueError):
                    continue
                if 60 <= sc <= 150 and str(sc) in norm_quote:
                    cleaned[subj] = max(cleaned.get(subj, 0), sc)
            if cleaned:
                return True, cleaned
            if pct_notes:
                joined = "；".join(pct_notes)[:120]
                return True, joined
            return False, None
        if isinstance(raw_value, str):
            note = raw_value.strip()
            if not note or len(note) > 120 or ("%" not in note and "百分" not in note):
                return False, None
            nums = _NUM_PAT.findall(note)
            if not nums or not all(tok in norm_quote for tok in nums):
                return False, None
            return True, note
        return False, None

    if field_name == "postgrad_rate_pct":
        if isinstance(raw_value, bool):
            return False, None
        try:
            pct = round(float(raw_value), 1)
        except (TypeError, ValueError):
            return False, None
        if not (1.0 <= pct <= 95.0):
            return False, None
        quote_nums = _NUM_PAT.findall(norm_quote)
        if not any(abs(float(tok) - pct) <= 0.05 for tok in quote_nums):
            return False, None
        return True, pct

    if field_name in ("regime_break", "is_sino_foreign", "is_remote_campus"):
        return (True, raw_value) if isinstance(raw_value, bool) else (False, None)

    if field_name == "charter_restrictions":
        if not isinstance(raw_value, list):
            return False, None
        items = [str(x).strip() for x in raw_value if isinstance(x, str) and 1 <= len(str(x).strip()) <= 60]
        deduped = list(dict.fromkeys(items))[:10]
        return (True, deduped) if deduped else (False, None)

    if field_name in ("foreign_language_req", "transfer_policy"):
        if not isinstance(raw_value, str):
            return False, None
        txt = raw_value.strip()
        if not (1 <= len(txt) <= 120):
            return False, None
        return True, txt

    return False, None


def _extract_llm_candidates_from_hit(
    hit: WebSearchHit,
    *,
    entity_key: str,
    target_year: int,
    model_client: ModelClient | None,
    reasoning_effort: str | None = None,
) -> list[CompiledFact]:
    """Semantic extraction for authoritative hits with strict quote-substring & bound verification."""
    if model_client is None:
        return []
    eff_tier = _effective_source_tier(hit)
    auth_rank = AUTHORITY_RANK.get(eff_tier, 0)
    if auth_rank < 3:
        return []
    combined = f"{hit.title}\n{hit.snippet}\n{hit.fetched_excerpt}".strip()
    if len(combined) < 40:
        return []

    norm_source = _normalize_ws(combined)
    fact_year = _extract_fact_year(combined, hit.url)
    base_conf = min(0.96, 0.43 + 0.10 * auth_rank + (0.05 if fact_year and fact_year >= target_year - 1 else 0.0))

    prompt = (
        "请从下方官方/半官方招生文本中抽取结构化事实，仅允许使用以下 field_name：\n"
        "- tuition_annual: 年学费整数（元/年，如“每生每学年 6.8 万元”填 68000）\n"
        "- single_subject_requirements: 单科最低分字典（如 {\"英语\": 115}）或百分比要求说明字符串（如 \"外语须达满分80%\"）\n"
        "- foreign_language_req: 外语语种限制（如 \"仅限英语\"）\n"
        "- charter_restrictions: 体检/章程限制词列表（如 [\"色盲\", \"色弱\"]）\n"
        "- regime_break: 布尔值，是否存在拆组/单列/改码/新设招生单元\n"
        "- is_sino_foreign: 布尔值，是否为中外合作办学\n"
        "- is_remote_campus: 布尔值，是否为异地或分校区\n"
        "- transfer_policy: 简短转专业政策说明（<=120字）\n"
        "- postgrad_rate_pct: 保研率/推免率百分比浮点数（1.0~95.0）\n"
        "每条事实必须附带 quote，且 quote 必须是原文中真实存在的连续原文片段（不得改写或拼接）。\n\n"
        f"来源标题：{hit.title}\n原文内容：\n{combined[:3200]}"
    )
    resp = model_client.complete_json(
        prompt=prompt,
        system=(
            'Return strict JSON {"facts": [{"field_name": str, "value": any, "quote": str}]}. '
            "Only extract facts explicitly stated in the source text with exact verbatim contiguous quote substrings."
        ),
        schema_name="fact_compiler_extract_v1",
        temperature=0.0,
        reasoning_effort=reasoning_effort or "none",
    )
    if resp.mode != "llm" or not isinstance(resp.parsed, dict):
        return []
    raw_facts = resp.parsed.get("facts")
    if not isinstance(raw_facts, list):
        return []

    verified: list[CompiledFact] = []
    for item in raw_facts:
        if not isinstance(item, dict):
            continue
        fname = str(item.get("field_name") or "").strip()
        raw_quote = str(item.get("quote") or "")
        norm_quote = _normalize_ws(raw_quote)
        if len(norm_quote) < 4 or norm_quote not in norm_source:
            continue
        ok, validated_val = _validate_llm_fact(fname, item.get("value"), norm_quote)
        if not ok:
            continue
        clean_quote = re.sub(r"\s+", " ", raw_quote).strip()[:160]
        dim: Literal["charter_hard_rules", "program_quality"] = (
            "charter_hard_rules" if fname in HARD_CONSTRAINT_FIELDS else "program_quality"
        )
        verified.append(
            CompiledFact(
                entity_key=entity_key,
                target_year=target_year,
                dimension=dim,
                field_name=fname,
                value=validated_val,
                fact_year=fact_year,
                source_tier=eff_tier,
                source_url=hit.url,
                source_title=hit.title[:120],
                quote=clean_quote,
                confidence=round(base_conf, 3),
                ttl_seconds=DIMENSION_TTL_SECONDS[dim],
                extraction_method="llm_verified",
            )
        )
    return verified


def compile_and_resolve_facts(
    hits: list[WebSearchHit],
    *,
    entity_key: str,
    target_year: int,
    unit_id: str | None = None,
    institution_name: str | None = None,
    model_client: ModelClient | None = None,
    reasoning_effort: str | None = None,
) -> tuple[list[CompiledFact], list[FactConflict], dict[str, Any], list[MarketShockEvent]]:
    """Compile schema-typed facts from raw hits, arbitrate conflicts, and emit sandbox shock seeds."""
    by_field: dict[str, list[CompiledFact]] = {}
    low_auth_by_field: dict[str, list[tuple[str, Any, str, str, int | None]]] = {}

    for h in hits:
        facts, low_hard = _extract_candidates_from_hit(h, entity_key=entity_key, target_year=target_year)
        for f in facts:
            by_field.setdefault(f.field_name, []).append(f)
        for item in low_hard:
            low_auth_by_field.setdefault(item[0], []).append(item)

    if model_client is not None and hits:
        auth_candidates: list[tuple[int, int, WebSearchHit]] = []
        for h in hits:
            eff_tier = _effective_source_tier(h)
            auth_rank = AUTHORITY_RANK.get(eff_tier, 0)
            combined_len = len(f"{h.title}\n{h.snippet}\n{h.fetched_excerpt}".strip())
            if auth_rank >= 3 and combined_len >= 40:
                auth_candidates.append((auth_rank, len(h.fetched_excerpt), h))
        auth_candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        for _, _, h in auth_candidates[:3]:
            llm_facts = _extract_llm_candidates_from_hit(
                h,
                entity_key=entity_key,
                target_year=target_year,
                model_client=model_client,
                reasoning_effort=reasoning_effort,
            )
            for f in llm_facts:
                by_field.setdefault(f.field_name, []).append(f)

    winners: list[CompiledFact] = []
    conflicts: list[FactConflict] = []
    effect_payload: dict[str, Any] = {}

    for fname, cand_list in sorted(by_field.items()):
        # Sort by (authority_rank, fact_year, confidence) descending
        ranked = sorted(
            cand_list,
            key=lambda x: (AUTHORITY_RANK.get(x.source_tier, 0), x.fact_year or 0, x.confidence),
            reverse=True,
        )
        win = ranked[0]
        # Merge dict/list fields carefully before finalizing
        if fname == "single_subject_requirements" and isinstance(win.value, dict):
            merged_reqs: dict[str, int] = dict(win.value)
            for other in ranked[1:]:
                if (
                    isinstance(other.value, dict)
                    and AUTHORITY_RANK.get(other.source_tier, 0) >= 3
                    and (other.fact_year or 0) >= (win.fact_year or 0)
                ):
                    for sk, sv in other.value.items():
                        merged_reqs[sk] = max(merged_reqs.get(sk, 0), int(sv))
            win = win.model_copy(update={"value": merged_reqs})
        elif fname == "charter_restrictions" and isinstance(win.value, list):
            merged_rest: list[str] = list(dict.fromkeys(win.value))
            for other in ranked[1:]:
                if isinstance(other.value, list) and AUTHORITY_RANK.get(other.source_tier, 0) >= 3:
                    for item in other.value:
                        if item not in merged_rest:
                            merged_rest.append(item)
            win = win.model_copy(update={"value": merged_rest})

        winners.append(win)
        if fname in HARD_CONSTRAINT_FIELDS or fname in ("transfer_policy", "postgrad_rate_pct"):
            effect_payload[fname] = win.value

        # Record disagreements among differing values
        seen_disagreements: set[str] = set()
        for other in ranked[1:]:
            if other.value != win.value:
                sig = f"{other.value}|{other.source_tier}|{other.fact_year}"
                if sig in seen_disagreements:
                    continue
                seen_disagreements.add(sig)
                reason = (
                    f"采信更高权威/更近时效来源（{win.source_tier}, {win.fact_year or '未知年'}）"
                    f"覆盖旧/次级信源（{other.source_tier}, {other.fact_year or '未知年'}）"
                )
                conflicts.append(
                    FactConflict(
                        field_name=fname,
                        winning_value=win.value,
                        winning_source_tier=win.source_tier,
                        winning_source_url=win.source_url,
                        winning_year=win.fact_year,
                        overridden_value=other.value,
                        overridden_source_tier=other.source_tier,
                        overridden_source_url=other.source_url,
                        overridden_year=other.fact_year,
                        reason=reason,
                    )
                )

        # Also log low-authority hard claims that were blocked from overriding official win
        for _, low_val, low_tier, low_url, low_yr in low_auth_by_field.get(fname, []):
            if low_val != win.value:
                conflicts.append(
                    FactConflict(
                        field_name=fname,
                        winning_value=win.value,
                        winning_source_tier=win.source_tier,
                        winning_source_url=win.source_url,
                        winning_year=win.fact_year,
                        overridden_value=low_val,
                        overridden_source_tier=low_tier,
                        overridden_source_url=low_url,
                        overridden_year=low_yr,
                        reason="低权威/自媒体来源不得覆盖官方硬约束",
                    )
                )

    # Compile Seed-to-Sandbox MarketShockEvent suggestions from signals & regime breaks
    shocks: list[MarketShockEvent] = []
    label = institution_name or entity_key
    target_ids = [unit_id] if unit_id else []
    crowd_facts = by_field.get("market_crowding_signal", [])
    quota_facts = by_field.get("market_quota_signal", [])
    has_regime = bool(effect_payload.get("regime_break"))

    if crowd_facts:
        top_c = crowd_facts[0]
        is_rebound = top_c.value == "rebound_squeeze"
        intensity = round(min(0.88, 0.55 + 0.08 * len(crowd_facts)), 2)
        ev_id = "dr_shock_" + hashlib.sha256(f"{entity_key}:{top_c.value}".encode("utf-8")).hexdigest()[:8]
        shocks.append(
            MarketShockEvent(
                event_id=ev_id,
                shock_type="rebound_squeeze" if is_rebound else "crowding_surge",
                title=f"调研信号：{label} 存在{'断档反弹踩踏' if is_rebound else '热门攻略挤兑'}倾向",
                description=f"Deep Research 捕获 {len(crowd_facts)} 条同分段关注/舆论热度线索：{top_c.quote}",
                target_unit_ids=target_ids,
                intensity=intensity,
                quota_delta_pct=0.0,
            )
        )
    elif has_regime:
        ev_id = "dr_regime_" + hashlib.sha256(f"{entity_key}:regime".encode("utf-8")).hexdigest()[:8]
        shocks.append(
            MarketShockEvent(
                event_id=ev_id,
                shock_type="crowding_surge",
                title=f"调研信号：{label} 涉及拆组/改码相变波动",
                description="官方资料显示目标招生单元存在改码或拆分重构，建议在沙盘检验跨组溢出风险。",
                target_unit_ids=target_ids,
                intensity=0.60,
                quota_delta_pct=0.0,
            )
        )

    if quota_facts:
        qf = quota_facts[0]
        delta_pct = -0.25 if qf.value == "shrink" else 0.25
        ev_id = "dr_quota_" + hashlib.sha256(f"{entity_key}:{qf.value}".encode("utf-8")).hexdigest()[:8]
        shocks.append(
            MarketShockEvent(
                event_id=ev_id,
                shock_type="plan_quota_shock",
                title=f"调研信号：{label} 计划{'缩招' if delta_pct < 0 else '扩招'}异动",
                description=f"检索发现计划规模变动线索：{qf.quote}",
                target_unit_ids=target_ids,
                intensity=0.65,
                quota_delta_pct=delta_pct,
            )
        )

    return winners, conflicts, effect_payload, shocks[:2]
