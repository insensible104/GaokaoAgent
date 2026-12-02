from __future__ import annotations

from pathfinder_harness.bus import MessageBus, OutboundMessage
from pathfinder_harness.channels import ChannelManager, ChannelSendResult


class _Channel:
    name = "web"

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, recipient: str, content: str, *, metadata: dict[str, object]) -> None:
        self.sent.append(f"{recipient}:{content}")


def test_channel_manager_normalizes_inbound_and_preserves_bus_boundary() -> None:
    channel = _Channel()
    manager = ChannelManager(MessageBus(), access_policy=lambda name, user: name == "web" and user == "alice")
    manager.register(channel)

    denied = manager.receive("web", "bob", "hello", session_key="web:session", workspace_id="case")
    accepted = manager.receive("web", "alice", "hello", session_key="web:session", workspace_id="case")

    assert denied.allowed is False
    assert accepted.allowed is True
    assert manager.bus.pending() == 1
    assert manager.health("web").healthy is True


def test_channel_manager_delivers_typed_outbound_and_acks() -> None:
    channel = _Channel()
    manager = ChannelManager(MessageBus(), access_policy=lambda *_: True)
    manager.register(channel)
    message = OutboundMessage(
        message_id="out-1",
        session_key="web:session",
        workspace_id="case",
        recipient="alice",
        content="done",
        correlation_id="in-1",
        idempotency_key="out-1",
    )
    manager.bus.publish_outbound(message)

    result: ChannelSendResult = manager.deliver_once("web")
    assert result.delivered is True
    assert channel.sent == ["alice:done"]
    assert manager.bus.pending() == 0
