from pathlib import Path

import pytest

from pathfinder_harness.contracts import MemoryAcceptanceStatus, MemoryRecord
from pathfinder_harness.memory import (
    MemoryPolicyError,
    MemoryRecall,
    MemoryReference,
    MemoryStore,
    MemoryWritePolicy,
    Retriever,
)


def _record(
    memory_id: str,
    *,
    kind: str = "case",
    source_run_id: str = "run-1",
    source_type: str = "evidence",
    provenance: str = "reviewed_evidence",
    acceptance_status: str = "accepted",
    version: str = "1.0.0",
    **content,
) -> MemoryRecord:
    return MemoryRecord(
        memory_id=memory_id,
        kind=kind,
        source_run_id=source_run_id,
        content={"source_type": source_type, **content},
        provenance=provenance,
        acceptance_status=acceptance_status,
        version=version,
    )


def test_write_policy_allows_only_admitted_or_reviewed_sources() -> None:
    policy = MemoryWritePolicy()

    assert policy.check(
        _record("evidence", provenance="admitted_evidence")
    ).allowed
    assert policy.check(
        _record("claim", source_type="claim", provenance="accepted_claim")
    ).allowed
    assert policy.check(
        _record("decision", source_type="decision", provenance="accepted_decision")
    ).allowed
    assert policy.check(
        _record(
            "human",
            source_type="human_response",
            provenance="reviewed_human",
            reviewed_by="counselor-1",
        )
    ).allowed

    with pytest.raises(MemoryPolicyError, match="generated"):
        policy.validate(_record("generated", provenance="generated_model"))
    with pytest.raises(MemoryPolicyError, match="tool"):
        policy.validate(
            _record("tool", source_type="raw_tool_output", provenance="tool_runtime")
        )
    with pytest.raises(MemoryPolicyError, match="failed"):
        policy.validate(
            _record(
                "attempt",
                source_type="failed_attempt",
                provenance="runtime_failure",
            )
        )


def test_case_memory_is_shared_only_by_the_same_case_and_is_immutable(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    fact = _record("fact-1", source_run_id="run-a", fact="official")
    store.write(fact, case_id="case-a")

    assert [item.memory_id for item in store.list(case_id="case-a")] == ["fact-1"]
    assert store.list(case_id="case-b") == []
    assert store.list(case_id="case-a", run_id="run-b")[0] == fact

    with pytest.raises(ValueError, match="immutable"):
        store.write(
            fact.model_copy(update={"content": {"changed": True}}),
            case_id="case-a",
        )


def test_session_memory_resumes_across_runs_without_cross_session_leak(
    tmp_path: Path,
) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    first = _record("session-1", kind="session", source_run_id="run-1", note="resume")
    store.write(first, session_id="session-a", run_id="run-1")

    assert [item.memory_id for item in store.list(session_id="session-a", run_id="run-2")] == [
        "session-1"
    ]
    assert store.list(session_id="session-b", run_id="run-2") == []


def test_failure_memory_is_classified_but_never_prompt_truth(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    failure = _record(
        "failure-1",
        kind="failure",
        source_type="classified_failure",
        provenance="reviewed_failure",
        category="provider_timeout",
        classified=True,
        detail="do not put this raw detail in a prompt",
    )
    store.write(failure, case_id="case-a")

    recalled = Retriever(store).retrieve(case_id="case-a", limit=10)
    assert isinstance(recalled, MemoryRecall)
    assert failure.memory_id not in {item.memory_id for item in recalled.records}
    assert failure.memory_id in recalled.failure_refs
    assert all(isinstance(item, MemoryReference) for item in recalled.references)
    assert "do not put" not in repr(recalled.prompt_records)


def test_procedural_memory_requires_explicit_promotion(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    candidate = _record(
        "procedure-candidate",
        kind="procedural",
        source_type="procedural",
        provenance="reviewed_procedure",
        acceptance_status="pending",
        recipe="candidate only",
    )
    with pytest.raises(MemoryPolicyError, match="promotion"):
        store.write(candidate)

    promoted = candidate.model_copy(
        update={
            "acceptance_status": MemoryAcceptanceStatus.ACCEPTED,
            "provenance": "promoted_by_reviewer",
            "version": "2.0.0",
            "content": {
                **candidate.content,
                "promoted": True,
                "promotion_id": "promotion-1",
            },
        }
    )
    stored = store.write(promoted)
    assert stored.version == "2.0.0"
    assert store.get("procedure-candidate") == promoted


def test_duplicate_write_is_idempotent_and_conflicts_are_rejected(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    record = _record("duplicate-1")

    assert store.write(record, case_id="case-a") == record
    assert store.write(record, case_id="case-a") == record
    assert store.count() == 1

    with pytest.raises(ValueError, match="conflict"):
        store.write(record.model_copy(update={"version": "2.0.0"}), case_id="case-a")


def test_retriever_is_bounded_and_returns_references_not_raw_events(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory.sqlite3")
    for index in range(4):
        store.write(_record(f"fact-{index}", fact=index), case_id="case-a")

    recalled = Retriever(store).retrieve(case_id="case-a", limit=2)
    assert len(recalled.records) == 2
    assert len(recalled.references) == 2
    assert all(isinstance(item, MemoryReference) for item in recalled.references)
    assert not hasattr(recalled, "events")

