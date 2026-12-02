"""Typed inbound, outbound, and delivery contracts."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import Field

from ..domain import ContractModel, utc_now


class DeliveryStatus(StrEnum):
    """Lifecycle of one bus delivery attempt."""

    QUEUED = "queued"
    DELIVERED = "delivered"
    RETRYING = "retrying"
    ACKED = "acked"
    FAILED = "failed"


class InboundMessage(ContractModel):
    """Message entering an agent session from a channel or API."""

    message_id: str = Field(min_length=1)
    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    sender: str = Field(min_length=1)
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=1)
    received_at: datetime = Field(default_factory=utc_now)


class OutboundMessage(ContractModel):
    """Message leaving an agent session for a channel or API client."""

    message_id: str = Field(min_length=1)
    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    recipient: str = Field(min_length=1)
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=utc_now)


class DeliveryReceipt(ContractModel):
    """Secret-free acknowledgement or retry state for one message."""

    message_id: str = Field(min_length=1)
    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    status: DeliveryStatus
    attempt: int = Field(ge=0)
    max_attempts: int = Field(ge=1)
    idempotency_key: str = Field(min_length=1)
    error: str | None = None
    updated_at: datetime = Field(default_factory=utc_now)


__all__ = ["DeliveryReceipt", "DeliveryStatus", "InboundMessage", "OutboundMessage"]
