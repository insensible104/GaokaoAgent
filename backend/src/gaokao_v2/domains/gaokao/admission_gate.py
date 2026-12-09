"""Two-tier admission gate delegating strict Tier-1 checks to engines.group_year_history."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import pandas as pd

from engines.group_year_history import HistoryAdmissionError, build_group_year_history
from gaokao_v2.core.schemas import EvidenceGap


TIER1_REASONS = {
    "missing_or_invalid_target_year",
    "missing_or_invalid_as_of",
    "as_of_after_target_year",
    "invalid_year",
    "multiple_group_identities",
    "unavailable_as_of",
    "missing_identity:province",
    "missing_identity:subject_group",
    "missing_identity:school_code",
    "missing_identity:major_group",
}


@dataclass
class AdmissionGateDecision:
    unit_id: str
    tier: Literal["OFFICIAL", "PROVISIONAL", "BLOCKED"]
    annual_bucket_count: int
    official_observation_count: int
    tier1_block_reasons: list[str] = field(default_factory=list)
    tier2_provisional_reasons: list[str] = field(default_factory=list)
    evidence_gaps: list[EvidenceGap] = field(default_factory=list)
    history_df: pd.DataFrame | None = None


def evaluate_two_tier_admission(
    raw_history: pd.DataFrame,
    *,
    unit_id: str,
    target_year: int,
    as_of: str | None,
    allow_provisional: bool = True,
    lineage_matched: bool = False,
    regime_break: bool = False,
    missing_major_anchors: bool = False,
) -> AdmissionGateDecision:
    """Enforce Tier-1 hard invariants via build_group_year_history while classifying Tier-2 gaps."""
    try:
        hist = build_group_year_history(raw_history, target_year=target_year, as_of=as_of)
    except HistoryAdmissionError as exc:
        return AdmissionGateDecision(
            unit_id=unit_id,
            tier="BLOCKED",
            annual_bucket_count=0,
            official_observation_count=0,
            tier1_block_reasons=[str(exc)],
        )

    meta = hist.attrs.get("history_admission", {})
    reasons = list(meta.get("reasons", []))
    bucket_count = int(meta.get("annual_bucket_count", 0))
    official_count = int(meta.get("admitted_observation_count", 0))

    t1: list[str] = []
    t2: list[str] = []
    for r in reasons:
        if r in TIER1_REASONS or r.startswith("conflicting_") or r.startswith("missing_identity:"):
            t1.append(r)
        elif r == "no_prior_observations":
            if allow_provisional:
                t2.append(r)
            else:
                t1.append(r)
        else:
            t2.append(r)

    if t1:
        return AdmissionGateDecision(
            unit_id=unit_id,
            tier="BLOCKED",
            annual_bucket_count=bucket_count,
            official_observation_count=official_count,
            tier1_block_reasons=sorted(set(t1)),
            tier2_provisional_reasons=sorted(set(t2)),
            history_df=hist,
        )

    gaps: list[EvidenceGap] = []
    if not t2 and official_count > 0:
        return AdmissionGateDecision(
            unit_id=unit_id,
            tier="OFFICIAL",
            annual_bucket_count=bucket_count,
            official_observation_count=official_count,
            history_df=hist,
        )

    if not allow_provisional:
        return AdmissionGateDecision(
            unit_id=unit_id,
            tier="BLOCKED",
            annual_bucket_count=bucket_count,
            official_observation_count=official_count,
            tier1_block_reasons=sorted(set(t2)) or ["provisional_disallowed"],
            history_df=hist,
        )

    if "rank_proxy_only" in t2:
        gaps.append(
            EvidenceGap(
                gap_id=f"{unit_id}:proxy_rank",
                unit_id=unit_id,
                category="proxy_rank_only",
                severity="P1",
                question="当前仅含分专业最低位次代理，缺少官方院校专业组投档线与公开可用时间校验。",
            )
        )
    if lineage_matched:
        t2.append("lineage_derived_recode")
        gaps.append(
            EvidenceGap(
                gap_id=f"{unit_id}:lineage_recode",
                unit_id=unit_id,
                category="regime_break" if regime_break else "proxy_rank_only",
                severity="P1",
                question="跨年组号发生调整，当前通过专业集合谱系匹配关联往年数据，需核对当年章程是否变更竞争范围。",
            )
        )
    if regime_break:
        t2.append("non_stationary_regime")
        gaps.append(
            EvidenceGap(
                gap_id=f"{unit_id}:regime_break",
                unit_id=unit_id,
                category="regime_break",
                severity="P0",
                question="该组发生跨年拆并或大幅重构，历史分布非平稳，已拉宽预测区间并需人工复核。",
            )
        )
    if missing_major_anchors or "no_prior_observations" in t2:
        gaps.append(
            EvidenceGap(
                gap_id=f"{unit_id}:missing_major_anchor",
                unit_id=unit_id,
                category="missing_major_anchor",
                severity="P0" if "no_prior_observations" in t2 else "P1",
                question="部分或全部专业缺直接对应的往年分专业录取位次锚点，禁止用组线充数。",
            )
        )

    return AdmissionGateDecision(
        unit_id=unit_id,
        tier="PROVISIONAL",
        annual_bucket_count=bucket_count,
        official_observation_count=official_count,
        tier2_provisional_reasons=sorted(set(t2)),
        evidence_gaps=gaps,
        history_df=hist,
    )
