from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from pathfinder_harness.agent_protocol import (
    CritiquePayload,
    ProposalPayload,
    SummaryPayload,
    VotePayload,
    AgentProtocol,
    parse_agent_message,
)
from pathfinder_harness.contracts import AgentMessage, AgentTaskStatus
from pathfinder_harness.domain import Run, RunStatus
from pathfinder_harness.roles import ROLE_NAMES, RoleSpec, role_definition
from pathfinder_harness.tasks import InMemoryTaskRepo, TaskManager


def _repo_with_run(run_id: str = "run-1") -> tuple[InMemoryTaskRepo, str]:
    repo = InMemoryTaskRepo()
    repo.add_run(Run(run_id=run_id, case_id="case-1", scenario_id="scenario-1"))
    return repo, run_id


def test_role_catalog_is_closed_and_synthesizer_can_claim() -> None:
    assert ROLE_NAMES == {
        "ProfileWorker",
        "QuantWorker",
        "ResearchWorker",
        "RiskGuardian",
        "Synthesizer",
    }
    assert isinstance(role_definition("ProfileWorker"), RoleSpec)
    assert role_definition("Synthesizer").can_create_claims is True
    assert role_definition("ResearchWorker").can_create_claims is False
    with pytest.raises(ValueError, match="Unsupported agent role"):
        role_definition("Planner")


def test_protocol_builds_all_typed_messages_and_deduplicates_refs() -> None:
    protocol = AgentProtocol()
    proposal = protocol.proposal(
        message_id="message-proposal",
        task_id="task-1",
        role="ProfileWorker",
        proposal={"profile": "bounded"},
        refs=["evidence-1", "evidence-1"],
    )
    critique = protocol.critique(
        message_id="message-critique",
        task_id="task-1",
        role="RiskGuardian",
        critique="The profile needs a source boundary.",
        refs=[proposal.message_id, proposal.message_id],
    )
    vote = protocol.vote(
        message_id="message-vote",
        task_id="task-1",
        role="Synthesizer",
        vote="revise",
        refs=[proposal.message_id, critique.message_id],
    )
    summary = protocol.summary(
        message_id="message-summary",
        task_id="task-1",
        role="Synthesizer",
        summary={"status": "bounded"},
        refs=[proposal.message_id, vote.message_id],
    )

    assert isinstance(parse_agent_message(proposal), ProposalPayload)
    assert isinstance(parse_agent_message(critique), CritiquePayload)
    assert isinstance(parse_agent_message(vote), VotePayload)
    assert isinstance(parse_agent_message(summary), SummaryPayload)
    assert proposal.refs == ["task-1", "evidence-1"]
    assert critique.refs == ["task-1", proposal.message_id]


def test_protocol_requires_task_ref_and_typed_payload() -> None:
    message = AgentMessage(
        message_id="message-1",
        task_id="task-1",
        role="QuantWorker",
        kind="proposal",
        payload={"proposal": {"score": 1}},
        refs=[],
    )
    with pytest.raises(ValueError, match="task_id"):
        parse_agent_message(message)
    with pytest.raises(ValidationError):
        ProposalPayload.model_validate({})
    with pytest.raises(ValidationError):
        VotePayload.model_validate({"vote": ""})


def test_create_enforces_parent_run_ownership() -> None:
    repo, run_id = _repo_with_run()
    manager = TaskManager(repo)
    task = manager.create_task(run_id, role="ProfileWorker", objective="Build profile")

    assert task.parent_run_id == run_id
    assert task.status is AgentTaskStatus.PENDING
    with pytest.raises(ValueError, match="parent Run"):
        manager.create_task("missing-run", role="QuantWorker", objective="Score profile")


def test_claim_has_one_active_lease_and_respects_max_parallel_and_dependencies() -> None:
    repo, run_id = _repo_with_run()
    manager = TaskManager(repo, max_parallel=1)
    first = manager.create_task(run_id, role="ProfileWorker", objective="Profile")
    second = manager.create_task(
        run_id,
        role="QuantWorker",
        objective="Score",
        dependencies=[first.task_id],
    )

    assert manager.claim("worker-a").task_id == first.task_id
    assert manager.claim("worker-b") is None
    assert manager.claim("worker-a", task_id=first.task_id) is None
    manager.complete(first.task_id, {"profile": "ok"}, worker_id="worker-a")
    assert manager.claim("worker-b").task_id == second.task_id
    assert len(repo.active_leases()) == 1


def test_complete_is_duplicate_safe_and_resume_requeues_cancelled_task() -> None:
    repo, run_id = _repo_with_run()
    manager = TaskManager(repo)
    task = manager.create_task(run_id, role="ResearchWorker", objective="Find sources")
    manager.claim("worker-a")

    first = manager.complete(task.task_id, {"source": "official"}, worker_id="worker-a")
    duplicate = manager.complete(task.task_id, {"source": "different"}, worker_id="worker-a")
    assert first.status is AgentTaskStatus.COMPLETED
    assert duplicate == first
    assert repo.result(task.task_id) == {"source": "official"}

    retry = manager.create_task(run_id, role="ResearchWorker", objective="Retry sources")
    manager.cancel(retry.task_id, reason="retry")
    assert manager.resume(retry.task_id).status is AgentTaskStatus.PENDING


def test_parent_cancel_propagates_to_tasks_and_active_leases() -> None:
    repo, run_id = _repo_with_run()
    manager = TaskManager(repo, max_parallel=2)
    tasks = [
        manager.create_task(run_id, role="ProfileWorker", objective="Profile"),
        manager.create_task(run_id, role="RiskGuardian", objective="Check risk"),
    ]
    manager.claim("worker-a")
    manager.claim("worker-b")

    cancelled_run = manager.cancel_run(run_id, reason="operator stop")
    assert cancelled_run.status is RunStatus.CANCELLED
    assert {manager.get_task(task.task_id).status for task in tasks} == {
        AgentTaskStatus.CANCELLED
    }
    assert {lease.status for lease in repo.leases()} == {"cancelled"}
    assert manager.claim("worker-c") is None
