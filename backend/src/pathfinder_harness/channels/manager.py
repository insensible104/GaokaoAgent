"""Nanobot-style channel registry over the typed Harness MessageBus."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from ..bus import DurableMessageBus, InboundMessage, MessageBus


class ChannelAdapter(Protocol):
    """Minimal channel contract; transport implementations stay replaceable."""

    name: str

    def send(self, recipient: str, content: str, *, metadata: dict[str, object]) -> None:
        ...


@dataclass(frozen=True)
class ChannelAuthorization:
    """Secret-free inbound access decision."""

    allowed: bool
    reason: str


@dataclass(frozen=True)
class ChannelHealth:
    """Operational health snapshot for one registered channel."""

    name: str
    healthy: bool
    reason: str


@dataclass(frozen=True)
class ChannelReceiveResult:
    """Result of accepting or rejecting one inbound message."""

    allowed: bool
    message_id: str | None
    reason: str


@dataclass(frozen=True)
class ChannelSendResult:
    """Result of one outbound delivery attempt."""

    delivered: bool
    message_id: str | None
    reason: str


class ChannelManager:
    """Register channels and route messages without owning agent decisions."""

    def __init__(
        self,
        bus: MessageBus | DurableMessageBus,
        *,
        access_policy: Callable[[str, str], bool] | None = None,
    ) -> None:
        """Configure the manager with a typed bus and explicit access policy."""
        self.bus = bus
        self.access_policy = access_policy or (lambda *_: True)
        self._channels: dict[str, ChannelAdapter] = {}

    def register(self, channel: ChannelAdapter) -> None:
        """Register one uniquely named channel adapter."""
        name = str(channel.name).strip().lower()
        if not name:
            raise ValueError("channel name must not be blank")
        if name in self._channels:
            raise ValueError(f"channel already registered: {name}")
        self._channels[name] = channel

    def receive(
        self,
        channel: str,
        sender: str,
        content: str,
        *,
        session_key: str,
        workspace_id: str,
    ) -> ChannelReceiveResult:
        """Authorize and enqueue one inbound channel message."""
        name = channel.strip().lower()
        if name not in self._channels:
            return ChannelReceiveResult(False, None, "channel is not registered")
        if not self.access_policy(name, sender):
            return ChannelReceiveResult(False, None, "sender is not authorized")
        message = InboundMessage(
            message_id=f"channel_{uuid4().hex[:16]}",
            session_key=session_key,
            workspace_id=workspace_id,
            sender=sender,
            content=content,
            metadata={"channel": name},
            idempotency_key=self._idempotency_key(name, sender, session_key, content),
        )
        self.bus.publish_inbound(message)
        return ChannelReceiveResult(True, message.message_id, "message enqueued")

    def deliver_once(self, channel: str) -> ChannelSendResult:
        """Deliver one queued outbound message through its registered channel."""
        name = channel.strip().lower()
        adapter = self._channels.get(name)
        if adapter is None:
            return ChannelSendResult(False, None, "channel is not registered")
        claimed = (
            self.bus.claim_outbound(f"channel:{name}", visibility_timeout=30)
            if isinstance(self.bus, DurableMessageBus)
            else None
        )
        message = claimed.message if claimed is not None else self.bus.receive_outbound()
        if message is None:
            return ChannelSendResult(False, None, "outbound queue is empty")
        try:
            adapter.send(message.recipient, message.content, metadata=dict(message.metadata))
            if isinstance(self.bus, DurableMessageBus):
                self.bus.ack(message.message_id, lease_id=claimed.lease_id if claimed else None)
            else:
                self.bus.ack(message.message_id)
        except Exception:
            if isinstance(self.bus, DurableMessageBus):
                self.bus.retry(
                    message.message_id,
                    lease_id=claimed.lease_id if claimed else None,
                    error="channel send failed",
                )
            else:
                self.bus.retry(message.message_id, error="channel send failed")
            return ChannelSendResult(False, message.message_id, "channel send failed")
        return ChannelSendResult(True, message.message_id, "message delivered")

    def health(self, channel: str) -> ChannelHealth:
        """Return a deterministic channel registration health snapshot."""
        name = channel.strip().lower()
        if name not in self._channels:
            return ChannelHealth(name, False, "channel is not registered")
        return ChannelHealth(name, True, "channel is registered")

    @staticmethod
    def _idempotency_key(channel: str, sender: str, session_key: str, content: str) -> str:
        """Derive a stable key without persisting the raw message content."""
        raw = "\x1f".join((channel, sender, session_key, content)).encode("utf-8")
        return f"channel:{hashlib.sha256(raw).hexdigest()}"


__all__ = [
    "ChannelAdapter",
    "ChannelAuthorization",
    "ChannelHealth",
    "ChannelManager",
    "ChannelReceiveResult",
    "ChannelSendResult",
]
