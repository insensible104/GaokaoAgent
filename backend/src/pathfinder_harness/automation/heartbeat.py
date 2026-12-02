"""Durable heartbeat facade built on the Automation lease and audit layer."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .contracts import AutomationJob, DeliveryAttempt
from .runner import AutomationRunner
from .store import AutomationStore


class HeartbeatRunner:
    """Execute one due heartbeat job with the same at-least-once rules as cron."""

    def __init__(self, store: AutomationStore, *, worker_id: str) -> None:
        """Bind heartbeat execution to a persisted interval job."""
        self.runner = AutomationRunner(store, worker_id=worker_id)

    def tick(self, handler: Callable[[AutomationJob, DeliveryAttempt], Any]):
        """Claim and execute one due heartbeat, or raise when idle."""
        return self.runner.run_once(handler)


__all__ = ["HeartbeatRunner"]
