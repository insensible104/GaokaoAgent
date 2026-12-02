"""Independent Worker entrypoint for durable Harness stages."""

from __future__ import annotations

import argparse
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from .bus import DurableMessageBus, InboundMessage, OutboundMessage
from .bootstrap import build_runtime
from .runtime import HarnessRuntime
from .store import SQLiteStore


MessageKind = Literal["inbound", "outbound"]


def run_once(
    database: str | None = None,
    worker_id: str = "pathfinder-worker",
    lease_seconds: float = 30,
    max_attempts: int = 3,
    store: SQLiteStore | None = None,
    runtime: HarnessRuntime | None = None,
) -> str | None:
    """Claim and execute one pending Run without importing FastAPI."""
    selected_store = store or (runtime.store if runtime is not None else None)
    selected_store = selected_store or SQLiteStore(database or os.getenv("PATHFINDER_HARNESS_DB", "runs/harness.db"))
    selected_runtime = build_runtime(
        selected_store,
        runtime=runtime,
        runtime_options={
            "worker_id": worker_id,
            "lease_seconds": lease_seconds,
            "max_attempts": max_attempts,
        },
    )
    run = selected_runtime.run_pending_once()
    return run.run_id if run else None


def run_forever(
    database: str | None = None,
    poll_interval: float = 1.0,
    worker_id: str = "pathfinder-worker",
    lease_seconds: float = 30,
    max_attempts: int = 3,
    stop_event: threading.Event | None = None,
    max_runs: int | None = None,
    store: SQLiteStore | None = None,
    runtime: HarnessRuntime | None = None,
) -> int:
    """Poll SQLite until stopped, while retaining a bounded testable mode."""
    processed = 0
    event = stop_event or threading.Event()
    while not event.is_set() and (max_runs is None or processed < max_runs):
        run_id = run_once(
            database,
            worker_id,
            lease_seconds,
            max_attempts,
            store=store,
            runtime=runtime,
        )
        if run_id:
            processed += 1
            continue
        if poll_interval > 0:
            event.wait(poll_interval)
        else:
            time.sleep(0)
    return processed


def run_message_once(
    *,
    database: str | None = None,
    worker_id: str = "pathfinder-message-worker",
    visibility_timeout: float = 30.0,
    kind: MessageKind = "inbound",
    handler: Callable[[InboundMessage | OutboundMessage], object],
) -> str | None:
    """Claim one durable channel message and settle it with at-least-once semantics."""
    db_path = Path(
        os.getenv(
            "PATHFINDER_HARNESS_MESSAGE_BUS_DB",
            str(Path(database).with_suffix(".messages.sqlite3") if database else "runs/messages.sqlite3"),
        )
    )
    bus = DurableMessageBus(db_path)
    claimed = (
        bus.claim_inbound(worker_id, visibility_timeout=visibility_timeout)
        if kind == "inbound"
        else bus.claim_outbound(worker_id, visibility_timeout=visibility_timeout)
    )
    if claimed is None:
        return None
    try:
        handler(claimed.message)
    except Exception as error:
        bus.retry(claimed.message.message_id, lease_id=claimed.lease_id, error=str(error))
        return claimed.message.message_id
    bus.ack(claimed.message.message_id, lease_id=claimed.lease_id)
    return claimed.message.message_id


def main() -> None:
    """Run one worker claim or poll continuously when requested."""
    parser = argparse.ArgumentParser(description="PathFinder Harness worker")
    parser.add_argument("--db", default=None)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-interval", type=float, default=1.0)
    parser.add_argument("--lease-seconds", type=float, default=30)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--worker-id", default="pathfinder-worker")
    args = parser.parse_args()
    if args.once:
        run_id = run_once(args.db, args.worker_id, args.lease_seconds, args.max_attempts)
        print(f"worker_run={run_id or 'idle'}")
        return
    processed = run_forever(
        args.db,
        poll_interval=args.poll_interval,
        worker_id=args.worker_id,
        lease_seconds=args.lease_seconds,
        max_attempts=args.max_attempts,
    )
    print(f"worker_processed={processed}")


if __name__ == "__main__":
    main()
