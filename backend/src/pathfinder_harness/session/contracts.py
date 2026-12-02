"""Typed workspace and JSONL history contracts for chat sessions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator

from ..domain import ContractModel, utc_now
from ..workspace import WorkspaceScope as FilesystemWorkspaceScope


class SessionWorkspaceScope(FilesystemWorkspaceScope):
    """Filesystem workspace boundary plus the owning session identity."""

    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)

    @field_validator("session_key", "workspace_id")
    @classmethod
    def validate_identifiers(cls, value: str) -> str:
        """Reject whitespace-only identifiers while retaining caller spelling."""
        if not value.strip():
            raise ValueError("workspace identifiers must not be blank")
        return value


class SessionRecord(ContractModel):
    """One secret-scrubbed, append-only history record."""

    record_type: Literal["inbound", "outbound", "delivery_receipt"]
    sequence: int = Field(ge=1)
    message_id: str = Field(min_length=1)
    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    message_fingerprint: str = Field(min_length=64, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


WorkspaceScope = SessionWorkspaceScope

__all__ = ["SessionRecord", "SessionWorkspaceScope", "WorkspaceScope"]
