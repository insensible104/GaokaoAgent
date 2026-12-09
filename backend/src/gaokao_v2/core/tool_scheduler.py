"""Read-parallel / write-serial tool scheduler with budget enforcement and truncation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    read_only: bool = True
    max_output_chars: int = 4000
    handler: Callable[[dict[str, Any]], Any] = field(default=lambda args: {})


@dataclass(frozen=True)
class ToolCallRequest:
    call_id: str
    tool_name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolCallResult:
    call_id: str
    tool_name: str
    read_only: bool
    ok: bool
    output: Any = None
    error: str | None = None
    truncated: bool = False
    original_chars: int = 0


class ToolScheduler:
    """Partitions contiguous read_only calls into parallel batches while serializing writes."""

    def __init__(self, specs: list[ToolSpec] | None = None, *, max_calls: int = 32, max_workers: int = 4) -> None:
        self._specs: dict[str, ToolSpec] = {s.name: s for s in (specs or [])}
        self.max_calls = max_calls
        self.max_workers = max_workers
        self.calls_used = 0

    def register(self, spec: ToolSpec) -> None:
        self._specs[spec.name] = spec

    def _run_one(self, req: ToolCallRequest) -> ToolCallResult:
        spec = self._specs.get(req.tool_name)
        if spec is None:
            return ToolCallResult(
                call_id=req.call_id,
                tool_name=req.tool_name,
                read_only=True,
                ok=False,
                error=f"unknown_tool:{req.tool_name}",
            )
        try:
            raw = spec.handler(req.args)
            if isinstance(raw, str) and len(raw) > spec.max_output_chars:
                return ToolCallResult(
                    call_id=req.call_id,
                    tool_name=req.tool_name,
                    read_only=spec.read_only,
                    ok=True,
                    output=raw[: spec.max_output_chars] + "...[TRUNCATED]",
                    truncated=True,
                    original_chars=len(raw),
                )
            return ToolCallResult(
                call_id=req.call_id,
                tool_name=req.tool_name,
                read_only=spec.read_only,
                ok=True,
                output=raw,
                original_chars=len(str(raw)),
            )
        except Exception as exc:
            return ToolCallResult(
                call_id=req.call_id,
                tool_name=req.tool_name,
                read_only=spec.read_only,
                ok=False,
                error=str(exc),
            )

    def execute_batch(self, requests: list[ToolCallRequest]) -> tuple[list[ToolCallResult], int]:
        """Execute requests preserving original ordering; returns (results, parallel_batch_count)."""
        if not requests:
            return [], 0
        if self.calls_used + len(requests) > self.max_calls:
            allowed = max(0, self.max_calls - self.calls_used)
            overflow = requests[allowed:]
            requests = requests[:allowed]
        else:
            overflow = []

        batches: list[tuple[bool, list[ToolCallRequest]]] = []
        for req in requests:
            spec = self._specs.get(req.tool_name)
            is_ro = spec.read_only if spec else True
            if is_ro and batches and batches[-1][0]:
                batches[-1][1].append(req)
            else:
                batches.append((is_ro, [req]))

        results: list[ToolCallResult] = []
        parallel_batches = 0
        for is_ro, chunk in batches:
            self.calls_used += len(chunk)
            if is_ro and len(chunk) > 1:
                parallel_batches += 1
                with ThreadPoolExecutor(max_workers=min(self.max_workers, len(chunk))) as pool:
                    chunk_results = list(pool.map(self._run_one, chunk))
                results.extend(chunk_results)
            else:
                if is_ro:
                    parallel_batches += 1
                for req in chunk:
                    results.append(self._run_one(req))

        for req in overflow:
            results.append(
                ToolCallResult(
                    call_id=req.call_id,
                    tool_name=req.tool_name,
                    read_only=True,
                    ok=False,
                    error="tool_budget_exceeded",
                )
            )
        return results, parallel_batches
