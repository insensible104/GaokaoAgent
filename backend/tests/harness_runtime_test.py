from pathlib import Path

from pathfinder_harness.domain import EventType, RunStatus
from pathfinder_harness.adapters import FakeModelAdapter
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.worker import run_once


def _runtime(tmp_path: Path) -> HarnessRuntime:
    return HarnessRuntime(SQLiteStore(tmp_path / "harness.db"))


def test_real_case_runs_to_completion_and_replays(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    case = runtime.create_case(
        case_id="real_case_v0",
        scenario_id="real_case_v0",
        inputs={"source_text": "official fixture"},
    )
    run = runtime.create_run(case.case_id)

    runtime.run_pending_once()
    projection = runtime.get_projection(run.run_id)

    assert projection.status is RunStatus.COMPLETED
    assert projection.artifacts
    assert projection.evidence
    assert projection.claims
    assert projection.gate is not None
    assert projection.gate.status.value == "pass"
    replay = runtime.replay(run.run_id)
    assert replay.matches is True
    assert [event.event_type for event in runtime.list_events(run.run_id)] == [
        EventType.RUN_CREATED,
        EventType.RUN_CLAIMED,
        EventType.STAGE_STARTED,
        EventType.ARTIFACT_CREATED,
        EventType.EVIDENCE_ADMITTED,
        EventType.CLAIM_CREATED,
        EventType.DECISION_CREATED,
        EventType.GATE_DECIDED,
        EventType.RUN_COMPLETED,
    ]


def test_independent_worker_claims_the_same_sqlite_run(tmp_path: Path) -> None:
    database = tmp_path / "worker.db"
    runtime = HarnessRuntime(SQLiteStore(database))
    case = runtime.create_case(
        case_id="worker_case",
        scenario_id="real_case_v0",
        inputs={"source_text": "worker fixture"},
    )
    run = runtime.create_run(case.case_id)

    assert run_once(str(database)) == run.run_id
    assert runtime.get_projection(run.run_id).status is RunStatus.COMPLETED


def test_runtime_records_provider_trace_without_admitting_model_text(tmp_path: Path) -> None:
    database = tmp_path / "model.db"
    adapter = FakeModelAdapter({"candidate": "model suggestion", "rationale": "bounded fixture proposal"})
    runtime = HarnessRuntime(SQLiteStore(database), model_adapter=adapter)
    case = runtime.create_case(
        case_id="model_case",
        scenario_id="real_case_v0",
        inputs={"source_text": "reviewed fixture", "model_prompt": "draft a research next step"},
    )
    run = runtime.create_run(case.case_id)

    runtime.run_pending_once()
    events = runtime.list_events(run.run_id)
    model_events = [event for event in events if event.event_type is EventType.MODEL_DECISION]
    projection = runtime.get_projection(run.run_id)

    assert projection.status is RunStatus.COMPLETED
    assert len(adapter.calls) == 1
    assert len(model_events) == 1
    assert model_events[0].payload["output"] == {
        "candidate": "model suggestion",
        "rationale": "bounded fixture proposal",
    }
    assert model_events[0].payload["trace"]["provider"] == "fake"
    assert projection.evidence[0].content == "reviewed fixture"


def test_blocked_case_waits_for_human_then_resumes_without_duplicate_claim(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)
    case = runtime.create_case(
        case_id="blocked_evidence_v0",
        scenario_id="blocked_evidence_v0",
        inputs={},
    )
    run = runtime.create_run(case.case_id)

    runtime.run_pending_once()
    waiting = runtime.get_projection(run.run_id)
    assert waiting.status is RunStatus.WAITING_HUMAN
    assert len(waiting.human_tasks) == 1

    runtime.respond_human_task(waiting.human_tasks[0].task_id, {"evidence_text": "reviewer fixture"})
    runtime.run_pending_once()
    completed = runtime.get_projection(run.run_id)

    assert completed.status is RunStatus.COMPLETED
    assert [event.event_type for event in runtime.list_events(run.run_id)].count(EventType.RUN_CLAIMED) == 2
    assert completed.human_tasks[0].status == "resolved"
    assert runtime.replay(run.run_id).matches is True
