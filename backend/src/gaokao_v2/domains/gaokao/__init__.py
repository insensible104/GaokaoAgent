"""Guangdong & mock Zhejiang domain adapters, lineage, admission gate, and honest quant engine."""

from .admission_gate import AdmissionGateDecision, evaluate_two_tier_admission
from .evidence_store import LocalCuratedEvidenceConnector
from .guangdong_adapter import GuangdongAdapter
from .lineage import GroupLineageResolver, LineageLink, LineageResolution
from .mock_zhejiang_adapter import MockZhejiangAdapter
from .quant_engine import QuantEngine

__all__ = [
    "AdmissionGateDecision",
    "GroupLineageResolver",
    "GuangdongAdapter",
    "LineageLink",
    "LineageResolution",
    "LocalCuratedEvidenceConnector",
    "MockZhejiangAdapter",
    "QuantEngine",
    "evaluate_two_tier_admission",
]
