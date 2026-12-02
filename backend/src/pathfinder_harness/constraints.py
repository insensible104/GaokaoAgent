"""Generic constraint outcomes shared by domain-specific Harness gates."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from .domain import ContractModel


class ConstraintStatus(StrEnum):
    PASS = "pass"
    HUMAN_REVIEW = "human_review"
    BLOCKED = "blocked"


class ConstraintFinding(ContractModel):
    constraint_id: str
    status: ConstraintStatus
    message: str
    subject_refs: list[str] = Field(default_factory=list)


class ConstraintReport(ContractModel):
    status: ConstraintStatus
    findings: list[ConstraintFinding] = Field(default_factory=list)

    @property
    def blocking_constraint_ids(self) -> list[str]:
        return [
            finding.constraint_id
            for finding in self.findings
            if finding.status is ConstraintStatus.BLOCKED
        ]

    @property
    def review_constraint_ids(self) -> list[str]:
        return [
            finding.constraint_id
            for finding in self.findings
            if finding.status is ConstraintStatus.HUMAN_REVIEW
        ]

    @property
    def blocking_subject_refs(self) -> list[str]:
        return [
            ref
            for finding in self.findings
            if finding.status is ConstraintStatus.BLOCKED
            for ref in finding.subject_refs
        ]
