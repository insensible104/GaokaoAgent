"""Thread-safe, idempotent in-process message delivery."""

from __future__ import annotations

import hashlib
import json
from collections import deque
from dataclasses import dataclass
from threading import RLock
from typing import Generic, TypeVar

from .contracts import DeliveryReceipt, DeliveryStatus, InboundMessage, OutboundMessage

Message = TypeVar("Message", InboundMessage, OutboundMessage)


@dataclass
class _MessageState(Generic[Message]):
    message: Message
    receipt: DeliveryReceipt
    fingerprint: str
    queued: bool = True


class MessageBus:
    """A minimal MessageBus with explicit ack, retry, and duplicate semantics."""

    run_event_boundary = "chat messages are not PathFinder RunEvent facts"

    def __init__(self, *, max_attempts: int = 3) -> None:
        """Create a bounded bus that never retries forever."""
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least one")
        self.max_attempts = max_attempts
        self._lock = RLock()
        self._inbound: deque[str] = deque()
        self._outbound: deque[str] = deque()
        self._states: dict[str, _MessageState[InboundMessage | OutboundMessage]] = {}
        self._idempotency: dict[str, tuple[str, str]] = {}

    def publish_inbound(self, message: InboundMessage) -> DeliveryReceipt:
        """Enqueue an inbound message once for its idempotency key."""
        return self._publish(message, self._inbound)

    def publish_outbound(self, message: OutboundMessage) -> DeliveryReceipt:
        """Enqueue an outbound message once for its idempotency key."""
        return self._publish(message, self._outbound)

    def receive_inbound(self) -> InboundMessage | None:
        """Claim the next inbound message, or return ``None`` when empty."""
        return self._receive(self._inbound)

    def receive_outbound(self) -> OutboundMessage | None:
        """Claim the next outbound message, or return ``None`` when empty."""
        return self._receive(self._outbound)

    def ack(self, message_id: str) -> DeliveryReceipt:
        """Acknowledge a claimed message; repeated acknowledgements are safe."""
        with self._lock:
            state = self._state(message_id)
            if state.receipt.status is DeliveryStatus.ACKED:
                return state.receipt
            if state.receipt.status is DeliveryStatus.FAILED:
                raise ValueError("failed message cannot be acknowledged")
            state.queued = False
            state.receipt = state.receipt.model_copy(update={"status": DeliveryStatus.ACKED})
            return state.receipt

    def retry(self, message_id: str, *, error: str | None = None) -> DeliveryReceipt:
        """Requeue a claimed message until its bounded attempt budget is exhausted."""
        with self._lock:
            state = self._state(message_id)
            if state.receipt.status is DeliveryStatus.ACKED:
                return state.receipt
            if state.receipt.status is DeliveryStatus.FAILED:
                return state.receipt
            attempt = state.receipt.attempt + 1
            if attempt >= state.receipt.max_attempts:
                state.queued = False
                state.receipt = state.receipt.model_copy(
                    update={"status": DeliveryStatus.FAILED, "attempt": attempt, "error": error}
                )
                return state.receipt
            state.queued = True
            state.receipt = state.receipt.model_copy(
                update={"status": DeliveryStatus.RETRYING, "attempt": attempt, "error": error}
            )
            self._retry_queue(state.message).append(message_id)
            return state.receipt

    def receipt(self, message_id: str) -> DeliveryReceipt:
        """Read the current delivery state without mutating the message."""
        with self._lock:
            return self._state(message_id).receipt

    def pending(self) -> int:
        """Return the number of messages waiting to be claimed."""
        with self._lock:
            return len(self._inbound) + len(self._outbound)

    def _publish(self, message: Message, queue: deque[str]) -> DeliveryReceipt:
        fingerprint = self._fingerprint(message)
        with self._lock:
            previous = self._states.get(message.message_id)
            if previous is not None:
                if previous.fingerprint != fingerprint:
                    raise ValueError("message_id was reused for different message")
                return previous.receipt
            existing = self._idempotency.get(message.idempotency_key)
            if existing is not None:
                existing_id, existing_fingerprint = existing
                if existing_fingerprint != fingerprint:
                    raise ValueError("idempotency key was reused for different message")
                return self._states[existing_id].receipt
            receipt = DeliveryReceipt(
                message_id=message.message_id,
                session_key=message.session_key,
                workspace_id=message.workspace_id,
                status=DeliveryStatus.QUEUED,
                attempt=0,
                max_attempts=self.max_attempts,
                idempotency_key=message.idempotency_key,
            )
            self._states[message.message_id] = _MessageState(message, receipt, fingerprint)
            self._idempotency[message.idempotency_key] = (message.message_id, fingerprint)
            queue.append(message.message_id)
            return receipt

    def _receive(self, queue: deque[str]) -> Message | None:
        with self._lock:
            while queue:
                message_id = queue.popleft()
                state = self._states[message_id]
                if not state.queued or state.receipt.status in {
                    DeliveryStatus.ACKED,
                    DeliveryStatus.FAILED,
                }:
                    continue
                state.queued = False
                state.receipt = state.receipt.model_copy(update={"status": DeliveryStatus.DELIVERED})
                return state.message  # type: ignore[return-value]
            return None

    def _state(self, message_id: str) -> _MessageState[InboundMessage | OutboundMessage]:
        try:
            return self._states[message_id]
        except KeyError as exc:
            raise KeyError(f"unknown message_id: {message_id}") from exc

    def _retry_queue(self, message: InboundMessage | OutboundMessage) -> deque[str]:
        return self._inbound if isinstance(message, InboundMessage) else self._outbound

    def _fingerprint(self, message: Message) -> str:
        data = message.model_dump(mode="json")
        return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
