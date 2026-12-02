from __future__ import annotations

from pathlib import Path

from pathfinder_harness.automation import AutomationJob, AutomationStore, HeartbeatRunner


class FrozenClock:
    def now(self) -> float:
        return 1000.0


def test_heartbeat_runner_is_a_durable_interval_job(tmp_path: Path) -> None:
    store = AutomationStore(tmp_path / "heartbeat.sqlite3", clock=FrozenClock())
    store.create_job(
        AutomationJob(
            id="heartbeat-1",
            name="runtime heartbeat",
            task_name="heartbeat",
            interval_seconds=30,
            next_due_at=1000.0,
            payload={"kind": "heartbeat"},
        )
    )
    runner = HeartbeatRunner(store, worker_id="heartbeat-worker")
    observed: list[str] = []

    outcome = runner.tick(lambda job, _: observed.append(job.id))

    assert outcome is not None
    assert observed == ["heartbeat-1"]
    assert store.get_job("heartbeat-1").next_due_at == 1030.0
    store.close()
