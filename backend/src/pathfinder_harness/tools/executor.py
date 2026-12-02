"""Dependency-injected, typed ToolCall executor."""

from __future__ import annotations

import concurrent.futures
import hashlib
import inspect
import json
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from ..contracts import (
    ContextProjection,
    ToolCall,
    ToolResult,
    ToolResultStatus,
    ToolSpec,
    utc_now,
)
from .errors import (
    BudgetExceededError,
    DuplicateCallError,
    IdempotencyConflictError,
    InputSchemaError,
    InvalidToolOutputError,
    OutputSchemaError,
    PermissionDeniedError,
    ToolRuntimeError,
    ToolTimeoutError,
)
from .hooks import EventSink, HookManager, PostHook, PreHook
from .permissions import PermissionPolicy
from .registry import ToolRegistry, _RegisteredTool
from .state import SQLiteToolStateStore, ToolStateRecord


class CancellationToken:
    """Cooperative cancellation signal passed to handlers that opt into it."""

    def __init__(self, cancel_event: threading.Event | None = None) -> None:
        self._event = threading.Event()
        self._external_events: list[threading.Event] = []
        self._reason: str | None = None
        if cancel_event is not None:
            self._external_events.append(cancel_event)

    @property
    def cancelled(self) -> bool:
        return self._event.is_set() or any(event.is_set() for event in self._external_events)

    @property
    def reason(self) -> str | None:
        if self._reason is not None:
            return self._reason
        if any(event.is_set() for event in self._external_events):
            return "cancel_event_set"
        return None

    def cancel(self, reason: str = "cancelled") -> None:
        self._reason = reason
        self._event.set()

    def attach(self, cancel_event: threading.Event | None) -> None:
        if cancel_event is not None and cancel_event not in self._external_events:
            self._external_events.append(cancel_event)

    def wait(self, timeout: float | None = None) -> bool:
        """Wait for cancellation without requiring handlers to poll manually."""
        if self.cancelled:
            return True
        if timeout is None:
            while not self.cancelled:
                self._event.wait(0.05)
            return True
        deadline = time.monotonic() + timeout
        while not self.cancelled:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self.cancelled
            self._event.wait(min(0.05, remaining))
        return True


class _ToolCancelledError(ToolRuntimeError):
    error_class = "cancelled"


_REJECTED_ERRORS = {
    "tool_not_found",
    "input_schema_error",
    "permission_denied",
    "budget_exceeded",
    "duplicate_call",
    "idempotency_conflict",
    "run_mismatch",
    "unsafe_parallel_execution",
}


class ToolExecutor:
    """Apply validation, permission, policy, budget, timeout and idempotency gates."""

    _COST_UNITS = {"low": 1.0, "medium": 5.0, "high": 10.0}

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        permission_policy: PermissionPolicy,
        pre_hooks: list[PreHook] | tuple[PreHook, ...] = (),
        post_hooks: list[PostHook] | tuple[PostHook, ...] = (),
        result_sink: Callable[[ToolResult], Any] | None = None,
        event_sink: EventSink | None = None,
        state_store: SQLiteToolStateStore | None = None,
    ) -> None:
        self.registry = registry
        self.permission_policy = permission_policy
        self.result_sink = result_sink
        self.event_sink = event_sink
        self.state_store = state_store
        self.hooks = HookManager(
            pre_hooks=pre_hooks,
            post_hooks=post_hooks,
            event_sink=event_sink,
        )
        self._call_fingerprints: dict[tuple[str, str], str] = {}
        self._idempotency: dict[tuple[str, str], tuple[str, ToolResult]] = {}
        self._budget_usage: dict[str, dict[str, float]] = {}
        self._execution_lock = state_store.lock if state_store is not None else threading.RLock()

    def execute(
        self,
        call: ToolCall,
        context: ContextProjection,
        cancellation_token: CancellationToken | None = None,
        *,
        cancel_event: threading.Event | None = None,
        parallel_safe: bool = False,
    ) -> ToolResult:
        """Execute one ToolCall and return a ToolResult for every outcome."""
        token = cancellation_token or CancellationToken()
        token.attach(cancel_event)
        if parallel_safe:
            return self._execute_locked(call, context, token, parallel_safe=True)
        with self._execution_lock:
            return self._execute_locked(call, context, token, parallel_safe=False)

    def _execute_locked(
        self,
        call: ToolCall,
        context: ContextProjection,
        cancellation_token: CancellationToken,
        *,
        parallel_safe: bool,
    ) -> ToolResult:
        started_at = utc_now()
        fingerprint = self._fingerprint(call)
        try:
            self._raise_if_cancelled(cancellation_token)
            self._check_duplicate_and_idempotency(call, fingerprint)
            try:
                call.validate_run_id(context.run_id)
            except ValueError as exc:
                raise ToolRuntimeError(str(exc), error_class="run_mismatch") from exc
            entry = self.registry._entry(call.tool_name, call.tool_version)
            if parallel_safe and not (
                entry.spec.read_only
                and not entry.spec.destructive
                and entry.spec.concurrency_safe
            ):
                raise ToolRuntimeError(
                    "parallel_safe execution requires an explicitly safe read-only tool",
                    error_class="unsafe_parallel_execution",
                )
            self._validate_input(call.arguments, entry.spec.input_schema)
            self._raise_if_cancelled(cancellation_token)
            decision = self.permission_policy.decide(call, entry.spec, context)
            self._emit(
                "tool_permission_requested",
                call_id=call.call_id,
                tool=f"{call.tool_name}@{call.tool_version}",
            )
            self._emit(
                "tool_permission_decided",
                call_id=call.call_id,
                decision=decision.decision,
                reason=decision.reason,
            )
            if decision.decision != "allow":
                raise PermissionDeniedError(decision.reason)
            self._reserve_budget(call, entry.spec, context)
            call, context = self.hooks.run_pre(call, context)
            fingerprint = self._fingerprint(call)
            self._validate_input(call.arguments, entry.spec.input_schema)
            self._raise_if_cancelled(cancellation_token)
            self._emit("tool_called", call_id=call.call_id, tool=call.tool_name)
            output = self._run_with_timeout(entry, call.arguments, cancellation_token)
            if not isinstance(output, Mapping):
                raise InvalidToolOutputError("tool handlers must return a mapping")
            output_dict = dict(output)
            self._validate_output(output_dict, entry.spec.output_schema)
            bounded_output, output_truncated = self._bound_output(output_dict, entry.spec)
            if output_truncated:
                self._emit(
                    "tool_output_truncated",
                    call_id=call.call_id,
                    tool=call.tool_name,
                    max_result_size_chars=entry.spec.max_result_size_chars,
                )
            result = self._result(
                call,
                status="succeeded",
                output=bounded_output,
                provenance=entry.spec.provenance,
                started_at=started_at,
                output_truncated=output_truncated,
            )
            result = self.hooks.run_post(call, context, result)
            result = self._mark_untrusted(result, entry.spec.provenance)
            if not result.output_truncated:
                self._validate_output(result.output, entry.spec.output_schema)
            self._remember(call, fingerprint, result)
            self._emit("tool_succeeded", call_id=call.call_id, tool=call.tool_name)
            self._persist(result, call=call, fingerprint=fingerprint)
            return result
        except _CachedResult as cached:
            self._persist(cached.result)
            return cached.result
        except ToolRuntimeError as exc:
            result = self._result(
                call,
                status=ToolResultStatus.CANCELLED
                if exc.error_class == "cancelled"
                else ToolResultStatus.TIMEOUT
                if exc.error_class == "timeout"
                else ToolResultStatus.REJECTED
                if exc.error_class in _REJECTED_ERRORS
                else ToolResultStatus.FAILED,
                error_class=exc.error_class,
                provenance="pathfinder.tool_runtime",
                started_at=started_at,
            )
            self._emit("tool_failed", call_id=call.call_id, error_class=exc.error_class)
            if exc.error_class not in {"duplicate_call", "idempotency_conflict"}:
                self._remember(call, fingerprint, result)
                self._persist(result, call=call, fingerprint=fingerprint)
            else:
                self._persist(result)
            return result
        except Exception:
            result = self._result(
                call,
                status="failed",
                error_class="execution_error",
                provenance="pathfinder.tool_runtime",
                started_at=started_at,
            )
            self._emit("tool_failed", call_id=call.call_id, error_class="execution_error")
            self._remember(call, fingerprint, result)
            self._persist(result, call=call, fingerprint=fingerprint)
            return result

    def _run_with_timeout(
        self,
        entry: _RegisteredTool,
        arguments: dict[str, Any],
        cancellation_token: CancellationToken,
    ) -> Any:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = pool.submit(self._invoke_handler, entry.handler, dict(arguments), cancellation_token)
        deadline = time.monotonic() + entry.spec.timeout_seconds
        try:
            while True:
                if cancellation_token.cancelled:
                    future.cancel()
                    raise _ToolCancelledError(cancellation_token.reason or "tool cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    future.cancel()
                    raise ToolTimeoutError(
                        f"tool exceeded timeout of {entry.spec.timeout_seconds} seconds"
                    )
                try:
                    output = future.result(timeout=min(0.05, remaining))
                except concurrent.futures.TimeoutError:
                    continue
                except Exception as exc:
                    if cancellation_token.cancelled:
                        raise _ToolCancelledError(cancellation_token.reason or "tool cancelled") from exc
                    raise ToolRuntimeError(str(exc), error_class="execution_error") from exc
                if cancellation_token.cancelled:
                    raise _ToolCancelledError(cancellation_token.reason or "tool cancelled")
                return output
        except Exception as exc:
            if isinstance(exc, ToolRuntimeError):
                raise
            raise ToolRuntimeError(str(exc), error_class="execution_error") from exc
        finally:
            # A Python thread cannot be force-killed; a non-cooperative handler may
            # continue after this call returns a typed cancellation or timeout.
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _invoke_handler(
        handler: Callable[..., Any],
        arguments: dict[str, Any],
        cancellation_token: CancellationToken,
    ) -> Any:
        """Call legacy one-argument handlers or cooperative two-argument handlers."""
        try:
            signature = inspect.signature(handler)
        except (TypeError, ValueError):
            return handler(arguments)
        try:
            signature.bind(arguments, cancellation_token=cancellation_token)
        except TypeError:
            try:
                signature.bind(arguments, cancellation_token)
            except TypeError:
                return handler(arguments)
            return handler(arguments, cancellation_token)
        return handler(arguments, cancellation_token=cancellation_token)

    def _validate_input(self, value: Any, schema: Mapping[str, Any], path: str = "$") -> None:
        if not isinstance(schema, Mapping):
            raise InputSchemaError("input_schema must be a JSON schema object")
        if "enum" in schema and value not in schema["enum"]:
            raise InputSchemaError(f"{path} is not one of the declared enum values")
        expected = schema.get("type")
        if expected == "object":
            if not isinstance(value, dict):
                raise InputSchemaError(f"{path} must be an object")
            properties = schema.get("properties", {})
            for field in schema.get("required", []):
                if field not in value:
                    raise InputSchemaError(f"{path}.{field} is required")
            if schema.get("additionalProperties") is False:
                extras = set(value) - set(properties)
                if extras:
                    raise InputSchemaError(f"{path} has undeclared properties: {sorted(extras)}")
            for field, item in value.items():
                if field in properties:
                    self._validate_input(item, properties[field], f"{path}.{field}")
            return
        if expected == "array":
            if not isinstance(value, list):
                raise InputSchemaError(f"{path} must be an array")
            item_schema = schema.get("items")
            if item_schema:
                for index, item in enumerate(value):
                    self._validate_input(item, item_schema, f"{path}[{index}]")
            return
        type_ok = {
            "string": lambda item: isinstance(item, str),
            "boolean": lambda item: isinstance(item, bool),
            "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
            "number": lambda item: isinstance(item, (int, float)) and not isinstance(item, bool),
            "null": lambda item: item is None,
        }
        if expected in type_ok and not type_ok[expected](value):
            raise InputSchemaError(f"{path} must be {expected}")

    def _validate_output(self, value: Any, schema: Mapping[str, Any]) -> None:
        try:
            self._validate_input(value, schema, "$output")
        except InputSchemaError as exc:
            raise OutputSchemaError(str(exc)) from exc

    def _check_duplicate_and_idempotency(self, call: ToolCall, fingerprint: str) -> None:
        with self._execution_lock:
            self._check_duplicate_and_idempotency_unsafe(call, fingerprint)

    def _check_duplicate_and_idempotency_unsafe(self, call: ToolCall, fingerprint: str) -> None:
        key = self._idempotency_key(call)
        if self.state_store is not None:
            lookup = self.state_store.lookup(
                run_id=call.run_id,
                call_id=call.call_id,
                fingerprint=fingerprint,
                idempotency_key=key,
            )
            if lookup.outcome == "duplicate":
                raise DuplicateCallError(
                    f"call id {call.call_id} was already used for different work"
                )
            if lookup.outcome == "conflict":
                raise IdempotencyConflictError(
                    f"idempotency key {key!r} was already used for different work"
                )
            if lookup.outcome == "cached" and lookup.record is not None:
                raise _CachedResult(self._cached_result(call, lookup.record))

        call_key = (call.run_id, call.call_id)
        previous = self._call_fingerprints.get(call_key)
        if previous is not None and previous != fingerprint:
            raise DuplicateCallError(f"call id {call.call_id} was already used for different work")
        previous_idempotency = self._idempotency.get((call.run_id, key))
        if previous_idempotency is not None:
            previous_fingerprint, previous_result = previous_idempotency
            if previous_fingerprint != fingerprint:
                raise IdempotencyConflictError(
                    f"idempotency key {key!r} was already used for different work"
                )
            cached = previous_result.model_copy(
                update={
                    "call_id": call.call_id,
                    "status": ToolResultStatus.CACHED,
                    "provenance": "pathfinder.tool_runtime.cache",
                }
            )
            self._persist(cached)
            raise _CachedResult(cached)

    @staticmethod
    def _cached_result(call: ToolCall, record: ToolStateRecord) -> ToolResult:
        return record.result.model_copy(
            update={
                "call_id": call.call_id,
                "status": ToolResultStatus.CACHED,
                "provenance": "pathfinder.tool_runtime.cache",
            }
        )

    def _reserve_budget(
        self,
        call: ToolCall,
        spec: ToolSpec,
        context: ContextProjection,
    ) -> None:
        with self._execution_lock:
            self._reserve_budget_unsafe(call, spec, context)

    def _reserve_budget_unsafe(
        self,
        call: ToolCall,
        spec: ToolSpec,
        context: ContextProjection,
    ) -> None:
        budget = context.budget if isinstance(context.budget, dict) else {"max_cost": context.budget}
        usage = self._budget_usage.setdefault(call.run_id, {"tool_calls": 0.0, "cost": 0.0})
        max_calls = budget.get("max_tool_calls")
        max_cost = budget.get("max_cost")
        cost = self._COST_UNITS.get(spec.cost_class, 1.0)
        if max_calls is not None and usage["tool_calls"] + 1 > max_calls:
            raise BudgetExceededError("Run max_tool_calls budget is exhausted")
        if max_cost is not None and usage["cost"] + cost > max_cost:
            raise BudgetExceededError("Run max_cost budget is exhausted")
        usage["tool_calls"] += 1
        usage["cost"] += cost

    def _remember(self, call: ToolCall, fingerprint: str, result: ToolResult) -> None:
        with self._execution_lock:
            self._call_fingerprints[(call.run_id, call.call_id)] = fingerprint
            self._idempotency[(call.run_id, self._idempotency_key(call))] = (fingerprint, result)

    @staticmethod
    def _idempotency_key(call: ToolCall) -> str:
        explicit = call.arguments.get("idempotency_key")
        return explicit if isinstance(explicit, str) and explicit else call.call_id

    @staticmethod
    def _fingerprint(call: ToolCall) -> str:
        payload = {
            "run_id": call.run_id,
            "tool_name": call.tool_name,
            "tool_version": call.tool_version,
            "arguments": call.arguments,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _result(
        self,
        call: ToolCall,
        *,
        status: str,
        provenance: str,
        started_at: datetime,
        output: dict[str, Any] | None = None,
        error_class: str | None = None,
        output_truncated: bool = False,
    ) -> ToolResult:
        return ToolResult(
            call_id=call.call_id,
            status=status,
            output=output or {},
            error_class=error_class,
            provenance=provenance,
            started_at=started_at,
            finished_at=utc_now(),
            untrusted_content=self._is_untrusted_provenance(provenance),
            output_truncated=output_truncated,
        )

    @staticmethod
    def _bound_output(output: dict[str, Any], spec: ToolSpec) -> tuple[dict[str, Any], bool]:
        limit = spec.max_result_size_chars
        if limit is None:
            return output, False
        encoded = json.dumps(output, ensure_ascii=True, sort_keys=True, default=str)
        if len(encoded) <= limit:
            return output, False
        return {
            "truncated": True,
            "preview": encoded[:limit],
            "original_size_chars": len(encoded),
        }, True

    @staticmethod
    def _is_untrusted_provenance(provenance: str) -> bool:
        normalized = provenance.casefold()
        return any(
            marker in normalized
            for marker in ("external", "provider", "model", "llm", "deepseek", "qwen")
        )

    def _mark_untrusted(self, result: ToolResult, provenance: str) -> ToolResult:
        if self._is_untrusted_provenance(provenance) or result.untrusted_content:
            return result.model_copy(update={"untrusted_content": True})
        return result

    @staticmethod
    def _raise_if_cancelled(cancellation_token: CancellationToken) -> None:
        if cancellation_token.cancelled:
            raise _ToolCancelledError(cancellation_token.reason or "tool cancelled")

    def _persist(
        self,
        result: ToolResult,
        *,
        call: ToolCall | None = None,
        fingerprint: str | None = None,
    ) -> None:
        if self.state_store is not None and call is not None and fingerprint is not None:
            self.state_store.save(
                run_id=call.run_id,
                call_id=call.call_id,
                fingerprint=fingerprint,
                idempotency_key=self._idempotency_key(call),
                result=result,
            )
        if self.result_sink is not None:
            self.result_sink(result)

    def _emit(self, event_type: str, **payload: Any) -> None:
        if self.event_sink is not None:
            try:
                self.event_sink({"event_type": event_type, **payload})
            except Exception:
                return


class _CachedResult(ToolRuntimeError):
    """Internal control flow for returning a previously completed result."""

    error_class = "cached"

    def __init__(self, result: ToolResult) -> None:
        super().__init__("cached idempotent result")
        self.result = result


__all__ = ["CancellationToken", "ToolExecutor"]
