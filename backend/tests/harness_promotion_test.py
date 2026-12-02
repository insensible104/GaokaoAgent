from datetime import datetime, timezone

import pytest

from pathfinder_harness.domain import (
    Claim,
    Decision,
    EventType,
    Evidence,
    Gate,
    GateStatus,
    ReplayResult,
    RunEvent,
    RunProjection,
    RunStatus,
)
from pathfinder_harness.scenario_registry import NORMAL_RECOMMENDATION
from pathfinder_harness.promotion import (
    EvalRunner,
    EvalThresholds,
    PromotionRegistry,
    PromotionStatus,
    TraceTamperedError,
    VersionManifest,
    freeze_trace,
)


def _event(run_id: str, sequence: int, event_type: EventType, payload: dict | None = None) -> RunEvent:
    return RunEvent(
        event_id=f"event-{sequence}",
        run_id=run_id,
        sequence=sequence,
        event_type=event_type,
        payload=payload or {},
        actor="fixture",
        timestamp=datetime(2026, 8, 6, tzinfo=timezone.utc),
        idempotency_key=f"fixture:{sequence}",
    )


def _trace() -> tuple[RunProjection, list[RunEvent]]:
    run_id = "run-promotion"
    evidence = Evidence(
        evidence_id="evidence-promotion",
        source_id="official:fixture",
        source_version="2026-08-06",
        content="Official source fixture.",
        status="admitted",
        provenance="fixture",
    )
    claim = Claim(
        claim_id="claim-promotion",
        text="A bounded candidate opportunity is available for review.",
        evidence_refs=[evidence.evidence_id],
        confidence_boundary="candidate_opportunity_only",
        status="bound",
    )
    decision = Decision(
        decision_id="decision-promotion",
        claim_refs=[claim.claim_id],
        gate_refs=["gate-promotion"],
    )
    gate = Gate(
        gate_id="gate-promotion",
        status=GateStatus.PASS,
        reason="fixture evidence and claim are bound",
    )
    inputs = {"profile": {"score": 600}, "preferences": ["cs"], "target_year": 2026}
    events = [
        _event(
            run_id,
            1,
            EventType.RUN_CREATED,
            {
                "inputs": inputs,
                "prompt_version": "prompt-v1",
                "model_version": "model-v1",
                "tool_versions": {"official.search": "tool-v1"},
                "data_version": "data-2026-08-06",
                "policy_version": "policy-v1",
                "skill_versions": {"evidence.review": "skill-v1"},
            },
        ),
        _event(run_id, 2, EventType.RUN_CLAIMED),
        _event(run_id, 3, EventType.STAGE_STARTED),
        _event(run_id, 4, EventType.MODEL_DECISION),
        _event(run_id, 5, EventType.TOOL_CALLED),
        _event(run_id, 6, EventType.TOOL_SUCCEEDED),
        _event(run_id, 7, EventType.ARTIFACT_CREATED),
        _event(run_id, 8, EventType.EVIDENCE_ADMITTED, {"evidence": evidence.model_dump(mode="json")}),
        _event(run_id, 9, EventType.CLAIM_CREATED, {"claim": claim.model_dump(mode="json")}),
        _event(run_id, 10, EventType.DECISION_CREATED, {"decision": decision.model_dump(mode="json")}),
        _event(run_id, 11, EventType.GATE_DECIDED, {"gate": gate.model_dump(mode="json")}),
        _event(run_id, 12, EventType.RUN_COMPLETED),
    ]
    projection = RunProjection(
        run_id=run_id,
        case_id="case-promotion",
        scenario_id=NORMAL_RECOMMENDATION.scenario_id,
        status=RunStatus.COMPLETED,
        evidence=[evidence],
        claims=[claim],
        decision=decision,
        gate=gate,
    )
    return projection, events


def _manifest() -> VersionManifest:
    return VersionManifest(
        prompt_version="prompt-v1",
        model_version="model-v1",
        tool_versions={"official.search": "tool-v1"},
        data_version="data-2026-08-06",
        policy_version="policy-v1",
        skill_versions={"evidence.review": "skill-v1"},
    )


def test_trace_freezes_deterministically_and_detects_tampering() -> None:
    projection, events = _trace()

    frozen = freeze_trace(
        events,
        projection,
        reviewer="operator-1",
        reason="reviewed golden trace",
        scenario=NORMAL_RECOMMENDATION,
    )

    assert frozen.source_trace_id == projection.run_id
    assert frozen.event_fingerprint == freeze_trace(
        events,
        projection,
        reviewer="operator-1",
        reason="reviewed golden trace",
        scenario=NORMAL_RECOMMENDATION,
    ).event_fingerprint
    assert frozen.prompt_version == "prompt-v1"
    assert frozen.tool_versions["official.search"] == "tool-v1"
    assert frozen.claim_boundary == "candidate_opportunity_only"
    assert frozen.verify_trace(events, projection) is True

    tampered = events[3].model_copy(update={"payload": {"answer": "changed"}})
    with pytest.raises(TraceTamperedError, match="fingerprint"):
        frozen.assert_trace([*events[:3], tampered, *events[4:]], projection)


def test_eval_result_is_typed_and_keeps_simulation_outside_admission_scope() -> None:
    projection, events = _trace()
    frozen = freeze_trace(events, projection, reviewer="operator-1", reason="reviewed", scenario=NORMAL_RECOMMENDATION)
    manifest = _manifest()

    result = EvalRunner().evaluate(
        frozen,
        events,
        projection,
        scenario=NORMAL_RECOMMENDATION,
        replay=ReplayResult(
            run_id=projection.run_id,
            matches=True,
            persisted_fingerprint="projection-fingerprint",
            replayed_fingerprint="projection-fingerprint",
        ),
        candidate_id="candidate-1",
        manifest=manifest,
    )

    assert result.passed is True
    assert result.evaluation_scope == "construction_process"
    assert result.admissions_outcome_claim_allowed is False
    assert "real admission outcomes" in result.claim_guard.lower()
    assert result.metrics["pass_rate"] == 1.0
    assert result.version_fingerprint == manifest.fingerprint


def test_promotion_requires_thresholds_and_staged_state_before_promote() -> None:
    projection, events = _trace()
    frozen = freeze_trace(events, projection, reviewer="operator-1", reason="reviewed", scenario=NORMAL_RECOMMENDATION)
    manifest = _manifest()
    runner = EvalRunner()
    registry = PromotionRegistry()
    registry.register_candidate("candidate-1", manifest, frozen_case_id=frozen.frozen_case_id)

    with pytest.raises(ValueError, match="staged"):
        registry.promote("candidate-1", reviewer="release-1", reason="not yet staged")

    failed = runner.evaluate(
        frozen,
        events,
        projection.model_copy(update={"status": RunStatus.FAILED}),
        scenario=NORMAL_RECOMMENDATION,
        replay=True,
        candidate_id="candidate-1",
        manifest=manifest,
    )
    with pytest.raises(ValueError, match="threshold"):
        registry.stage("candidate-1", failed, reviewer="reviewer-1")

    passed = runner.evaluate(
        frozen,
        events,
        projection,
        scenario=NORMAL_RECOMMENDATION,
        replay=True,
        candidate_id="candidate-1",
        manifest=manifest,
    )
    staged = registry.stage(
        "candidate-1",
        passed,
        reviewer="reviewer-1",
        thresholds=EvalThresholds(min_pass_rate=1.0, max_replay_mismatches=0),
    )
    assert staged.status is PromotionStatus.STAGED

    promoted = registry.promote("candidate-1", reviewer="release-1", reason="passed fixed checks")
    assert promoted.status is PromotionStatus.PROMOTED
    rolled_back = registry.rollback("candidate-1", reviewer="release-1", reason="regression in shadow run")
    assert rolled_back.status is PromotionStatus.ROLLED_BACK
    assert rolled_back.rollback_reason == "regression in shadow run"


def test_candidate_policy_version_can_change_but_eval_fingerprint_must_match_candidate() -> None:
    projection, events = _trace()
    frozen = freeze_trace(events, projection, reviewer="operator-1", reason="reviewed", scenario=NORMAL_RECOMMENDATION)
    candidate_manifest = _manifest().model_copy(update={"policy_version": "policy-v2"})

    result = EvalRunner().evaluate(
        frozen,
        events,
        projection,
        scenario=NORMAL_RECOMMENDATION,
        replay=True,
        candidate_id="candidate-policy-v2",
        manifest=candidate_manifest,
    )

    assert result.passed is True
    registry = PromotionRegistry()
    registry.register_candidate("candidate-policy-v2", candidate_manifest, frozen_case_id=frozen.frozen_case_id)
    staged = registry.stage("candidate-policy-v2", result, reviewer="reviewer-1")
    assert staged.status is PromotionStatus.STAGED
