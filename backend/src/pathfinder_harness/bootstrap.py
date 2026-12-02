"""Configuration-only construction for the standalone Harness runtime.

The builder is deliberately the only place where process configuration chooses
optional providers.  Constructing the default runtime never performs a model
call or imports the legacy evidence implementation's network-facing path.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from dotenv import load_dotenv

from .adapters import (
    DeepSeekAdapter,
    LegacyEvidenceAutopilotAdapter,
    OpenAICompatibleAdapter,
)
from .adapters.legacy import LegacyFlowAdapter
from .adapters.legacy_runner import LegacyGraphRunner
from .flows.evidence import EvidenceFlow
from .flows.legacy_recommendation import LegacyRecommendationFlow
from .runtime import HarnessRuntime
from .store import SQLiteStore
from .tools import PermissionPolicy, ToolExecutor, build_default_tool_registry
from .tools.state import SQLiteToolStateStore


_UNSET = object()


def _setting(name: str, explicit: str | None) -> str:
    return (explicit if explicit is not None else os.getenv(name, "")).strip().lower()


def _build_gaokao_pipeline(model_adapter: Any) -> Any | None:
    """Load the optional product pipeline without breaking the lean API image."""
    try:
        from .gaokao_pipeline import GaokaoPipeline
    except ModuleNotFoundError as error:
        # The standalone API/Worker image can intentionally omit pandas and
        # other legacy recommendation dependencies. The pipeline becomes
        # available automatically in the full legacy image or local install.
        if error.name in {"pandas", "numpy", "scipy", "sklearn"}:
            return None
        raise
    return GaokaoPipeline(model_adapter=model_adapter)


def build_model_adapter(provider: str | None = None) -> Any | None:
    """Build the configured model adapter without making a provider request."""
    selected = _setting("PATHFINDER_HARNESS_MODEL_PROVIDER", provider)
    if selected in {"", "none", "disabled", "off"}:
        return None
    if selected == "deepseek":
        env_file = os.getenv("PATHFINDER_HARNESS_ENV_FILE", "").strip()
        if env_file:
            # Load an existing local secret file without copying its contents
            # into PathFinder or exposing it through logs.
            load_dotenv(env_file, override=False)
        return DeepSeekAdapter.from_env()
    if selected in {"qwen", "cloud", "openai", "openai-compatible"}:
        env_file = os.getenv("PATHFINDER_HARNESS_ENV_FILE", "").strip()
        if env_file:
            load_dotenv(env_file, override=False)
        return OpenAICompatibleAdapter.from_env()
    raise ValueError(
        "Unsupported PATHFINDER_HARNESS_MODEL_PROVIDER: "
        f"{selected!r}; expected 'deepseek', 'qwen'/'cloud', or 'none'"
    )


def build_evidence_adapter(mode: str | None = None) -> Any | None:
    """Build the optional legacy Evidence Autopilot adapter from configuration."""
    selected = _setting("PATHFINDER_HARNESS_EVIDENCE_FLOW", mode)
    if selected in {"", "none", "disabled", "off"}:
        return None
    if selected == "legacy":
        return LegacyEvidenceAutopilotAdapter()
    raise ValueError(
        "Unsupported PATHFINDER_HARNESS_EVIDENCE_FLOW: "
        f"{selected!r}; expected 'legacy', 'hybrid', or 'none'"
    )


def build_recommendation_flow(mode: str | None = None) -> Any | None:
    """Build the product recommendation flow without importing LangGraph eagerly."""
    selected = _setting("PATHFINDER_HARNESS_RECOMMENDATION_FLOW", mode or "legacy")
    if selected in {"", "none", "disabled", "off"}:
        return None
    if selected == "legacy":
        runner = LegacyGraphRunner()
        return LegacyRecommendationFlow(LegacyFlowAdapter(runner=runner))
    if selected == "hybrid":
        from .flows.hybrid_recommendation import HybridRecommendationFlow

        runner = LegacyGraphRunner()
        return HybridRecommendationFlow(
            LegacyRecommendationFlow(LegacyFlowAdapter(runner=runner))
        )
    raise ValueError(
        "Unsupported PATHFINDER_HARNESS_RECOMMENDATION_FLOW: "
        f"{selected!r}; expected 'legacy' or 'none'"
    )


def build_runtime(
    store: SQLiteStore,
    *,
    runtime: HarnessRuntime | None = None,
    model_adapter: Any = _UNSET,
    evidence_adapter: Any = _UNSET,
    gaokao_pipeline: Any = _UNSET,
    runtime_options: Mapping[str, Any] | None = None,
) -> HarnessRuntime:
    """Build a configured runtime while retaining injection seams for tests.

    ``runtime`` wins unchanged when supplied.  Explicit adapter arguments also
    win over environment configuration, which lets tests use deterministic
    fakes without mutating process configuration.  The current runtime accepts
    the model adapter directly; the optional evidence adapter is exposed as
    ``evidence_flow_adapter`` for the Evidence Flow integration seam.
    """
    if runtime is not None:
        return runtime

    options = dict(runtime_options or {})
    if model_adapter is _UNSET:
        if "model_adapter" in options:
            raise ValueError("model_adapter must be passed either directly or in runtime_options, not both")
        options["model_adapter"] = build_model_adapter()
    else:
        options["model_adapter"] = model_adapter

    selected_evidence_adapter = (
        build_evidence_adapter() if evidence_adapter is _UNSET else evidence_adapter
    )
    if gaokao_pipeline is _UNSET:
        if "gaokao_pipeline" in options:
            raise ValueError("gaokao_pipeline must be passed directly, not in runtime_options")
        options["gaokao_pipeline"] = _build_gaokao_pipeline(options["model_adapter"])
    else:
        if "gaokao_pipeline" in options:
            raise ValueError("gaokao_pipeline must be passed directly or in runtime_options, not both")
        options["gaokao_pipeline"] = gaokao_pipeline
    if selected_evidence_adapter is not None:
        if "evidence_flow" in options:
            raise ValueError("evidence_flow must be passed through evidence_adapter, not runtime_options")
        options["evidence_flow"] = EvidenceFlow(selected_evidence_adapter)
    if "recommendation_flow" not in options:
        options["recommendation_flow"] = build_recommendation_flow()
    if "tool_executor" not in options:
        options["tool_executor"] = ToolExecutor(
            build_default_tool_registry(),
            permission_policy=PermissionPolicy(
                {
                    "agent:quant": {"quant.read"},
                    "agent:research": {"quant.read"},
                    "worker": {"quant.read"},
                }
            ),
            state_store=SQLiteToolStateStore(store.path.with_suffix(".tools.sqlite3")),
        )
    configured_runtime = HarnessRuntime(store, **options)
    configured_runtime.evidence_flow_adapter = selected_evidence_adapter
    return configured_runtime
