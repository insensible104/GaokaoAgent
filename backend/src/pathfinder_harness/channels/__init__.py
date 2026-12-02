"""Typed channel manager for API, WebUI, and chat transport adapters."""

from .manager import (
    ChannelAdapter,
    ChannelAuthorization,
    ChannelHealth,
    ChannelManager,
    ChannelReceiveResult,
    ChannelSendResult,
)

__all__ = [
    "ChannelAdapter",
    "ChannelAuthorization",
    "ChannelHealth",
    "ChannelManager",
    "ChannelReceiveResult",
    "ChannelSendResult",
]
