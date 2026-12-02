import sys
import types
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum

import pytest

from pathfinder_harness.adapters.legacy_runner import (
    LegacyGraphExecutionError,
    LegacyGraphInputError,
    LegacyGraphRunner,
)
from pathfinder_harness.adapters.legacy import LegacyFlowAdapter


class FakeHumanMessage:
    def __init__(self, *, content: str):
        self.content = content


class FakeDecision(Enum):
    PASS = "pass"


@dataclass
class FakeObject:
    name: str
    decision: FakeDecision


class FakeGraph:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result if result is not None else {}
        self.error = error

    def invoke(self, state, *, config):
        self.calls.append((state, config))
        if self.error:
            raise self.error
        return self.result


def _install_fake_legacy_modules(monkeypatch, graph):
    graph_package = types.ModuleType("graph")
    graph_package.__path__ = []
    graph_module = types.ModuleType("graph.dual_loop_supervisor")
    graph_module.supervisor_graph = graph
    messages_package = types.ModuleType("langchain_core")
    messages_package.__path__ = []
    messages_module = types.ModuleType("langchain_core.messages")
    messages_module.HumanMessage = FakeHumanMessage
    monkeypatch.setitem(sys.modules, "graph", graph_package)
    monkeypatch.setitem(sys.modules, "graph.dual_loop_supervisor", graph_module)
    monkeypatch.setitem(sys.modules, "langchain_core", messages_package)
    monkeypatch.setitem(sys.modules, "langchain_core.messages", messages_module)


def test_runner_imports_legacy_dependencies_only_when_called(monkeypatch):
    import pathfinder_harness.adapters.legacy_runner as module

    imported = []
    original_import_module = module.import_module

    def spy_import_module(name):
        imported.append(name)
        return original_import_module(name)

    monkeypatch.setattr(module, "import_module", spy_import_module)
    runner = LegacyGraphRunner()
    assert imported == []

    graph = FakeGraph(result={"status": FakeDecision.PASS})
    _install_fake_legacy_modules(monkeypatch, graph)
    assert runner({"case_id": "case-1", "message": "分析我的志愿"}) == {"status": "pass"}
    assert imported == ["langchain_core.messages", "graph.dual_loop_supervisor"]


def test_runner_builds_main_supervisor_state_and_uses_executor(monkeypatch):
    result = {"decision": FakeObject("bounded", FakeDecision.PASS), "values": [FakeDecision.PASS]}
    graph = FakeGraph(result=result)
    _install_fake_legacy_modules(monkeypatch, graph)

    with ThreadPoolExecutor(max_workers=1) as executor:
        runner = LegacyGraphRunner(executor=executor, recursion_limit=19)
        output = runner(
            {
                "case_id": "case-2",
                "run_id": "run-2",
                "message": "请分析志愿方案",
                "inputs": {"explicit_profile": {"score": 620}},
                "config": {"recursion_limit": 7},
            }
        )

    assert output == {
        "decision": {"name": "bounded", "decision": "pass"},
        "values": ["pass"],
    }
    state, config = graph.calls[0]
    assert isinstance(state["messages"][0], FakeHumanMessage)
    assert state["messages"][0].content == "请分析志愿方案"
    assert state["explicit_profile"] == {"score": 620}
    assert state["retry_count"] == 0
    assert state["max_loops"] == 3
    assert "research_evidence_cards" in state
    assert config == {"recursion_limit": 7}


def test_runner_accepts_legacy_flow_adapter_payload(monkeypatch):
    graph = FakeGraph(result={"ok": True})
    _install_fake_legacy_modules(monkeypatch, graph)

    output = LegacyGraphRunner()(
        {
            "schema_version": "legacy-flow-input/v1",
            "case_id": "case-adapter",
            "state": {
                "messages": [{"role": "user", "content": "来自旧 Adapter 的请求"}],
                "retry_count": 2,
            },
            "config": {"recursion_limit": 11},
        }
    )

    assert output == {"ok": True}
    state, config = graph.calls[0]
    assert state["messages"][0].content == "来自旧 Adapter 的请求"
    assert state["retry_count"] == 2
    assert config["recursion_limit"] == 11


@pytest.mark.parametrize("entry", ["state", "inputs", "adapter"])
def test_quantitative_blocker_survives_all_supported_state_inputs(monkeypatch, entry):
    graph = FakeGraph(result={})
    _install_fake_legacy_modules(monkeypatch, graph)
    blocker = {"code": "history_not_admitted", "reasons": ["unknown_lineage"]}
    state = {"quantitative_blocker": blocker,
             "report_draft": {"full_markdown": "stale"}, "human_approved": True}
    runner = LegacyGraphRunner()
    if entry == "adapter":
        result = LegacyFlowAdapter(runner=runner).run({
            "case_id": "blocked", "message": "fixture",
            "inputs": {"legacy_state": state},
        })
        assert result["status"] == "completed"
    else:
        payload = {"case_id": "blocked", "message": "fixture"}
        payload.update({"state": state} if entry == "state" else {"inputs": {"legacy_state": state}})
        runner(payload)
    assert graph.calls[0][0].get("quantitative_blocker") == blocker


def test_runner_is_injectable_into_existing_legacy_adapter(monkeypatch):
    graph = FakeGraph(result={"current_agent": "supervisor", "decision": FakeDecision.PASS})
    _install_fake_legacy_modules(monkeypatch, graph)

    response = LegacyFlowAdapter(runner=LegacyGraphRunner()).run(
        {"case_id": "case-injected", "message": "执行旧高考流程"}
    )

    assert response["status"] == "completed"
    assert response["output"]["state"] == {
        "current_agent": "supervisor",
        "decision": "pass",
    }


def test_missing_input_is_structured():
    with pytest.raises(LegacyGraphInputError) as captured:
        LegacyGraphRunner()({"case_id": "case-3"})

    error = captured.value
    assert error.code == "legacy_input_invalid"
    assert error.stage == "validate_input"
    assert error.as_dict()["details"] == {"field": "message"}


def test_graph_failure_is_structured(monkeypatch):
    _install_fake_legacy_modules(monkeypatch, FakeGraph(error=RuntimeError("graph exploded")))

    with pytest.raises(LegacyGraphExecutionError) as captured:
        LegacyGraphRunner()({"case_id": "case-4", "message": "运行旧图"})

    error = captured.value
    assert error.code == "legacy_graph_execution_error"
    assert error.stage == "invoke_legacy_graph"
    assert error.as_dict()["exception_type"] == "RuntimeError"
    assert error.as_dict()["details"]["phase"] == "invoke_or_serialize"


def test_runner_rejects_non_strict_graph_output(monkeypatch):
    _install_fake_legacy_modules(monkeypatch, FakeGraph(result={"score": float("nan")}))

    with pytest.raises(LegacyGraphExecutionError) as captured:
        LegacyGraphRunner()({"case_id": "case-5", "message": "输出结果"})

    assert "non-finite float" in captured.value.message
