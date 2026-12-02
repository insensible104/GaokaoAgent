"""Pure tool-call batching rules used before an executor is invoked."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from ..contracts import ToolCall
from .registry import ToolRegistry

T = TypeVar("T")


def _is_parallel_safe(call: ToolCall, registry: ToolRegistry) -> bool:
    spec = registry.resolve(f"{call.tool_name}@{call.tool_version}")
    return spec.read_only and not spec.destructive and spec.concurrency_safe


def partition_tool_calls(
    calls: Sequence[ToolCall],
    registry: ToolRegistry,
) -> list[list[ToolCall]]:
    """Partition model tool calls into ordered batches.

    Only contiguous calls whose descriptors explicitly opt into safe parallel
    execution share a batch. Writes, destructive tools and unsafe reads each
    form a serial boundary. The function does not execute calls, so callers can
    add approval, checkpoint and cancellation handling around each batch.
    """
    batches: list[list[ToolCall]] = []
    current: list[ToolCall] = []
    for call in calls:
        if _is_parallel_safe(call, registry):
            current.append(call)
            continue
        if current:
            batches.append(current)
            current = []
        batches.append([call])
    if current:
        batches.append(current)
    return batches


def execute_tool_batches(
    calls: Sequence[ToolCall],
    registry: ToolRegistry,
    execute: Callable[[ToolCall, object, bool], T],
    context: object,
    *,
    max_workers: int | None = None,
    cancel_event: threading.Event | None = None,
) -> list[T]:
    """Execute partitioned calls, parallelizing only safe read batches.

    Results retain model order even when a faster call finishes first. The
    caller owns approval, checkpoint and cancellation policy through the
    injected ``execute`` function.
    """
    results: list[T] = []
    for batch in partition_tool_calls(calls, registry):
        # The callback owns the typed cancellation result. We still invoke
        # every remaining call so the caller receives one result per proposal
        # and can persist a complete, ordered cancellation trace.
        cancelled = cancel_event is not None and cancel_event.is_set()
        if len(batch) == 1:
            results.append(execute(batch[0], context, False))
            continue
        if cancelled:
            results.extend(execute(call, context, False) for call in batch)
            continue
        workers = max_workers or len(batch)
        with ThreadPoolExecutor(max_workers=min(workers, len(batch))) as pool:
            results.extend(pool.map(lambda call: execute(call, context, True), batch))
    return results


__all__ = ["execute_tool_batches", "partition_tool_calls"]
