"""Composable OpportunityFactor plugins matching the domain-agnostic OpportunityFactor Protocol."""

from __future__ import annotations

from gaokao_v2.core.schemas import (
    AdmissionUnit,
    ConcessionProfile,
    FactorContribution,
    HonestIntraUnitMetrics,
)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


class TuitionArbitrageFactor:
    name = "tuition_arbitrage"
    label = "高学费筛选折价"

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        tuition = unit.tuition_annual or 0
        if tuition < 35000:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.0,
                rationale="常规公办/非高学费档，无学费过滤折价",
            )
        raw_disc = _clamp((tuition - 30000) / 70000.0)
        if profile.max_annual_tuition is None or tuition <= profile.max_annual_tuition:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=round(raw_disc, 4),
                rationale=f"年学费 {tuition} 元在预算内，可承接部分竞争者过滤带来的机会折价",
            )
        return FactorContribution(
            factor_name=self.name,
            label=self.label,
            score=0.0,
            rationale="超出预算区间，无有效套利收益",
        )


class RemoteCampusFactor:
    name = "remote_campus_discount"
    label = "异地校区折价"

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        if not unit.is_remote_campus:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.0,
                rationale="主校区培养，无异地校区折价",
            )
        if profile.accept_remote_campus is True:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.65,
                rationale=f"家庭明确接受异地校区（{unit.city or '分校区'}），可享同平台低分窗口",
            )
        if profile.accept_remote_campus is None:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.25,
                rationale="异地校区意愿待定，保留温和折价信号供参考",
            )
        return FactorContribution(
            factor_name=self.name,
            label=self.label,
            score=0.0,
            rationale="不接受异地校区",
        )


class PlanChangeDiffFactor:
    name = "cross_year_plan_diff"
    label = "跨年计划增减 Diff"

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        pd = unit.plan_diff
        if pd is None or pd.prev_plan_quota is None:
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.0,
                rationale="缺上年度同口径招生计划基数",
            )
        delta = pd.plan_quota_delta
        rate = pd.plan_change_rate
        if delta > 0:
            sc = _clamp(rate * 1.4, 0.08, 0.85)
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=round(sc, 4),
                rationale=f"跨年扩招 +{delta} 人（{pd.prev_plan_quota}→{unit.plan_quota}，{rate:+.0%}），名额供给充裕",
            )
        if delta < 0:
            sc = -_clamp(abs(rate) * 0.8, 0.05, 0.40)
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=round(sc, 4),
                rationale=f"跨年缩招 {delta} 人（{pd.prev_plan_quota}→{unit.plan_quota}），竞争略有收紧",
            )
        return FactorContribution(
            factor_name=self.name,
            label=self.label,
            score=0.05,
            rationale=f"跨年总计划持平（{unit.plan_quota} 人）",
        )


class FrontMajorSeatFactor:
    name = "front_major_seat_advantage"
    label = "目标专业席位安全垫"

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        pos_margins = [c.rank_margin for c in intra.major_rank_cushions if c.rank_margin is not None]
        margin_bonus = _clamp(max(pos_margins) / 5000.0, 0.0, 0.45) if pos_margins else 0.0
        sc = _clamp(0.68 * intra.target_seat_share + 0.32 * margin_bonus)
        return FactorContribution(
            factor_name=self.name,
            label=self.label,
            score=round(sc, 4),
            rationale=f"目标专业占 {intra.target_seat_count}/{intra.total_seat_count} 席（{intra.target_seat_share:.0%}）",
        )


class RegimeBreakCautionFactor:
    name = "regime_break_caution"
    label = "非平稳改码与锚点风险"

    def evaluate(
        self,
        profile: ConcessionProfile,
        unit: AdmissionUnit,
        intra: HonestIntraUnitMetrics,
    ) -> FactorContribution:
        if unit.lineage_status == "regime_break":
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=-0.35,
                rationale="跨年专业组发生拆分/大幅重构（非平稳），已自动放宽方差与预警",
            )
        if unit.lineage_status == "lineage_matched_recode":
            return FactorContribution(
                factor_name=self.name,
                label=self.label,
                score=0.30,
                rationale="跨年专业包谱系高重合对应，修正改码造成的历史位次信息差",
            )
        return FactorContribution(
            factor_name=self.name,
            label=self.label,
            score=0.0,
            rationale="同码延续或常规状态",
        )


DEFAULT_OPPORTUNITY_FACTORS = [
    TuitionArbitrageFactor(),
    RemoteCampusFactor(),
    PlanChangeDiffFactor(),
    FrontMajorSeatFactor(),
    RegimeBreakCautionFactor(),
]
