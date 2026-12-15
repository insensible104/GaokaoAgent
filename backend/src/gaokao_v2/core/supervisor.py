"""Supervisor decisions are values. Only the harness owns tools and mutable run state."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

Action = Literal["research", "audit", "repair", "report"]
PolicyName = Literal["v2_fixed", "adaptive_voi"]


@dataclass(frozen=True, slots=True)
class Observation:
    """A single decision point. No profile, document text, keys or tool handles."""

    allowed_actions: tuple[Action, ...]
    remaining_budget: int
    # Current high-VoI shortlist, in descending priority, excluding visited targets.
    candidates: tuple[str, ...] = ()
    investigated: tuple[str, ...] = ()
    critical_gaps: tuple[str, ...] = ()
    warning_count: int = 0


@dataclass(frozen=True, slots=True)
class Decision:
    """Propose one action, optionally naming an ordered batch of read-only targets."""

    action: Action
    unit_ids: tuple[str, ...] = ()


class SupervisorPolicy(Protocol):
    """A stateless selector. All progress, budget accounting and validation live outside it."""

    name: str

    def decide(self, observation: Observation) -> Decision:
        """Choose one permitted action from an immutable observation."""
        ...


class FixedBatchPolicy:
    """V2 baseline: research the initial shortlist once, then request audit."""

    name = "v2_fixed"

    def decide(self, observation: Observation) -> Decision:
        """Submit the full shortlist once and preserve the requested repair mode."""
        if "audit" in observation.allowed_actions:
            if "research" in observation.allowed_actions and not observation.investigated:
                return Decision("research", observation.candidates[: observation.remaining_budget])
            return Decision("audit")
        return Decision("repair" if "repair" in observation.allowed_actions else "report")


class AdaptiveVoIPolicy(FixedBatchPolicy):
    """Revisit the latest quant ranking after each read, within the same total budget."""

    name = "adaptive_voi"

    def decide(self, observation: Observation) -> Decision:
        """Spend at most one slot before receiving an updated observation."""
        if "research" in observation.allowed_actions:
            return Decision("research", observation.candidates[:1])
        return super().decide(observation)


def resolve_policy(name: str) -> SupervisorPolicy:
    """Resolve only built-in policies for API requests and fresh workers."""
    if name == FixedBatchPolicy.name:
        return FixedBatchPolicy()
    if name == AdaptiveVoIPolicy.name:
        return AdaptiveVoIPolicy()
    raise ValueError(f"Unavailable supervisor policy: {name}")


class InvalidDecision(ValueError):
    """An executor must reject the proposal before any side effect."""


def validate_decision(observation: Observation, decision: Decision) -> None:
    """Reject invalid or over-budget actions before dispatching any tools."""
    if not isinstance(decision, Decision) or decision.action not in observation.allowed_actions:
        raise InvalidDecision("action_not_allowed")
    targets = decision.unit_ids
    if not isinstance(targets, tuple) or not all(isinstance(uid, str) for uid in targets):
        raise InvalidDecision("invalid_targets")
    if decision.action != "research":
        if targets:
            raise InvalidDecision("unexpected_targets")
        return
    if not targets or len(targets) > observation.remaining_budget:
        raise InvalidDecision("invalid_batch_size")
    if len(set(targets)) != len(targets) or not set(targets).issubset(observation.candidates):
        raise InvalidDecision("duplicate_or_unavailable_target")
