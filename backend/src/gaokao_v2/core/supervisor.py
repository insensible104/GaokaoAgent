"""Supervisor decisions are values. Only the harness owns tools and mutable run state."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Protocol

from .protocols import ModelClient
from .schemas import QuantSlateResult

Action = Literal["research", "audit", "repair", "report"]
# HTTP allowlist. Only offline Python experiments may execute the model's plan.
PolicyName = Literal["v2_fixed", "adaptive_voi", "critical_first", "llm_shadow"]


@dataclass(frozen=True, slots=True)
class CandidateSignal:
    """Expose only computed numbers and closed categories, in shortlist order."""

    band: str
    voi_delta: float
    gaps: tuple[tuple[str, str], ...]


def candidate_signals(quant: QuantSlateResult, candidates: tuple[str, ...]) -> tuple[CandidateSignal, ...]:
    """Exclude free text, applicant details and untrusted evidence from the planner."""
    selected = {c.unit.unit_id: c for c in quant.choices}
    gaps: dict[str, set[tuple[str, str]]] = {uid: set() for uid in candidates}
    for gap in quant.evidence_gaps:
        if not gap.resolved and gap.unit_id in gaps:
            gaps[gap.unit_id].add((gap.severity, gap.category))
    return tuple(
        CandidateSignal(
            band=selected[uid].strategy_band,
            voi_delta=round(selected[uid].voi_delta_utility, 4),
            gaps=tuple(sorted(gaps[uid])),
        )
        for uid in candidates
    )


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
    signals: tuple[CandidateSignal, ...] = ()
    previous_candidates: tuple[str, ...] = ()
    previous_plan: tuple[str, ...] = ()
    last_recomputed: bool = False
    last_target_removed: bool = False


@dataclass(frozen=True, slots=True)
class ResearchPlan:
    """Uncommitted tail and optional model proposal. Empty proposal means early audit."""

    remaining_plan: tuple[str, ...] = ()
    model_queue: tuple[str, ...] | None = None
    fallback_reason: str | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    """Propose one action, optionally naming an ordered batch of read-only targets."""

    action: Action
    unit_ids: tuple[str, ...] = ()
    plan: ResearchPlan | None = None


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


def resolve_policy(name: str, *, model_client: ModelClient | None = None) -> SupervisorPolicy:
    """Resolve only built-in policies for API requests and fresh workers."""
    if name == FixedBatchPolicy.name:
        return FixedBatchPolicy()
    if name == AdaptiveVoIPolicy.name:
        return AdaptiveVoIPolicy()
    if name in ("critical_first", "llm_shadow", "llm_planner"):
        return ResearchPlanner(name, model_client)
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


_PLANNER_SYSTEM = """Plan read-only research for an ordered college application slate.
Return only JSON {"action":"research","slots":[2,1]} or {"action":"audit","slots":[]}.
Slots are 1-based and local to THIS observation. List unique slots up to remaining_budget.
The executor runs only the first slot. Revise the rest after every observation.
Check reachable critical (P0) gaps first. A critical gap may invalidate a choice.
Last_target_removed means the previous unit left the slate. Unresolved restrictions
on already investigated units require review. New means newly eligible for research.
Consider unresolved gap types, safety band (RUSH, TARGET, SAFE) and
voi_delta (estimated utility gain, not admission probability). Candidates are in quant
priority order. Use previous_plan_slots only if still useful. Audit early if further
reads are unlikely to change the slate and no candidate is critical. Never score,
accept evidence, change constraints, request repair, sign off or deliver."""


def _planner_prompt(obs: Observation) -> str:
    slots = {uid: i for i, uid in enumerate(obs.candidates, 1)}
    candidates = []
    for uid, slot in slots.items():
        signal = obs.signals[slot - 1] if obs.signals else None
        candidates.append(
            {
                "slot": slot,
                "critical": uid in obs.critical_gaps,
                "new": bool(obs.previous_candidates) and uid not in obs.previous_candidates,
                "band": signal.band if signal else None,
                "voi_delta": signal.voi_delta if signal else None,
                "gaps": signal.gaps if signal else (),
            }
        )
    return json.dumps(
        {
            "remaining_budget": obs.remaining_budget,
            "investigated_count": len(obs.investigated),
            "last_recomputed": obs.last_recomputed,
            "last_target_removed": obs.last_target_removed,
            "last_target_still_critical": bool(obs.investigated)
            and obs.investigated[-1] in obs.critical_gaps,
            "previous_plan_slots": [slots[uid] for uid in obs.previous_plan if uid in slots],
            "candidates": candidates,
        },
        allow_nan=False,
    )


def _parse_queue(obs: Observation, raw: dict | None) -> tuple[str, ...]:
    if not isinstance(raw, dict) or set(raw) != {"action", "slots"}:
        raise InvalidDecision("invalid_shape")
    slots = raw["slots"]
    if not isinstance(slots, list) or any(
        type(i) is not int or not 1 <= i <= len(obs.candidates) for i in slots
    ):
        raise InvalidDecision("invalid_slot")
    queue = tuple(obs.candidates[i - 1] for i in slots)
    if raw["action"] not in ("research", "audit"):
        raise InvalidDecision("invalid_action")
    # Check the entire proposed order, including the tail that will not run yet.
    validate_decision(obs, Decision(raw["action"], queue))
    critical = set(obs.critical_gaps).intersection(obs.candidates)
    if critical and (not queue or any(uid not in critical for uid in queue[: len(critical)])):
        raise InvalidDecision("critical_gap_deferred")
    return queue


class ResearchPlanner(FixedBatchPolicy):
    """Replan after each observation. The model can drive offline runs or advise in shadow."""

    def __init__(self, name: str, model_client: ModelClient | None) -> None:
        """Bind the planning mode and optional existing JSON client."""
        self.name = name
        self.model_client = model_client

    def _propose(self, obs: Observation) -> tuple[tuple[str, ...] | None, str | None]:
        if self.model_client is None:
            return None, "no_client"
        prompt = _planner_prompt(obs)
        try:
            response = self.model_client.complete_json(
                prompt=prompt,
                system=_PLANNER_SYSTEM,
                schema_name="supervisor_plan_v1",
                temperature=0.0,
                reasoning_effort="none",
            )
        except Exception:
            # Provider exceptions may contain credentials or arbitrary response text.
            return None, "client_error"
        if getattr(response, "mode", None) != "llm":
            return None, "client_fallback"
        try:
            return _parse_queue(obs, response.parsed), None
        except InvalidDecision as exc:
            return None, str(exc)

    def decide(self, observation: Observation) -> Decision:
        """Delegate one read or request audit. Preserve the existing post-audit policy."""
        if "audit" not in observation.allowed_actions:
            return super().decide(observation)
        if "research" not in observation.allowed_actions:
            return Decision("audit", plan=ResearchPlan())

        # Python's stable sort preserves the quant order inside either priority group.
        queue = tuple(
            sorted(
                observation.candidates,
                key=lambda uid: uid not in observation.critical_gaps,
            )
        )
        queue = queue[: observation.remaining_budget]
        proposal, reason = None, None
        if self.name != "critical_first":
            proposal, reason = self._propose(observation)
            if self.name == "llm_planner" and proposal is not None:
                queue = proposal
        plan = ResearchPlan(remaining_plan=queue[1:], model_queue=proposal, fallback_reason=reason)
        return Decision("research" if queue else "audit", queue[:1], plan)
