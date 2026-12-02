"""Typed messages exchanged by bounded Agent Harness roles."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import Field

from .contracts import AgentMessage, AgentMessageKind
from .domain import ContractModel
from .roles import role_definition


class ProposalPayload(ContractModel):
    """Payload for a worker's proposed bounded output."""

    proposal: dict[str, Any]


class CritiquePayload(ContractModel):
    """Payload for a reviewer's concrete critique."""

    critique: str = Field(min_length=1)


class VotePayload(ContractModel):
    """Payload for a role's review vote."""

    vote: str = Field(min_length=1)


class SummaryPayload(ContractModel):
    """Payload for the synthesizer's bounded summary."""

    summary: str | dict[str, Any]


_PAYLOADS = {
    AgentMessageKind.PROPOSAL: ProposalPayload,
    AgentMessageKind.CRITIQUE: CritiquePayload,
    AgentMessageKind.VOTE: VotePayload,
    AgentMessageKind.SUMMARY: SummaryPayload,
}


def _unique_refs(*groups: Sequence[str]) -> list[str]:
    """Merge references in order, dropping repeats without reordering them."""
    result: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for ref in group:
            if ref not in seen:
                seen.add(ref)
                result.append(ref)
    return result


def _message(
    *,
    message_id: str,
    task_id: str,
    role: str,
    kind: AgentMessageKind,
    payload: Mapping[str, Any],
    refs: Sequence[str] = (),
) -> AgentMessage:
    """Build one message while enforcing the task ownership reference."""
    role_definition(role)
    return AgentMessage(
        message_id=message_id,
        task_id=task_id,
        role=role,
        kind=kind,
        payload=dict(payload),
        refs=_unique_refs((task_id,), refs),
    )


class AgentProtocol:
    """Factory and parser for the four inter-agent message kinds."""

    def proposal(
        self,
        *,
        message_id: str,
        task_id: str,
        role: str,
        proposal: dict[str, Any],
        refs: Sequence[str] = (),
        task_refs: Sequence[str] = (),
        claim_refs: Sequence[str] = (),
        evidence_refs: Sequence[str] = (),
        decision_refs: Sequence[str] = (),
    ) -> AgentMessage:
        return _message(
            message_id=message_id,
            task_id=task_id,
            role=role,
            kind=AgentMessageKind.PROPOSAL,
            payload=ProposalPayload(proposal=proposal).model_dump(),
            refs=_unique_refs(refs, task_refs, claim_refs, evidence_refs, decision_refs),
        )

    def critique(
        self,
        *,
        message_id: str,
        task_id: str,
        role: str,
        critique: str,
        refs: Sequence[str] = (),
        proposal_refs: Sequence[str] = (),
        evidence_refs: Sequence[str] = (),
    ) -> AgentMessage:
        return _message(
            message_id=message_id,
            task_id=task_id,
            role=role,
            kind=AgentMessageKind.CRITIQUE,
            payload=CritiquePayload(critique=critique).model_dump(),
            refs=_unique_refs(refs, proposal_refs, evidence_refs),
        )

    def vote(
        self,
        *,
        message_id: str,
        task_id: str,
        role: str,
        vote: str,
        refs: Sequence[str] = (),
        proposal_refs: Sequence[str] = (),
        critique_refs: Sequence[str] = (),
    ) -> AgentMessage:
        return _message(
            message_id=message_id,
            task_id=task_id,
            role=role,
            kind=AgentMessageKind.VOTE,
            payload=VotePayload(vote=vote).model_dump(),
            refs=_unique_refs(refs, proposal_refs, critique_refs),
        )

    def summary(
        self,
        *,
        message_id: str,
        task_id: str,
        role: str,
        summary: str | dict[str, Any],
        refs: Sequence[str] = (),
        claim_refs: Sequence[str] = (),
        evidence_refs: Sequence[str] = (),
        decision_refs: Sequence[str] = (),
    ) -> AgentMessage:
        return _message(
            message_id=message_id,
            task_id=task_id,
            role=role,
            kind=AgentMessageKind.SUMMARY,
            payload=SummaryPayload(summary=summary).model_dump(),
            refs=_unique_refs(refs, claim_refs, evidence_refs, decision_refs),
        )


def parse_agent_message(message: AgentMessage) -> ProposalPayload | CritiquePayload | VotePayload | SummaryPayload:
    """Validate ownership and decode an AgentMessage's typed payload."""
    if message.task_id not in message.refs:
        raise ValueError("AgentMessage refs must include task_id")
    role_definition(message.role)
    return _PAYLOADS[message.kind].model_validate(message.payload)


_PROTOCOL = AgentProtocol()


def make_proposal(**kwargs: Any) -> AgentMessage:
    """Compatibility helper for proposal construction."""
    return _PROTOCOL.proposal(**kwargs)


def make_critique(**kwargs: Any) -> AgentMessage:
    """Compatibility helper for critique construction."""
    return _PROTOCOL.critique(**kwargs)


def make_vote(**kwargs: Any) -> AgentMessage:
    """Compatibility helper for vote construction."""
    return _PROTOCOL.vote(**kwargs)


def make_summary(**kwargs: Any) -> AgentMessage:
    """Compatibility helper for summary construction."""
    return _PROTOCOL.summary(**kwargs)


__all__ = [
    "AgentProtocol",
    "CritiquePayload",
    "ProposalPayload",
    "SummaryPayload",
    "VotePayload",
    "make_critique",
    "make_proposal",
    "make_summary",
    "make_vote",
    "parse_agent_message",
]
