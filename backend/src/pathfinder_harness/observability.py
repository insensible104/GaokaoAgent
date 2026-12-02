"""Typed, claim-bounded runtime cost and latency observation."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .security import SecurityDecision


class MetricsSnapshot(BaseModel):
    """Aggregated runtime measurements, not evidence of user outcomes."""

    model_config = ConfigDict(extra="forbid")

    model_input_tokens: int = Field(default=0, ge=0)
    model_output_tokens: int = Field(default=0, ge=0)
    model_total_tokens: int = Field(default=0, ge=0)
    tool_input_tokens: int = Field(default=0, ge=0)
    tool_output_tokens: int = Field(default=0, ge=0)
    tool_total_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0)
    retries: int = Field(default=0, ge=0)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    claim_boundary: str = "runtime_observability_only"
    outcome_validated: Literal[False] = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible metrics record."""
        return self.model_dump(mode="json")


class BudgetDecision(SecurityDecision):
    """Typed decision emitted when an observed runtime budget is exceeded."""

    budget_type: str = Field(min_length=1)
    observed: float = Field(ge=0)
    limit: float | None = Field(default=None, ge=0)


class CostLatencyObserver:
    """Collect model/tool usage and return a hard, auditable budget decision."""

    def __init__(
        self,
        *,
        max_tokens: int | None = None,
        max_cost_usd: float | None = None,
        max_latency_ms: float | None = None,
        max_retries: int | None = None,
        budget: Mapping[str, int | float] | None = None,
        policy_version: str = "observability-v1",
    ) -> None:
        configured = dict(budget or {})
        self.max_tokens = self._limit(max_tokens if max_tokens is not None else configured.get("tokens"))
        self.max_cost_usd = self._limit(max_cost_usd if max_cost_usd is not None else configured.get("cost_usd"))
        self.max_latency_ms = self._limit(max_latency_ms if max_latency_ms is not None else configured.get("latency_ms"))
        self.max_retries = self._limit(max_retries if max_retries is not None else configured.get("retries"))
        self.policy_version = policy_version
        self._metrics = MetricsSnapshot()

    def record_model(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int | None = None,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
        retries: int = 0,
        tokens: Mapping[str, int] | None = None,
        token_usage: Mapping[str, int] | None = None,
    ) -> MetricsSnapshot:
        """Record one provider/model call and return the current snapshot."""
        values = self._tokens(input_tokens, output_tokens, total_tokens, tokens or token_usage)
        self._add(
            model_input_tokens=values[0],
            model_output_tokens=values[1],
            model_total_tokens=values[2],
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            retries=retries,
            model_calls=1,
        )
        return self.snapshot()

    def record_tool(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        total_tokens: int | None = None,
        cost_usd: float = 0.0,
        latency_ms: float = 0.0,
        retries: int = 0,
        tokens: Mapping[str, int] | None = None,
        token_usage: Mapping[str, int] | None = None,
    ) -> MetricsSnapshot:
        """Record one tool/MCP call, including token-like provider usage if present."""
        values = self._tokens(input_tokens, output_tokens, total_tokens, tokens or token_usage)
        self._add(
            tool_input_tokens=values[0],
            tool_output_tokens=values[1],
            tool_total_tokens=values[2],
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            retries=retries,
            tool_calls=1,
        )
        return self.snapshot()

    def snapshot(self) -> MetricsSnapshot:
        """Return a copy so callers cannot mutate the observer's counters."""
        return self._metrics.model_copy(deep=True)

    def summary(self) -> MetricsSnapshot:
        """Compatibility alias for snapshot."""
        return self.snapshot()

    @property
    def metrics(self) -> MetricsSnapshot:
        """Expose the same immutable-by-convention snapshot property."""
        return self.snapshot()

    def budget_decision(self) -> BudgetDecision:
        """Return allow or the first typed budget denial, without inventing outcomes."""
        metrics = self._metrics
        checks = (
            ("tokens", float(metrics.total_tokens), self.max_tokens),
            ("cost_usd", metrics.cost_usd, self.max_cost_usd),
            ("latency_ms", metrics.latency_ms, self.max_latency_ms),
            ("retries", float(metrics.retries), self.max_retries),
        )
        for budget_type, observed, limit in checks:
            if limit is not None and observed > limit:
                return BudgetDecision(
                    decision="deny",
                    reason=f"{budget_type} budget exceeded",
                    policy_version=self.policy_version,
                    actor="cost-latency-observer",
                    subject="runtime",
                    budget_type=budget_type,
                    observed=observed,
                    limit=limit,
                    metadata={"metrics": metrics.model_dump(mode="json")},
                )
        return BudgetDecision(
            decision="allow",
            reason="configured runtime budgets are not exceeded",
            policy_version=self.policy_version,
            actor="cost-latency-observer",
            subject="runtime",
            budget_type="none",
            observed=0.0,
            limit=None,
            metadata={"metrics": metrics.model_dump(mode="json")},
        )

    def decision(self) -> BudgetDecision:
        """Compatibility alias for budget_decision."""
        return self.budget_decision()

    def _add(self, **increments: int | float) -> None:
        values = self._metrics.model_dump()
        for name, increment in increments.items():
            self._validate_nonnegative(name, increment)
            values[name] += increment
        values["total_tokens"] = values["model_total_tokens"] + values["tool_total_tokens"]
        self._metrics = MetricsSnapshot.model_validate(values)

    @staticmethod
    def _tokens(
        input_tokens: int,
        output_tokens: int,
        total_tokens: int | None,
        aliases: Mapping[str, int] | None,
    ) -> tuple[int, int, int]:
        if aliases:
            input_tokens = aliases.get("input_tokens", aliases.get("prompt_tokens", input_tokens))
            output_tokens = aliases.get("output_tokens", aliases.get("completion_tokens", output_tokens))
            total_tokens = aliases.get("total_tokens", total_tokens)
        total = input_tokens + output_tokens if total_tokens is None else total_tokens
        for name, value in (("input_tokens", input_tokens), ("output_tokens", output_tokens), ("total_tokens", total)):
            CostLatencyObserver._validate_nonnegative(name, value)
        if total < input_tokens + output_tokens:
            raise ValueError("total_tokens cannot be smaller than input plus output tokens")
        return input_tokens, output_tokens, total

    @staticmethod
    def _validate_nonnegative(name: str, value: int | float) -> None:
        if value < 0:
            raise ValueError(f"{name} must be non-negative")

    @classmethod
    def _limit(cls, value: int | float | None) -> int | float | None:
        if value is None:
            return None
        cls._validate_nonnegative("budget", value)
        return value


__all__ = ["BudgetDecision", "CostLatencyObserver", "MetricsSnapshot"]
