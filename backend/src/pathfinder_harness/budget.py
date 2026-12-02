"""Hard runtime budgets for a generic agent loop."""

from __future__ import annotations

import math
import time
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any


class BudgetLedger:
    """Track step, token, wall-clock, and repeated-call limits."""

    def __init__(
        self,
        *,
        max_steps: int | None = None,
        max_tokens: int | float | None = None,
        max_wall_seconds: float | None = None,
        max_repeated_calls: int | None = None,
        clock: Callable[[], float] = time.monotonic,
        started_at: float | None = None,
    ) -> None:
        """Create an empty usage ledger with hard dimension limits."""
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.max_wall_seconds = max_wall_seconds
        self.max_repeated_calls = max_repeated_calls
        self.clock = clock
        self.started_at = clock() if started_at is None else started_at
        self.steps = 0
        self.tokens = 0.0
        self.calls: Counter[str] = Counter()

    @property
    def remaining_steps(self) -> int | None:
        """Return unused model iterations, or None when unlimited."""
        return None if self.max_steps is None else max(self.max_steps - self.steps, 0)

    @property
    def remaining_tokens(self) -> float | None:
        """Return unused model tokens, or None when unlimited."""
        return None if self.max_tokens is None else max(self.max_tokens - self.tokens, 0)

    @property
    def elapsed_seconds(self) -> float:
        """Return elapsed wall time according to the injected clock."""
        return max(self.clock() - self.started_at, 0.0)

    def reserve_step(self, count: int = 1) -> None:
        """Reserve model iterations or raise when the step budget is spent."""
        if count < 0:
            raise ValueError("step count must be non-negative")
        if self.max_steps is not None and self.steps + count > self.max_steps:
            raise RuntimeError("step budget exhausted")
        self.steps += count

    def charge_tokens(self, count: int | float) -> None:
        """Charge model tokens or raise when the token budget is spent."""
        if count < 0:
            raise ValueError("token count must be non-negative")
        if self.max_tokens is not None and self.tokens + count > self.max_tokens:
            raise RuntimeError("token budget exhausted")
        self.tokens += count

    def check_wall_clock(self) -> None:
        """Raise when the configured wall-clock limit has elapsed."""
        if (
            self.max_wall_seconds is not None
            and self.elapsed_seconds >= self.max_wall_seconds
        ):
            raise RuntimeError("wall-clock budget exhausted")

    def reserve_call(self, fingerprint: str) -> None:
        """Reserve one call fingerprint against the repeat limit."""
        if self.max_repeated_calls is not None:
            if self.calls[fingerprint] >= self.max_repeated_calls:
                raise RuntimeError("repeated call budget exhausted")
        self.calls[fingerprint] += 1

    def extend(self, *, max_steps: int | None = None, max_tokens: int | float | None = None) -> None:
        """Add externally granted step or token capacity for a resume."""
        if max_steps is not None:
            self.max_steps = max_steps if self.max_steps is None else self.max_steps + max_steps
        if max_tokens is not None:
            self.max_tokens = max_tokens if self.max_tokens is None else self.max_tokens + max_tokens

    def snapshot(self) -> dict[str, Any]:
        """Return JSON-safe limits and usage needed for a durable resume."""
        return {
            "max_steps": self.max_steps,
            "max_tokens": self.max_tokens,
            "max_wall_seconds": self.max_wall_seconds,
            "max_repeated_calls": self.max_repeated_calls,
            "elapsed_seconds": self.elapsed_seconds,
            "steps": self.steps,
            "tokens": self.tokens,
            "calls": dict(self.calls),
        }

    @classmethod
    def from_snapshot(
        cls,
        snapshot: Mapping[str, Any],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> "BudgetLedger":
        """Restore a ledger without serializing the process-local clock."""
        if not isinstance(snapshot, Mapping):
            raise ValueError("budget snapshot must be a mapping")

        elapsed = _non_negative_number(snapshot.get("elapsed_seconds"), "elapsed_seconds")
        steps = _non_negative_int(snapshot.get("steps"), "steps")
        tokens = _non_negative_number(snapshot.get("tokens"), "tokens")
        calls_payload = snapshot.get("calls", {})
        if not isinstance(calls_payload, Mapping):
            raise ValueError("calls must be a mapping")
        calls: Counter[str] = Counter()
        for fingerprint, count in calls_payload.items():
            if not isinstance(fingerprint, str) or not fingerprint:
                raise ValueError("call fingerprints must be non-empty strings")
            calls[fingerprint] = _non_negative_int(count, f"calls[{fingerprint!r}]")

        max_steps = _optional_non_negative_int(snapshot.get("max_steps"), "max_steps")
        max_tokens = _optional_non_negative_number(snapshot.get("max_tokens"), "max_tokens")
        max_wall_seconds = _optional_non_negative_number(
            snapshot.get("max_wall_seconds"), "max_wall_seconds"
        )
        max_repeated_calls = _optional_non_negative_int(
            snapshot.get("max_repeated_calls"), "max_repeated_calls"
        )
        ledger = cls(
            max_steps=max_steps,
            max_tokens=max_tokens,
            max_wall_seconds=max_wall_seconds,
            max_repeated_calls=max_repeated_calls,
            clock=clock,
            started_at=clock() - elapsed,
        )
        ledger.steps = steps
        ledger.tokens = tokens
        ledger.calls = calls
        return ledger


def _non_negative_number(value: Any, field_name: str) -> int | float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value < 0
        or (isinstance(value, float) and not math.isfinite(value))
    ):
        raise ValueError(f"{field_name} must be a non-negative number")
    return value


def _optional_non_negative_number(value: Any, field_name: str) -> int | float | None:
    if value is None:
        return None
    return _non_negative_number(value, field_name)


def _non_negative_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer")
    return value


def _optional_non_negative_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    return _non_negative_int(value, field_name)


__all__ = ["BudgetLedger"]
