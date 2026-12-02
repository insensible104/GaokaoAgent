"""Nanobot-shaped chat gateway that remains outside the PathFinder domain log."""

from __future__ import annotations

import time
from collections.abc import Iterator
from uuid import uuid4

from pydantic import Field

from .adapters.model_adapter import (
    ChatMessage,
    ErrorClass,
    ModelAdapter,
    ModelAdapterError,
    ModelRequest,
    ModelStreamDelta,
)
from .bus import ClaimedMessage, DeliveryReceipt, DurableMessageBus, InboundMessage, MessageBus, OutboundMessage
from .domain import ContractModel
from .session import JsonlSessionStore, WorkspaceScope


class ChatCompletionRequest(ContractModel):
    """OpenAI-compatible request with explicit PathFinder session ownership."""

    session_key: str = Field(min_length=1)
    workspace_id: str = Field(min_length=1)
    messages: list[ChatMessage] = Field(min_length=1)
    model: str | None = None
    idempotency_key: str = Field(default_factory=lambda: f"turn-{uuid4().hex}", min_length=1)


class ChatChoice(ContractModel):
    """One deterministic assistant choice."""

    index: int = 0
    message: ChatMessage
    finish_reason: str = "stop"


class ChatCompletionResponse(ContractModel):
    """Secret-free response envelope for the gateway."""

    id: str
    object: str = "chat.completion"
    created: int
    model: str
    choices: list[ChatChoice] = Field(min_length=1)
    metadata: dict[str, str | int | float | None] = Field(default_factory=dict)


class ChatChunkDelta(ContractModel):
    """OpenAI-compatible partial assistant message."""

    role: str | None = None
    content: str = ""


class ChatChunkChoice(ContractModel):
    index: int = 0
    delta: ChatChunkDelta
    finish_reason: str | None = None


class ChatCompletionChunk(ContractModel):
    """One typed gateway chunk emitted before the SSE framing layer."""

    id: str
    object: str = "chat.completion.chunk"
    created: int
    model: str
    choices: list[ChatChunkChoice] = Field(min_length=1)
    metadata: dict[str, str | int | float | None] = Field(default_factory=dict)


class ChatGateway:
    """Persist a session turn, deliver it through a bus, and call one provider."""

    def __init__(
        self,
        model_adapter: ModelAdapter,
        *,
        session_store: JsonlSessionStore,
        message_bus: MessageBus | DurableMessageBus,
        scope: WorkspaceScope,
    ) -> None:
        """Configure the gateway with explicit storage and workspace scope."""
        self.model_adapter = model_adapter
        self.session_store = session_store
        self.message_bus = message_bus
        self.scope = scope

    def complete(self, request: ChatCompletionRequest) -> ChatCompletionResponse:
        """Complete one non-streaming turn with durable inbound/outbound records."""
        if request.session_key != self.scope.session_key or request.workspace_id != self.scope.workspace_id:
            raise ValueError("chat request does not match its WorkspaceScope")
        user_messages = [message for message in request.messages if message.role == "user"]
        if not user_messages:
            raise ValueError("chat request must contain a user message")
        replayed = self._replay_idempotent_response(request)
        if replayed is not None:
            return replayed
        inbound = InboundMessage(
            message_id=f"msg_{uuid4().hex[:16]}",
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            sender="channel:api",
            content=user_messages[-1].content,
            metadata={"model": request.model},
            idempotency_key=request.idempotency_key,
        )
        self.session_store.append(inbound, scope=self.scope)
        self._deliver_and_record(inbound)
        result = self.model_adapter.chat(
            ModelRequest(
                messages=request.messages,
                prompt_version="nanobot-chat:v1",
                model_version=request.model,
                metadata={"session_key": request.session_key, "workspace_id": request.workspace_id},
            )
        )
        outbound = OutboundMessage(
            message_id=f"msg_{uuid4().hex[:16]}",
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            recipient="channel:api",
            content=result.output,
            correlation_id=inbound.message_id,
            idempotency_key=f"{request.idempotency_key}:assistant",
            metadata={
                "trace_id": result.trace.trace_id,
                "provider": result.trace.provider,
                "model": result.trace.model,
                "latency_ms": result.trace.latency_ms,
                "total_tokens": result.trace.token_usage.total_tokens,
            },
        )
        self.session_store.append(outbound, scope=self.scope)
        self._deliver_and_record(outbound)
        return ChatCompletionResponse(
            id=f"chatcmpl_{uuid4().hex[:16]}",
            created=int(time.time()),
            model=result.trace.model,
            choices=[ChatChoice(message=ChatMessage(role="assistant", content=result.output))],
            metadata={
                "provider": result.trace.provider,
                "trace_id": result.trace.trace_id,
                "latency_ms": result.trace.latency_ms,
                "total_tokens": result.trace.token_usage.total_tokens,
            },
        )

    def stream(self, request: ChatCompletionRequest) -> Iterator[ChatCompletionChunk]:
        """Stream provider deltas and persist the assistant turn after completion."""
        self._validate_request(request)
        replayed = self._replay_idempotent_response(request)
        if replayed is not None:
            yield ChatCompletionChunk(
                id=replayed.id,
                created=replayed.created,
                model=replayed.model,
                choices=[ChatChunkChoice(delta=ChatChunkDelta(role="assistant"))],
                metadata=replayed.metadata,
            )
            yield ChatCompletionChunk(
                id=replayed.id,
                created=replayed.created,
                model=replayed.model,
                choices=[
                    ChatChunkChoice(
                        delta=ChatChunkDelta(content=replayed.choices[0].message.content),
                    )
                ],
                metadata=replayed.metadata,
            )
            yield ChatCompletionChunk(
                id=replayed.id,
                created=replayed.created,
                model=replayed.model,
                choices=[ChatChunkChoice(delta=ChatChunkDelta(), finish_reason="stop")],
                metadata=replayed.metadata,
            )
            return

        user_messages = [message for message in request.messages if message.role == "user"]
        inbound = InboundMessage(
            message_id=f"msg_{uuid4().hex[:16]}",
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            sender="channel:api",
            content=user_messages[-1].content,
            metadata={"model": request.model},
            idempotency_key=request.idempotency_key,
        )
        self.session_store.append(inbound, scope=self.scope)
        self._deliver_and_record(inbound)
        stream_fn = getattr(self.model_adapter, "chat_stream", None)
        if not callable(stream_fn):
            raise ModelAdapterError(
                "Configured provider does not support streaming",
                ErrorClass.CONFIGURATION,
            )

        content_parts: list[str] = []
        final_delta: ModelStreamDelta | None = None
        for delta in stream_fn(
            ModelRequest(
                messages=request.messages,
                prompt_version="nanobot-chat:v1",
                model_version=request.model,
                metadata={"session_key": request.session_key, "workspace_id": request.workspace_id},
            )
        ):
            if delta.done:
                final_delta = delta
                continue
            content_parts.append(delta.content)
            yield ChatCompletionChunk(
                id=delta.id,
                created=int(time.time()),
                model=delta.model,
                choices=[
                    ChatChunkChoice(
                        index=delta.index,
                        delta=ChatChunkDelta(role=delta.role, content=delta.content),
                        finish_reason=delta.finish_reason,
                    )
                ],
            )

        if final_delta is None or final_delta.trace is None:
            raise ModelAdapterError(
                "Provider stream did not produce a terminal trace",
                ErrorClass.PROVIDER,
            )
        trace = final_delta.trace
        content = "".join(content_parts)
        outbound = OutboundMessage(
            message_id=f"msg_{uuid4().hex[:16]}",
            session_key=request.session_key,
            workspace_id=request.workspace_id,
            recipient="channel:api",
            content=content,
            correlation_id=inbound.message_id,
            idempotency_key=f"{request.idempotency_key}:assistant",
            metadata=self._trace_metadata(trace),
        )
        self.session_store.append(outbound, scope=self.scope)
        self._deliver_and_record(outbound)
        yield ChatCompletionChunk(
            id=final_delta.id,
            created=int(time.time()),
            model=final_delta.model,
            choices=[ChatChunkChoice(delta=ChatChunkDelta(), finish_reason="stop")],
            metadata=self._trace_metadata(trace),
        )

    def _validate_request(self, request: ChatCompletionRequest) -> None:
        if request.session_key != self.scope.session_key or request.workspace_id != self.scope.workspace_id:
            raise ValueError("chat request does not match its WorkspaceScope")
        if not any(message.role == "user" for message in request.messages):
            raise ValueError("chat request must contain a user message")

    @staticmethod
    def _trace_metadata(trace) -> dict[str, str | int | float | None]:
        return {
            "provider": trace.provider,
            "trace_id": trace.trace_id,
            "latency_ms": trace.latency_ms,
            "total_tokens": trace.token_usage.total_tokens,
        }

    def _replay_idempotent_response(
        self,
        request: ChatCompletionRequest,
    ) -> ChatCompletionResponse | None:
        """Return a stored assistant message before invoking a provider again."""
        records = self.session_store.replay(request.session_key)
        inbound = next(
            (
                record
                for record in records
                if record.record_type == "inbound" and record.idempotency_key == request.idempotency_key
            ),
            None,
        )
        if inbound is None:
            return None
        outbound = next(
            (
                record
                for record in records
                if record.record_type == "outbound"
                and record.payload.get("correlation_id") == inbound.message_id
            ),
            None,
        )
        if outbound is None:
            return None
        metadata = outbound.payload.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        model = metadata.get("model") or getattr(self.model_adapter, "model", "unknown")
        return ChatCompletionResponse(
            id=f"chatcmpl_replay_{outbound.message_id}",
            created=int(outbound.created_at.timestamp()),
            model=str(model),
            choices=[
                ChatChoice(
                    message=ChatMessage(
                        role="assistant",
                        content=str(outbound.payload.get("content", "")),
                    )
                )
            ],
            metadata={key: value for key, value in metadata.items() if isinstance(value, (str, int, float))},
        )

    def _deliver_and_record(self, message: InboundMessage | OutboundMessage) -> DeliveryReceipt:
        if isinstance(self.message_bus, DurableMessageBus):
            receipt = (
                self.message_bus.enqueue_inbound(message)
                if isinstance(message, InboundMessage)
                else self.message_bus.enqueue_outbound(message)
            )
            claimed: ClaimedMessage[InboundMessage | OutboundMessage] | None = (
                self.message_bus.claim_inbound("chat-gateway", visibility_timeout=30)
                if isinstance(message, InboundMessage)
                else self.message_bus.claim_outbound("chat-gateway", visibility_timeout=30)
            )
            if claimed is None:
                raise RuntimeError("durable message bus failed to claim published message")
            receipt = self.message_bus.ack(message.message_id, lease_id=claimed.lease_id)
            self.session_store.append(receipt, scope=self.scope)
            return receipt
        receipt = (
            self.message_bus.publish_inbound(message)
            if isinstance(message, InboundMessage)
            else self.message_bus.publish_outbound(message)
        )
        claimed = (
            self.message_bus.receive_inbound()
            if isinstance(message, InboundMessage)
            else self.message_bus.receive_outbound()
        )
        if claimed is None:
            raise RuntimeError("message bus failed to claim published message")
        receipt = self.message_bus.ack(message.message_id)
        self.session_store.append(receipt, scope=self.scope)
        return receipt


__all__ = [
    "ChatChoice",
    "ChatChunkChoice",
    "ChatChunkDelta",
    "ChatCompletionChunk",
    "ChatCompletionRequest",
    "ChatCompletionResponse",
    "ChatGateway",
]
