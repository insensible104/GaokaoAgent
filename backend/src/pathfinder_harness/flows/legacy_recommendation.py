"""Bridge the existing high-stakes flow into the Harness result contract.

The legacy graph remains replaceable and is invoked only through
``LegacyFlowAdapter``.  Its JSON state is preserved as an artifact; it is
never silently promoted to admitted evidence or a real admission outcome.
"""

from __future__ import annotations

from ..domain import Claim, Decision, Gate, GateStatus
from ..adapters.legacy import LegacyFlowAdapter
from ..flows.recommendation_runtime import (
    RecommendationFlowInput,
    RecommendationFlowResult,
)


class LegacyRecommendationFlow:
    """Run the old supervisor behind a Harness-owned recommendation boundary."""

    def __init__(self, adapter: LegacyFlowAdapter) -> None:
        """Create a flow around one injected legacy adapter."""
        self.adapter = adapter

    def run(self, flow_input: RecommendationFlowInput) -> RecommendationFlowResult:
        """Run the legacy graph after Harness-owned profile validation."""
        missing = [
            name
            for name, value in (
                ("score", flow_input.score),
                ("rank", flow_input.rank),
                ("subject_group", flow_input.subject_group),
            )
            if value in (None, "", 0)
        ]
        if missing:
            gate = Gate(
                gate_id=f"gate_{flow_input.run_id}_recommendation",
                status=GateStatus.HUMAN_REVIEW,
                reason=f"missing critical profile fields: {', '.join(missing)}",
            )
            from ..domain import HumanTask

            return RecommendationFlowResult(
                case_id=flow_input.case_id,
                run_id=flow_input.run_id,
                outcome="human_required",
                report_markdown="",
                claim_boundary=flow_input.claim_boundary,
                gate=gate,
                human_task=HumanTask(
                    task_id=f"task_{flow_input.run_id}_recommendation_profile",
                    run_id=flow_input.run_id,
                    kind="profile_missing",
                    prompt="请补充分数、位次和选科组合后再生成志愿方案。",
                    required_fields=missing,
                ),
                blocked_reasons=["critical profile fields are missing"],
            )

        response = self.adapter.run(
            {
                "case_id": flow_input.case_id,
                "run_id": flow_input.run_id,
                "message": flow_input.message,
                "inputs": flow_input.inputs,
                "config": {
                    "recursion_limit": int(flow_input.inputs.get("recursion_limit", 50))
                },
                "claim_boundary": {
                    "evidence_tier": "construction_process",
                    "allowed_claims": [
                        "legacy recommendation flow was invoked through Harness"
                    ],
                    "forbidden_claims": [
                        "real_admission_outcome",
                        "admission_effectiveness",
                    ],
                },
            }
        )
        if response["status"] != "completed":
            failure = response.get("failure") or {}
            reason = str(failure.get("message") or "legacy recommendation flow failed")
            gate = Gate(
                gate_id=f"gate_{flow_input.run_id}_recommendation",
                status=GateStatus.BLOCKED,
                reason=reason,
            )
            return RecommendationFlowResult(
                case_id=flow_input.case_id,
                run_id=flow_input.run_id,
                outcome="blocked",
                claim_boundary=flow_input.claim_boundary,
                artifact_content={
                    "legacy_failure": failure,
                    "legacy_trace": response.get("trace", {}),
                },
                gate=gate,
                blocked_reasons=[reason],
                warnings=[str(failure.get("code") or "legacy_flow_failure")],
            )

        output = response.get("output") or {}
        state = output.get("state", output)
        if state.get("quantitative_blocker"):
            from engines.quantitative_boundary import QUANTITATIVE_BLOCK_MESSAGE

            # Invocation completion does not mean the quantitative evidence passed.
            state = {**state, "game_matrix": None, "report_draft": None,
                     "human_approved": False}
            return RecommendationFlowResult(
                case_id=flow_input.case_id,
                run_id=flow_input.run_id,
                outcome="blocked",
                report_markdown="",
                artifact_content={"legacy_response": response, "state": state},
                gate=Gate(
                    gate_id=f"gate_{flow_input.run_id}_recommendation",
                    status=GateStatus.BLOCKED,
                    reason=QUANTITATIVE_BLOCK_MESSAGE,
                ),
                blocked_reasons=[QUANTITATIVE_BLOCK_MESSAGE],
                warnings=[str(state["quantitative_blocker"].get("code", "quantitative_rejected"))],
                claim_boundary=flow_input.claim_boundary,
            )
        report = state.get("report_draft") or {}
        report_markdown = str(
            report.get("full_markdown")
            or state.get("research_report")
            or state.get("report")
            or ""
        )
        if not report_markdown:
            report_markdown = (
                "Legacy flow completed without a family-facing report draft."
            )
        gate = Gate(
            gate_id=f"gate_{flow_input.run_id}_recommendation",
            status=GateStatus.PASS,
            reason=(
                "legacy flow completed; result is a bounded planning draft, "
                "not an admission outcome"
            ),
        )
        claim = Claim(
            claim_id=f"claim_{flow_input.run_id}_legacy_report",
            text="The legacy recommendation flow produced a reviewable planning draft.",
            evidence_refs=[],
            confidence_boundary="construction_process_only; not an admission outcome",
            status="draft",
        )
        decision = Decision(
            decision_id=f"decision_{flow_input.run_id}_recommendation",
            claim_refs=[claim.claim_id],
            gate_refs=[gate.gate_id],
            status="draft",
            rationale=(
                "Legacy graph output is preserved as a draft artifact under "
                "the Harness claim boundary."
            ),
        )
        return RecommendationFlowResult(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            outcome="completed",
            report_markdown=report_markdown,
            artifact_content={"legacy_response": response, "state": state},
            claims=[claim],
            decision=decision,
            gate=gate,
            claim_boundary=flow_input.claim_boundary,
        )


__all__ = ["LegacyRecommendationFlow"]
