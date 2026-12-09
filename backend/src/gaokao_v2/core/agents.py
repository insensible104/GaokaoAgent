"""Three strictly isolated agents, ActionMask, and ArtifactGroundingVerifier."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from .context_compiler import compile_context
from .protocols import EvidenceConnector, ModelClient
from .schemas import (
    AuditDimension,
    AuditReport,
    EvidenceCard,
    QuantSlateResult,
    RankedChoice,
    RunState,
    RunStatus,
)
from .tool_scheduler import ToolCallRequest, ToolScheduler, ToolSpec


_SINGLE_SUBJ_AUDIT_PAT = re.compile(
    r"(英语|外语|数学|语文|物理|化学)[^\d\n]{0,12}(?:不低于|>=|≥|须达|需达|要求|达到)\s*(\d{2,3})\s*分?"
)
_SINGLE_SUBJ_PCT_PAT = re.compile(
    r"(英语|外语|数学|语文|物理|化学)[^\d\n]{0,14}(?:满分(?:的)?)?\s*(\d{2,3})\s*%"
)
_FOREIGN_LANG_ENGLISH_ONLY_PAT = re.compile(
    r"(?:仅限英语|仅招英语|外语语种为英语|外语语种要求为英语)"
)


class ActionMask:
    """State-dependent action mask moving guardrails from prompt prose into runtime code."""

    @staticmethod
    def allowed_actions(state: RunState) -> set[str]:
        if state.status in (RunStatus.CANCELLED, RunStatus.FAILED):
            return set()
        actions = {"inspect_replay"}
        if state.status == RunStatus.WAITING_USER_INPUT:
            actions.add("submit_user_input")
            return actions
        if state.status == RunStatus.WAITING_EVIDENCE:
            actions.add("submit_counselor_evidence")
            return actions

        if state.quant_result is None or state.quant_result.admission_tier == "BLOCKED":
            return actions

        actions.add("run_research_subagent")
        actions.add("run_plan_auditor")
        if state.audit_report is not None and state.audit_report.verdict == "PASS":
            actions.add("commit_final_plan")

        if state.status in (RunStatus.WAITING_REVIEW, RunStatus.COMPLETED_DRAFT, RunStatus.COMPLETED_SIGNED):
            actions.add("submit_counselor_evidence")
            actions.add("submit_counselor_signoff")

        if state.profile is not None:
            if state.profile.delivery_mode == "self_service_draft" and state.status == RunStatus.COMPLETED_DRAFT:
                actions.add("export_deliverable")
            elif (
                state.profile.delivery_mode == "counselor_signoff"
                and state.status == RunStatus.COMPLETED_SIGNED
                and state.signoff is not None
                and state.signoff.valid
                and not state.requires_resignoff
                and state.manifest is not None
                and state.signoff.manifest_hash == state.manifest.manifest_hash
            ):
                actions.add("export_deliverable")
        return actions


class ArtifactGroundingVerifier:
    """Deterministic post-condition verifier preventing hallucinated IDs, fake probabilities, or constraint leaks."""

    FAKE_INTRA_PROB_RE = re.compile(
        r"(?:进组后|组内).{0,14}\d+(?:\.\d+)?%\s*(?:的)?(?:概率|把握|胜率|录取率)"
    )

    @classmethod
    def verify(
        cls,
        *,
        draft_text: str,
        quant_result: QuantSlateResult,
        state: RunState,
    ) -> list[str]:
        errors: list[str] = []
        if quant_result.quant_digest not in draft_text:
            errors.append("missing_quant_digest_anchor")
        if cls.FAKE_INTRA_PROB_RE.search(draft_text):
            errors.append("unauthorized_exact_intra_unit_probability_claim")
        if quant_result.admission_tier == "PROVISIONAL" and "PROVISIONAL" not in draft_text:
            errors.append("missing_provisional_warning")
        if any(c.unit.lineage_status == "regime_break" for c in quant_result.choices):
            if "非平稳" not in draft_text and "REGIME" not in draft_text and "拆组" not in draft_text and "变动" not in draft_text:
                errors.append("missing_regime_break_warning")
        # Verify profile hard constraints against every choice in slate
        profile = state.profile
        if profile is not None:
            for choice in quant_result.choices:
                u = choice.unit
                if profile.excluded_cities and any(ec in u.city for ec in profile.excluded_cities):
                    errors.append(f"excluded_city_violation:{u.unit_id}:{u.city}")
                if profile.max_annual_tuition is not None and u.tuition_annual is not None:
                    if u.tuition_annual > profile.max_annual_tuition:
                        errors.append(f"tuition_cap_violation:{u.unit_id}:{u.tuition_annual}")
                if profile.accept_remote_campus is False and u.is_remote_campus:
                    errors.append(f"remote_campus_violation:{u.unit_id}")
                if profile.accept_sino_foreign is False and u.is_sino_foreign:
                    errors.append(f"sino_foreign_violation:{u.unit_id}")
        return errors


class EvidenceResearchSubagent:
    """Isolated read-only per-unit evidence subagent running through ToolScheduler."""

    def __init__(self, connector: EvidenceConnector, model_client: ModelClient | None = None) -> None:
        self.connector = connector
        self.model_client = model_client

    def investigate_unit(
        self,
        state: RunState,
        unit_id: str,
    ) -> tuple[list[EvidenceCard], dict[str, Any], str]:
        ctx = compile_context(state, "evidence_subagent", unit_id=unit_id)
        unit = ctx.get("unit")
        if unit is None and not ctx.get("unit_id"):
            return [], {"unit_id": unit_id, "calls": [], "parallel_batches": 0}, "deterministic"

        # Notice ctx contains ONLY unit metadata & gaps; zero applicant score/rank/budget/PII.
        inst_name = ctx["institution_name"]
        unit_code = ctx["unit_code"]
        gaps = state.quant_result.evidence_gaps if state.quant_result else []
        unit_gaps = [g for g in gaps if g.unit_id == unit_id]

        scheduler = ToolScheduler(
            specs=[
                ToolSpec(
                    name="lookup_curated_evidence",
                    description="Read-only lookup of verified unit evidence & counter-evidence",
                    read_only=True,
                    handler=lambda a: [
                        c.model_dump(mode="json")
                        for c in self.connector.lookup_unit_evidence(
                            a["unit_id"], a["institution_name"], a["unit_code"], unit_gaps
                        )
                    ],
                ),
                ToolSpec(
                    name="lookup_charter_rules",
                    description="Read-only lookup of admission charter restrictions",
                    read_only=True,
                    handler=lambda a: self.connector.lookup_charter_rules(
                        a["institution_name"], a["unit_code"]
                    ),
                ),
            ],
            max_calls=8,
        )
        requests = [
            ToolCallRequest(
                call_id=f"{unit_id}:ev",
                tool_name="lookup_curated_evidence",
                args={"unit_id": unit_id, "institution_name": inst_name, "unit_code": unit_code},
            ),
            ToolCallRequest(
                call_id=f"{unit_id}:charter",
                tool_name="lookup_charter_rules",
                args={"institution_name": inst_name, "unit_code": unit_code},
            ),
        ]
        results, parallel_batches = scheduler.execute_batch(requests)
        cards: list[EvidenceCard] = []
        if results and results[0].ok and isinstance(results[0].output, list):
            for raw in results[0].output:
                cards.append(EvidenceCard.model_validate(raw))
        charter_rules = results[1].output if len(results) > 1 and results[1].ok else {}
        has_substantive_charter = isinstance(charter_rules, dict) and any(k != "notes" for k in charter_rules)

        mode = "deterministic"
        summary_note = f"Retrieved {len(cards)} evidence cards via {parallel_batches} parallel read batch(es)."
        if self.model_client is not None and (cards or has_substantive_charter):
            resp = self.model_client.complete_json(
                prompt=json.dumps(
                    {
                        "unit": ctx,
                        "cards": [c.model_dump(mode="json") for c in cards],
                        "charter_rules": charter_rules,
                    },
                    ensure_ascii=False,
                ),
                system=(
                    "Summarize verified unit evidence, charter rules & risks in JSON {\"summary\": str}. "
                    "Do not fabricate facts or claim exact intra-unit admission percentages."
                ),
                schema_name="evidence_summary_v1",
                reasoning_effort="none",
            )
            if resp.mode == "llm" and resp.parsed and resp.parsed.get("summary"):
                cand_summary = str(resp.parsed["summary"]).strip()
                if cand_summary and not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(cand_summary):
                    mode = "llm"
                    summary_note = cand_summary

        trace = {
            "role": "EvidenceResearchSubagent",
            "unit_id": unit_id,
            "context_keys": sorted(ctx.keys()),
            "pii_excluded": all(k not in ctx for k in ("rank", "score", "max_annual_tuition", "excluded_cities", "notes")),
            "parallel_batches": parallel_batches,
            "calls": [{"tool": r.tool_name, "ok": r.ok, "read_only": r.read_only} for r in results],
            "cards_found": len(cards),
            "charter_rules_found": bool(charter_rules),
            "summary": summary_note,
            "mode": mode,
        }
        return cards, trace, mode


class PlanAuditor:
    """Independent 4-dimension plan auditor isolated from Orchestrator scratchpads."""

    def __init__(self, model_client: ModelClient | None = None) -> None:
        self.model_client = model_client

    def audit(self, state: RunState) -> tuple[AuditReport, dict[str, Any]]:
        ctx = compile_context(state, "plan_auditor")
        hard = ctx.get("hard_constraints") or {}
        qsum = ctx.get("quant_summary")

        if qsum is None or qsum["admission_tier"] == "BLOCKED" or not qsum.get("choices"):
            report = AuditReport(
                verdict="BLOCK",
                dimensions=[
                    AuditDimension(dimension="concession_boundary", passed=False, detail="No valid slate available."),
                    AuditDimension(dimension="prefix_truncation", passed=False, detail="No slate."),
                    AuditDimension(dimension="adjustment_floor", passed=False, detail="No slate."),
                    AuditDimension(dimension="evidence_closure", passed=False, detail="Quant blocked."),
                ],
                blocking_issues=list((qsum or {}).get("blocked_reasons", ["quant_blocked"])),
                mode="deterministic",
            )
            return report, {"role": "PlanAuditor", "context_keys": sorted(ctx.keys()), "verdict": report.verdict}

        choices = qsum["choices"]
        excluded_cities = set(hard.get("excluded_cities") or [])
        max_tuition = hard.get("max_annual_tuition")
        accept_remote = hard.get("accept_remote_campus")
        accept_sf = hard.get("accept_sino_foreign")

        concession_issues: list[str] = []
        for ch in choices:
            if excluded_cities and any(ec in (ch.get("city") or "") for ec in excluded_cities):
                concession_issues.append(f"{ch['unit_id']} violates excluded city {ch.get('city')}")
            if max_tuition is not None and ch.get("tuition_annual") is not None and ch["tuition_annual"] > max_tuition:
                concession_issues.append(f"{ch['unit_id']} tuition {ch['tuition_annual']} > cap {max_tuition}")
            if accept_remote is False and ch.get("is_remote_campus"):
                concession_issues.append(f"{ch['unit_id']} violates accept_remote_campus=False")
            if accept_sf is False and ch.get("is_sino_foreign"):
                concession_issues.append(f"{ch['unit_id']} violates accept_sino_foreign=False")

        # Dimension 2: Prefix truncation & safe anchor presence
        safe_choices = [ch for ch in choices if ch.get("strategy_band") == "SAFE" and ch.get("safe_anchor_eligible")]
        truncation_ok = len(safe_choices) > 0 or len(choices) <= 2
        truncation_detail = (
            f"Verified {len(safe_choices)} clean safe anchor(s) positioned after higher-preference opportunities."
            if truncation_ok
            else "Missing clean safe anchor without excluded-major exposure."
        )

        # Dimension 3: Adjustment floor — safe anchors must have 0 excluded-major exposure
        floor_issues = [
            f"{ch['unit_id']} marked SAFE with excluded_seat_exposure={ch['intra_unit']['excluded_seat_exposure']:.2f}"
            for ch in choices
            if ch.get("strategy_band") == "SAFE" and ch["intra_unit"]["excluded_seat_exposure"] > 0
        ]

        # Dimension 4: Evidence closure
        p0_gaps = qsum.get("unresolved_p0_gaps") or []
        admitted_ev = ctx.get("admitted_evidence") or []
        warnings: list[str] = []
        if qsum["admission_tier"] == "PROVISIONAL":
            warnings.append("Slate uses PROVISIONAL data (major-level proxy or lineage-matched recode) requiring review.")
        if p0_gaps:
            warnings.append(f"{len(p0_gaps)} P0 evidence gap(s) flagged for review.")

        # Deterministic check: non-English foreign language or low subject scores vs admitted evidence restrictions
        foreign_lang = hard.get("foreign_language") or (
            state.profile.foreign_language if state.profile is not None else None
        )
        subject_scores = hard.get("subject_scores") or (
            state.profile.subject_scores if state.profile is not None else {}
        )
        seen_lang_uids: set[str] = set()
        seen_subj_keys: set[tuple[str, str]] = set()
        for ev in admitted_ev:
            if not isinstance(ev, dict):
                continue
            ev_uid = str(ev.get("unit_id") or "")
            ev_text = f"{ev.get('claim', '')} {ev.get('source_excerpt', '')}"
            ev_eff = ev.get("effect_payload") if isinstance(ev.get("effect_payload"), dict) else {}

            if foreign_lang and "英语" not in str(foreign_lang):
                fl_eff = str(ev_eff.get("foreign_language_req") or "")
                if _FOREIGN_LANG_ENGLISH_ONLY_PAT.search(ev_text) or _FOREIGN_LANG_ENGLISH_ONLY_PAT.search(fl_eff):
                    if ev_uid not in seen_lang_uids:
                        seen_lang_uids.add(ev_uid)
                        warnings.append(
                            f"外语语种核验提示：考生外语语种为「{foreign_lang}」，但已采信证据（{ev_uid}）提及「仅限英语」要求，请复核报考资格。"
                        )

            if isinstance(subject_scores, dict) and subject_scores:
                matched_specific = False
                eff_reqs = ev_eff.get("single_subject_requirements")
                if isinstance(eff_reqs, dict):
                    for raw_subj, raw_min in eff_reqs.items():
                        subj = "英语" if str(raw_subj).strip() == "外语" else str(raw_subj).strip()
                        try:
                            min_req = int(raw_min)
                        except (TypeError, ValueError):
                            continue
                        if subj in subject_scores and subject_scores[subj] is not None and int(subject_scores[subj]) < min_req:
                            matched_specific = True
                            if (ev_uid, subj) not in seen_subj_keys:
                                seen_subj_keys.add((ev_uid, subj))
                                warnings.append(
                                    f"单科成绩核验提示：考生{subj}成绩 {subject_scores[subj]} 分低于已采信证据（{ev_uid}）要求 {min_req} 分，请重点复核。"
                                )

                for m in _SINGLE_SUBJ_AUDIT_PAT.finditer(ev_text):
                    subj = "英语" if m.group(1) == "外语" else m.group(1)
                    min_req = int(m.group(2))
                    if 60 <= min_req <= 150 and subj in subject_scores and subject_scores[subj] is not None:
                        if int(subject_scores[subj]) < min_req:
                            matched_specific = True
                            if (ev_uid, subj) not in seen_subj_keys:
                                seen_subj_keys.add((ev_uid, subj))
                                warnings.append(
                                    f"单科成绩核验提示：考生{subj}成绩 {subject_scores[subj]} 分低于已采信证据（{ev_uid}）要求 {min_req} 分，请重点复核。"
                                )

                pct_source = f"{ev_text} {eff_reqs if isinstance(eff_reqs, str) else ''}"
                for m in _SINGLE_SUBJ_PCT_PAT.finditer(pct_source):
                    subj = "英语" if m.group(1) == "外语" else m.group(1)
                    pct = int(m.group(2))
                    if 50 <= pct <= 100 and subj in subject_scores and subject_scores[subj] is not None:
                        full_sc = 150 if subj in ("语文", "数学", "英语") else 100
                        min_req = int(round(full_sc * pct / 100.0))
                        if int(subject_scores[subj]) < min_req:
                            matched_specific = True
                            if (ev_uid, subj) not in seen_subj_keys:
                                seen_subj_keys.add((ev_uid, subj))
                                warnings.append(
                                    f"单科成绩核验提示：考生{subj}成绩 {subject_scores[subj]} 分低于已采信证据（{ev_uid}）满分 {pct}%（约 {min_req} 分）要求，请重点复核。"
                                )

                if not matched_specific and "单科" in ev_text:
                    low_subjs = [
                        f"{sk}({sv})"
                        for sk, sv in subject_scores.items()
                        if sv is not None and int(sv) < 105
                    ]
                    if low_subjs and (ev_uid, "__general__") not in seen_subj_keys:
                        seen_subj_keys.add((ev_uid, "__general__"))
                        warnings.append(
                            f"单科成绩核验提示：考生存在偏低科目 {'、'.join(low_subjs)}，且已采信证据（{ev_uid}）提及单科要求，请核对原文阈值。"
                        )

        dims = [
            AuditDimension(
                dimension="concession_boundary",
                passed=len(concession_issues) == 0,
                detail="All hard concession constraints satisfied." if not concession_issues else "; ".join(concession_issues),
            ),
            AuditDimension(
                dimension="prefix_truncation",
                passed=truncation_ok,
                detail=truncation_detail,
            ),
            AuditDimension(
                dimension="adjustment_floor",
                passed=len(floor_issues) == 0,
                detail="All SAFE anchors clear excluded-major exposure." if not floor_issues else "; ".join(floor_issues),
            ),
            AuditDimension(
                dimension="evidence_closure",
                passed=True,
                detail=f"Admitted evidence cards: {len(admitted_ev)}; P0 open gaps: {len(p0_gaps)}.",
            ),
        ]
        # Deterministic checks remain the SOLE authority for verdict (PASS vs BLOCK).
        blocking = concession_issues + floor_issues
        verdict = "BLOCK" if blocking else "PASS"

        report_mode: Literal["deterministic", "llm", "fallback"] = "deterministic"
        llm_warnings_added = 0
        if self.model_client is not None and choices:
            valid_choice_ids = {str(ch["unit_id"]) for ch in choices if ch.get("unit_id")}
            resp = self.model_client.complete_json(
                prompt=json.dumps(
                    {
                        "hard_constraints": hard,
                        "choices": [
                            {
                                "order_index": ch.get("order_index"),
                                "unit_id": ch.get("unit_id"),
                                "institution_name": ch.get("institution_name"),
                                "unit_code": ch.get("unit_code"),
                                "strategy_band": ch.get("strategy_band"),
                                "safe_anchor_eligible": ch.get("safe_anchor_eligible"),
                                "intra_unit": ch.get("intra_unit"),
                            }
                            for ch in choices[:12]
                        ],
                        "admitted_evidence": admitted_ev,
                    },
                    ensure_ascii=False,
                ),
                system=(
                    "You are an independent admission plan auditor. Cross-examine admitted_evidence counter-evidence and "
                    "charter traps against candidate choices. Return JSON {\"warnings\": [{\"unit_id\": str, \"warning\": str}]} "
                    "in Chinese. Only cite unit_ids present in choices. NEVER invent rank numbers or claim exact intra-unit percentages."
                ),
                schema_name="plan_auditor_crossexam_v1",
                temperature=0.0,
                reasoning_effort="low",
            )
            if resp.mode == "llm" and isinstance(resp.parsed, dict) and isinstance(resp.parsed.get("warnings"), list):
                raw_warns = resp.parsed["warnings"]
                seen_llm: set[tuple[str, str]] = set()
                for item in raw_warns:
                    if not isinstance(item, dict):
                        continue
                    uid = str(item.get("unit_id") or "").strip()
                    w_txt = str(item.get("warning") or "").strip()
                    if not uid or uid not in valid_choice_ids or not w_txt:
                        continue
                    if ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(w_txt):
                        continue
                    formatted = f"[LLM复核-{uid}] {w_txt[:220]}"
                    if (uid, formatted) not in seen_llm:
                        seen_llm.add((uid, formatted))
                        warnings.append(formatted)
                        llm_warnings_added += 1
                if len(raw_warns) == 0 or llm_warnings_added > 0:
                    report_mode = "llm"

        report = AuditReport(verdict=verdict, dimensions=dims, blocking_issues=blocking, warnings=warnings, mode=report_mode)
        trace = {
            "role": "PlanAuditor",
            "context_keys": sorted(ctx.keys()),
            "isolated_from_orchestrator_draft": "orchestrator_thoughts" not in ctx,
            "verdict": verdict,
            "blocking_count": len(blocking),
            "llm_warnings_added": llm_warnings_added,
            "mode": report_mode,
        }
        return report, trace


class Orchestrator:
    """Single-writer Orchestrator compiling grounded white-box advisory reports."""

    def __init__(self, model_client: ModelClient | None = None) -> None:
        self.model_client = model_client

    def compose_report(self, state: RunState) -> tuple[str, str, dict[str, Any]]:
        ctx = compile_context(state, "orchestrator")
        q = state.quant_result
        assert q is not None
        p = state.profile
        assert p is not None

        lines: list[str] = [
            f"# 志愿规划白盒决策方案（目标年份 {q.target_year}）",
            "",
            f"- **数据状态**: `{q.admission_tier}`（时点截止 `as_of={q.as_of}`，量化摘要 `quant_digest={q.quant_digest}`）",
            f"- **考生位次与选科**: `{p.province}` / `{p.subject_group}` / 位次 `{p.rank}`"
            + (f"（对应参考分 `{p.score}`）" if p.score else ""),
            f"- **让利与约束边界**: 预算上限 `{'不限' if p.max_annual_tuition is None else str(p.max_annual_tuition) + '元/年'}`"
            f" | 异地校区 `{'接受' if p.accept_remote_campus is True else '未确认/不接受' if p.accept_remote_campus is False else '待定'}`"
            f" | 中外合作 `{'接受' if p.accept_sino_foreign is True else '不接受' if p.accept_sino_foreign is False else '待定'}`"
            f" | 取舍倾向 `{p.school_vs_major_priority}`",
        ]
        if q.admission_tier == "PROVISIONAL":
            lines.append(
                "- **PROVISIONAL 诚实边界提示**: 本方案包含代理位次或跨年谱系推导映射（非官方逐年同码组线），且**不展示未校准的组内专业精确录取概率**，仅供排序与复核参考。"
            )
        if any(c.unit.lineage_status == "regime_break" for c in q.choices):
            lines.append(
                "- **REGIME 非平稳拆组/改码提示**: 候选方案中含跨年拆组或大幅改码（`regime_break` 非平稳）单元，历史组线仅作辅助边界，须重点核对当年专业包与招生计划。"
            )

        lines.extend(["", "## 有序志愿建议与四项诚实组内指标", ""])
        for ch in q.choices[:12]:
            u = ch.unit
            iu = ch.intra_unit
            band_zh = {"RUSH": "冲", "TARGET": "稳", "SAFE": "保"}[ch.strategy_band]
            lineage_str = " / ".join(u.lineage_chain) if u.lineage_chain else u.lineage_status
            lines.append(
                f"### {ch.order_index}. [{band_zh}] {u.institution_name}（代码 {u.institution_code} - 单元 {u.unit_code}）"
            )
            lines.append(
                f"- **基本盘与谱系**: 计划 `{u.plan_quota}` 名 | 城市 `{u.city or '未标'}` | 学费 `{u.tuition_annual or '待核'}元/年` | 谱系 `{lineage_str}` | 状态 `{u.data_status}`"
            )
            if ch.group_rank_p50 is not None:
                lines.append(
                    f"- **投档位次参考区间**（`{ch.calibration_status}`）: P10 `{ch.group_rank_p10}` / P50 `{ch.group_rank_p50}` / P90 `{ch.group_rank_p90}`"
                )
            lines.append(
                f"- **① 组内席位结构**: 目标专业占 `{iu.target_seat_count}/{iu.total_seat_count}` 席（`{iu.target_seat_share:.1%}`），排斥专业暴露 `{iu.excluded_seat_count}/{iu.total_seat_count}` 席"
            )
            cushion_parts = []
            for mc in iu.major_rank_cushions[:4]:
                if mc.has_historical_anchor and mc.rank_margin is not None:
                    cushion_parts.append(f"{mc.major_name}(历年{mc.historical_min_rank}, 余量{mc.rank_margin:+d})")
                else:
                    cushion_parts.append(f"{mc.major_name}(缺历年专业线锚点)")
            lines.append(f"- **② 分专业安全垫**: {'；'.join(cushion_parts) if cushion_parts else '待补充分专业线'}")
            lines.append(f"- **③ 硬规则风险分档**: `{iu.risk_tier}` — {iu.tier_rule_explanation}")
            if iu.recommended_major_order:
                rec_order_str = " > ".join(iu.recommended_major_order[:6])
                lines.append(f"- **组内建议专业填报序（前6）**: {rec_order_str}")
            worst_str = "、".join(iu.worst_case_majors) if iu.worst_case_majors else "无额外调剂专业"
            cond_str = "；".join(iu.worst_case_conditions) if iu.worst_case_conditions else "无特殊补充限制"
            lines.append(f"- **④ 最坏调剂兜底**: 可能被调剂至 `{worst_str}`；附加条件：{cond_str}")
            if ch.selection_rationale:
                lines.append(f"- **入选/排序依据**: {ch.selection_rationale}")
            lines.append("")

        if q.choices:
            lines.extend(
                [
                    f"### 完整有序志愿汇总表（共 {len(q.choices)} 席）",
                    "",
                    "| 序号 | 梯度 | 院校与招生单元 | 投档位次P50 | 进组估算 | 目标席位 | 建议专业排序（前6） | 风险分档 |",
                    "| --- | --- | --- | --- | --- | --- | --- | --- |",
                ]
            )
            for ch in q.choices:
                u = ch.unit
                iu = ch.intra_unit
                band_zh = {"RUSH": "冲", "TARGET": "稳", "SAFE": "保"}[ch.strategy_band]
                unit_label = f"{u.institution_name} ({u.institution_code}-{u.unit_code})".replace("|", "/")
                p50_str = str(ch.group_rank_p50) if ch.group_rank_p50 is not None else "待估"
                prob_str = f"{ch.group_admission_score:.1%}"
                seats_str = f"{iu.target_seat_count}/{iu.total_seat_count}"
                if iu.recommended_major_order:
                    maj_order = " > ".join(iu.recommended_major_order[:6])
                elif iu.major_rank_cushions:
                    maj_order = "、".join(mc.major_name for mc in iu.major_rank_cushions[:6])
                else:
                    maj_order = "按组内梯度核定"
                maj_order = maj_order.replace("|", "/").replace("\n", " ")
                lines.append(
                    f"| {ch.order_index} | {band_zh} | {unit_label} | {p50_str} | {prob_str} | {seats_str} | {maj_order} | {iu.risk_tier} |"
                )
            lines.append("")

        if state.repair_history or state.autonomous_stress_summary:
            lines.extend(["## 自主攻防修复与帕累托验收记录", ""])
            if state.autonomous_stress_summary:
                ss = state.autonomous_stress_summary
                base_s = ss.get("baseline_slip_risk")
                shock_s = ss.get("shocked_slip_risk")
                delta_s = ss.get("slip_risk_delta")
                vuln_id = ss.get("most_vulnerable_unit_id") or "无"
                shock_tp = ss.get("shock_type") or "crowding_surge"
                base_fmt = f"{float(base_s):.1%}" if isinstance(base_s, (int, float)) else "-"
                shock_fmt = f"{float(shock_s):.1%}" if isinstance(shock_s, (int, float)) else "-"
                delta_fmt = f"{float(delta_s):+.1%}" if isinstance(delta_s, (int, float)) else "-"
                lines.append(
                    f"- **压力测试基线（`{shock_tp}`）**: 基线滑档率 `{base_fmt}` -> 冲击后滑档率 `{shock_fmt}`（变动 `{delta_fmt}`），最脆弱单元 `{vuln_id}`"
                )
            if state.repair_history:
                lines.extend(
                    [
                        "",
                        "| 轮次 | 修复策略 | 基线指标（滑档率 / 冲击滑档 / CVaR90） | 修复后指标（滑档率 / 冲击滑档 / CVaR90） | 帕累托验收结果 |",
                        "| --- | --- | --- | --- | --- |",
                    ]
                )
                for rec in state.repair_history:
                    bm = rec.before_metrics or {}
                    am = rec.after_metrics or {}
                    b_slip = f"{bm['slip_risk_rate']:.1%}" if "slip_risk_rate" in bm else "-"
                    b_shock = f"{bm['shocked_slip_risk_rate']:.1%}" if "shocked_slip_risk_rate" in bm else "-"
                    b_cvar = f"{bm['cvar_90_downside_loss']:.3f}" if "cvar_90_downside_loss" in bm else "-"
                    a_slip = f"{am['slip_risk_rate']:.1%}" if "slip_risk_rate" in am else "-"
                    a_shock = f"{am['shocked_slip_risk_rate']:.1%}" if "shocked_slip_risk_rate" in am else "-"
                    a_cvar = f"{am['cvar_90_downside_loss']:.3f}" if "cvar_90_downside_loss" in am else "-"
                    if rec.committed:
                        verdict_str = "已采纳并提交"
                    elif rec.accepted:
                        verdict_str = "验收通过（备选）"
                    else:
                        reason = (rec.rejection_reason or "未达帕累托阈值").replace("|", "/").replace("\n", " ")
                        verdict_str = f"拒绝（{reason}）"
                    strat_label = f"`{rec.strategy}` ({rec.rationale})".replace("|", "/").replace("\n", " ")
                    lines.append(
                        f"| R{rec.repair_round} | {strat_label} | {b_slip} / {b_shock} / {b_cvar} | {a_slip} / {a_shock} / {a_cvar} | {verdict_str} |"
                    )
            lines.append("")

        admitted = [c for c in state.evidence_cards if c.status == "admitted"]
        if admitted:
            lines.extend(["## 已采信核验与反证证据", ""])
            for card in admitted:
                lines.append(f"- **[{card.unit_id}] {card.claim}**（来源：{card.source_title}）— {card.source_excerpt}")

        if q.evidence_gaps:
            lines.extend(["", "## 待核查缺口（Evidence Gaps）", ""])
            for gap in q.evidence_gaps[:10]:
                status_str = "已解决" if gap.resolved else f"待核({gap.severity})"
                lines.append(f"- `{gap.unit_id}` [{status_str}] {gap.question}")

        mode = "deterministic"
        llm_summary_note = ""
        if self.model_client is not None:
            resp = self.model_client.complete_json(
                prompt=json.dumps(
                    {
                        "profile": ctx.get("profile"),
                        "top_choices": ctx.get("choices", [])[:5],
                        "admitted_evidence": ctx.get("admitted_evidence", []),
                        "audit_report": ctx.get("audit_report"),
                        "portfolio_metrics": q.portfolio_metrics.model_dump(mode="json") if q.portfolio_metrics else None,
                        "evidence_gaps": [g.model_dump(mode="json") for g in q.evidence_gaps[:10]],
                        "quant_digest": q.quant_digest,
                    },
                    ensure_ascii=False,
                ),
                system=(
                    "You are an objective Gaokao advisory explainer. Return JSON {\"executive_note\": str} in Chinese. "
                    "NEVER invent rank numbers, NEVER claim exact intra-group major admission percentages."
                ),
                schema_name="orchestrator_executive_note_v1",
                reasoning_effort="low",
            )
            if resp.mode == "llm" and resp.parsed and "executive_note" in resp.parsed:
                # Verify LLM prose did not smuggle forbidden intra-group probabilities
                note_candidate = str(resp.parsed["executive_note"])
                if not ArtifactGroundingVerifier.FAKE_INTRA_PROB_RE.search(note_candidate):
                    mode = "llm"
                    llm_summary_note = note_candidate

        if llm_summary_note:
            lines.extend(["", "## 综合分析摘要", "", llm_summary_note])

        draft = "\n".join(lines).strip()
        trace = {
            "role": "Orchestrator",
            "mode": mode,
            "quant_digest": q.quant_digest,
            "choices_rendered": len(q.choices[:12]),
            "table_choices_rendered": len(q.choices),
            "repair_records_rendered": len(state.repair_history),
            "used_llm_note": bool(llm_summary_note),
        }
        return draft, mode, trace
