"""Explicit permission policy for ToolCall execution."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from ..contracts import ContextProjection, PermissionDecision, ToolCall, ToolSpec


class PermissionPolicy:
    """Allow only identities and scopes explicitly present in policy and context."""

    def __init__(
        self,
        allowed_permissions: Mapping[str, Iterable[str]],
        *,
        policy_version: str = "tool-policy-v1",
    ) -> None:
        self.policy_version = policy_version
        self._allowed = {
            actor: frozenset(permissions) for actor, permissions in allowed_permissions.items()
        }

    def decide(
        self,
        call: ToolCall,
        spec: ToolSpec,
        context: ContextProjection,
    ) -> PermissionDecision:
        """Return an allow/deny decision without executing the tool."""
        policy_permissions = self._allowed.get(call.requested_by, frozenset())
        in_policy = spec.permission in policy_permissions
        in_scope = spec.permission in set(context.allowed_actions)
        decision = "allow" if in_policy and in_scope else "deny"
        if decision == "allow":
            reason = "explicit actor policy and Run context scope matched"
        elif not in_policy:
            reason = "actor is not explicitly allowed this permission"
        else:
            reason = "Run context does not explicitly allow this permission"
        return PermissionDecision(
            call_id=call.call_id,
            decision=decision,
            reason=reason,
            policy_version=self.policy_version,
            actor=call.requested_by,
        )


__all__ = ["PermissionPolicy"]
