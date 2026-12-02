"""Explicit registry for versioned Gaokao quant factors."""

from __future__ import annotations

from collections.abc import Iterable

from .contracts import FactorDefinition, FactorDirection, FactorObservation

DEFAULT_FACTOR_VERSION = "1.0.0"


class FactorRegistry:
    """Ordered factor registry with definition/observation compatibility checks."""

    def __init__(self, definitions: Iterable[FactorDefinition] = ()) -> None:
        self._definitions: dict[str, FactorDefinition] = {}
        for definition in definitions:
            self.register(definition)

    def register(self, definition: FactorDefinition) -> None:
        """Register one factor definition and reject duplicate identifiers."""
        if definition.factor_id in self._definitions:
            raise ValueError(f"Factor already registered: {definition.factor_id}")
        self._definitions[definition.factor_id] = definition

    def get(self, factor_id: str) -> FactorDefinition | None:
        """Return a definition or ``None`` for an unknown factor."""
        return self._definitions.get(factor_id)

    def require(self, factor_id: str) -> FactorDefinition:
        """Return a definition or fail closed for an unknown factor."""
        definition = self.get(factor_id)
        if definition is None:
            raise KeyError(f"Unknown factor: {factor_id}")
        return definition

    def all(self) -> tuple[FactorDefinition, ...]:
        """Return definitions in deterministic registration order."""
        return tuple(self._definitions.values())

    def validate_observation(self, observation: FactorObservation) -> FactorObservation:
        """Ensure an observation points to the exact registered factor version."""
        definition = self.require(observation.factor_id)
        if observation.factor_version != definition.factor_version:
            raise ValueError(
                f"Factor version mismatch for {observation.factor_id}: "
                f"{observation.factor_version} != {definition.factor_version}"
            )
        if observation.family != definition.family:
            raise ValueError(
                f"Factor family mismatch for {observation.factor_id}: "
                f"{observation.family} != {definition.family}"
            )
        return observation


def _definition(
    factor_id: str,
    name: str,
    family: str,
    formula_or_rule: str,
    input_fields: tuple[str, ...],
    *,
    direction: FactorDirection = FactorDirection.NEUTRAL,
    source_refs: tuple[str, ...] = (),
) -> FactorDefinition:
    return FactorDefinition(
        factor_id=factor_id,
        factor_version=DEFAULT_FACTOR_VERSION,
        name=name,
        family=family,
        direction=direction,
        formula_or_rule=formula_or_rule,
        input_fields=list(input_fields),
        normalization="clamp_to_[0,1] unless raw_value is retained",
        missing_policy="preserve uncertainty and lower confidence; do not impute outcome",
        data_vintage="bound_at_recommendation_input",
        source_refs=list(source_refs),
    )


def build_default_factor_registry() -> FactorRegistry:
    """Build the current deterministic factor definitions."""
    return FactorRegistry(
        (
            _definition(
                "gaokao.rank_buffer",
                "Rank buffer",
                "admission_margin",
                "min_rank_pred - user_rank normalized by uncertainty_width",
                ("min_rank_pred", "user_rank", "uncertainty_width"),
            ),
            _definition(
                "gaokao.history_stability",
                "Historical cutoff stability",
                "historical_cutoff",
                "one minus normalized historical min-rank span",
                ("historical_min_ranks",),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.data_confidence",
                "Historical data confidence",
                "data_quality",
                "coverage, quota stability, stability, and volatility penalty",
                ("historical_min_ranks", "quota_stability"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.trend",
                "Historical trend",
                "historical_cutoff",
                "rank-time slope normalized by user rank",
                ("historical_min_ranks", "user_rank"),
            ),
            _definition(
                "gaokao.quota_stability",
                "Quota stability",
                "enrollment_plan",
                "structured enrollment-plan stability score",
                ("quota_stability",),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.group_admission_probability",
                "Group admission probability",
                "admission_probability",
                "existing calibrated or deterministic group probability",
                ("admission_prob",),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.relative_lift",
                "Relative lift",
                "market_arbitrage",
                "candidate value relative to same-rank counterfactual",
                ("school_major_score", "major_utility_mean", "rank"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.market_discount",
                "Market discount",
                "market_arbitrage",
                "evidence-weighted structural and behavioral discount",
                ("market_evidence_cards", "quota", "major_list"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.personal_acceptability",
                "Personal acceptability",
                "student_fit",
                "student-specific willingness to absorb candidate sacrifices",
                ("profile", "major_options", "city_preference_score"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.sacrifice_cost",
                "Sacrifice cost",
                "student_fit",
                "weighted cost of region, major, tuition, campus, pathway, and adjustment",
                ("profile", "major_options", "tail_assignment_risk"),
                direction=FactorDirection.RISK,
            ),
            _definition(
                "gaokao.front_major_hit_probability",
                "Front-major hit probability",
                "within_group_assignment",
                "P(front major | group admitted) from quota and utility context",
                ("major_options", "preferred_majors", "group_admission_prob"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.assignment_opportunity",
                "Within-group assignment opportunity",
                "within_group_assignment",
                "probability-weighted utility opportunity among admitted group majors",
                ("major_options", "major_utility_mean", "major_utility_dispersion"),
                direction=FactorDirection.SUPPORT,
            ),
            _definition(
                "gaokao.tail_assignment_risk",
                "Tail assignment risk",
                "within_group_assignment",
                "risk of assignment to a low-utility or unacceptable group major",
                ("major_options", "tail_assignment_risk"),
                direction=FactorDirection.RISK,
            ),
            _definition(
                "gaokao.rebound_risk",
                "Opportunity rebound risk",
                "market_arbitrage",
                "risk that a discovered discount is erased by attention or demand rebound",
                ("market_evidence_cards", "publicity_heat_score", "segment_demand_score"),
                direction=FactorDirection.RISK,
            ),
        )
    )


__all__ = [
    "DEFAULT_FACTOR_VERSION",
    "FactorRegistry",
    "build_default_factor_registry",
]
