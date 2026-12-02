"""Harness-owned execution contract for the real recommendation flow.

The flow is intentionally adapter-driven. It can wrap the legacy LangGraph
runner or a future native implementation, while Runtime only persists its
typed result and never imports LangGraph.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from ..domain import Claim, ContractModel, Decision, Gate, GateStatus, HumanTask


class RecommendationFlowInput(ContractModel):
    """Minimal input contract for Runtime-facing recommendation stages."""

    case_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    message: str = ""
    score: int | None = None
    rank: int | None = None
    subject_group: str = ""
    inputs: dict[str, Any] = Field(default_factory=dict)
    claim_boundary: str = "construction_process_only"


class RecommendationFlowResult(ContractModel):
    """Minimal result envelope consumed by Runtime and its projections."""

    case_id: str
    run_id: str
    outcome: str
    report_markdown: str = ""
    artifact_content: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    decision: Decision | None = None
    gate: Gate
    human_task: HumanTask | None = None
    claim_boundary: str
    blocked_reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @classmethod
    def completed(
        cls,
        *,
        case_id: str,
        run_id: str,
        report_markdown: str,
        claim_boundary: str,
        artifact_content: dict[str, Any] | None = None,
        claims: list[Claim] | None = None,
        decision: Decision | None = None,
    ) -> RecommendationFlowResult:
        return cls(
            case_id=case_id,
            run_id=run_id,
            outcome="completed",
            report_markdown=report_markdown,
            artifact_content=artifact_content or {},
            claims=claims or [],
            decision=decision,
            gate=Gate(
                gate_id=f"gate_{run_id}_recommendation",
                status=GateStatus.PASS,
                reason=(
                    "recommendation flow execution completed; output remains "
                    "within claim boundary"
                ),
            ),
            claim_boundary=claim_boundary,
        )
