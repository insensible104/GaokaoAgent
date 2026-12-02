from pathlib import Path

import pytest

import pathfinder_harness.bootstrap as bootstrap
from pathfinder_harness.adapters import (
    DeepSeekAdapter,
    LegacyEvidenceAutopilotAdapter,
    OpenAICompatibleAdapter,
)
from pathfinder_harness.api import create_app
from pathfinder_harness.bootstrap import build_evidence_adapter, build_model_adapter, build_runtime
from pathfinder_harness.runtime import HarnessRuntime
from pathfinder_harness.store import SQLiteStore
from pathfinder_harness.worker import run_once


def test_default_builder_is_provider_free_and_does_not_construct_deepseek(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PATHFINDER_HARNESS_MODEL_PROVIDER", raising=False)
    monkeypatch.delenv("PATHFINDER_HARNESS_EVIDENCE_FLOW", raising=False)

    def unexpected_deepseek(*args: object, **kwargs: object) -> object:
        raise AssertionError("default Harness construction must not construct DeepSeek")

    monkeypatch.setattr(DeepSeekAdapter, "from_env", unexpected_deepseek)
    assert build_model_adapter() is None
    assert build_evidence_adapter() is None


def test_deepseek_is_constructed_only_when_explicitly_selected(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setenv("PATHFINDER_HARNESS_MODEL_PROVIDER", "deepseek")
    monkeypatch.setattr(DeepSeekAdapter, "from_env", lambda **_: sentinel)

    assert build_model_adapter() is sentinel


def test_deepseek_can_load_an_existing_local_env_file_without_copying_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    monkeypatch.setenv("PATHFINDER_HARNESS_MODEL_PROVIDER", "deepseek")
    monkeypatch.setenv("PATHFINDER_HARNESS_ENV_FILE", "C:/local/deepseek.env")
    loaded: list[tuple[str, bool]] = []
    monkeypatch.setattr(bootstrap, "load_dotenv", lambda path, override: loaded.append((str(path), override)))
    monkeypatch.setattr(DeepSeekAdapter, "from_env", lambda **_: sentinel)

    assert build_model_adapter() is sentinel
    assert loaded == [("C:/local/deepseek.env", False)]


def test_qwen_compatible_provider_is_constructed_only_when_explicitly_selected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    monkeypatch.setenv("PATHFINDER_HARNESS_MODEL_PROVIDER", "qwen")
    monkeypatch.setattr(OpenAICompatibleAdapter, "from_env", lambda **_: sentinel)

    assert build_model_adapter() is sentinel


def test_cloud_alias_selects_the_openai_compatible_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = object()
    monkeypatch.setattr(OpenAICompatibleAdapter, "from_env", lambda **_: sentinel)

    assert build_model_adapter("cloud") is sentinel


def test_legacy_evidence_adapter_is_constructed_only_when_explicitly_selected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PATHFINDER_HARNESS_EVIDENCE_FLOW", "legacy")

    adapter = build_evidence_adapter()

    assert isinstance(adapter, LegacyEvidenceAutopilotAdapter)


def test_builder_preserves_explicit_runtime_and_adapter_injection(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "injection.db")
    injected_runtime = HarnessRuntime(store)
    assert build_runtime(store, runtime=injected_runtime) is injected_runtime

    model = object()
    evidence = object()
    configured = build_runtime(store, model_adapter=model, evidence_adapter=evidence)
    assert configured.model_adapter is model
    assert configured.evidence_flow_adapter is evidence
    assert configured.evidence_flow.adapter is evidence


def test_api_and_worker_use_injected_runtime_without_rebuilding_providers(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "injected-runtime.db")
    runtime = HarnessRuntime(store)
    app = create_app(store, runtime=runtime)
    assert app.state.runtime is runtime

    runtime.create_case("bootstrap_case", "real_case_v0", {"source_text": "fixture"})
    run = runtime.create_run("bootstrap_case")
    assert run_once(runtime=runtime, store=store) == run.run_id


def test_lean_runtime_can_start_without_optional_gaokao_dependencies(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(bootstrap, "_build_gaokao_pipeline", lambda _: None)

    runtime = build_runtime(SQLiteStore(tmp_path / "lean.db"))

    assert runtime.gaokao_pipeline is None
