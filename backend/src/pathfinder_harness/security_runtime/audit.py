"""Secret-free typed audit records for runtime security gates."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AuditEffect = Literal["allow", "deny", "review"]


class AuditDecision(BaseModel):
    """A security decision whose serialized fields contain no raw secrets."""

    model_config = ConfigDict(extra="forbid")

    decision: AuditEffect
    reason: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    claim_boundary: str = Field(default="security_control_decision_only", min_length=1)

    @classmethod
    def create(
        cls,
        *,
        decision: AuditEffect,
        reason: str,
        subject: str,
        policy_version: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> AuditDecision:
        """Build an audit record after recursively removing credential material."""
        return cls(
            decision=decision,
            reason=_secret_free_text(reason),
            subject=_secret_free_text(subject),
            policy_version=policy_version,
            metadata=_secret_free(metadata or {}),
        )


_SENSITIVE_KEY = re.compile(
    r"(?:api[_ -]?key|access[_ -]?key|secret|token|password|credential|authorization|cookie|pairing[_ -]?code)",
    re.IGNORECASE,
)
_ASSIGNMENT = re.compile(
    r"(?P<prefix>\b(?:api[_ -]?key|access[_ -]?key|secret|token|password|credential|authorization|cookie|pairing[_ -]?code)\b\s*[:=]\s*(?:bearer\s+)?)"
    r"(?P<quote>[\"']?)(?P<value>[^\s,;\"'}]+)(?P=quote)",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{8,}", re.IGNORECASE)
_TOKEN = re.compile(r"\b(?:sk-[A-Za-z0-9][A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9_]{20,})\b")


def _secret_free_text(value: str) -> str:
    redacted = _ASSIGNMENT.sub(lambda match: f"{match.group('prefix')}[REDACTED]", str(value))
    redacted = _BEARER.sub("Bearer [REDACTED]", redacted)
    return _TOKEN.sub("[REDACTED]", redacted)


def _secret_free(value: Any, *, key: str | None = None) -> Any:
    if key is not None and _SENSITIVE_KEY.search(key):
        return "[REDACTED]"
    if isinstance(value, str):
        return _secret_free_text(value)
    if isinstance(value, Mapping):
        return {str(name): _secret_free(item, key=str(name)) for name, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray, str)):
        return [_secret_free(item) for item in value]
    return value


__all__ = ["AuditDecision"]
