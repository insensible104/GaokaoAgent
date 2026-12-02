from __future__ import annotations

import ast
from pathlib import Path
from uuid import UUID

import pytest

from pathfinder_harness.adapters import LegacyFlowAdapter
from pathfinder_harness.adapters import legacy


def _request(**overrides):
    request = {
        "case_id": "case-legacy-001",
        "run_id": "run-legacy-001",
        "message": "fixture legacy request",
        "inputs": {
            "explicit_profile": {"score": 650, "rank": 12000},
            "max_loops": 3,
        },
        "claim_boundary": {"experiment_id": "fixture-only"},
    }
    request.update(overrides)
    return request


def test_legacy_adapter_normalizes_state_and_records_boundary(monkeypatch):
    calls = []

    def fake_runner(payload):
        calls.append(payload)
        return {
            "intent_classification": {"primary_intent": "recommendation"},
            "report_draft": {"full_markdown": "fixture report"},
        }

    monkeypatch.setattr(
        legacy,
        "uuid4",
        lambda: UUID("00000000-0000-0000-0000-000000000001"),
    )

    result = legacy.LegacyFlowAdapter(fake_runner).run(_request())

    assert result["status"] == "completed"
    assert result["failure"] is None
    assert result["adapter_version"] == legacy.ADAPTER_VERSION
    assert result["legacy_state_version"] == legacy.LEGACY_STATE_VERSION
    assert result["output"]["state"]["report_draft"]["full_markdown"] == "fixture report"
    assert result["trace"]["invocation_id"] == "00000000-0000-0000-0000-000000000001"
    assert result["trace"]["runner_configured"] is True
    assert result["claim_boundary"]["real_admission_outcome_supported"] is False
    assert "improved_real_admission_outcomes" in result["claim_boundary"]["forbidden_claims"]
    assert result["claim_boundary"]["experiment_id"] == "fixture-only"

    assert len(calls) == 1
    payload = calls[0]
    assert payload["case_id"] == "case-legacy-001"
    assert payload["config"]["recursion_limit"] == 50
    assert payload["state"]["messages"] == [
        {"role": "user", "content": "fixture legacy request"}
    ]
    assert payload["state"]["explicit_profile"] == {"score": 650, "rank": 12000}
    assert payload["state"]["max_loops"] == 3


def test_legacy_runner_failure_is_structured_and_does_not_leak_raw_state():
    class FakeLegacyError(RuntimeError):
        retryable = True

    def failing_runner(_payload):
        raise FakeLegacyError("fixture runner failure")

    result = legacy.LegacyFlowAdapter(failing_runner).run(_request())

    assert result["status"] == "failed"
    assert result["output"] == {}
    assert result["failure"] == {
        "code": "legacy_runner_error",
        "message": "fixture runner failure",
        "retryable": True,
        "stage": "legacy_invoke",
        "exception_type": "FakeLegacyError",
    }
    assert result["trace"]["runner_configured"] is True
    assert result["claim_boundary"]["real_admission_outcome_supported"] is False


def test_unconfigured_adapter_fails_closed_without_importing_legacy_graph():
    result = legacy.LegacyFlowAdapter().run(_request())

    assert result["status"] == "failed"
    assert result["failure"]["code"] == "legacy_runner_unconfigured"
    assert result["failure"]["retryable"] is False
    assert result["trace"]["runner_configured"] is False
    assert result["output"] == {}
    assert LegacyFlowAdapter is legacy.LegacyFlowAdapter


def test_invalid_request_is_a_harness_failure_not_a_provider_exception():
    result = legacy.LegacyFlowAdapter(lambda _payload: {}).run({"message": "missing case"})

    assert result["status"] == "failed"
    assert result["failure"]["code"] == "invalid_legacy_request"
    assert result["failure"]["stage"] == "validate_input"


def test_adapter_source_has_no_direct_langgraph_or_legacy_entrypoint_imports():
    source_path = Path(legacy.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))

    imported_modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)

    assert not any(
        module == "langgraph"
        or module.startswith("langgraph.")
        or module == "main"
        or module.startswith("graph.")
        for module in imported_modules
    )


@pytest.mark.parametrize("raw_output", [{"state": {"report": "ok"}}, {"report": "ok"}])
def test_output_is_json_compatible_for_mapping_and_nested_values(raw_output):
    result = legacy.LegacyFlowAdapter(lambda _payload: raw_output).run(_request())

    assert result["status"] == "completed"
    assert isinstance(result["output"], dict)
    assert isinstance(result["output"]["state"], dict)
