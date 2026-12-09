"""Multimodal Vision Document Intake for score reports, physical exams, and admission charter scans."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from gaokao_v2.core.fact_compiler import _RESTRICTION_WORDS
from gaokao_v2.core.protocols import ModelClient
from gaokao_v2.core.schemas import EvidenceCard, VisionExtractResult

_UNIT_ID_PAT = re.compile(r"\b([A-Z]{2,4}-\d{4,6}-\d{2,4})\b")
_WAN_PAT = re.compile(r"(\d+(?:\.\d+)?)\s*万")
_NUM_PAT = re.compile(r"\d+(?:\.\d+)?")


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _clean_str_list(raw: Any, *, max_items: int = 10, max_len: int = 80) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s and s not in out:
            out.append(s[:max_len])
            if len(out) >= max_items:
                break
    return out


def _safe_int(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(round(float(raw)))
    if isinstance(raw, str):
        s = raw.strip().replace(",", "")
        m = re.match(r"^(-?\d+)(?:\.0+)?$", s)
        if m:
            return int(m.group(1))
    return None


def _safe_float(raw: Any) -> float | None:
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        return float(str(raw).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None


def _parse_tuition(raw: Any, norm_raw: str) -> tuple[int | None, bool]:
    """Parse annual tuition in [2000, 250000] and check numeric anchor if raw_text_excerpt exists."""
    val_int: int | None = None
    if isinstance(raw, bool) or raw is None:
        return None, False
    if isinstance(raw, (int, float)):
        val_int = int(round(float(raw)))
    elif isinstance(raw, str):
        s = raw.strip().replace(",", "")
        m_wan = re.match(r"^(\d+(?:\.\d+)?)\s*万", s)
        if m_wan:
            val_int = int(round(float(m_wan.group(1)) * 10000))
        else:
            m_num = re.match(r"^(\d+)(?:\.0+)?\s*(?:元.*)?$", s)
            if m_num:
                val_int = int(m_num.group(1))
    if val_int is None or not (2000 <= val_int <= 250000):
        return None, False
    if not norm_raw:
        return val_int, True
    norm_no_comma = norm_raw.replace(",", "")
    anchored = str(val_int) in norm_no_comma or any(
        int(round(float(m.group(1)) * 10000)) == val_int for m in _WAN_PAT.finditer(norm_no_comma)
    )
    return val_int, anchored


def _verify_quotes(raw_quotes: Any, norm_raw: str, *, min_len: int = 3) -> tuple[list[str], int]:
    """Verify candidate quotes against normalized raw_text_excerpt; return (kept, dropped_count)."""
    candidates = _clean_str_list(raw_quotes, max_items=8, max_len=200)
    if not norm_raw:
        return candidates, 0
    kept: list[str] = []
    dropped = 0
    for q in candidates:
        nq = _norm_ws(q)
        if len(nq) >= min_len and nq in norm_raw:
            kept.append(q)
        else:
            dropped += 1
    return kept, dropped


def _build_prompt(
    doc_type: Literal["score_report", "physical_exam", "charter_scan"],
    context_hint: str,
) -> tuple[str, str]:
    hint_block = f"\n补充上下文提示：{context_hint.strip()[:300]}\n" if context_hint.strip() else ""
    if doc_type == "score_report":
        system = (
            "你是高考成绩单与一分一段位次截图视觉解析助手。"
            "仅提取图片中清晰可见的字段，禁止猜测或编造未出现的分数或位次，严格输出合法 JSON。"
        )
        prompt = (
            "请识别图片中的高考成绩单/位次查询截图，提取以下 JSON 字段：\n"
            "- province: 招生省份字符串（如 \"广东\"）\n"
            "- subject_group: 科类（仅限 \"物理\" | \"历史\" | \"综合\"）\n"
            "- score: 总分整数（100~750）\n"
            "- rank: 省排名/位次整数（>=1）\n"
            "- target_year: 年份整数（2020~2027）\n"
            "- subject_scores: 分科成绩字典（如 {\"语文\": 118, \"数学\": 122, \"英语\": 130}，每科 0~150）\n"
            "- foreign_language: 外语语种字符串（如 \"英语\"、\"日语\"）\n"
            "- raw_text_excerpt: 图片中识别到的关键原始文字摘录（尽量保持原样）\n"
            "- quotes: 支撑关键数值的原文片段列表\n"
            "- warnings: 遮挡、模糊或不确定项提示列表\n"
            f"{hint_block}"
            "未识别到的字段请设为 null 或空列表/空字典，严格返回 JSON 对象。"
        )
        return system, prompt

    if doc_type == "physical_exam":
        system = (
            "你是高考招生体检表视觉解析助手。"
            "仅提取图片中清晰可见的体检指标、色觉结论与限报备注，严格输出合法 JSON，不得凭空推断未写明的疾病。"
        )
        prompt = (
            "请识别图片中的高校招生体格检查表/体检结论截图，提取以下 JSON 字段：\n"
            "- color_vision: 辨色力结论（仅限 \"正常\" | \"色弱\" | \"色盲\"，无法辨识则为 null）\n"
            "- vision_left: 左眼视力数值（如 4.8 或 1.0）\n"
            "- vision_right: 右眼视力数值（如 4.7 或 0.8）\n"
            "- height_cm: 身高厘米数值（120~230）\n"
            "- charter_restriction_flags: 涉及的章程受限关键词列表（尽量匹配：色盲、色弱、单科、视力、体检受限、身高）\n"
            "- suggested_excluded_majors: 建议排查或回避的专业名称列表（如 [\"药学\", \"化学\", \"临床医学\"]）\n"
            "- notes: 体检表医生结论或备注摘要\n"
            "- raw_text_excerpt: 图片中识别到的关键原始文字摘录\n"
            "- quotes: 支撑体检结论的原文片段列表\n"
            "- warnings: 清晰度或需人工复核提示列表\n"
            f"{hint_block}"
            "严格返回 JSON 对象。"
        )
        return system, prompt

    system = (
        "你是高校本科招生章程与专业备注截图视觉解析助手。"
        "仅提取原文明确记载的硬约束条款，quotes 必须为 raw_text_excerpt 中的连续原文片段，严格输出合法 JSON。"
    )
    prompt = (
        "请识别图片中的高校招生章程/专业组备注/招生简章截图，提取以下 JSON 字段：\n"
        "- institution_name: 院校名称\n"
        "- major_name: 涉及专业或专业组名称\n"
        "- target_year: 招生年份整数（2020~2027）\n"
        "- tuition_annual: 年学费整数（2000~250000 元/年；如“6.8万元/学年”请换算为 68000）\n"
        "- single_subject_requirements: 单科最低分字典（如 {\"英语\": 115}，60~150）或百分比要求说明字符串\n"
        "- foreign_language_req: 外语语种要求（如 \"仅限英语\"）\n"
        "- charter_restrictions: 体检/章程受限词列表（如 [\"色盲\", \"色弱\", \"视力\"]）\n"
        "- transfer_policy: 转专业政策简述\n"
        "- raw_text_excerpt: 图片中识别到的完整连续原文摘录\n"
        "- quotes: 原文中的逐字连续片段列表（用于审计溯源）\n"
        "- warnings: 截图截断、模糊或需核实官方PDF的提示列表\n"
        f"{hint_block}"
        "严格返回 JSON 对象。"
    )
    return system, prompt


def extract_vision_document(
    model_client: ModelClient | None,
    *,
    doc_type: Literal["score_report", "physical_exam", "charter_scan"],
    images_base64: list[str],
    mime_type: str = "image/jpeg",
    context_hint: str = "",
) -> VisionExtractResult:
    """Parse score report, physical exam, or charter scan images with strict schema validation and human confirmation."""
    if model_client is None or not hasattr(model_client, "complete_vision_json"):
        return VisionExtractResult(
            doc_type=doc_type,
            mode="fallback",
            fallback_reason="model_client_not_configured",
            warnings=["未配置视觉模型，无法解析图片"],
            requires_human_confirmation=True,
        )

    clean_images = [img.strip() for img in images_base64 if isinstance(img, str) and img.strip()]
    if not clean_images:
        return VisionExtractResult(
            doc_type=doc_type,
            mode="fallback",
            fallback_reason="empty_image_list",
            warnings=["未提供有效图片数据，无法解析"],
            requires_human_confirmation=True,
        )

    system, prompt = _build_prompt(doc_type, context_hint)
    resp = model_client.complete_vision_json(
        prompt=prompt,
        system=system,
        image_base64_list=clean_images,
        schema_name=f"vision_{doc_type}_v1",
        temperature=0.0,
        reasoning_effort="none",
        mime_type=mime_type,
    )

    if resp.mode != "llm" or not isinstance(resp.parsed, dict):
        return VisionExtractResult(
            doc_type=doc_type,
            mode="fallback",
            model_name=resp.model_name or None,
            latency_ms=resp.latency_ms,
            fallback_reason=resp.fallback_reason or "vision_json_parse_failed",
            warnings=["视觉模型未能返回结构化 JSON，请人工核对或改用手动录入。"],
            raw_text_excerpt=(resp.content or "")[:800],
            requires_human_confirmation=True,
        )

    parsed = resp.parsed
    raw_excerpt = str(parsed.get("raw_text_excerpt") or "").strip()[:1200]
    norm_raw = _norm_ws(raw_excerpt)
    warnings = _clean_str_list(parsed.get("warnings"), max_items=10, max_len=160)
    confidence_notes: list[str] = ["视觉提取结果仅作辅助预填，必须由考生或咨询师人工核对确认后方可生效。"]
    extracted: dict[str, Any] = {}
    quotes: list[str] = []
    draft_card: EvidenceCard | None = None

    if doc_type == "score_report":
        quotes, dropped = _verify_quotes(parsed.get("quotes"), norm_raw, min_len=2)
        if dropped:
            warnings.append("部分成绩单引用片段未能在识别原文中找到，已自动过滤。")

        prov = str(parsed.get("province") or "").strip()
        if prov and len(prov) <= 24:
            extracted["province"] = prov

        sg_raw = str(parsed.get("subject_group") or "").strip()
        sg_norm = {"物理类": "物理", "历史类": "历史", "综合类": "综合"}.get(sg_raw, sg_raw)
        if sg_norm in ("物理", "历史", "综合"):
            extracted["subject_group"] = sg_norm
        elif sg_raw:
            warnings.append(f"识别到未知选科类型「{sg_raw}」，请人工确认。")

        score_val = _safe_int(parsed.get("score"))
        if score_val is not None:
            if 100 <= score_val <= 750:
                extracted["score"] = score_val
            else:
                warnings.append(f"识别总分 {score_val} 超出常规范围 [100, 750]，已拦截。")

        rank_val = _safe_int(parsed.get("rank"))
        if rank_val is not None:
            if 1 <= rank_val <= 2_000_000:
                extracted["rank"] = rank_val
            else:
                warnings.append(f"识别位次 {rank_val} 无效，已拦截。")

        yr_val = _safe_int(parsed.get("target_year"))
        if yr_val is not None and 2020 <= yr_val <= 2027:
            extracted["target_year"] = yr_val

        raw_subjs = parsed.get("subject_scores")
        if isinstance(raw_subjs, dict):
            subj_clean: dict[str, int] = {}
            for sk, sv in raw_subjs.items():
                sname = str(sk or "").strip()
                sc_int = _safe_int(sv)
                if not sname or len(sname) > 16 or sc_int is None:
                    continue
                if 0 <= sc_int <= 150:
                    subj_clean[sname] = sc_int
                else:
                    warnings.append(f"科目「{sname}」分数 {sc_int} 超出 [0, 150] 范围，已忽略。")
            if subj_clean:
                extracted["subject_scores"] = subj_clean

        fl = str(parsed.get("foreign_language") or "").strip()
        if fl and len(fl) <= 24:
            extracted["foreign_language"] = fl

        if norm_raw:
            if "score" in extracted and str(extracted["score"]) not in norm_raw:
                confidence_notes.append("总分数字未在 raw_text_excerpt 中直接复现，请核对截图原图。")
            if "rank" in extracted and str(extracted["rank"]) not in norm_raw.replace(",", ""):
                confidence_notes.append("位次数字未在 raw_text_excerpt 中直接复现，请核对截图原图。")

    elif doc_type == "physical_exam":
        quotes, dropped = _verify_quotes(parsed.get("quotes"), norm_raw, min_len=2)
        if dropped:
            warnings.append("部分体检引用片段未能在识别原文中找到，已自动过滤。")

        cv_raw = str(parsed.get("color_vision") or "").strip()
        cv_clean: str | None = None
        if "色盲" in cv_raw:
            cv_clean = "色盲"
        elif "色弱" in cv_raw:
            cv_clean = "色弱"
        elif "正常" in cv_raw:
            cv_clean = "正常"
        elif cv_raw:
            warnings.append(f"识别到非标准辨色力描述「{cv_raw}」，请人工确认。")
        if cv_clean is not None:
            extracted["color_vision"] = cv_clean

        for side in ("vision_left", "vision_right"):
            v_num = _safe_float(parsed.get(side))
            if v_num is not None:
                if 0.05 <= v_num <= 5.5:
                    extracted[side] = round(v_num, 2)
                else:
                    warnings.append(f"{side}={v_num} 超出视力表合理范围，已忽略。")

        h_cm = _safe_float(parsed.get("height_cm"))
        if h_cm is not None:
            if 120.0 <= h_cm <= 230.0:
                extracted["height_cm"] = round(h_cm, 1)
            else:
                warnings.append(f"身高 {h_cm}cm 超出合理范围 [120, 230]，已忽略。")

        raw_flags = _clean_str_list(parsed.get("charter_restriction_flags"), max_items=10, max_len=32)
        flags: list[str] = []
        for f_item in raw_flags:
            matched_word = next((w for w in _RESTRICTION_WORDS if w in f_item), None)
            tok = matched_word or f_item
            if tok not in flags:
                flags.append(tok)
        if cv_clean in ("色盲", "色弱") and cv_clean not in flags:
            flags.append(cv_clean)
        vl = extracted.get("vision_left")
        vr = extracted.get("vision_right")
        low_vision = any(
            v is not None and ((v >= 3.0 and v < 4.8) or (v < 3.0 and v < 0.6))
            for v in (vl, vr)
        )
        if low_vision and "视力" not in flags:
            flags.append("视力")
        for w in _RESTRICTION_WORDS:
            if w in raw_excerpt and w not in flags:
                flags.append(w)
        if flags:
            extracted["charter_restriction_flags"] = flags

        excl_majors = _clean_str_list(parsed.get("suggested_excluded_majors"), max_items=12, max_len=40)
        if excl_majors:
            extracted["suggested_excluded_majors"] = excl_majors
        elif cv_clean in ("色盲", "色弱"):
            warnings.append("检出辨色力异常，建议排查医学、药学、化学、化工、材料、地矿及航海等限报专业。")

        notes_str = str(parsed.get("notes") or "").strip()[:240]
        if notes_str:
            extracted["notes"] = notes_str

    elif doc_type == "charter_scan":
        quotes, dropped = _verify_quotes(parsed.get("quotes"), norm_raw, min_len=4)
        if dropped:
            warnings.append("部分章程引文未在识别原文中找到连续匹配，已自动过滤。")

        inst_name = str(parsed.get("institution_name") or "").strip()[:60]
        if inst_name:
            extracted["institution_name"] = inst_name
        major_name = str(parsed.get("major_name") or "").strip()[:60]
        if major_name:
            extracted["major_name"] = major_name
        yr_val = _safe_int(parsed.get("target_year"))
        if yr_val is not None and 2020 <= yr_val <= 2027:
            extracted["target_year"] = yr_val

        tuition_val, tuition_anchored = _parse_tuition(parsed.get("tuition_annual"), norm_raw)
        if tuition_val is not None and tuition_anchored:
            extracted["tuition_annual"] = tuition_val
        elif parsed.get("tuition_annual") is not None:
            warnings.append("学费数值未通过边界或原文数字锚点核验，已拦截。")

        raw_ssr = parsed.get("single_subject_requirements")
        if isinstance(raw_ssr, dict):
            cleaned_ssr: dict[str, int] = {}
            for sk, sv in raw_ssr.items():
                subj = str(sk or "").strip()
                if subj == "外语":
                    subj = "英语"
                sc = _safe_int(sv)
                if not subj or len(subj) > 16 or sc is None or not (60 <= sc <= 150):
                    continue
                if norm_raw and str(sc) not in norm_raw:
                    warnings.append(f"单科门槛「{subj}>={sc}」未在识别原文中匹配到数字，已拦截。")
                    continue
                cleaned_ssr[subj] = max(cleaned_ssr.get(subj, 0), sc)
            if cleaned_ssr:
                extracted["single_subject_requirements"] = cleaned_ssr
        elif isinstance(raw_ssr, str) and raw_ssr.strip():
            note_ssr = raw_ssr.strip()[:120]
            nums = _NUM_PAT.findall(note_ssr)
            if not norm_raw or (nums and all(tok in norm_raw for tok in nums)):
                extracted["single_subject_requirements"] = note_ssr
            else:
                warnings.append("单科百分比说明未在识别原文中匹配到数字锚点，已拦截。")

        fl_req = str(parsed.get("foreign_language_req") or "").strip()[:120]
        if fl_req:
            extracted["foreign_language_req"] = fl_req

        raw_rest = _clean_str_list(parsed.get("charter_restrictions"), max_items=10, max_len=60)
        if raw_rest:
            extracted["charter_restrictions"] = raw_rest

        trans_pol = str(parsed.get("transfer_policy") or "").strip()[:120]
        if trans_pol:
            extracted["transfer_policy"] = trans_pol

        effect_payload: dict[str, Any] = {}
        for eff_key in (
            "tuition_annual",
            "single_subject_requirements",
            "foreign_language_req",
            "charter_restrictions",
            "transfer_policy",
        ):
            if eff_key in extracted:
                effect_payload[eff_key] = extracted[eff_key]

        hint_uid_m = _UNIT_ID_PAT.search(context_hint or "")
        unit_id = hint_uid_m.group(1) if hint_uid_m else "VISION_CHARTER_DRAFT"
        inst_label = inst_name or "招生章程截图"
        maj_label = f"（{major_name}）" if major_name else ""
        summary_parts: list[str] = []
        if "tuition_annual" in extracted:
            summary_parts.append(f"学费 {extracted['tuition_annual']} 元/年")
        if "single_subject_requirements" in extracted:
            summary_parts.append(f"单科要求 {extracted['single_subject_requirements']}")
        if "foreign_language_req" in extracted:
            summary_parts.append(f"语种 {extracted['foreign_language_req']}")
        if "charter_restrictions" in extracted:
            summary_parts.append(f"限制 {'/'.join(extracted['charter_restrictions'])}")
        if "transfer_policy" in extracted:
            summary_parts.append(f"转专业：{extracted['transfer_policy']}")
        claim_txt = (
            f"{inst_label}{maj_label}视觉识别草案：{'；'.join(summary_parts)}"
            if summary_parts
            else f"{inst_label}{maj_label}视觉识别草案（待人工核对章程原文）"
        )
        card_digest = hashlib.sha256(f"{inst_label}|{raw_excerpt}|{quotes}".encode("utf-8")).hexdigest()[:10]
        has_hard = any(
            k in effect_payload
            for k in ("tuition_annual", "single_subject_requirements", "foreign_language_req", "charter_restrictions")
        )
        draft_card = EvidenceCard(
            card_id=f"vis_{card_digest}",
            unit_id=unit_id,
            kind="hard_constraint" if has_hard else "anchor_backfill",
            claim=claim_txt[:220],
            source_title=f"{inst_label} 招生章程扫描件（待人工核验）"[:160],
            source_url="",
            source_excerpt=(quotes[0] if quotes else raw_excerpt)[:420],
            source_type="official_plan",
            verified_by="vision_intake:semi_official",
            status="candidate",
            effect_payload=effect_payload,
        )
        if not quotes and norm_raw:
            confidence_notes.append("未能自动匹配到连续引文片段，请人工对照截图原文逐项确认。")
    else:
        raise ValueError(f"Unsupported vision doc_type: {doc_type}")

    return VisionExtractResult(
        doc_type=doc_type,
        mode="llm",
        model_name=resp.model_name or None,
        latency_ms=resp.latency_ms,
        fallback_reason=resp.fallback_reason,
        extracted_fields=extracted,
        quotes=quotes,
        confidence_notes=confidence_notes,
        warnings=warnings,
        raw_text_excerpt=raw_excerpt,
        requires_human_confirmation=True,
        draft_evidence_card=draft_card,
    )
