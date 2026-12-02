"""Provider-neutral boundary for the existing legacy supervisor flow.

This module deliberately knows only the JSON-shaped state assembled by the
legacy entrypoint.  A caller may inject a callable that invokes the old flow,
but this adapter never imports LangGraph, ``main``, or the legacy graph.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping
from datetime import date, datetime, timezone
from enum import Enum
from typing import Any, Protocol, TypedDict
from uuid import uuid4


ADAPTER_VERSION = "legacy-flow-adapter/v1"
LEGACY_STATE_VERSION = "legacy-supervisor-state/v1"
CLAIM_BOUNDARY_VERSION = "claim-boundary/v1"


class LegacyFlowRequest(TypedDict, total=False):
    """Harness-owned request accepted by :class:`LegacyFlowAdapter`."""

    case_id: str
    run_id: str
    message: str
    inputs: dict[str, Any]
    config: dict[str, Any]
    claim_boundary: dict[str, Any]


class LegacyFlowFailure(TypedDict):
    code: str
    message: str
    retryable: bool
    stage: str
    exception_type: str


class LegacyFlowTrace(TypedDict):
    adapter_version: str
    invocation_id: str
    started_at: str
    finished_at: str
    duration_ms: int
    runner_configured: bool
    runner_type: str | None
    legacy_state_version: str
    legacy_state_keys: list[str]
    output_keys: list[str]


class ClaimBoundary(TypedDict, total=False):
    version: str
    evidence_tier: str
    real_admission_outcome_supported: bool
    real_outcome_labels_available: bool
    allowed_claims: list[str]
    forbidden_claims: list[str]


class LegacyFlowResponse(TypedDict):
    status: str
    adapter_version: str
    legacy_state_version: str
    output: dict[str, Any]
    failure: LegacyFlowFailure | None
    trace: LegacyFlowTrace
    claim_boundary: ClaimBoundary


class LegacyRunner(Protocol):
    """Minimal callable contract for an injected legacy provider."""

    def __call__(self, payload: dict[str, Any]) -> Any:
        """Execute the provider with a JSON-shaped payload."""


# These keys mirror the initial state constructed in backend/src/main.py.
# Values are intentionally JSON-shaped; conversion to LangChain messages or
# other provider-native objects belongs in the injected runner, not here.
_LEGACY_STATE_DEFAULTS: dict[str, Any] = {
    "messages": [],
    "intent_classification": None,
    "active_loop": None,
    "loop_history": [],
    "user_profile": None,
    "explicit_profile": None,
    "game_matrix": None,
    "quantitative_blocker": None,
    "report_draft": None,
    "research_topic": None,
    "search_queries": [],
    "web_research_results": [],
    "research_evidence_cards": [],
    "knowledge_gaps": [],
    "research_loop_count": 0,
    "research_report": None,
    "pdf_sources": [],
    "vision_results": [],
    "health_restrictions": [],
    "audit_result": None,
    "step_rewards": [],
    "reflection_history": [],
    "orchestration_trace": [],
    "next_action": None,
    "orchestration_reward": None,
    "orchestration_reward_components": None,
    "agent_messages": [],
    "agent_memories": [],
    "deliberation_summaries": [],
    "protocol_violations": [],
    "recommended_next_action": None,
    "current_agent": "",
    "retry_count": 0,
    "human_approved": False,
    "max_loops": 3,
    "debug_logs": [],
}

_LEGACY_STATE_KEYS = tuple(_LEGACY_STATE_DEFAULTS)
_DEFAULT_ALLOWED_CLAIMS = [
    "the legacy provider was invoked through a versioned harness boundary",
    "the returned payload is construction/process evidence",
]
_FORBIDDEN_CLAIMS = [
    "real_admission_outcome",
    "improved_real_admission_outcomes",
    "admission_effectiveness",
    "production_readiness",
]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _json_value(value: Any, *, path: str = "value") -> Any:
    """Convert common provider/model values to strict JSON-compatible data."""

    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Enum):
        return _json_value(value.value, path=path)
    if isinstance(value, Mapping):
        return {
            str(key): _json_value(item, path=f"{path}.{key}")
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item, path=f"{path}[{index}]") for index, item in enumerate(value)]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _json_value(dataclasses.asdict(value), path=path)
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return _json_value(model_dump(mode="json"), path=path)
    as_dict = getattr(value, "dict", None)
    if callable(as_dict):
        return _json_value(as_dict(), path=path)
    raise TypeError(f"{path} contains non-JSON value {type(value).__name__}")


def _claim_boundary(raw_boundary: Any) -> ClaimBoundary:
    boundary: dict[str, Any] = {}
    if isinstance(raw_boundary, Mapping):
        normalized = _json_value(raw_boundary, path="claim_boundary")
        if isinstance(normalized, dict):
            boundary.update(normalized)

    incoming_allowed = boundary.get("allowed_claims", [])
    allowed = list(incoming_allowed) if isinstance(incoming_allowed, list) else []
    boundary["version"] = CLAIM_BOUNDARY_VERSION
    boundary["evidence_tier"] = "construction_process"
    boundary["real_admission_outcome_supported"] = False
    boundary["real_outcome_labels_available"] = False
    boundary["allowed_claims"] = list(dict.fromkeys(_DEFAULT_ALLOWED_CLAIMS + allowed))
    boundary["forbidden_claims"] = list(
        dict.fromkeys(_FORBIDDEN_CLAIMS + list(boundary.get("forbidden_claims", [])))
    )
    return boundary  # type: ignore[return-value]


def _failure(code: str, message: str, stage: str, *, retryable: bool = False, exc: Exception | None = None) -> LegacyFlowFailure:
    return {
        "code": code,
        "message": message,
        "retryable": retryable,
        "stage": stage,
        "exception_type": type(exc).__name__ if exc else "",
    }


class LegacyFlowAdapter:
    """Normalize a legacy flow behind a Harness-owned JSON contract."""

    def __init__(self, runner: LegacyRunner | Callable[[dict[str, Any]], Any] | None = None):
        self._runner = runner

    def run(self, request: Mapping[str, Any]) -> LegacyFlowResponse:
        invocation_id = str(uuid4())
        started = _utc_now()
        boundary = _claim_boundary(request.get("claim_boundary") if isinstance(request, Mapping) else None)
        state_keys = list(_LEGACY_STATE_KEYS)
        trace = self._trace(
            invocation_id,
            started,
            runner_configured=self._runner is not None,
            runner_type=type(self._runner).__name__ if self._runner is not None else None,
            state_keys=state_keys,
            output_keys=[],
        )

        try:
            payload = self._build_payload(request, boundary)
        except (TypeError, ValueError) as exc:
            return self._result(
                status="failed",
                output={},
                failure=_failure("invalid_legacy_request", str(exc), "validate_input"),
                trace=trace,
                boundary=boundary,
                started=started,
            )

        if self._runner is None:
            return self._result(
                status="failed",
                output={},
                failure=_failure(
                    "legacy_runner_unconfigured",
                    "No legacy provider runner is configured",
                    "configure_runner",
                ),
                trace=trace,
                boundary=boundary,
                started=started,
            )

        try:
            raw_output = self._invoke(payload)
            normalized_output = _json_value(raw_output, path="legacy_output")
            output = self._normalize_output(normalized_output)
        except Exception as exc:  # provider failures must cross as typed data
            retryable = bool(getattr(exc, "retryable", False))
            return self._result(
                status="failed",
                output={},
                failure=_failure(
                    "legacy_runner_error",
                    str(exc),
                    "legacy_invoke",
                    retryable=retryable,
                    exc=exc,
                ),
                trace=trace,
                boundary=boundary,
                started=started,
            )

        trace["output_keys"] = sorted(output["state"])
        return self._result(
            status="completed",
            output=output,
            failure=None,
            trace=trace,
            boundary=boundary,
            started=started,
        )

    def _build_payload(self, request: Mapping[str, Any], boundary: ClaimBoundary) -> dict[str, Any]:
        case_id = request.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("case_id must be a non-empty string")

        inputs = request.get("inputs", {})
        if not isinstance(inputs, Mapping):
            raise ValueError("inputs must be a JSON object")
        normalized_inputs = _json_value(inputs, path="inputs")
        if not isinstance(normalized_inputs, dict):
            raise ValueError("inputs must be a JSON object")

        state = {key: _json_value(value, path=f"state.{key}") for key, value in _LEGACY_STATE_DEFAULTS.items()}
        message = request.get("message", normalized_inputs.get("message", ""))
        if not isinstance(message, str):
            raise ValueError("message must be a string")
        state["messages"] = [{"role": "user", "content": message}]

        state_overrides = normalized_inputs.get("legacy_state", normalized_inputs)
        if isinstance(state_overrides, Mapping):
            for key in _LEGACY_STATE_KEYS:
                if key in state_overrides:
                    state[key] = _json_value(state_overrides[key], path=f"state.{key}")

        config = request.get("config", {})
        if not isinstance(config, Mapping):
            raise ValueError("config must be a JSON object")
        normalized_config = _json_value(config, path="config")
        if not isinstance(normalized_config, dict):
            raise ValueError("config must be a JSON object")
        normalized_config.setdefault("recursion_limit", 50)

        return {
            "schema_version": "legacy-flow-input/v1",
            "case_id": case_id,
            "run_id": request.get("run_id"),
            "state": state,
            "config": normalized_config,
            "claim_boundary": boundary,
        }

    def _invoke(self, payload: dict[str, Any]) -> Any:
        if callable(self._runner):
            return self._runner(payload)
        run = getattr(self._runner, "run", None)
        if callable(run):
            return run(payload)
        raise RuntimeError("legacy runner must be callable or expose run(payload)")

    @staticmethod
    def _normalize_output(normalized_output: Any) -> dict[str, Any]:
        if not isinstance(normalized_output, Mapping):
            raise TypeError("legacy output must be a JSON object")
        state = normalized_output.get("state", normalized_output)
        if not isinstance(state, Mapping):
            raise TypeError("legacy output state must be a JSON object")
        return {"state": dict(state)}

    @staticmethod
    def _trace(
        invocation_id: str,
        started: datetime,
        *,
        runner_configured: bool,
        runner_type: str | None,
        state_keys: list[str],
        output_keys: list[str],
    ) -> LegacyFlowTrace:
        return {
            "adapter_version": ADAPTER_VERSION,
            "invocation_id": invocation_id,
            "started_at": started.isoformat(),
            "finished_at": started.isoformat(),
            "duration_ms": 0,
            "runner_configured": runner_configured,
            "runner_type": runner_type,
            "legacy_state_version": LEGACY_STATE_VERSION,
            "legacy_state_keys": state_keys,
            "output_keys": output_keys,
        }

    @classmethod
    def _result(
        cls,
        *,
        status: str,
        output: dict[str, Any],
        failure: LegacyFlowFailure | None,
        trace: LegacyFlowTrace,
        boundary: ClaimBoundary,
        started: datetime,
    ) -> LegacyFlowResponse:
        finished = _utc_now()
        trace["finished_at"] = finished.isoformat()
        trace["duration_ms"] = max(0, int((finished - started).total_seconds() * 1000))
        return {
            "status": status,
            "adapter_version": ADAPTER_VERSION,
            "legacy_state_version": LEGACY_STATE_VERSION,
            "output": output,
            "failure": failure,
            "trace": trace,
            "claim_boundary": boundary,
        }


__all__ = [
    "ADAPTER_VERSION",
    "CLAIM_BOUNDARY_VERSION",
    "ClaimBoundary",
    "LEGACY_STATE_VERSION",
    "LegacyFlowAdapter",
    "LegacyFlowFailure",
    "LegacyFlowRequest",
    "LegacyFlowResponse",
    "LegacyFlowTrace",
    "LegacyRunner",
]
