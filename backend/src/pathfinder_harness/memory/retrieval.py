"""Bounded memory recall that keeps failures out of prompt truth."""

from __future__ import annotations

from dataclasses import dataclass

from ..contracts import MemoryRecord
from .store import MemoryStore


@dataclass(frozen=True)
class MemoryReference:
    """Safe metadata reference; it deliberately carries no record content."""

    memory_id: str
    kind: str
    source_run_id: str
    provenance: str
    version: str
    prompt_safe: bool


@dataclass(frozen=True)
class MemoryRecall:
    """Bounded recall split into prompt-safe records and diagnostic refs."""

    records: tuple[MemoryRecord, ...]
    references: tuple[MemoryReference, ...]
    failure_refs: tuple[str, ...]

    @property
    def prompt_records(self) -> tuple[MemoryRecord, ...]:
        """Records eligible for a ContextProjection prompt."""
        return self.records


class Retriever:
    """Retrieve typed memory, never raw events or untrusted failure content."""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def retrieve(
        self,
        *,
        run_id: str | None = None,
        case_id: str | None = None,
        session_id: str | None = None,
        limit: int = 20,
        include_failures: bool = True,
    ) -> MemoryRecall:
        """Return at most ``limit`` records/references for the requested scopes."""
        records = self.store.list(
            run_id=run_id,
            case_id=case_id,
            session_id=session_id,
            include_failures=include_failures,
            limit=limit,
        )
        prompt_records: list[MemoryRecord] = []
        references: list[MemoryReference] = []
        failure_refs: list[str] = []
        for record in records:
            prompt_safe = record.kind != "failure"
            references.append(
                MemoryReference(
                    memory_id=record.memory_id,
                    kind=record.kind,
                    source_run_id=record.source_run_id,
                    provenance=record.provenance,
                    version=record.version,
                    prompt_safe=prompt_safe,
                )
            )
            if prompt_safe:
                prompt_records.append(record)
            else:
                failure_refs.append(record.memory_id)
        return MemoryRecall(
            records=tuple(prompt_records),
            references=tuple(references),
            failure_refs=tuple(failure_refs),
        )


__all__ = ["MemoryRecall", "MemoryReference", "Retriever"]
