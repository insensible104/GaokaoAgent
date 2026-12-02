"""Trace-native frozen cases, typed evaluation, and guarded promotion.

This module is deliberately read-only with respect to Harness execution. It
turns durable facts into deterministic evaluation inputs and records promotion
state, but it never selects a newest model or prompt implicitly.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
from typing import Any

from pydantic import ConfigDict, Field, model_validator

from .acceptance import AcceptanceReport, accept_run
from .domain import ContractModel, EventType, ReplayResult, RunEvent, RunProjection, RunStatus
from .evaluation import EvaluationReport, ScenarioSpec as EvaluationScenarioSpec, evaluate_trace
from .scenario_registry import ExpectedEvent, ScenarioSpec as RegistryScenarioSpec


class FrozenMap(dict[str, Any]):
    """JSON-compatible mapping that rejects mutation after freezing."""

    def _immutable(self, *args: Any, **kwargs: Any) -> None:
        raise TypeError("FrozenCase contents are immutable")

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = _immutable

    def __ior__(self, other: Any) -> "FrozenMap":
        self._immutable(other)
        return self


def _deep_freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return FrozenMap({str(key): _deep_freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_deep_freeze(item) for item in value)
    if isinstance(value, set):
        return frozenset(_deep_freeze(item) for item in value)
    return value


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return _jsonable(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in sorted(value.items(), key=lambda item: str(item[0]))}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item) for item in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    return value


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(_jsonable(value), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def event_fingerprint(events: Sequence[RunEvent]) -> str:
    """Hash the complete ordered durable event facts, including payloads."""
    return _fingerprint([event.model_dump(mode="json") for event in events])


def projection_fingerprint(projection: RunProjection) -> str:
    """Hash the projection in the same canonical form used by replay checks."""
    return _fingerprint(projection.model_dump(mode="json"))


class TraceTamperedError(ValueError):
    """Raised when a trace no longer matches its frozen event/projection hash."""


class VersionManifest(ContractModel):
    """All version pins that make a candidate comparable on frozen cases."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    prompt_version: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    data_version: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    skill_versions: dict[str, str] = Field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        return _fingerprint(self.model_dump(mode="json"))

    @property
    def policy_fingerprint(self) -> str:
        return _fingerprint({"policy_version": self.policy_version})


class FrozenCase(ContractModel):
    """Immutable Golden Scenario mined from one reviewed durable trace."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    frozen_case_id: str = Field(min_length=1)
    source_trace_id: str = Field(min_length=1)
    source_run_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    scenario_id: str = Field(min_length=1)
    reviewer: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    case_inputs: dict[str, Any] = Field(default_factory=dict)
    expected_event_types: tuple[EventType, ...] = ()
    expected_status: RunStatus
    required_inputs: tuple[str, ...] = ()
    replay_required: bool = True
    claim_boundary: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    tool_versions: dict[str, str] = Field(default_factory=dict)
    data_version: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    skill_versions: dict[str, str] = Field(default_factory=dict)
    event_fingerprint: str = Field(min_length=1)
    projection_fingerprint: str = Field(min_length=1)
    created_at: datetime

    def model_post_init(self, __context: Any) -> None:
        for field_name in ("case_inputs", "tool_versions", "skill_versions"):
            object.__setattr__(self, field_name, _deep_freeze(getattr(self, field_name)))
        object.__setattr__(self, "expected_event_types", tuple(self.expected_event_types))
        object.__setattr__(self, "required_inputs", tuple(self.required_inputs))

    @property
    def version_manifest(self) -> VersionManifest:
        return VersionManifest(
            prompt_version=self.prompt_version,
            model_version=self.model_version,
            tool_versions=dict(self.tool_versions),
            data_version=self.data_version,
            policy_version=self.policy_version,
            skill_versions=dict(self.skill_versions),
        )

    @property
    def version_fingerprint(self) -> str:
        return self.version_manifest.fingerprint

    @property
    def policy_fingerprint(self) -> str:
        return self.version_manifest.policy_fingerprint

    def verify_trace(
        self,
        events: Sequence[RunEvent],
        projection: RunProjection | None = None,
    ) -> bool:
        """Return whether durable facts still equal this frozen case."""
        if event_fingerprint(events) != self.event_fingerprint:
            return False
        return projection is None or projection_fingerprint(projection) == self.projection_fingerprint

    def assert_trace(
        self,
        events: Sequence[RunEvent],
        projection: RunProjection | None = None,
    ) -> None:
        if event_fingerprint(events) != self.event_fingerprint:
            raise TraceTamperedError("FrozenCase event fingerprint does not match the durable trace")
        if projection is not None and projection_fingerprint(projection) != self.projection_fingerprint:
            raise TraceTamperedError("FrozenCase projection fingerprint does not match the durable projection")

    @classmethod
    def from_trace(
        cls,
        events: Sequence[RunEvent],
        projection: RunProjection,
        *,
        reviewer: str,
        reason: str,
        scenario: RegistryScenarioSpec | EvaluationScenarioSpec | None = None,
        **version_overrides: Any,
    ) -> "FrozenCase":
        return freeze_trace(
            events,
            projection,
            reviewer=reviewer,
            reason=reason,
            scenario=scenario,
            **version_overrides,
        )


def _require_text(value: str, name: str) -> str:
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{name} is required to freeze a trace")
    return normalized


def _first_run_inputs(events: Sequence[RunEvent]) -> dict[str, Any]:
    for event in events:
        if event.event_type is EventType.RUN_CREATED:
            for key in ("inputs", "case_inputs"):
                value = event.payload.get(key)
                if isinstance(value, Mapping):
                    return dict(value)
    return {}


def _version_values(events: Sequence[RunEvent]) -> dict[str, Any]:
    values: dict[str, Any] = {
        "prompt_version": None,
        "model_version": None,
        "tool_versions": {},
        "data_version": None,
        "policy_version": None,
        "skill_versions": {},
    }
    for event in events:
        payload = event.payload
        sources = [payload]
        for key in ("metadata", "versions", "manifest", "model", "tool", "policy", "skill"):
            nested = payload.get(key)
            if isinstance(nested, Mapping):
                sources.append(nested)
        for source in sources:
            for key in ("prompt_version", "model_version", "data_version", "policy_version"):
                if isinstance(source.get(key), str) and source[key].strip():
                    values[key] = source[key].strip()
            for key, target in (("tool_versions", "tool_versions"), ("skill_versions", "skill_versions")):
                item = source.get(key)
                if isinstance(item, Mapping):
                    values[target].update({str(name): str(version) for name, version in item.items()})
            if isinstance(source.get("tool_name"), str) and isinstance(source.get("tool_version"), str):
                values["tool_versions"][source["tool_name"]] = source["tool_version"]
            if isinstance(source.get("skill_name"), str) and isinstance(source.get("skill_version"), str):
                values["skill_versions"][source["skill_name"]] = source["skill_version"]
    return values


def _scenario_values(
    scenario: RegistryScenarioSpec | EvaluationScenarioSpec | None,
    projection: RunProjection,
    events: Sequence[RunEvent],
) -> dict[str, Any]:
    if scenario is None:
        expected_events = tuple(event.event_type for event in events)
        required_inputs = tuple(_first_run_inputs(events))
        return {
            "expected_event_types": expected_events,
            "expected_status": projection.status,
            "required_inputs": required_inputs,
            "claim_boundary": next((claim.confidence_boundary for claim in projection.claims), "construction_process_only"),
            "replay_required": True,
        }
    if hasattr(scenario, "expected_events"):
        expected = tuple(item.event_type for item in scenario.expected_events for _ in range(item.min_count))
        return {
            "expected_event_types": expected,
            "expected_status": scenario.terminal_status,
            "required_inputs": tuple(scenario.required_inputs),
            "claim_boundary": scenario.claim_boundary,
            "replay_required": scenario.replay_required,
        }
    return {
        "expected_event_types": tuple(scenario.expected_event_types),
        "expected_status": scenario.expected_status,
        "required_inputs": tuple(scenario.case_inputs),
        "claim_boundary": next((claim.confidence_boundary for claim in projection.claims), "construction_process_only"),
        "replay_required": scenario.replay_required,
    }


def freeze_trace(
    events: Sequence[RunEvent],
    projection: RunProjection,
    *,
    reviewer: str,
    reason: str,
    scenario: RegistryScenarioSpec | EvaluationScenarioSpec | None = None,
    **version_overrides: Any,
) -> FrozenCase:
    """Create a deterministic FrozenCase from durable RunEvent/RunProjection."""
    ordered = list(events)
    if not ordered:
        raise ValueError("cannot freeze an empty trace")
    if any(event.run_id != projection.run_id for event in ordered):
        raise ValueError("all trace events must belong to the projection Run")
    if [event.sequence for event in ordered] != list(range(1, len(ordered) + 1)):
        raise ValueError("trace sequences must be contiguous and ordered")
    reviewer = _require_text(reviewer, "reviewer")
    reason = _require_text(reason, "reason")
    versions = _version_values(ordered)
    for key in ("prompt_version", "model_version", "data_version", "policy_version"):
        if version_overrides.get(key) is not None:
            versions[key] = str(version_overrides[key])
    for key in ("tool_versions", "skill_versions"):
        if version_overrides.get(key) is not None:
            versions[key] = {str(name): str(value) for name, value in version_overrides[key].items()}
    versions = {key: (value or "unknown") for key, value in versions.items()}
    scenario_values = _scenario_values(scenario, projection, ordered)
    event_hash = event_fingerprint(ordered)
    projection_hash = projection_fingerprint(projection)
    identity = _fingerprint(
        {
            "source_trace_id": projection.run_id,
            "case_id": projection.case_id,
            "scenario_id": projection.scenario_id,
            "event_fingerprint": event_hash,
            "projection_fingerprint": projection_hash,
            "versions": versions,
            "claim_boundary": scenario_values["claim_boundary"],
        }
    )
    created_at = min(event.timestamp for event in ordered)
    return FrozenCase(
        frozen_case_id=f"frozen_{identity[:20]}",
        source_trace_id=projection.run_id,
        source_run_id=projection.run_id,
        case_id=projection.case_id,
        scenario_id=projection.scenario_id,
        reviewer=reviewer,
        reason=reason,
        case_inputs=_first_run_inputs(ordered),
        expected_event_types=scenario_values["expected_event_types"],
        expected_status=scenario_values["expected_status"],
        required_inputs=scenario_values["required_inputs"],
        replay_required=scenario_values["replay_required"],
        claim_boundary=scenario_values["claim_boundary"],
        prompt_version=versions["prompt_version"],
        model_version=versions["model_version"],
        tool_versions=versions["tool_versions"],
        data_version=versions["data_version"],
        policy_version=versions["policy_version"],
        skill_versions=versions["skill_versions"],
        event_fingerprint=event_hash,
        projection_fingerprint=projection_hash,
        created_at=created_at,
    )


trace_to_frozen_case = freeze_trace


class EvalMetrics(ContractModel):
    """Typed, scope-limited metrics used by the promotion gate."""

    pass_rate: float = Field(ge=0, le=1)
    gate_bypass_rate: float = Field(ge=0, le=1)
    boundary_violations: int = Field(ge=0)
    replay_mismatches: int = Field(ge=0)
    budget_violations: int = Field(ge=0)
    event_exact: bool
    acceptance_passed: bool

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


class EvalResult(ContractModel):
    """Typed evaluation output; construction success is not admission efficacy."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    result_id: str = Field(min_length=1)
    frozen_case_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    evaluation_scope: str = "construction_process"
    claim_boundary: str = Field(min_length=1)
    claim_guard: str = "Real admission outcomes require verified outcome labels; this result has none."
    real_outcome_labels_available: bool = False
    admissions_outcome_claim_allowed: bool = False
    passed: bool
    metrics: EvalMetrics
    failures: tuple[str, ...] = ()
    event_fingerprint: str = Field(min_length=1)
    version_fingerprint: str = Field(min_length=1)
    policy_fingerprint: str = Field(min_length=1)
    acceptance: AcceptanceReport
    evaluation_report: EvaluationReport | None = None

    @model_validator(mode="after")
    def guard_outcome_claims(self) -> "EvalResult":
        if not self.real_outcome_labels_available:
            object.__setattr__(self, "admissions_outcome_claim_allowed", False)
        if self.evaluation_scope == "real_outcome" and not self.real_outcome_labels_available:
            raise ValueError("real outcome evaluation requires real outcome labels")
        return self


def _as_registry_scenario(frozen: FrozenCase, scenario: Any | None) -> RegistryScenarioSpec:
    if scenario is not None and hasattr(scenario, "expected_events"):
        return scenario
    expected = tuple(ExpectedEvent(event_type=item) for item in frozen.expected_event_types)
    return RegistryScenarioSpec(
        scenario_id=frozen.scenario_id,
        description="Frozen trace scenario",
        required_inputs=list(frozen.required_inputs),
        expected_events=list(expected),
        terminal_status=frozen.expected_status,
        claim_boundary=frozen.claim_boundary,
        replay_required=frozen.replay_required,
    )


class EvalRunner:
    """Run deterministic acceptance checks against one FrozenCase."""

    def evaluate(
        self,
        frozen_case: FrozenCase,
        events: Sequence[RunEvent],
        projection: RunProjection,
        *,
        scenario: RegistryScenarioSpec | EvaluationScenarioSpec | None = None,
        replay: ReplayResult | bool | None = None,
        candidate_id: str = "candidate",
        manifest: VersionManifest | None = None,
    ) -> EvalResult:
        integrity_ok = frozen_case.verify_trace(events, projection)
        replay_matches = replay.matches if isinstance(replay, ReplayResult) else replay if isinstance(replay, bool) else not frozen_case.replay_required
        registry_scenario = _as_registry_scenario(frozen_case, scenario)
        acceptance = accept_run(
            registry_scenario,
            projection,
            list(events),
            inputs=frozen_case.case_inputs,
            replay=replay,
        )
        evaluation_report: EvaluationReport | None = None
        if isinstance(scenario, EvaluationScenarioSpec):
            evaluation_report = evaluate_trace(scenario, list(events), projection, replay)
        version = manifest or frozen_case.version_manifest
        failures: list[str] = []
        if not integrity_ok:
            failures.append("trace fingerprint mismatch")
        if not acceptance.accepted:
            failures.append("acceptance checks failed")
        if frozen_case.replay_required and not replay_matches:
            failures.append("replay did not match or was not supplied")
        # A candidate may intentionally change policy. The candidate manifest is
        # the version being evaluated; the frozen trace retains the prior policy
        # only as provenance, not as an implicit veto on a staged candidate.
        if acceptance.claim_boundary_violations:
            failures.extend(acceptance.claim_boundary_violations)
        gate_bypass_rate = 0.0
        if evaluation_report is not None:
            gate_bypass_rate = evaluation_report.gate_bypass.bypass_rate
            if evaluation_report.gate_bypass.bypass_detected:
                failures.extend(evaluation_report.gate_bypass.reasons)
        metrics = EvalMetrics(
            pass_rate=1.0 if not failures else 0.0,
            gate_bypass_rate=gate_bypass_rate,
            boundary_violations=len(acceptance.claim_boundary_violations),
            replay_mismatches=0 if replay_matches else 1,
            budget_violations=0,
            event_exact=acceptance.event_order_matches and not acceptance.missing_events and not acceptance.unexpected_events,
            acceptance_passed=acceptance.accepted,
        )
        result_id = _fingerprint(
            {
                "frozen_case_id": frozen_case.frozen_case_id,
                "candidate_id": candidate_id,
                "event_fingerprint": frozen_case.event_fingerprint,
                "version_fingerprint": version.fingerprint,
                "metrics": metrics.model_dump(mode="json"),
            }
        )
        return EvalResult(
            result_id=f"eval_{result_id[:20]}",
            frozen_case_id=frozen_case.frozen_case_id,
            candidate_id=candidate_id,
            evaluation_scope=(scenario.evidence_tier.value if isinstance(scenario, EvaluationScenarioSpec) else "construction_process"),
            claim_boundary=frozen_case.claim_boundary,
            passed=not failures,
            real_outcome_labels_available=False,
            admissions_outcome_claim_allowed=False,
            metrics=metrics,
            failures=tuple(dict.fromkeys(failures)),
            event_fingerprint=frozen_case.event_fingerprint,
            version_fingerprint=version.fingerprint,
            policy_fingerprint=version.policy_fingerprint,
            acceptance=acceptance,
            evaluation_report=evaluation_report,
        )

    run = evaluate


class PromotionStatus(StrEnum):
    CANDIDATE = "candidate"
    STAGED = "staged"
    PROMOTED = "promoted"
    ROLLED_BACK = "rolled_back"


class EvalThresholds(ContractModel):
    """Explicit non-outcome thresholds required before staging."""

    min_pass_rate: float = Field(default=1.0, ge=0, le=1)
    max_gate_bypass_rate: float = Field(default=0.0, ge=0, le=1)
    max_boundary_violations: int = Field(default=0, ge=0)
    max_replay_mismatches: int = Field(default=0, ge=0)
    max_budget_violations: int = Field(default=0, ge=0)


class PromotionRecord(ContractModel):
    """Append-style view of one candidate's guarded lifecycle."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    promotion_id: str = Field(min_length=1)
    candidate_id: str = Field(min_length=1)
    status: PromotionStatus
    manifest: VersionManifest
    frozen_case_id: str = Field(min_length=1)
    version_fingerprint: str = Field(min_length=1)
    policy_fingerprint: str = Field(min_length=1)
    evaluation: EvalResult | None = None
    thresholds: EvalThresholds | None = None
    reviewer: str | None = None
    reason: str | None = None
    rollback_reason: str | None = None
    rollback_target: str | None = None
    created_at: datetime
    updated_at: datetime


class PromotionRegistry:
    """In-memory promotion ledger with an explicit candidate -> staged gate."""

    def __init__(self) -> None:
        self._records: dict[str, PromotionRecord] = {}

    def register_candidate(
        self,
        candidate_id: str,
        manifest: VersionManifest,
        *,
        frozen_case_id: str,
    ) -> PromotionRecord:
        candidate_id = _require_text(candidate_id, "candidate_id")
        if candidate_id in self._records:
            raise ValueError(f"candidate already registered: {candidate_id}")
        now = datetime.now(timezone.utc)
        record = PromotionRecord(
            promotion_id=f"promotion_{_fingerprint({'candidate_id': candidate_id, 'manifest': manifest.fingerprint})[:20]}",
            candidate_id=candidate_id,
            status=PromotionStatus.CANDIDATE,
            manifest=manifest,
            frozen_case_id=frozen_case_id,
            version_fingerprint=manifest.fingerprint,
            policy_fingerprint=manifest.policy_fingerprint,
            created_at=now,
            updated_at=now,
        )
        self._records[candidate_id] = record
        return record

    def get(self, candidate_id: str) -> PromotionRecord:
        try:
            return self._records[candidate_id]
        except KeyError as error:
            raise KeyError(f"unknown candidate: {candidate_id}") from error

    def stage(
        self,
        candidate_id: str,
        evaluation: EvalResult,
        *,
        reviewer: str,
        thresholds: EvalThresholds | None = None,
    ) -> PromotionRecord:
        record = self.get(candidate_id)
        if record.status is not PromotionStatus.CANDIDATE:
            raise ValueError(f"candidate {candidate_id} cannot be staged from {record.status.value}")
        thresholds = thresholds or EvalThresholds()
        failures: list[str] = []
        if evaluation.candidate_id != candidate_id:
            failures.append("evaluation candidate does not match registry candidate")
        if evaluation.frozen_case_id != record.frozen_case_id:
            failures.append("evaluation frozen case does not match registry case")
        if evaluation.version_fingerprint != record.version_fingerprint:
            failures.append("evaluation version fingerprint does not match candidate manifest")
        if evaluation.policy_fingerprint != record.policy_fingerprint:
            failures.append("evaluation policy fingerprint does not match candidate manifest")
        if not evaluation.passed:
            failures.extend(evaluation.failures or ("evaluation did not pass",))
        if evaluation.metrics.pass_rate < thresholds.min_pass_rate:
            failures.append("pass rate is below evaluation threshold")
        if evaluation.metrics.gate_bypass_rate > thresholds.max_gate_bypass_rate:
            failures.append("gate bypass rate exceeds evaluation threshold")
        if evaluation.metrics.boundary_violations > thresholds.max_boundary_violations:
            failures.append("claim boundary violations exceed evaluation threshold")
        if evaluation.metrics.replay_mismatches > thresholds.max_replay_mismatches:
            failures.append("replay mismatches exceed evaluation threshold")
        if evaluation.metrics.budget_violations > thresholds.max_budget_violations:
            failures.append("budget violations exceed evaluation threshold")
        if failures:
            raise ValueError("promotion threshold rejection: " + "; ".join(dict.fromkeys(failures)))
        reviewer = _require_text(reviewer, "reviewer")
        staged = record.model_copy(
            update={
                "status": PromotionStatus.STAGED,
                "evaluation": evaluation,
                "thresholds": thresholds,
                "reviewer": reviewer,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        self._records[candidate_id] = staged
        return staged

    def promote(self, candidate_id: str, *, reviewer: str, reason: str) -> PromotionRecord:
        record = self.get(candidate_id)
        if record.status is not PromotionStatus.STAGED:
            raise ValueError(f"candidate must be staged before promote; current state is {record.status.value}")
        if record.evaluation is None or record.thresholds is None:
            raise ValueError("promote requires a staged evaluation and thresholds")
        reviewer = _require_text(reviewer, "reviewer")
        reason = _require_text(reason, "reason")
        promoted = record.model_copy(
            update={
                "status": PromotionStatus.PROMOTED,
                "reviewer": reviewer,
                "reason": reason,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        self._records[candidate_id] = promoted
        return promoted

    def rollback(
        self,
        candidate_id: str,
        *,
        reviewer: str,
        reason: str,
        rollback_target: str | None = None,
    ) -> PromotionRecord:
        record = self.get(candidate_id)
        if record.status is not PromotionStatus.PROMOTED:
            raise ValueError(f"only a promoted candidate can be rolled back; current state is {record.status.value}")
        reviewer = _require_text(reviewer, "reviewer")
        reason = _require_text(reason, "rollback reason")
        rolled_back = record.model_copy(
            update={
                "status": PromotionStatus.ROLLED_BACK,
                "reviewer": reviewer,
                "rollback_reason": reason,
                "rollback_target": rollback_target,
                "updated_at": datetime.now(timezone.utc),
            }
        )
        self._records[candidate_id] = rolled_back
        return rolled_back


__all__ = [
    "EvalMetrics",
    "EvalResult",
    "EvalRunner",
    "EvalThresholds",
    "FrozenCase",
    "PromotionRecord",
    "PromotionRegistry",
    "PromotionStatus",
    "TraceTamperedError",
    "VersionManifest",
    "event_fingerprint",
    "freeze_trace",
    "projection_fingerprint",
    "trace_to_frozen_case",
]
