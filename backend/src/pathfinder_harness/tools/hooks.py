"""Observable pre/post execution hooks for the Tool Runtime."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..contracts import ContextProjection, ToolCall, ToolResult
from .errors import HookExecutionError

PreHook = Callable[[ToolCall, ContextProjection], Any]
PostHook = Callable[[ToolCall, ContextProjection, ToolResult], Any]
EventSink = Callable[[Mapping[str, Any]], Any]


class HookManager:
    """Run injected hooks and emit lifecycle events without FastAPI coupling."""

    def __init__(
        self,
        *,
        pre_hooks: list[PreHook] | tuple[PreHook, ...] = (),
        post_hooks: list[PostHook] | tuple[PostHook, ...] = (),
        event_sink: EventSink | None = None,
    ) -> None:
        self.pre_hooks = tuple(pre_hooks)
        self.post_hooks = tuple(post_hooks)
        self.event_sink = event_sink

    def _emit(self, event_type: str, **payload: Any) -> None:
        if self.event_sink is None:
            return
        try:
            self.event_sink({"event_type": event_type, **payload})
        except Exception:
            # An observability sink cannot turn a successful tool into an arbitrary error.
            return

    def run_pre(
        self, call: ToolCall, context: ContextProjection
    ) -> tuple[ToolCall, ContextProjection]:
        """Run all pre-hooks; stop before the handler on the first failure."""
        baseline_call = (call.call_id, call.run_id, call.tool_name, call.tool_version)
        baseline_context = (context.run_id, tuple(context.allowed_actions))
        current_call = call
        current_context = context
        for index, hook in enumerate(self.pre_hooks):
            self._emit("hook_started", phase="pre", hook_index=index, call_id=call.call_id)
            try:
                hook_call = current_call.model_copy(deep=True)
                hook_context = current_context.model_copy(deep=True)
                returned = hook(hook_call, hook_context)
                current_call, current_context = self._coerce_pre_result(
                    returned, hook_call, hook_context
                )
                if (
                    current_call.call_id,
                    current_call.run_id,
                    current_call.tool_name,
                    current_call.tool_version,
                ) != baseline_call:
                    raise HookExecutionError(
                        "pre-hook attempted to mutate protected ToolCall identity"
                    )
                if (
                    current_context.run_id,
                    tuple(current_context.allowed_actions),
                ) != baseline_context:
                    raise HookExecutionError(
                        "pre-hook attempted to mutate protected ContextProjection scope"
                    )
            except HookExecutionError:
                self._emit(
                    "hook_finished",
                    phase="pre",
                    hook_index=index,
                    call_id=call.call_id,
                    status="failed",
                )
                raise
            except Exception as exc:
                self._emit(
                    "hook_finished",
                    phase="pre",
                    hook_index=index,
                    call_id=call.call_id,
                    status="failed",
                )
                raise HookExecutionError(f"pre-hook {index} failed: {exc}") from exc
            self._emit(
                "hook_finished",
                phase="pre",
                hook_index=index,
                call_id=current_call.call_id,
                status="succeeded",
            )
        return current_call, current_context

    @staticmethod
    def _coerce_pre_result(
        returned: Any,
        call: ToolCall,
        context: ContextProjection,
    ) -> tuple[ToolCall, ContextProjection]:
        """Accept optional typed replacements while rejecting arbitrary values."""
        if returned is None:
            return call, context
        if isinstance(returned, ToolCall):
            return returned, context
        if isinstance(returned, ContextProjection):
            return call, returned
        if isinstance(returned, tuple) and len(returned) == 2:
            next_call, next_context = returned
            if isinstance(next_call, ToolCall) and isinstance(next_context, ContextProjection):
                return next_call, next_context
        if isinstance(returned, Mapping):
            next_call = returned.get("call", call)
            next_context = returned.get("context", context)
            if isinstance(next_call, ToolCall) and isinstance(next_context, ContextProjection):
                return next_call, next_context
        raise HookExecutionError("pre-hook must return None, ToolCall, ContextProjection, or a typed pair")

    def run_post(
        self,
        call: ToolCall,
        context: ContextProjection,
        result: ToolResult,
    ) -> ToolResult:
        """Run all post-hooks and classify hook failures."""
        current_result = result
        for index, hook in enumerate(self.post_hooks):
            self._emit("hook_started", phase="post", hook_index=index, call_id=call.call_id)
            try:
                returned = hook(
                    call.model_copy(deep=True),
                    context.model_copy(deep=True),
                    current_result,
                )
                if returned is not None:
                    if not isinstance(returned, ToolResult):
                        raise HookExecutionError("post-hook must return None or ToolResult")
                    current_result = returned
            except Exception as exc:
                self._emit(
                    "hook_finished",
                    phase="post",
                    hook_index=index,
                    call_id=call.call_id,
                    status="failed",
                )
                raise HookExecutionError(f"post-hook {index} failed: {exc}") from exc
            self._emit(
                "hook_finished",
                phase="post",
                hook_index=index,
                call_id=call.call_id,
                status="succeeded",
            )
        return current_result


__all__ = ["EventSink", "HookManager", "PostHook", "PreHook"]
