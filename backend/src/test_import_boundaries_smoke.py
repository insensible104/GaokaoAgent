"""Smoke checks for lightweight import boundaries.

The recommendation core should be usable without importing the full agent
runtime or LLM provider SDKs.  These checks protect fast domain-model tests from
accidental LangGraph/LangChain coupling.
"""

from __future__ import annotations

import json
import subprocess
import sys


def _assert_import_isolated(module_name: str, *forbidden: str) -> None:
    """Check a fresh interpreter so unrelated legacy tests cannot contaminate the boundary."""
    script = (
        "import importlib, json, sys; "
        f"importlib.import_module({module_name!r}); "
        f"loaded=[name for name in {list(forbidden)!r} if name in sys.modules]; "
        "print(json.dumps(loaded))"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )
    loaded = json.loads(completed.stdout.strip() or "[]")
    assert loaded == [], f"unexpected heavyweight imports loaded by {module_name}: {loaded}"


def test_models_package_does_not_import_langgraph_by_default() -> None:
    _assert_import_isolated("models.game_matrix", "langgraph")


def test_utils_package_does_not_import_llm_providers_by_default() -> None:
    _assert_import_isolated("utils", "langchain_openai", "langchain_ollama", "langchain_google_genai")


def test_recommendation_submodule_import_does_not_import_llm_factory() -> None:
    _assert_import_isolated("recommendation.bundle_risk", "langchain_openai", "utils.llm_factory")


def test_enrollment_loader_import_does_not_import_probability_stack() -> None:
    _assert_import_isolated("engines.enrollment_loader", "scipy", "engines.probability")


def test_agents_package_does_not_import_llm_agents_by_default() -> None:
    _assert_import_isolated("agents", "langchain_openai", "utils.llm_factory")


if __name__ == "__main__":
    test_models_package_does_not_import_langgraph_by_default()
    test_utils_package_does_not_import_llm_providers_by_default()
    test_recommendation_submodule_import_does_not_import_llm_factory()
    test_enrollment_loader_import_does_not_import_probability_stack()
    test_agents_package_does_not_import_llm_agents_by_default()
    print("import boundary smoke tests passed")
