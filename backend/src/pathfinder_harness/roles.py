"""Closed role vocabulary for the minimum Agent Harness team."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RoleSpec:
    """Small policy record describing one bounded worker role."""

    name: str
    purpose: str
    can_create_claims: bool = False


_ROLE_SPECS = {
    "ProfileWorker": RoleSpec(
        "ProfileWorker", "Normalize the student's bounded profile inputs."
    ),
    "QuantWorker": RoleSpec("QuantWorker", "Compute transparent quantitative scores."),
    "ResearchWorker": RoleSpec(
        "ResearchWorker", "Collect source-bound research candidates."
    ),
    "RiskGuardian": RoleSpec(
        "RiskGuardian", "Check uncertainty, counter-evidence, and delivery risk."
    ),
    "Synthesizer": RoleSpec(
        "Synthesizer", "Synthesize bounded outputs into a reviewable draft.", True
    ),
}

ROLE_NAMES = frozenset(_ROLE_SPECS)


def role_definition(role: str) -> RoleSpec:
    """Return a role definition or reject an unknown role."""
    try:
        return _ROLE_SPECS[role]
    except KeyError as exc:
        raise ValueError(f"Unsupported agent role: {role}") from exc


__all__ = ["ROLE_NAMES", "RoleSpec", "role_definition"]
