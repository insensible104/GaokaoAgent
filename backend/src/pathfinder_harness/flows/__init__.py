"""Application flows for the PathFinder Harness."""

from .evidence import EvidenceFlow, EvidenceFlowInput, EvidenceFlowResult
from .registry import FlowRegistry, FlowSpec

__all__ = [
    "EvidenceFlow",
    "EvidenceFlowInput",
    "EvidenceFlowResult",
    "FlowRegistry",
    "FlowSpec",
    "LegacySafeRecommendationAdapter",
    "RecommendationFlow",
    "RecommendationFlowInput",
    "RecommendationFlowResult",
    "LegacyRecommendationFlow",
    "HybridRecommendationFlow",
]


def __getattr__(name: str):
    """Load the optional recommendation stack only when it is requested."""
    if name in {
        "LegacySafeRecommendationAdapter",
        "RecommendationFlow",
        "RecommendationFlowInput",
        "RecommendationFlowResult",
    }:
        from . import recommendation

        return getattr(recommendation, name)
    if name == "LegacyRecommendationFlow":
        from .legacy_recommendation import LegacyRecommendationFlow

        return LegacyRecommendationFlow
    if name == "HybridRecommendationFlow":
        from .hybrid_recommendation import HybridRecommendationFlow

        return HybridRecommendationFlow
    raise AttributeError(name)
