"""Pure deterministic event reducer, delivery manifest builder, and independent replay verifier."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .schemas import (
    AuditReport,
    ConcessionProfile,
    DeliveryManifest,
    EvidenceCard,
    EventType,
    PendingIntent,
    PendingWait,
    QuantSlateResult,
    RepairAttemptRecord,
    ReplayResult,
    RunEvent,
    RunState,
    RunStatus,
    SignoffRecord,
)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_state_hash(prev_hash: str, event_body: dict[str, Any], state: RunState) -> str:
    state_dict = state.model_dump(mode="json")
    raw = f"{prev_hash}||{canonical_json(event_body)}||{canonical_json(state_dict)}"
    return sha256_text(raw)


def compute_delivery_manifest(state: RunState) -> DeliveryManifest | None:
    if state.profile is None or state.quant_result is None:
        return None
    admitted_evidence = sorted(
        (c.model_dump(mode="json") for c in state.evidence_cards if c.status == "admitted"),
        key=lambda item: item["card_id"],
    )
    profile_hash = sha256_text(canonical_json(state.profile.model_dump(mode="json")))
    evidence_digest = sha256_text(canonical_json(admitted_evidence))
    slate_digest = sha256_text(
        canonical_json([c.model_dump(mode="json") for c in state.quant_result.choices])
    )
    report_digest = sha256_text(state.draft_report or "")
    deps = {
        "profile_hash": profile_hash,
        "as_of": state.quant_result.as_of,
        "data_version": state.quant_result.data_version,
        "lineage_version": state.quant_result.lineage_version,
        "quant_digest": state.quant_result.quant_digest,
        "policy_version": state.quant_result.policy_version,
        "evidence_digest": evidence_digest,
        "slate_digest": slate_digest,
        "report_digest": report_digest,
    }
    manifest_hash = sha256_text(canonical_json(deps))
    return DeliveryManifest(manifest_hash=manifest_hash, **deps)


def _invalidate_signoff_if_stale(state: RunState) -> None:
    manifest = compute_delivery_manifest(state)
    state.manifest = manifest
    if state.signoff is not None and state.signoff.valid:
        if manifest is None or state.signoff.manifest_hash != manifest.manifest_hash:
            state.signoff.valid = False
            state.signoff.invalidated_reason = "upstream_manifest_changed"
            state.requires_resignoff = True
            if state.status == RunStatus.COMPLETED_SIGNED:
                state.status = RunStatus.WAITING_REVIEW


def reduce_event(current: RunState, event: RunEvent) -> RunState:
    """Pure deterministic state transition: S_t = reduce(S_{t-1}, e_t)."""
    state = current.model_copy(deep=True)
    state.version = event.version
    state.updated_at = event.created_at
    if event.mode in state.mode_counts:
        state.mode_counts[event.mode] = state.mode_counts.get(event.mode, 0) + 1

    etype = event.event_type
    p = event.payload

    if etype == EventType.RUN_CREATED:
        state.created_at = event.created_at
        state.status = RunStatus.RUNNING
        if "profile" in p and p["profile"] is not None:
            state.profile = ConcessionProfile.model_validate(p["profile"])

    elif etype == EventType.PROFILE_UPDATED:
        if "profile" in p and p["profile"] is not None:
            state.profile = ConcessionProfile.model_validate(p["profile"])
        elif state.profile is not None and "patch" in p:
            merged = state.profile.model_dump(mode="json")
            for k, v in p["patch"].items():
                if v is not None:
                    merged[k] = v
            state.profile = ConcessionProfile.model_validate(merged)
        _invalidate_signoff_if_stale(state)

    elif etype == EventType.SUPERVISOR_DECIDED:
        state.agent_traces.append({"role": "Supervisor", "mode": event.mode, **p})

    elif etype == EventType.INTENT_RECORDED:
        intent = PendingIntent(
            intent_id=event.intent_id or p["intent_id"],
            idempotency_key=p.get("intent_key", event.idempotency_key),
            action=p.get("action", "unknown"),
            args_hash=p.get("args_hash", ""),
            attempt=int(p.get("attempt", state.attempt)),
            recorded_at=event.created_at,
        )
        state.pending_intents[intent.intent_id] = intent

    elif etype == EventType.OUTCOME_RECORDED:
        iid = event.intent_id or p.get("intent_id")
        if iid and iid in state.pending_intents:
            del state.pending_intents[iid]
        if "trace" in p and isinstance(p["trace"], dict):
            state.agent_traces.append(p["trace"])

    elif etype == EventType.QUANT_COMPUTED:
        state.quant_result = QuantSlateResult.model_validate(p["quant_result"])
        state.blocked_reasons = list(state.quant_result.blocked_reasons)
        _invalidate_signoff_if_stale(state)

    elif etype == EventType.TOOL_BATCH_EXECUTED:
        state.agent_traces.append(
            {
                "kind": "tool_batch",
                "agent": p.get("agent", "research_subagent"),
                "unit_id": p.get("unit_id"),
                "calls": p.get("calls", []),
                "parallel_batches": p.get("parallel_batches", 0),
                "mode": event.mode,
            }
        )

    elif etype == EventType.EVIDENCE_RECORDED:
        incoming = [EvidenceCard.model_validate(item) for item in p.get("cards", [])]
        by_id = {c.card_id: c for c in state.evidence_cards}
        for card in incoming:
            by_id[card.card_id] = card
        state.evidence_cards = list(by_id.values())
        _invalidate_signoff_if_stale(state)

    elif etype == EventType.PLAN_AUDITED:
        state.audit_report = AuditReport.model_validate(p["audit_report"])

    elif etype == EventType.AUTONOMOUS_STRESS_TESTED:
        state.autonomous_stress_summary = dict(p.get("summary") or {})
        if "trace" in p and isinstance(p["trace"], dict):
            state.agent_traces.append(p["trace"])

    elif etype == EventType.REPAIR_PROPOSED:
        prop = RepairAttemptRecord.model_validate(p["proposal"])
        state.repair_history.append(prop)

    elif etype == EventType.REPAIR_VERIFIED:
        pid = str(p.get("proposal_id") or "")
        matched = next((r for r in reversed(state.repair_history) if r.proposal_id == pid), None)
        if matched is not None:
            if isinstance(p.get("after_metrics"), dict):
                matched.after_metrics = {str(k): float(v) for k, v in p["after_metrics"].items()}
            matched.accepted = bool(p.get("accepted", False))
            if p.get("rejection_reason") is not None:
                matched.rejection_reason = str(p["rejection_reason"])
        elif "proposal" in p:
            state.repair_history.append(RepairAttemptRecord.model_validate(p["proposal"]))

    elif etype == EventType.REPAIR_COMMITTED:
        state.quant_result = QuantSlateResult.model_validate(p["quant_result"])
        state.blocked_reasons = list(state.quant_result.blocked_reasons)
        pid = str(p.get("proposal_id") or "")
        for rec in state.repair_history:
            if rec.proposal_id == pid:
                rec.accepted = True
                rec.committed = True
        if "trace" in p and isinstance(p["trace"], dict):
            state.agent_traces.append(p["trace"])
        _invalidate_signoff_if_stale(state)

    elif etype == EventType.DRAFT_COMMITTED:
        state.draft_report = str(p.get("draft_report", ""))
        if "trace" in p and isinstance(p["trace"], dict):
            state.agent_traces.append(p["trace"])
        _invalidate_signoff_if_stale(state)

    elif etype == EventType.WAIT_SUSPENDED:
        wait = PendingWait.model_validate(p["pending_wait"])
        state.pending_wait = wait
        state.status = RunStatus(wait.wait_type)

    elif etype == EventType.HUMAN_RESUMED:
        state.pending_wait = None
        state.attempt += 1
        state.status = RunStatus.RUNNING
        if "trace" in p and isinstance(p["trace"], dict):
            state.agent_traces.append(p["trace"])

    elif etype == EventType.COUNSELOR_SIGNOFF:
        rec = SignoffRecord.model_validate(p["signoff"])
        state.signoff = rec
        state.pending_wait = None
        if rec.decision == "approved" and rec.valid:
            state.requires_resignoff = False
            state.status = RunStatus.COMPLETED_SIGNED
        elif rec.decision == "needs_evidence":
            state.requires_resignoff = True
            state.status = RunStatus.WAITING_EVIDENCE
        else:
            state.requires_resignoff = True
            state.status = RunStatus.BLOCKED
            state.blocked_reasons = [rec.note or "counselor_rejected"]

    elif etype == EventType.SIGNOFF_INVALIDATED:
        if state.signoff is not None:
            state.signoff.valid = False
            state.signoff.invalidated_reason = str(p.get("reason", "manual_invalidation"))
        state.requires_resignoff = True
        if state.status == RunStatus.COMPLETED_SIGNED:
            state.status = RunStatus.WAITING_REVIEW

    elif etype == EventType.RUN_COMPLETED:
        state.pending_wait = None
        if state.signoff is not None and state.signoff.valid and not state.requires_resignoff:
            state.status = RunStatus.COMPLETED_SIGNED
        else:
            state.status = RunStatus.COMPLETED_DRAFT

    elif etype == EventType.RUN_BLOCKED:
        state.pending_wait = None
        state.status = RunStatus.BLOCKED
        state.blocked_reasons = list(p.get("reasons", state.blocked_reasons))

    elif etype == EventType.RUN_CANCELLED:
        state.pending_wait = None
        state.status = RunStatus.CANCELLED

    elif etype == EventType.RUN_FAILED:
        state.pending_wait = None
        state.status = RunStatus.FAILED
        state.blocked_reasons = list(p.get("reasons", state.blocked_reasons))

    # NOTE: state_hash is stored directly from event.state_hash during replay verification
    # after verify_replay checks computed_hash == event.state_hash.
    state.state_hash = event.state_hash
    return state


def verify_replay(store: Any, run_id: str) -> ReplayResult:
    """Independently fold all immutable events from genesis and compare hashes & snapshot."""
    events: list[RunEvent] = store.load_events(run_id)
    persisted_state, persisted_status, persisted_hash, persisted_version = store.load_snapshot(run_id)

    state = RunState(run_id=run_id)
    prev_hash = "GENESIS"
    chain_valid = True
    mismatches: list[str] = []
    step_hashes: list[dict[str, Any]] = []

    for event in events:
        if event.prev_hash != prev_hash:
            chain_valid = False
            mismatches.append(
                f"seq={event.seq} prev_hash mismatch: expected={prev_hash[:12]} actual={event.prev_hash[:12]}"
            )
        event_body = {
            "seq": event.seq,
            "version": event.version,
            "run_id": event.run_id,
            "event_type": event.event_type.value,
            "mode": event.mode,
            "actor": event.actor,
            "idempotency_key": event.idempotency_key,
            "intent_id": event.intent_id,
            "wait_token": event.wait_token,
            "payload": event.payload,
            "created_at": event.created_at,
        }
        next_state_preview = reduce_event(state, event)
        # Recompute hash with state_hash field cleared to pre-hash state before computing H_t,
        # matching EventStore.append_event exactly.
        pre_hash_state = next_state_preview.model_copy(deep=True)
        pre_hash_state.state_hash = prev_hash
        recomputed = compute_state_hash(prev_hash, event_body, pre_hash_state)
        if recomputed != event.state_hash:
            chain_valid = False
            mismatches.append(
                f"seq={event.seq} state_hash tampered: expected={recomputed[:12]} actual={event.state_hash[:12]}"
            )
        state = next_state_preview
        state.state_hash = event.state_hash
        prev_hash = event.state_hash
        step_hashes.append(
            {
                "seq": event.seq,
                "event_type": event.event_type.value,
                "status_after": state.status.value,
                "state_hash": recomputed[:16],
            }
        )

    if state.status != persisted_status:
        mismatches.append(
            f"snapshot_status_mismatch: replayed={state.status.value} persisted={persisted_status.value}"
        )
    if prev_hash != persisted_hash:
        mismatches.append(
            f"snapshot_hash_mismatch: replayed={prev_hash[:12]} persisted={persisted_hash[:12]}"
        )
    if state.version != persisted_version:
        mismatches.append(
            f"snapshot_version_mismatch: replayed={state.version} persisted={persisted_version}"
        )
    if persisted_state.model_dump(mode="json") != state.model_dump(mode="json"):
        mismatches.append("snapshot_payload_mismatch: runs snapshot differs from reduced event state")

    return ReplayResult(
        run_id=run_id,
        verified=chain_valid and len(mismatches) == 0,
        event_count=len(events),
        replayed_status=state.status,
        persisted_status=persisted_status,
        replayed_state_hash=prev_hash,
        persisted_state_hash=persisted_hash,
        replayed_version=state.version,
        persisted_version=persisted_version,
        chain_valid=chain_valid,
        mismatches=mismatches,
        step_hashes=step_hashes,
    )
