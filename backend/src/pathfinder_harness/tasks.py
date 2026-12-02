"""In-memory task kernel for the bounded Agent Harness subagents."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from .contracts import AgentTask, AgentTaskStatus
from .domain import Run, RunStatus, utc_now
from .roles import role_definition
from .store import SQLiteStore


@dataclass(slots=True)
class TaskLease:
    """One active worker lease for one task."""

    task_id: str
    worker_id: str
    status: str = "active"
    reason: str | None = None


class InMemoryTaskRepo:
    """Small injectable repository used by the Task 4 kernel and tests."""

    def __init__(self) -> None:
        self.runs: dict[str, Run] = {}
        self.tasks: dict[str, AgentTask] = {}
        self.dependencies: dict[str, tuple[str, ...]] = {}
        self._leases: dict[str, TaskLease] = {}
        self._results: dict[str, dict[str, Any]] = {}
        self.lock = RLock()

    def add_run(self, run: Run) -> None:
        with self.lock:
            if run.run_id in self.runs:
                raise ValueError(f"Run already exists: {run.run_id}")
            self.runs[run.run_id] = run

    def get_run(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)

    def save_run(self, run: Run) -> None:
        self.runs[run.run_id] = run

    def add_task(self, task: AgentTask, dependencies: Iterable[str] = ()) -> None:
        if task.task_id in self.tasks:
            raise ValueError(f"Task already exists: {task.task_id}")
        self.tasks[task.task_id] = task
        self.dependencies[task.task_id] = tuple(dependencies)

    def get_task(self, task_id: str) -> AgentTask | None:
        return self.tasks.get(task_id)

    def save_task(self, task: AgentTask) -> None:
        self.tasks[task.task_id] = task

    def list_tasks(self, parent_run_id: str | None = None) -> list[AgentTask]:
        tasks = list(self.tasks.values())
        if parent_run_id is not None:
            tasks = [task for task in tasks if task.parent_run_id == parent_run_id]
        return tasks

    def get_task_lease(self, task_id: str) -> TaskLease | None:
        return self._leases.get(task_id)

    def leases(self) -> list[TaskLease]:
        return list(self._leases.values())

    def active_leases(self) -> list[TaskLease]:
        return [lease for lease in self._leases.values() if lease.status == "active"]

    def result(self, task_id: str) -> dict[str, Any] | None:
        result = self._results.get(task_id)
        return None if result is None else dict(result)

    def dependencies_for(self, task_id: str) -> tuple[str, ...]:
        return self.dependencies.get(task_id, ())

    def save_lease(self, lease: TaskLease) -> None:
        self._leases[lease.task_id] = lease

    def save_result(self, task_id: str, output: dict[str, Any]) -> None:
        self._results[task_id] = dict(output)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


class SQLiteTaskRepo:
    """SQLite-backed child-task repository that survives worker replacement."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        self.path = Path(store.path)
        self.lock = RLock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_tasks (
                    task_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    dependencies TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS agent_task_leases (
                    task_id TEXT PRIMARY KEY,
                    worker_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT
                );
                CREATE TABLE IF NOT EXISTS agent_task_results (
                    task_id TEXT PRIMARY KEY,
                    payload TEXT NOT NULL
                );
                """
            )

    def add_run(self, run: Run) -> None:
        if self.get_run(run.run_id) is not None:
            raise ValueError(f"Run already exists: {run.run_id}")
        self.store.create_run(run)

    def get_run(self, run_id: str) -> Run | None:
        return self.store.get_run(run_id)

    def save_run(self, run: Run) -> None:
        self.store.update_run(run)

    def add_task(self, task: AgentTask, dependencies: Iterable[str] = ()) -> None:
        dependency_ids = tuple(dependencies)
        with self.lock, self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM agent_tasks WHERE task_id = ?", (task.task_id,)
            ).fetchone():
                raise ValueError(f"Task already exists: {task.task_id}")
            connection.execute(
                "INSERT INTO agent_tasks(task_id, payload, dependencies) VALUES (?, ?, ?)",
                (task.task_id, _json(task.model_dump(mode="json")), _json(dependency_ids)),
            )

    def get_task(self, task_id: str) -> AgentTask | None:
        with self.lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM agent_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        return AgentTask.model_validate(json.loads(row["payload"])) if row else None

    def save_task(self, task: AgentTask) -> None:
        with self.lock, self._connect() as connection:
            connection.execute(
                "UPDATE agent_tasks SET payload = ? WHERE task_id = ?",
                (_json(task.model_dump(mode="json")), task.task_id),
            )

    def list_tasks(self, parent_run_id: str | None = None) -> list[AgentTask]:
        with self.lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT payload FROM agent_tasks ORDER BY rowid"
            ).fetchall()
        tasks = [AgentTask.model_validate(json.loads(row["payload"])) for row in rows]
        if parent_run_id is not None:
            tasks = [task for task in tasks if task.parent_run_id == parent_run_id]
        return tasks

    def dependencies_for(self, task_id: str) -> tuple[str, ...]:
        with self.lock, self._connect() as connection:
            row = connection.execute(
                "SELECT dependencies FROM agent_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            return ()
        return tuple(json.loads(row["dependencies"]))

    def get_task_lease(self, task_id: str) -> TaskLease | None:
        with self.lock, self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM agent_task_leases WHERE task_id = ?", (task_id,)
            ).fetchone()
        return self._lease_from_row(row) if row else None

    def leases(self) -> list[TaskLease]:
        with self.lock, self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_task_leases ORDER BY rowid"
            ).fetchall()
        return [self._lease_from_row(row) for row in rows]

    def active_leases(self) -> list[TaskLease]:
        return [lease for lease in self.leases() if lease.status == "active"]

    def save_lease(self, lease: TaskLease) -> None:
        with self.lock, self._connect() as connection:
            connection.execute(
                """
                INSERT INTO agent_task_leases(task_id, worker_id, status, reason)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    worker_id = excluded.worker_id,
                    status = excluded.status,
                    reason = excluded.reason
                """,
                (lease.task_id, lease.worker_id, lease.status, lease.reason),
            )

    def result(self, task_id: str) -> dict[str, Any] | None:
        with self.lock, self._connect() as connection:
            row = connection.execute(
                "SELECT payload FROM agent_task_results WHERE task_id = ?", (task_id,)
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def save_result(self, task_id: str, output: dict[str, Any]) -> None:
        with self.lock, self._connect() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO agent_task_results(task_id, payload) VALUES (?, ?)",
                (task_id, _json(output)),
            )

    @staticmethod
    def _lease_from_row(row: sqlite3.Row) -> TaskLease:
        return TaskLease(
            task_id=row["task_id"],
            worker_id=row["worker_id"],
            status=row["status"],
            reason=row["reason"],
        )


class TaskManager:
    """Coordinate bounded child tasks without API, worker, or store coupling."""

    def __init__(
        self,
        repo: InMemoryTaskRepo | None = None,
        *,
        max_parallel: int = 1,
        max_parallelism: int | None = None,
    ) -> None:
        limit = max_parallel if max_parallelism is None else max_parallelism
        if limit < 1:
            raise ValueError("max_parallel must be positive")
        self.repo = repo or InMemoryTaskRepo()
        self.max_parallel = limit

    def _guard(self):
        return getattr(self.repo, "lock", nullcontext())

    def create_task(
        self,
        parent_run_id: str,
        *,
        role: str,
        objective: str,
        input_refs: list[str] | None = None,
        output_schema: dict[str, Any] | None = None,
        permission_scope: list[str] | None = None,
        budget: float | dict[str, float] | None = None,
        dependencies: Iterable[str] = (),
        task_id: str | None = None,
    ) -> AgentTask:
        """Create a task only when its parent Run exists and owns it."""
        role_definition(role)
        with self._guard():
            parent = self.repo.get_run(parent_run_id)
            if parent is None:
                raise ValueError(f"Unknown parent Run: {parent_run_id}")
            if parent.status is RunStatus.CANCELLED:
                raise ValueError("Cannot create task for a cancelled parent Run")
            task = AgentTask(
                task_id=task_id or f"task_{uuid4().hex[:12]}",
                parent_run_id=parent_run_id,
                role=role,
                objective=objective,
                input_refs=input_refs or [],
                output_schema=output_schema or {},
                permission_scope=permission_scope or [],
                budget={} if budget is None else budget,
                status=AgentTaskStatus.PENDING,
            )
            dependency_ids = tuple(dependencies)
            for dependency_id in dependency_ids:
                dependency = self.repo.get_task(dependency_id)
                if dependency is None or dependency.parent_run_id != parent_run_id:
                    raise ValueError("dependencies must belong to the same parent Run")
            self.repo.add_task(task, dependency_ids)
            return task

    def get_task(self, task_id: str) -> AgentTask:
        task = self.repo.get_task(task_id)
        if task is None:
            raise ValueError(f"Unknown task: {task_id}")
        return task

    def claim(self, worker_id: str, *, task_id: str | None = None) -> AgentTask | None:
        """Atomically claim one eligible task under the global parallel limit."""
        if not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        with self._guard():
            if len(self.repo.active_leases()) >= self.max_parallel:
                return None
            candidates = self.repo.list_tasks()
            if task_id is not None:
                candidates = [task for task in candidates if task.task_id == task_id]
            for task in candidates:
                parent = self.repo.get_run(task.parent_run_id)
                if (
                    task.status is not AgentTaskStatus.PENDING
                    or parent is None
                    or parent.status is RunStatus.CANCELLED
                    or self.repo.get_task_lease(task.task_id)
                    and self.repo.get_task_lease(task.task_id).status == "active"
                ):
                    continue
                dependencies = self.repo.dependencies_for(task.task_id)
                if any(self.get_task(dependency_id).status is not AgentTaskStatus.COMPLETED for dependency_id in dependencies):
                    continue
                claimed = task.model_copy(update={"status": AgentTaskStatus.RUNNING, "updated_at": utc_now()})
                self.repo.save_task(claimed)
                self.repo.save_lease(TaskLease(task.task_id, worker_id))
                return claimed
            return None

    def complete(self, task_id: str, output: dict[str, Any], *, worker_id: str | None = None) -> AgentTask:
        """Complete once; later retries return the original completion unchanged."""
        with self._guard():
            task = self.get_task(task_id)
            if task.status is AgentTaskStatus.COMPLETED:
                return task
            if task.status is not AgentTaskStatus.RUNNING:
                raise ValueError(f"Task is not running: {task_id}")
            lease = self.repo.get_task_lease(task_id)
            if lease is None or lease.status != "active" or lease.worker_id != worker_id:
                raise ValueError("worker does not own the active task lease")
            self.repo.save_result(task_id, output)
            lease.status = "completed"
            self.repo.save_lease(lease)
            completed = task.model_copy(update={"status": AgentTaskStatus.COMPLETED, "updated_at": utc_now()})
            self.repo.save_task(completed)
            return completed

    def cancel(self, task_id: str, *, reason: str = "cancelled") -> AgentTask:
        """Cancel a pending or running task and release its active lease."""
        with self._guard():
            task = self.get_task(task_id)
            if task.status is AgentTaskStatus.COMPLETED:
                return task
            cancelled = task.model_copy(update={"status": AgentTaskStatus.CANCELLED, "updated_at": utc_now()})
            self.repo.save_task(cancelled)
            lease = self.repo.get_task_lease(task_id)
            if lease is not None and lease.status == "active":
                lease.status = "cancelled"
                lease.reason = reason
                self.repo.save_lease(lease)
            return cancelled

    def cancel_run(self, parent_run_id: str, *, reason: str = "parent cancelled") -> Run:
        """Cancel a parent Run and every child task it owns."""
        with self._guard():
            parent = self.repo.get_run(parent_run_id)
            if parent is None:
                raise ValueError(f"Unknown parent Run: {parent_run_id}")
            cancelled = parent.model_copy(update={"status": RunStatus.CANCELLED, "updated_at": utc_now()})
            self.repo.save_run(cancelled)
            for task in self.repo.list_tasks(parent_run_id):
                self.cancel(task.task_id, reason=reason)
            return cancelled

    def resume(self, task_id: str) -> AgentTask:
        """Requeue a failed, blocked, or explicitly cancelled child task."""
        with self._guard():
            task = self.get_task(task_id)
            parent = self.repo.get_run(task.parent_run_id)
            if parent is None or parent.status is RunStatus.CANCELLED:
                raise ValueError("Cannot resume a task under a cancelled parent Run")
            if task.status not in {
                AgentTaskStatus.FAILED,
                AgentTaskStatus.BLOCKED,
                AgentTaskStatus.CANCELLED,
            }:
                raise ValueError(f"Task is not resumable: {task_id}")
            resumed = task.model_copy(update={"status": AgentTaskStatus.PENDING, "updated_at": utc_now()})
            self.repo.save_task(resumed)
            return resumed


__all__ = ["InMemoryTaskRepo", "SQLiteTaskRepo", "TaskLease", "TaskManager"]
