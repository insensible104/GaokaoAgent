"""Clock boundary used by automation so tests never depend on wall time."""

from __future__ import annotations

import time
from typing import Protocol


class Clock(Protocol):
    def now(self) -> float:
        """Return a Unix timestamp."""


class SystemClock:
    def now(self) -> float:
        return time.time()

