"""Injection runner for the existing LangGraph supervisor.

The Harness imports this module without importing LangGraph or the legacy
application.  Those dependencies are loaded only when a run is invoked.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Callable, Mapping
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from importlib import import_module
from pathlib import Path
from typing import Any
from uuid import UUID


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
_LEGACY_STATE_KEYS = frozenset(_LEGACY_STATE_DEFAULTS)


class LegacyGraphRunnerError(Exception):
    """Base error with a stable, serializable Harness classification."""

    code = "legacy_graph_runner_error"
    stage = "legacy_runner"
    retryable = False

    def __init__(
        self,
        message: str,
        *,
        details: Mapping[str, Any] | None = None,
        cause: BaseException | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = dict(details or {})
        self.cause = cause

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "stage": self.stage,
            "retryable": self.retryable,
            "exception_type": type(self.cause).__name__ if self.cause else type(self).__name__,
            "details": to_strict_json(self.details),
        }


class LegacyGraphInputError(LegacyGraphRunnerError):
    """The Harness request cannot be converted into SupervisorState."""

    code = "legacy_input_invalid"
    stage = "validate_input"


class LegacyGraphImportError(LegacyGraphRunnerError):
    """The legacy graph or LangChain message dependency could not be loaded."""

    code = "legacy_graph_import_error"
    stage = "load_legacy_graph"


class LegacyGraphExecutionError(LegacyGraphRunnerError):
    """The injected legacy graph failed during invocation or output conversion."""

    code = "legacy_graph_execution_error"
    stage = "invoke_legacy_graph"


def to_strict_json(value: Any, *, path: str = "value") -> Any:
    """Recursively normalize provider objects into strict JSON-compatible data.

    ``json.dumps(..., allow_nan=False)`` is used as a final guard so that a
    successful return value can always cross a REST/event boundary unchanged.
    """

    normalized = _to_strict_json(value, path=path, active_ids=set())
    try:
        json.dumps(normalized, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise TypeError(f"{path} is not strict JSON: {exc}") from exc
    return normalized


def _to_strict_json(value: Any, *, path: str, active_ids: set[int]) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise TypeError(f"{path} contains non-finite float")
        return value
    if isinstance(value, (datetime, date, time, UUID, Decimal, Path)):
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    if isinstance(value, Enum):
        return _to_strict_json(value.value, path=path, active_ids=active_ids)

    object_id = id(value)
    if object_id in active_ids:
        raise TypeError(f"{path} contains a cyclic object")

    if isinstance(value, Mapping):
        active_ids.add(object_id)
        try:
            return {
                str(key): _to_strict_json(item, path=f"{path}.{key}", active_ids=active_ids)
                for key, item in value.items()
            }
        finally:
            active_ids.remove(object_id)

    if isinstance(value, (list, tuple, set, frozenset)):
        active_ids.add(object_id)
        try:
            items = value
            if isinstance(value, (set, frozenset)):
                items = sorted(value, key=repr)
            return [
                _to_strict_json(item, path=f"{path}[{index}]", active_ids=active_ids)
                for index, item in enumerate(items)
            ]
        finally:
            active_ids.remove(object_id)

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _to_strict_json(dataclasses.asdict(value), path=path, active_ids=active_ids)

    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        try:
            dumped = model_dump(mode="json")
        except TypeError:
            dumped = model_dump()
        return _to_strict_json(dumped, path=path, active_ids=active_ids)

    as_dict = getattr(value, "dict", None)
    if callable(as_dict):
        return _to_strict_json(as_dict(), path=path, active_ids=active_ids)

    attributes = getattr(value, "__dict__", None)
    if isinstance(attributes, dict):
        active_ids.add(object_id)
        try:
            return _to_strict_json(
                {key: item for key, item in attributes.items() if not key.startswith("_")},
                path=path,
                active_ids=active_ids,
            )
        finally:
            active_ids.remove(object_id)

    raise TypeError(f"{path} contains unsupported object {type(value).__name__}")


class LegacyGraphRunner:
    """Invoke the old supervisor graph behind a Harness-owned callable boundary."""

    def __init__(self, *, executor: Any | None = None, recursion_limit: int = 50) -> None:
        self.executor = executor
        self.recursion_limit = self._validate_recursion_limit(recursion_limit)

    def __call__(self, request: Mapping[str, Any]) -> dict[str, Any]:
        return self.run(request)

    def run(self, request: Mapping[str, Any]) -> dict[str, Any]:
        state, config = self._build_invocation(request)
        graph = self._load_graph()
        try:
            raw_result = self._invoke(graph, state, config)
            result = to_strict_json(raw_result, path="legacy_graph_result")
        except LegacyGraphRunnerError:
            raise
        except Exception as exc:
            raise LegacyGraphExecutionError(
                str(exc) or type(exc).__name__,
                details={"phase": "invoke_or_serialize"},
                cause=exc,
            ) from exc
        if not isinstance(result, dict):
            raise LegacyGraphExecutionError(
                "Legacy graph must return a JSON object",
                details={"phase": "serialize", "result_type": type(raw_result).__name__},
            )
        return result

    @staticmethod
    def _validate_recursion_limit(value: Any) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError("recursion_limit must be a positive integer")
        return value

    def _build_invocation(self, request: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        if not isinstance(request, Mapping):
            raise LegacyGraphInputError(
                "request must be a JSON object",
                details={"field": "request"},
            )

        case_id = request.get("case_id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise LegacyGraphInputError(
                "case_id must be a non-empty string",
                details={"field": "case_id"},
            )

        inputs = request.get("inputs", {})
        if not isinstance(inputs, Mapping):
            raise LegacyGraphInputError(
                "inputs must be a JSON object",
                details={"field": "inputs"},
            )
        try:
            normalized_inputs = to_strict_json(inputs, path="inputs")
        except (TypeError, ValueError) as exc:
            raise LegacyGraphInputError(
                str(exc), details={"field": "inputs"}, cause=exc
            ) from exc

        message = request.get("message", normalized_inputs.get("message", ""))
        if not isinstance(message, str) or not message.strip():
            message = self._message_from_state(request.get("state"))
        if not isinstance(message, str) or not message.strip():
            raise LegacyGraphInputError(
                "message must be a non-empty string",
                details={"field": "message"},
            )

        state = {
            key: to_strict_json(value, path=f"state.{key}")
            for key, value in _LEGACY_STATE_DEFAULTS.items()
        }
        human_message = self._human_message(message)
        state["messages"] = [human_message]
        explicit_profile = request.get(
            "explicit_profile", normalized_inputs.get("explicit_profile")
        )
        state["explicit_profile"] = (
            to_strict_json(explicit_profile, path="state.explicit_profile")
            if explicit_profile is not None
            else None
        )

        overrides = request.get("state", normalized_inputs.get("legacy_state", normalized_inputs))
        if overrides is not None and not isinstance(overrides, Mapping):
            raise LegacyGraphInputError(
                "state overrides must be a JSON object",
                details={"field": "state"},
            )
        if isinstance(overrides, Mapping):
            for key in _LEGACY_STATE_KEYS:
                if key in overrides:
                    try:
                        state[key] = to_strict_json(overrides[key], path=f"state.{key}")
                    except (TypeError, ValueError) as exc:
                        raise LegacyGraphInputError(
                            str(exc), details={"field": f"state.{key}"}, cause=exc
                        ) from exc
        # The legacy entrypoint always starts with the user's HumanMessage.
        state["messages"] = [human_message]
        raw_config = request.get("config", {})
        if not isinstance(raw_config, Mapping):
            raise LegacyGraphInputError(
                "config must be a JSON object",
                details={"field": "config"},
            )
        try:
            config = to_strict_json(raw_config, path="config")
        except (TypeError, ValueError) as exc:
            raise LegacyGraphInputError(
                str(exc), details={"field": "config"}, cause=exc
            ) from exc
        recursion_limit = config.get("recursion_limit", self.recursion_limit)
        try:
            config["recursion_limit"] = self._validate_recursion_limit(recursion_limit)
        except ValueError as exc:
            raise LegacyGraphInputError(
                str(exc), details={"field": "config.recursion_limit"}, cause=exc
            ) from exc
        return state, config

    @staticmethod
    def _message_from_state(raw_state: Any) -> str:
        if not isinstance(raw_state, Mapping):
            return ""
        messages = raw_state.get("messages")
        if not isinstance(messages, (list, tuple)):
            return ""
        for message in reversed(messages):
            if isinstance(message, Mapping):
                content = message.get("content")
                if isinstance(content, str) and content.strip():
                    return content
                data = message.get("data")
                if isinstance(data, Mapping):
                    content = data.get("content")
                    if isinstance(content, str) and content.strip():
                        return content
        return ""

    @staticmethod
    def _human_message(content: str) -> Any:
        try:
            messages_module = import_module("langchain_core.messages")
            human_message = getattr(messages_module, "HumanMessage")
            return human_message(content=content)
        except Exception as exc:
            raise LegacyGraphImportError(
                "Unable to import langchain HumanMessage",
                details={"module": "langchain_core.messages", "symbol": "HumanMessage"},
                cause=exc,
            ) from exc

    @staticmethod
    def _load_graph() -> Any:
        try:
            graph_module = import_module("graph.dual_loop_supervisor")
            graph = getattr(graph_module, "supervisor_graph")
        except Exception as exc:
            raise LegacyGraphImportError(
                "Unable to import graph.dual_loop_supervisor.supervisor_graph",
                details={"module": "graph.dual_loop_supervisor", "symbol": "supervisor_graph"},
                cause=exc,
            ) from exc
        if not callable(getattr(graph, "invoke", None)):
            raise LegacyGraphImportError(
                "Legacy supervisor_graph does not expose invoke(state, config=...)",
                details={"graph_type": type(graph).__name__},
            )
        return graph

    def _invoke(self, graph: Any, state: dict[str, Any], config: dict[str, Any]) -> Any:
        invoke: Callable[..., Any] = graph.invoke
        if self.executor is None:
            return invoke(state, config=config)
        submit = getattr(self.executor, "submit", None)
        if not callable(submit):
            raise LegacyGraphExecutionError(
                "executor must expose submit(callable, *args, **kwargs)",
                details={"executor_type": type(self.executor).__name__},
            )
        future = submit(invoke, state, config=config)
        result = future.result()
        return result


__all__ = [
    "LegacyGraphExecutionError",
    "LegacyGraphImportError",
    "LegacyGraphInputError",
    "LegacyGraphRunner",
    "LegacyGraphRunnerError",
    "to_strict_json",
]
