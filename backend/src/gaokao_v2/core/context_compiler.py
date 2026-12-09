"""Deterministic per-role context projection compiler enforcing physical isolation."""

from __future__ import annotations

import json
from typing import Any

from .schemas import RunState


def _clip_json(payload: dict[str, Any], token_budget: int) -> dict[str, Any]:
    char_limit = max(500, token_budget * 3)
    raw = json.dumps(payload, ensure_ascii=False)
    if len(raw) <= char_limit:
        return payload
    # Trim non-essential trace/notes if over budget, preserving hard facts.
    trimmed = dict(payload)
    if "choices" in trimmed and isinstance(trimmed["choices"], list) and len(trimmed["choices"]) > 8:
        trimmed["choices"] = trimmed["choices"][:8]
        trimmed["truncated_choices"] = True
    return trimmed


def compile_context(
    state: RunState,
    role: str,
    *,
    unit_id: str | None = None,
    token_budget: int = 4000,
) -> dict[str, Any]:
    """Build strictly isolated context view for each agent role."""
    if role == "evidence_subagent":
        if state.quant_result is None or unit_id is None:
            return {"unit": None, "evidence_gaps": []}
        target_choice = next(
            (c for c in state.quant_result.choices if c.unit.unit_id == unit_id),
            None,
        )
        if target_choice is None:
            return {"unit": None, "evidence_gaps": []}
        u = target_choice.unit
        # Physical isolation: NO applicant score, rank, budget, excluded_cities, notes, or other units!
        view = {
            "unit_id": u.unit_id,
            "institution_code": u.institution_code,
            "institution_name": u.institution_name,
            "unit_code": u.unit_code,
            "target_year": u.target_year,
            "plan_quota": u.plan_quota,
            "tuition_annual": u.tuition_annual,
            "city": u.city,
            "is_remote_campus": u.is_remote_campus,
            "is_sino_foreign": u.is_sino_foreign,
            "lineage_status": u.lineage_status,
            "lineage_chain": u.lineage_chain,
            "majors": [
                {
                    "major_name": m.major_name,
                    "plan_quota": m.plan_quota,
                    "subject_requirement": m.subject_requirement,
                    "notes": m.notes,
                    "historical_min_rank": m.historical_min_rank,
                }
                for m in u.majors
            ],
            "evidence_gaps": [g.model_dump(mode="json") for g in u.evidence_gaps],
        }
        return _clip_json(view, token_budget)

    if role == "plan_auditor":
        # Physical isolation: ONLY 4 read-only objects, NO orchestrator reasoning traces!
        hard_constraints = {}
        if state.profile is not None:
            hard_constraints = {
                "province": state.profile.province,
                "subject_group": state.profile.subject_group,
                "rank": state.profile.rank,
                "score": state.profile.score,
                "preferred_majors": state.profile.preferred_majors,
                "excluded_majors": state.profile.excluded_majors,
                "excluded_cities": state.profile.excluded_cities,
                "max_annual_tuition": state.profile.max_annual_tuition,
                "accept_remote_campus": state.profile.accept_remote_campus,
                "accept_sino_foreign": state.profile.accept_sino_foreign,
                "delivery_mode": state.profile.delivery_mode,
            }
        quant_summary = None
        if state.quant_result is not None:
            quant_summary = {
                "quant_digest": state.quant_result.quant_digest,
                "admission_tier": state.quant_result.admission_tier,
                "blocked_reasons": state.quant_result.blocked_reasons,
                "provisional_reasons": state.quant_result.provisional_reasons,
                "choices": [
                    {
                        "order_index": c.order_index,
                        "unit_id": c.unit.unit_id,
                        "institution_name": c.unit.institution_name,
                        "unit_code": c.unit.unit_code,
                        "city": c.unit.city,
                        "tuition_annual": c.unit.tuition_annual,
                        "is_remote_campus": c.unit.is_remote_campus,
                        "is_sino_foreign": c.unit.is_sino_foreign,
                        "strategy_band": c.strategy_band,
                        "group_admission_score": c.group_admission_score,
                        "safe_anchor_eligible": c.safe_anchor_eligible,
                        "intra_unit": c.intra_unit.model_dump(mode="json"),
                        "prefix_cumulative_reach": c.prefix_cumulative_reach,
                    }
                    for c in state.quant_result.choices
                ],
                "unresolved_p0_gaps": [
                    g.model_dump(mode="json")
                    for g in state.quant_result.evidence_gaps
                    if g.severity == "P0" and not g.resolved
                ],
            }
        view = {
            "hard_constraints": hard_constraints,
            "quant_summary": quant_summary,
            "admitted_evidence": [
                c.model_dump(mode="json") for c in state.evidence_cards if c.status == "admitted"
            ],
            "draft_report": state.draft_report,
        }
        return _clip_json(view, token_budget)

    if role == "orchestrator":
        view = {
            "profile": state.profile.model_dump(mode="json") if state.profile else None,
            "quant_digest": state.quant_result.quant_digest if state.quant_result else None,
            "admission_tier": state.quant_result.admission_tier if state.quant_result else None,
            "choices": [
                {
                    "order_index": c.order_index,
                    "unit_id": c.unit.unit_id,
                    "institution_name": c.unit.institution_name,
                    "unit_code": c.unit.unit_code,
                    "strategy_band": c.strategy_band,
                    "group_rank_p10": c.group_rank_p10,
                    "group_rank_p50": c.group_rank_p50,
                    "group_rank_p90": c.group_rank_p90,
                    "lineage_chain": c.unit.lineage_chain,
                    "data_status": c.unit.data_status,
                    "intra_unit": c.intra_unit.model_dump(mode="json"),
                    "selection_rationale": c.selection_rationale,
                }
                for c in (state.quant_result.choices[:12] if state.quant_result else [])
            ],
            "admitted_evidence": [
                c.model_dump(mode="json") for c in state.evidence_cards if c.status == "admitted"
            ],
            "audit_report": state.audit_report.model_dump(mode="json") if state.audit_report else None,
        }
        return _clip_json(view, token_budget)

    raise ValueError(f"Unknown context compiler role: {role}")
