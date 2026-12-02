"""Admission rules for durable Harness memory."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..contracts import MemoryAcceptanceStatus, MemoryRecord


class MemoryPolicyError(ValueError):
    """Raised when an unsafe or unaccepted value is written to durable memory."""


@dataclass(frozen=True)
class MemoryPolicyDecision:
    """Explain whether a memory record can cross the durable-write boundary."""

    allowed: bool
    reason: str


_FORBIDDEN_MARKERS = frozenset(
    {
        "generated",
        "model",
        "llm",
        "assistant",
        "synthetic",
        "raw_tool",
        "tool_output",
        "failed_attempt",
        "failure_attempt",
    }
)
_SOURCE_TYPES = frozenset({"evidence", "claim", "decision", "human_response"})


def _tokens(value: str) -> set[str]:
    return {token for token in value.casefold().replace("-", "_").split("_") if token}


class MemoryWritePolicy:
    """Allow only reviewed, versioned material to become durable memory.

    A failure record may be retained as a classified diagnostic, but the
    Retriever exposes it only as a non-prompt-safe reference. Raw attempts and
    unclassified failures are rejected at this boundary.
    """

    def check(
        self,
        record: MemoryRecord,
        *,
        source: Any | None = None,
    ) -> MemoryPolicyDecision:
        """Return a reasoned admission decision without mutating the record."""
        if not isinstance(record, MemoryRecord):
            return MemoryPolicyDecision(False, "only MemoryRecord values may be durable")

        if source is not None:
            source_decision = self._check_source(source)
            if not source_decision.allowed:
                return source_decision

        provenance_tokens = _tokens(record.provenance)
        if provenance_tokens & _FORBIDDEN_MARKERS:
            marker = sorted(provenance_tokens & _FORBIDDEN_MARKERS)[0]
            return MemoryPolicyDecision(False, f"{marker} provenance is not durable")

        if record.acceptance_status is not MemoryAcceptanceStatus.ACCEPTED:
            if record.kind == "procedural":
                return MemoryPolicyDecision(False, "procedural memory requires explicit promotion")
            return MemoryPolicyDecision(False, "memory record is not accepted")

        source_type = str(record.content.get("source_type", "")).casefold()
        if source_type in {"raw_tool_output", "tool_output", "failed_attempt", "model_output"}:
            return MemoryPolicyDecision(False, f"{source_type} is not durable")

        if record.kind == "procedural":
            if not record.content.get("promoted") or not record.content.get("promotion_id"):
                return MemoryPolicyDecision(False, "procedural memory requires explicit promotion")
            if "promot" not in record.provenance.casefold():
                return MemoryPolicyDecision(False, "procedural memory provenance must record promotion")
            return MemoryPolicyDecision(True, "explicitly promoted procedural memory")

        if record.kind == "failure":
            if source_type != "classified_failure" or not record.content.get("classified"):
                return MemoryPolicyDecision(False, "failed attempts must be classified before retention")
            return MemoryPolicyDecision(True, "classified failure retained outside prompt truth")

        if source_type and source_type not in _SOURCE_TYPES:
            return MemoryPolicyDecision(False, f"unsupported memory source: {source_type}")
        if source_type == "human_response" and not record.content.get("reviewed_by"):
            return MemoryPolicyDecision(False, "human response must identify its reviewer")
        return MemoryPolicyDecision(True, "accepted evidence-bearing memory")

    def validate(
        self,
        record: MemoryRecord,
        *,
        source: Any | None = None,
    ) -> MemoryRecord:
        """Validate a record or raise a stable policy error."""
        decision = self.check(record, source=source)
        if not decision.allowed:
            raise MemoryPolicyError(decision.reason)
        return record

    def allow(self, record: MemoryRecord, *, source: Any | None = None) -> bool:
        """Boolean admission helper for callers that do not need the reason."""
        return self.check(record, source=source).allowed

    def promote(
        self,
        record: MemoryRecord,
        *,
        promotion_id: str,
        reviewer: str,
        version: str | None = None,
    ) -> MemoryRecord:
        """Create an explicitly promoted procedural version.

        Promotion is a new immutable record rather than an in-place update.
        """
        if record.kind != "procedural":
            raise MemoryPolicyError("only procedural records can be promoted")
        if not promotion_id.strip() or not reviewer.strip():
            raise MemoryPolicyError("procedural promotion requires promotion_id and reviewer")
        promoted = record.model_copy(
            update={
                "acceptance_status": MemoryAcceptanceStatus.ACCEPTED,
                "provenance": f"promoted_by_{reviewer}",
                "version": version or record.version,
                "content": {
                    **record.content,
                    "promoted": True,
                    "promotion_id": promotion_id,
                    "reviewed_by": reviewer,
                },
            }
        )
        return self.validate(promoted)

    @staticmethod
    def _check_source(source: Any) -> MemoryPolicyDecision:
        """Check typed source provenance when the caller supplies it."""
        source_type = type(source).__name__.casefold()
        if source_type == "evidence":
            if getattr(source, "status", "") != "admitted":
                return MemoryPolicyDecision(False, "only admitted Evidence is durable")
            if "generated" in str(getattr(source, "provenance", "")).casefold():
                return MemoryPolicyDecision(False, "generated evidence is not durable")
        elif source_type in {"claim", "decision"}:
            if getattr(source, "status", "") != "accepted":
                return MemoryPolicyDecision(False, f"only accepted {source_type} is durable")
        elif source_type == "humantask":
            if not getattr(source, "response", None) or getattr(source, "status", "") not in {
                "reviewed",
                "accepted",
                "resolved",
            }:
                return MemoryPolicyDecision(False, "only reviewed human response is durable")
        elif isinstance(source, Mapping):
            if not source.get("reviewed") and source.get("source_type") == "human_response":
                return MemoryPolicyDecision(False, "only reviewed human response is durable")
        else:
            return MemoryPolicyDecision(False, "unsupported memory source")
        return MemoryPolicyDecision(True, "typed source passed admission")


__all__ = ["MemoryPolicyDecision", "MemoryPolicyError", "MemoryWritePolicy"]
