"""Select the typed deterministic planner or legacy supervisor by Case shape."""

from __future__ import annotations

from typing import Any

from models.user_profile import UserProfile
from recommendation.data_vintage import RecommendationDataVintage

from .legacy_recommendation import LegacyRecommendationFlow
from .recommendation import RecommendationFlow, RecommendationFlowInput
from .recommendation_runtime import (
    RecommendationFlowInput as RuntimeRecommendationFlowInput,
)


class HybridRecommendationFlow:
    """Use the native typed flow when a frozen candidate bundle is supplied."""

    def __init__(
        self,
        legacy_flow: LegacyRecommendationFlow,
        deterministic_flow: RecommendationFlow | None = None,
    ) -> None:
        self.legacy_flow = legacy_flow
        self.deterministic_flow = deterministic_flow or RecommendationFlow()

    def run(self, flow_input: RuntimeRecommendationFlowInput) -> Any:
        """Run a frozen typed bundle, otherwise invoke the legacy graph adapter."""
        inputs = flow_input.inputs
        if inputs.get("candidates") and inputs.get("data_vintage"):
            typed_input = RecommendationFlowInput(
                case_id=flow_input.case_id,
                run_id=flow_input.run_id,
                target_year=int(inputs.get("target_year", 2026)),
                profile=UserProfile.model_validate(
                    inputs.get(
                        "profile",
                        {
                            "score": flow_input.score,
                            "rank": flow_input.rank,
                            "subject_group": flow_input.subject_group,
                        },
                    )
                ),
                candidates=list(inputs["candidates"]),
                data_vintage=RecommendationDataVintage.model_validate(inputs["data_vintage"]),
                evidence=list(inputs.get("evidence") or []),
                max_choices=int(inputs.get("max_choices", 6)),
            )
            return self.deterministic_flow.run(typed_input)
        return self.legacy_flow.run(flow_input)


__all__ = ["HybridRecommendationFlow"]
