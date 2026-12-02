"""Bounded GaokaoAgent migration slice for the Harness.

The pipeline keeps the existing deterministic recommendation flow as the
Profile/Quant boundary. Research is a typed, non-evidence proposal stage, and
RiskGuardian is the only stage that can block delivery before Synthesizer.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
from typing import Any

from pydantic import Field

from .adapters.model_adapter import (
    FakeModelAdapter,
    ModelAdapter,
    ModelProposal,
    ModelRequest,
)
from .agent_protocol import AgentProtocol
from .contracts import AgentMessage
from .domain import ContractModel, Gate, GateStatus, HumanTask
from .flows.recommendation import (
    RecommendationClaim,
    RecommendationClaimBoundary,
    RecommendationFlow,
    RecommendationFlowInput,
    RecommendationFlowResult,
    RecommendationOutcome,
)

PIPELINE_ROLE_ORDER: tuple[str, ...] = (
    "ProfileWorker",
    "QuantWorker",
    "ResearchWorker",
    "RiskGuardian",
    "Synthesizer",
)


class PipelineOutcome(StrEnum):
    """Terminal status of the bounded migration pipeline."""

    COMPLETED = "completed"
    HUMAN_REQUIRED = "human_required"
    BLOCKED = "blocked"


class RoleTraceStatus(StrEnum):
    """Status of one role task in the in-memory migration trace."""

    COMPLETED = "completed"
    HUMAN_REQUIRED = "human_required"
    BLOCKED = "blocked"


class ProviderStatus(ContractModel):
    """Explicit provider boundary for the ResearchWorker."""

    requested_provider: str = "deepseek"
    configured: bool = False
    active_provider: str = "fixture"
    model: str = "fixture-model"
    reason: str = "DeepSeek is not configured; deterministic fixture adapter is active."


class RoleTrace(ContractModel):
    """Auditable output summary for one bounded role task."""

    role: str
    task_id: str
    status: RoleTraceStatus
    message_ids: list[str] = Field(default_factory=list)
    output_refs: list[str] = Field(default_factory=list)
    provider: str | None = None
    notes: list[str] = Field(default_factory=list)


class PipelineResult(ContractModel):
    """Typed result for one bounded GaokaoAgent migration execution."""

    case_id: str
    run_id: str
    outcome: PipelineOutcome
    role_order: tuple[str, ...] = PIPELINE_ROLE_ORDER
    role_traces: list[RoleTrace] = Field(default_factory=list)
    task_messages: list[AgentMessage] = Field(default_factory=list)
    gates: list[Gate] = Field(default_factory=list)
    human_task: HumanTask | None = None
    provider_status: ProviderStatus
    recommendation: RecommendationFlowResult | None = None
    research_proposal: ModelProposal | None = None
    claim_boundary: RecommendationClaimBoundary | None = None
    claims: list[RecommendationClaim] = Field(default_factory=list)
    report_draft: str = ""
    blocked_reasons: list[str] = Field(default_factory=list)


def _fixture_response(_: ModelRequest, response_model: type[Any] | None) -> Any:
    """Return a typed proposal without presenting it as provider evidence."""
    del response_model
    return ModelProposal(
        candidate="fixture research candidate",
        rationale="Fixture-only research proposal; it is not admitted evidence.",
    )


class GaokaoPipeline:
    """Run the fixed five-role migration slice without changing Runtime."""

    def __init__(
        self,
        *,
        recommendation_flow: RecommendationFlow | None = None,
        model_adapter: ModelAdapter | None = None,
        research_adapter: ModelAdapter | None = None,
    ) -> None:
        """Create the pipeline with one explicit adapter injection seam.

        ``research_adapter`` remains as a compatibility alias for callers of
        the earlier narrow ResearchWorker API.  The public selection boundary
        is now ``model_adapter`` so Bootstrap and Runtime can pass the same
        configured adapter without constructing a second provider.
        """
        if model_adapter is not None and research_adapter is not None:
            raise ValueError("pass model_adapter or research_adapter, not both")
        self.recommendation_flow = recommendation_flow or RecommendationFlow()
        selected_adapter = model_adapter if model_adapter is not None else research_adapter
        self.model_adapter = selected_adapter or FakeModelAdapter(_fixture_response, model="fixture-model")
        self.research_adapter = self.model_adapter
        self.provider_status = self._provider_status(self.model_adapter)

    def run(
        self,
        flow_input: RecommendationFlowInput,
        *,
        research_stage: Callable[
            [RecommendationFlowInput, RecommendationFlowResult], ModelProposal
        ]
        | None = None,
    ) -> PipelineResult:
        """Execute roles in order and stop at the first hard boundary."""
        recommendation = self.recommendation_flow.run(flow_input)
        traces: list[RoleTrace] = []
        messages: list[AgentMessage] = []
        gates: list[Gate] = []
        protocol = AgentProtocol()

        profile_task = self._task_id(flow_input.run_id, "ProfileWorker")
        profile_message = protocol.proposal(
            message_id=f"message_{profile_task}",
            task_id=profile_task,
            role="ProfileWorker",
            proposal=recommendation.profile_audit.model_dump(mode="json"),
        )
        messages.append(profile_message)
        if recommendation.profile_audit.status != "passed":
            human_task = self._profile_human_task(flow_input, recommendation)
            traces.append(
                RoleTrace(
                    role="ProfileWorker",
                    task_id=profile_task,
                    status=RoleTraceStatus.HUMAN_REQUIRED,
                    message_ids=[profile_message.message_id],
                    notes=list(recommendation.profile_audit.missing_fields),
                )
            )
            gates.append(
                Gate(
                    gate_id=f"gate_{flow_input.run_id}_profile",
                    status=GateStatus.HUMAN_REVIEW,
                    reason="critical profile fields require human input",
                )
            )
            return PipelineResult(
                case_id=flow_input.case_id,
                run_id=flow_input.run_id,
                outcome=PipelineOutcome.HUMAN_REQUIRED,
                role_traces=traces,
                task_messages=messages,
                gates=gates,
                human_task=human_task,
                provider_status=self.provider_status,
                recommendation=recommendation,
                claim_boundary=recommendation.claim_boundary,
            )

        traces.append(
            RoleTrace(
                role="ProfileWorker",
                task_id=profile_task,
                status=RoleTraceStatus.COMPLETED,
                message_ids=[profile_message.message_id],
                notes=["delegated to existing deterministic RecommendationFlow"],
            )
        )
        gates.append(
            Gate(
                gate_id=f"gate_{flow_input.run_id}_profile",
                status=GateStatus.PASS,
                reason="profile audit passed",
            )
        )

        quant_task = self._task_id(flow_input.run_id, "QuantWorker")
        quant_message = protocol.proposal(
            message_id=f"message_{quant_task}",
            task_id=quant_task,
            role="QuantWorker",
            proposal={
                "item_count": len(recommendation.quant_plan.items),
                "decision_count": len(recommendation.quant_plan.decisions),
                "factor_observation_count": sum(
                    len(decision.factor_observations)
                    for decision in recommendation.quant_plan.decisions
                ),
                "policy_version": recommendation.quant_plan.policy_version,
                "data_vintage": recommendation.quant_plan.data_vintage,
                "portfolio_decision": bool(recommendation.quant_plan.portfolio_decision),
                "outcome": recommendation.outcome.value,
            },
            evidence_refs=[item.evidence_id for item in recommendation.evidence],
        )
        messages.append(quant_message)
        if not recommendation.quant_plan.items:
            traces.append(
                RoleTrace(
                    role="QuantWorker",
                    task_id=quant_task,
                    status=RoleTraceStatus.BLOCKED,
                    message_ids=[quant_message.message_id],
                    notes=["deterministic quant stage did not produce a plan"],
                )
            )
            gates.append(
                Gate(
                    gate_id=f"gate_{flow_input.run_id}_quant",
                    status=GateStatus.BLOCKED,
                    reason="deterministic recommendation flow did not produce quant output",
                )
            )
        else:
            traces.append(
                RoleTrace(
                    role="QuantWorker",
                    task_id=quant_task,
                    status=RoleTraceStatus.COMPLETED,
                    message_ids=[quant_message.message_id],
                    output_refs=[item.candidate_id for item in recommendation.quant_plan.items],
                    notes=["delegated to existing deterministic RecommendationFlow/tool plane"],
                )
            )
            gates.append(
                Gate(
                    gate_id=f"gate_{flow_input.run_id}_quant",
                    status=GateStatus.PASS,
                    reason="deterministic quant plan produced",
                )
            )

        if recommendation.outcome is not RecommendationOutcome.COMPLETED:
            return self._blocked_before_research(
                flow_input,
                recommendation,
                traces,
                messages,
                gates,
            )

        research_task = self._task_id(flow_input.run_id, "ResearchWorker")
        try:
            if research_stage is None:
                model_call = self.research_adapter.complete(
                    ModelRequest(
                        messages=[
                            {
                                "role": "user",
                                "content": (
                                    "Return one bounded research proposal for this deterministic "
                                    f"recommendation case: {flow_input.case_id}."
                                ),
                            }
                        ],
                        prompt_version="gaokao-pipeline-research:v1",
                        model_version=self.provider_status.model,
                        metadata={"case_id": flow_input.case_id, "evidence_is_not_created": True},
                    ),
                    ModelProposal,
                )
                research_proposal = model_call.output
                research_provider = model_call.trace.provider
            else:
                research_proposal = research_stage(flow_input, recommendation)
                research_provider = self.provider_status.active_provider
        except Exception as exc:
            reason = f"ResearchWorker typed adapter failed: {exc}"
            research_message = protocol.proposal(
                message_id=f"message_{research_task}",
                task_id=research_task,
                role="ResearchWorker",
                proposal={"status": "blocked", "reason": reason},
            )
            messages.append(research_message)
            traces.append(
                RoleTrace(
                    role="ResearchWorker",
                    task_id=research_task,
                    status=RoleTraceStatus.BLOCKED,
                    message_ids=[research_message.message_id],
                    provider=self.provider_status.active_provider,
                    notes=[reason],
                )
            )
            gates.append(
                Gate(
                    gate_id=f"gate_{flow_input.run_id}_research",
                    status=GateStatus.BLOCKED,
                    reason=reason,
                )
            )
            return self._blocked_result(
                flow_input,
                recommendation,
                traces,
                messages,
                gates,
                [reason],
            )

        research_message = protocol.proposal(
            message_id=f"message_{research_task}",
            task_id=research_task,
            role="ResearchWorker",
            proposal=research_proposal.model_dump(mode="json"),
            evidence_refs=[item.evidence_id for item in recommendation.evidence],
        )
        messages.append(research_message)
        traces.append(
            RoleTrace(
                role="ResearchWorker",
                task_id=research_task,
                status=RoleTraceStatus.COMPLETED,
                message_ids=[research_message.message_id],
                provider=research_provider,
                notes=["proposal only; no evidence admission occurs here"],
            )
        )
        gates.append(
            Gate(
                gate_id=f"gate_{flow_input.run_id}_research",
                status=GateStatus.PASS,
                reason="typed research proposal returned without evidence admission",
            )
        )

        risk_task = self._task_id(flow_input.run_id, "RiskGuardian")
        admitted_ids = {item.evidence_id for item in recommendation.evidence}
        risk_reasons = self._risk_reasons(recommendation, admitted_ids)
        risk_message = protocol.critique(
            message_id=f"message_{risk_task}",
            task_id=risk_task,
            role="RiskGuardian",
            critique=("; ".join(risk_reasons) if risk_reasons else "admitted evidence and claim boundary passed"),
            evidence_refs=sorted(admitted_ids),
        )
        messages.append(risk_message)
        risk_status = RoleTraceStatus.BLOCKED if risk_reasons else RoleTraceStatus.COMPLETED
        traces.append(
            RoleTrace(
                role="RiskGuardian",
                task_id=risk_task,
                status=risk_status,
                message_ids=[risk_message.message_id],
                output_refs=sorted(admitted_ids),
                notes=risk_reasons or ["2026 outcome and guarantee claims remain forbidden"],
            )
        )
        gates.append(
            Gate(
                gate_id=f"gate_{flow_input.run_id}_risk",
                status=GateStatus.BLOCKED if risk_reasons else GateStatus.PASS,
                reason=("; ".join(risk_reasons) if risk_reasons else "claim and evidence risk checks passed"),
            )
        )
        if risk_reasons:
            return self._blocked_result(
                flow_input,
                recommendation,
                traces,
                messages,
                gates,
                risk_reasons,
                research_proposal=research_proposal,
            )

        report = self._bounded_report(recommendation)
        synth_task = self._task_id(flow_input.run_id, "Synthesizer")
        synth_message = protocol.summary(
            message_id=f"message_{synth_task}",
            task_id=synth_task,
            role="Synthesizer",
            summary=report,
            claim_refs=[claim.claim_id for claim in recommendation.claims],
            evidence_refs=sorted(admitted_ids),
        )
        messages.append(synth_message)
        traces.append(
            RoleTrace(
                role="Synthesizer",
                task_id=synth_task,
                status=RoleTraceStatus.COMPLETED,
                message_ids=[synth_message.message_id],
                output_refs=[claim.claim_id for claim in recommendation.claims],
                notes=["bounded report draft only; no outcome claim"],
            )
        )
        gates.append(
            Gate(
                gate_id=f"gate_{flow_input.run_id}_synthesizer",
                status=GateStatus.PASS,
                reason="bounded report draft generated after RiskGuardian pass",
            )
        )
        return PipelineResult(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            outcome=PipelineOutcome.COMPLETED,
            role_traces=traces,
            task_messages=messages,
            gates=gates,
            provider_status=self.provider_status,
            recommendation=recommendation,
            research_proposal=research_proposal,
            claim_boundary=recommendation.claim_boundary,
            claims=recommendation.claims,
            report_draft=report,
        )

    def _blocked_before_research(
        self,
        flow_input: RecommendationFlowInput,
        recommendation: RecommendationFlowResult,
        traces: list[RoleTrace],
        messages: list[AgentMessage],
        gates: list[Gate],
    ) -> PipelineResult:
        """Convert an upstream deterministic stop into an explicit risk block."""
        research_task = self._task_id(flow_input.run_id, "ResearchWorker")
        reason = self._evidence_reason(recommendation)
        research_message = AgentProtocol().proposal(
            message_id=f"message_{research_task}",
            task_id=research_task,
            role="ResearchWorker",
            proposal={"status": "blocked", "reason": reason},
        )
        messages.append(research_message)
        traces.append(
            RoleTrace(
                role="ResearchWorker",
                task_id=research_task,
                status=RoleTraceStatus.BLOCKED,
                message_ids=[research_message.message_id],
                notes=["cannot turn a model proposal into admitted evidence"],
            )
        )
        risk_task = self._task_id(flow_input.run_id, "RiskGuardian")
        risk_message = AgentProtocol().critique(
            message_id=f"message_{risk_task}",
            task_id=risk_task,
            role="RiskGuardian",
            critique=reason,
        )
        messages.append(risk_message)
        traces.append(
            RoleTrace(
                role="RiskGuardian",
                task_id=risk_task,
                status=RoleTraceStatus.BLOCKED,
                message_ids=[risk_message.message_id],
                notes=[reason],
            )
        )
        gates.append(
            Gate(
                gate_id=f"gate_{flow_input.run_id}_risk",
                status=GateStatus.BLOCKED,
                reason=reason,
            )
        )
        return self._blocked_result(
            flow_input,
            recommendation,
            traces,
            messages,
            gates,
            [reason],
        )

    def _blocked_result(
        self,
        flow_input: RecommendationFlowInput,
        recommendation: RecommendationFlowResult,
        traces: list[RoleTrace],
        messages: list[AgentMessage],
        gates: list[Gate],
        reasons: list[str],
        *,
        research_proposal: ModelProposal | None = None,
    ) -> PipelineResult:
        return PipelineResult(
            case_id=flow_input.case_id,
            run_id=flow_input.run_id,
            outcome=PipelineOutcome.BLOCKED,
            role_traces=traces,
            task_messages=messages,
            gates=gates,
            provider_status=self.provider_status,
            recommendation=recommendation,
            research_proposal=research_proposal,
            claim_boundary=recommendation.claim_boundary,
            claims=recommendation.claims,
            blocked_reasons=reasons,
        )

    @staticmethod
    def _task_id(run_id: str, role: str) -> str:
        return f"task_{run_id}_{role}"

    @staticmethod
    def _provider_status(adapter: ModelAdapter) -> ProviderStatus:
        provider = getattr(adapter, "provider", "fixture")
        model = getattr(adapter, "model", "fixture-model")
        provider_name = str(provider).strip().lower() or "fixture"
        if provider_name in {"fake", "fixture"}:
            return ProviderStatus(model=model, active_provider="fixture")
        return ProviderStatus(
            configured=True,
            requested_provider=provider_name,
            active_provider=provider_name,
            model=model,
            reason="Explicit configured ModelAdapter injection is active.",
        )

    @staticmethod
    def _profile_human_task(
        flow_input: RecommendationFlowInput,
        recommendation: RecommendationFlowResult,
    ) -> HumanTask:
        missing = recommendation.profile_audit.missing_fields
        return HumanTask(
            task_id=f"{flow_input.run_id}-profile-review",
            run_id=flow_input.run_id,
            kind="profile_missing",
            prompt="Provide the missing score, rank, and subject group before recommendation.",
            required_fields=missing,
        )

    @staticmethod
    def _evidence_reason(recommendation: RecommendationFlowResult) -> str:
        if not recommendation.evidence:
            return "RiskGuardian blocked: no admitted evidence is available."
        return "RiskGuardian blocked: evidence is not admitted or is generated."

    @staticmethod
    def _risk_reasons(
        recommendation: RecommendationFlowResult,
        admitted_ids: set[str],
    ) -> list[str]:
        reasons: list[str] = []
        if not admitted_ids:
            reasons.append("RiskGuardian blocked: no admitted evidence is available.")
        if any(
            evidence.status != "admitted"
            or evidence.provenance.casefold() in {"generated", "model", "llm", "ai", "synthetic"}
            for evidence in recommendation.evidence
        ):
            reasons.append("RiskGuardian blocked: evidence is not admitted or is generated.")
        boundary = recommendation.claim_boundary
        if "2026 admission outcome" not in boundary.forbidden_claims:
            reasons.append("RiskGuardian blocked: 2026 admission outcome is not forbidden.")
        if "guaranteed admission" not in boundary.forbidden_claims:
            reasons.append("RiskGuardian blocked: guaranteed admission is not forbidden.")
        for claim in recommendation.claims:
            if not set(claim.evidence_refs).issubset(admitted_ids):
                reasons.append(f"RiskGuardian blocked: claim {claim.claim_id} lacks admitted evidence.")
            if "2026 admission outcome" in claim.text.casefold() or "guaranteed admission" in claim.text.casefold():
                reasons.append(f"RiskGuardian blocked: claim {claim.claim_id} crosses the outcome boundary.")
        return list(dict.fromkeys(reasons))

    @staticmethod
    def _bounded_report(recommendation: RecommendationFlowResult) -> str:
        summary = recommendation.report_draft.summary.strip()
        return (
            f"{summary}\n\n"
            "Bounded planning draft: cites reviewed evidence and deterministic tradeoffs only. "
            "It does not assert an outcome or guarantee."
        )


GaokaoAgentPipeline = GaokaoPipeline


def run_gaokao_pipeline(
    flow_input: RecommendationFlowInput,
    *,
    recommendation_flow: RecommendationFlow | None = None,
    model_adapter: ModelAdapter | None = None,
    research_adapter: ModelAdapter | None = None,
) -> PipelineResult:
    """Run the bounded migration slice through its fixed role order."""
    return GaokaoPipeline(
        recommendation_flow=recommendation_flow,
        model_adapter=model_adapter,
        research_adapter=research_adapter,
    ).run(flow_input)


__all__ = [
    "GaokaoAgentPipeline",
    "GaokaoPipeline",
    "PIPELINE_ROLE_ORDER",
    "PipelineOutcome",
    "PipelineResult",
    "ProviderStatus",
    "RoleTrace",
    "RoleTraceStatus",
    "run_gaokao_pipeline",
]
