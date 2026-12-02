from pathlib import Path

import pytest

from pathfinder_harness.domain import Case, RunStatus
from pathfinder_harness.flows.registry import FlowRegistry, FlowSpec
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore


def _spec(route_id: str, matches) -> FlowSpec:
    def execute(runtime, run, case, attempt_no, worker_id):
        return run

    def resume_checkpoint(runtime, run, output, attempt_no, worker_id):
        return run

    return FlowSpec(
        route_id=route_id,
        flow_id=f"{route_id}_flow",
        flow_version="1.0.0",
        stage=f"{route_id}_stage",
        matches=matches,
        execute=execute,
        resume_checkpoint=resume_checkpoint,
    )


def test_registry_resolves_matching_flow_in_registration_order() -> None:
    case = Case(case_id="case-1", scenario_id="custom_v1")
    registry = FlowRegistry(
        [
            _spec("specific", lambda candidate: candidate.scenario_id == "custom_v1"),
            _spec("fallback", lambda candidate: True),
        ]
    )

    resolved = registry.resolve_for_case(case)

    assert resolved.route_id == "specific"
    assert registry.route_ids == ("specific", "fallback")


def test_registry_rejects_duplicate_routes_and_unknown_cases() -> None:
    registry = FlowRegistry([_spec("only", lambda candidate: False)])

    with pytest.raises(ValueError, match="duplicate route_id"):
        registry.register(_spec("only", lambda candidate: True))

    with pytest.raises(ValueError, match="No flow matched"):
        registry.resolve_for_case(Case(case_id="case-1", scenario_id="unknown"))


def test_runtime_uses_injected_flow_registry_for_metadata_and_execution(tmp_path: Path) -> None:
    calls: list[tuple[str, str]] = []

    def execute(runtime, run, case, attempt_no, worker_id):
        calls.append((run.run_id, case.case_id))
        return runtime._complete_evidence_stage(
            run,
            "custom fixture",
            "fixture",
            attempt_no,
            worker_id,
        )

    def resume_checkpoint(runtime, run, output, attempt_no, worker_id):
        return runtime._finalize_checkpoint(run, output, attempt_no, worker_id)

    spec = FlowSpec(
        route_id="custom_route",
        flow_id="custom_flow_v1",
        flow_version="2.0.0",
        stage="custom_stage",
        matches=lambda case: case.scenario_id == "custom_v1",
        execute=execute,
        resume_checkpoint=resume_checkpoint,
    )
    runtime = HarnessRuntime(
        SQLiteStore(tmp_path / "harness.db"),
        flow_registry=FlowRegistry([spec]),
    )
    case = runtime.create_case("custom-case", "custom_v1")

    run = runtime.create_run(case.case_id)
    completed = runtime.run_pending_once()

    assert run.flow_id == "custom_flow_v1"
    assert run.flow_version == "2.0.0"
    assert completed is not None
    assert completed.status is RunStatus.COMPLETED
    assert calls == [(run.run_id, case.case_id)]
