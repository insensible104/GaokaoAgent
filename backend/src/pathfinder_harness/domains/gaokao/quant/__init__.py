"""Typed quantitative decision boundary for GaokaoAgent."""

from .adapter import QuantDomainAdapter, QuantEvaluation
from .contracts import (
    FactorDirection,
    FactorDefinition,
    FactorObservation,
    GroupAdmissionDecision,
    MajorAssignmentDecision,
    OpportunityDecision,
    PolicyEvaluation,
    PortfolioDecision,
    QuantDecision,
)
from .policy import DecisionPolicy
from .registry import FactorRegistry, build_default_factor_registry
from .shadow import QuantPromotionGate, QuantShadowEvaluation

__all__ = [
    "FactorDirection",
    "FactorDefinition",
    "FactorObservation",
    "FactorRegistry",
    "GroupAdmissionDecision",
    "MajorAssignmentDecision",
    "OpportunityDecision",
    "PolicyEvaluation",
    "PortfolioDecision",
    "QuantDecision",
    "QuantDomainAdapter",
    "QuantEvaluation",
    "DecisionPolicy",
    "QuantPromotionGate",
    "QuantShadowEvaluation",
    "build_default_factor_registry",
]
