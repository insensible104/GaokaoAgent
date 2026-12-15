"""Unified Agent Harness executing two-phase intents, isolated agents, replay, and signoff gates."""

from __future__ import annotations

import hashlib
import inspect
import statistics
import uuid
from typing import Any, Literal

from .agents import (
    ActionMask,
    ArtifactGroundingVerifier,
    EvidenceResearchSubagent,
    Orchestrator,
    PlanAuditor,
)
from .event_store import EventStore
from .protocols import (
    EvidenceConnector,
    MarketClearingEngine,
    ModelClient,
    ProvinceAdapter,
)
from .reducer import canonical_json, verify_replay
from .schemas import (
    AdmissionUnit,
    AuditReport,
    ConcessionProfile,
    EventType,
    EvidenceCard,
    MarketShockEvent,
    MarketSimulationResult,
    PendingWait,
    QuantSlateResult,
    RankedChoice,
    RepairAttemptRecord,
    ReplayResult,
    RunEvent,
    RunState,
    RunStatus,
    SignoffRecord,
    utc_now_iso,
)
from .supervisor import (
    FixedBatchPolicy,
    InvalidDecision,
    Observation,
    SupervisorPolicy,
    candidate_signals,
    resolve_policy,
    validate_decision,
)


def _args_hash(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()[:16]


class DeliveryBlockedError(PermissionError):
    """Raised when export/delivery violates signoff or manifest hard gates."""


class InvalidWaitTokenError(ValueError):
    """Raised when resume is called with missing or mismatched wait_token."""


class AgentHarness:
    """Single canonical runtime driving QuantEngine, 3 isolated agents, HITL resume, and signoff gates."""

    def __init__(
        self,
        *,
        store: EventStore,
        province_adapter: ProvinceAdapter,
        quant_engine: Any,
        evidence_connector: EvidenceConnector,
        model_client: ModelClient | None = None,
        clearinghouse: MarketClearingEngine | None = None,
        research_budget: int = 3,
        supervisor_policy: SupervisorPolicy | None = None,
    ) -> None:
        """Bind execution services and the initial supervisor for new runs."""
        self.store = store
        self.province_adapter = province_adapter
        self.quant_engine = quant_engine
        self.evidence_subagent = EvidenceResearchSubagent(evidence_connector, model_client=model_client)
        self.plan_auditor = PlanAuditor(model_client=model_client)
        self.orchestrator = Orchestrator(model_client=model_client)
        self.model_client = model_client
        self.clearinghouse = clearinghouse
        if research_budget < 0:
            raise ValueError("research_budget must be non-negative")
        self.research_budget = research_budget
        self.supervisor_policy = supervisor_policy if supervisor_policy is not None else FixedBatchPolicy()

    def _evaluate_quant(
        self,
        *,
        profile: ConcessionProfile,
        units: list[AdmissionUnit],
        admitted_evidence: list[EvidenceCard],
        as_of: str,
        allow_provisional: bool,
        excluded_unit_ids: list[str] | None = None,
        min_safe_anchors: int | None = None,
        max_per_sector: int | None = None,
        risk_aversion_lambda: float | None = None,
        n_simulations: int | None = None,
    ) -> QuantSlateResult:
        params = inspect.signature(self.quant_engine.evaluate).parameters
        eval_units = list(units)
        kwargs: dict[str, Any] = {
            "profile": profile,
            "units": eval_units,
            "admitted_evidence": admitted_evidence,
            "as_of": as_of,
            "allow_provisional": allow_provisional,
        }
        if "max_choices" in params:
            kwargs["max_choices"] = profile.max_choices
        if excluded_unit_ids:
            if "excluded_unit_ids" in params:
                kwargs["excluded_unit_ids"] = set(excluded_unit_ids)
            else:
                excl_set = set(excluded_unit_ids)
                kwargs["units"] = [u for u in eval_units if u.unit_id not in excl_set]
        if min_safe_anchors is not None and "min_safe_anchors" in params:
            kwargs["min_safe_anchors"] = min_safe_anchors
        if max_per_sector is not None and "max_per_sector" in params:
            kwargs["max_per_sector"] = max_per_sector
        if risk_aversion_lambda is not None and "risk_aversion_lambda" in params:
            kwargs["risk_aversion_lambda"] = risk_aversion_lambda
        if n_simulations is not None and "n_simulations" in params:
            kwargs["n_simulations"] = n_simulations
        return self.quant_engine.evaluate(**kwargs)

    def _run_clearinghouse_stress(
        self,
        *,
        run_id: str,
        user_rank: int,
        choices: list[RankedChoice],
        competing_units: list[AdmissionUnit],
        event: MarketShockEvent,
    ) -> MarketSimulationResult | None:
        if self.clearinghouse is None or not choices:
            return None
        params = inspect.signature(self.clearinghouse.simulate).parameters
        pool = competing_units if competing_units else [c.unit for c in choices]
        kwargs: dict[str, Any] = {
            "user_rank": user_rank,
            "slate_choices": choices,
            "competing_units": pool,
            "event": event,
            "n_applicants": 1000,
            "n_rounds": 6,
            "seed": 42,
        }
        if "n_timesteps" in params:
            kwargs["n_timesteps"] = 3
        if "only_critical_triggers" in params:
            kwargs["only_critical_triggers"] = False
        if "use_llm_personas" in params:
            kwargs["use_llm_personas"] = False
        if "run_id" in params:
            kwargs["run_id"] = run_id
        return self.clearinghouse.simulate(**kwargs)

    def _emit(
        self,
        run_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        *,
        expected_version: int,
        idempotency_key: str,
        mode: str = "deterministic",
        actor: str = "harness",
        intent_id: str | None = None,
        wait_token: str | None = None,
    ) -> RunState:
        _, state, _ = self.store.append_event(
            run_id,
            event_type,
            payload,
            expected_version=expected_version,
            idempotency_key=idempotency_key,
            mode=mode,
            actor=actor,
            intent_id=intent_id,
            wait_token=wait_token,
        )
        return state

    def start_run(
        self,
        profile: ConcessionProfile,
        *,
        run_id: str | None = None,
        official_only: bool = False,
        require_evidence_resolution: bool = False,
        enable_autonomous_repair: bool = False,
        max_repair_rounds: int = 2,
        actor: str = "user",
    ) -> RunState:
        """Create a run with pinned policy settings or resume its unfinished work."""
        rid = run_id or f"run_{uuid.uuid4().hex[:12]}"
        self.store.create_run_if_absent(rid)
        state = self.store.get_state(rid)
        if state.version == 0:
            norm_profile = self.province_adapter.normalize_profile(profile)
            state = self._emit(
                rid,
                EventType.RUN_CREATED,
                {
                    "profile": norm_profile.model_dump(mode="json"),
                    "supervisor_policy": self.supervisor_policy.name,
                    "research_budget": self.research_budget,
                    "require_evidence_resolution": require_evidence_resolution,
                    "official_only": official_only,
                    "enable_autonomous_repair": enable_autonomous_repair,
                    "max_repair_rounds": max_repair_rounds,
                },
                expected_version=0,
                idempotency_key=f"{rid}:create",
                actor=actor,
            )
        elif state.status != RunStatus.RUNNING:
            # A retry with the same run ID must not re-enter tools or bypass a wait.
            return state
        return self._drive_pipeline(
            state,
            official_only=official_only,
            require_evidence_resolution=require_evidence_resolution,
            enable_autonomous_repair=enable_autonomous_repair,
            max_repair_rounds=max_repair_rounds,
        )

    def _reject_decision(self, state: RunState, error: InvalidDecision) -> RunState:
        return self._emit(
            state.run_id,
            EventType.RUN_FAILED,
            {"reasons": [f"invalid_supervisor_decision:{error}"]},
            expected_version=state.version,
            idempotency_key=f"{state.run_id}:a{state.attempt}:invalid_decision",
        )

    def _research_until_audit(
        self,
        state: RunState,
        *,
        profile: ConcessionProfile,
        units: list[AdmissionUnit],
        as_of: str,
        official_only: bool,
        policy: SupervisorPolicy,
        budget: int,
        history: dict[str, RunEvent],
    ) -> RunState | None:
        """Execute one proposal at a time. Return None if another worker won this decision."""
        rid, attempt = state.run_id, state.attempt
        prefix = f"{rid}:a{attempt}:"
        visited: list[str] = []
        # Only recovery has prior research events for this attempt. Reuse accepted
        # decisions and completed reads, including a batch interrupted midway.
        recorded = {
            e.payload["offset"]: tuple(e.payload["targets"])
            for e in history.values()
            if e.event_type == EventType.INTENT_RECORDED and "targets" in e.payload
        }
        plans = {
            e.payload["offset"]: e.payload
            for e in history.values()
            if e.event_type == EventType.SUPERVISOR_DECIDED
        }
        previous: dict[str, Any] = {}
        last_recomputed = False
        while True:
            quant = state.quant_result
            assert quant is not None
            offset = len(visited)
            remaining = budget - offset
            if offset in plans or offset in recorded:
                if offset in plans:
                    previous = plans[offset]
                    if previous["action"] == "audit":
                        return state
                    targets = tuple(previous["targets"])
                    if recorded.get(offset, targets) != targets:
                        return self._reject_decision(state, InvalidDecision("saved_target_mismatch"))
                else:
                    targets = recorded[offset]
                if not targets or len(targets) > remaining:
                    return self._reject_decision(state, InvalidDecision("invalid_saved_budget"))
            else:
                selected = {choice.unit.unit_id for choice in quant.choices}
                candidates = tuple(
                    uid for uid in dict.fromkeys(quant.high_voi_unit_ids) if uid in selected and uid not in visited
                )
                observation = Observation(
                    allowed_actions=("research", "audit") if remaining and candidates else ("audit",),
                    remaining_budget=remaining,
                    candidates=candidates,
                    investigated=tuple(visited),
                    signals=candidate_signals(quant, candidates),
                    previous_candidates=tuple(previous.get("candidates", ())),
                    previous_plan=tuple(previous.get("remaining_plan", ())),
                    last_recomputed=last_recomputed,
                    last_target_removed=bool(visited) and visited[-1] not in selected,
                    critical_gaps=tuple(
                        sorted({g.unit_id for g in quant.evidence_gaps if g.severity == "P0" and not g.resolved})
                    ),
                )
                try:
                    decision = policy.decide(observation)
                    validate_decision(observation, decision)
                except InvalidDecision as exc:
                    return self._reject_decision(state, exc)
                plan = decision.plan
                if plan is not None:
                    # Persist the chosen step before dispatch. If a second worker won
                    # this offset, it owns that step, even if the two models disagreed.
                    mode = "llm" if plan.model_queue is not None else "deterministic"
                    if plan.fallback_reason:
                        mode = "fallback"
                    previous = {
                        "policy": policy.name,
                        "offset": offset,
                        "remaining_budget": remaining,
                        "quant_digest": quant.quant_digest,
                        "candidates": list(candidates),
                        "critical_gaps": list(observation.critical_gaps),
                        "last_recomputed": last_recomputed,
                        "action": decision.action,
                        "targets": list(decision.unit_ids),
                        "remaining_plan": list(plan.remaining_plan),
                        "model_queue": list(plan.model_queue) if plan.model_queue is not None else None,
                        "fallback_reason": plan.fallback_reason,
                    }
                    _, state, created = self.store.append_event(
                        rid,
                        EventType.SUPERVISOR_DECIDED,
                        previous,
                        actor="supervisor",
                        mode=mode,
                        expected_version=state.version,
                        idempotency_key=prefix + f"supervisor:{offset}",
                    )
                    if not created:
                        return None
                if decision.action == "audit":
                    return state
                targets = decision.unit_ids

            # Keep original event keys for the first (and only baseline) batch.
            suffix = f":{offset}" if offset else ""
            evidence_key = prefix + "evidence_batch" + suffix
            replan_key = prefix + "quant_recomputed_after_evidence" + suffix
            visited.extend(targets)
            last_recomputed = replan_key in history
            if last_recomputed:
                continue
            if evidence_key in history:
                cards = [EvidenceCard.model_validate(c) for c in history[evidence_key].payload["cards"]]
            else:
                cards = []
                seen = {c.card_id for c in state.evidence_cards}
                for unit_id in targets:
                    state, results = self._investigate(
                        state,
                        unit_id,
                        offset=offset,
                        targets=targets,
                        history=history,
                    )
                    for card in results:
                        if card.card_id not in seen:
                            cards.append(card)
                            seen.add(card.card_id)
                if cards:
                    state = self._emit(
                        rid,
                        EventType.EVIDENCE_RECORDED,
                        {"cards": [c.model_dump(mode="json") for c in cards]},
                        expected_version=state.version,
                        idempotency_key=evidence_key,
                    )
            if not any(c.status == "admitted" and c.effect_payload for c in cards):
                continue
            updated = self._evaluate_quant(
                profile=profile,
                units=units,
                admitted_evidence=[c for c in state.evidence_cards if c.status == "admitted"],
                as_of=as_of,
                allow_provisional=not official_only,
            )
            state = self._emit(
                rid,
                EventType.QUANT_COMPUTED,
                {"quant_result": updated.model_dump(mode="json")},
                expected_version=state.version,
                idempotency_key=replan_key,
            )
            last_recomputed = True
            if updated.admission_tier == "BLOCKED" or not updated.choices:
                return self._emit(
                    rid,
                    EventType.RUN_BLOCKED,
                    {"reasons": updated.blocked_reasons or ["blocked_after_evidence_constraints"]},
                    expected_version=state.version,
                    idempotency_key=prefix + "blocked_post_ev",
                )

    def _investigate(
        self,
        state: RunState,
        unit_id: str,
        *,
        offset: int,
        targets: tuple[str, ...],
        history: dict[str, RunEvent],
    ) -> tuple[RunState, list[EvidenceCard]]:
        rid, attempt = state.run_id, state.attempt
        ev_intent_id = f"intent_ev_{unit_id}_a{attempt}"
        prefix = f"{rid}:a{attempt}:{ev_intent_id}"
        completed = history.get(prefix + ":out")
        if completed is not None and "cards" in completed.payload:
            return state, [EvidenceCard.model_validate(c) for c in completed.payload["cards"]]
        state = self._emit(
            rid,
            EventType.INTENT_RECORDED,
            {
                "intent_id": ev_intent_id,
                "action": "evidence_subagent",
                "args_hash": _args_hash({"unit_id": unit_id}),
                "attempt": attempt,
                "offset": offset,
                "targets": list(targets),
            },
            expected_version=state.version,
            idempotency_key=prefix + ":rec",
            intent_id=ev_intent_id,
        )
        cards, trace, sub_mode = self.evidence_subagent.investigate_unit(state, unit_id)
        state = self._emit(
            rid,
            EventType.TOOL_BATCH_EXECUTED,
            {
                "agent": "EvidenceResearchSubagent",
                "unit_id": unit_id,
                "calls": trace["calls"],
                "parallel_batches": trace["parallel_batches"],
            },
            expected_version=state.version,
            idempotency_key=prefix + ":tools",
            mode=sub_mode,
        )
        state = self._emit(
            rid,
            EventType.OUTCOME_RECORDED,
            {"intent_id": ev_intent_id, "trace": trace, "cards": [c.model_dump(mode="json") for c in cards]},
            expected_version=state.version,
            idempotency_key=prefix + ":out",
            mode=sub_mode,
            intent_id=ev_intent_id,
        )
        return state, cards

    def _drive_pipeline(
        self,
        state: RunState,
        *,
        official_only: bool = False,
        require_evidence_resolution: bool = False,
        enable_autonomous_repair: bool = False,
        max_repair_rounds: int = 2,
    ) -> RunState:
        rid = state.run_id
        attempt = state.attempt
        assert state.profile is not None
        profile = self.province_adapter.normalize_profile(state.profile)

        # Bind choices to the run, including when resumed by a different API instance.
        events = self.store.load_events(rid)
        config = events[0].payload
        name = config.get("supervisor_policy", FixedBatchPolicy.name)
        policy = self.supervisor_policy if self.supervisor_policy.name == name else resolve_policy(
            name, model_client=self.model_client
        )
        budget = min(self.research_budget, config.get("research_budget", self.research_budget))
        require_evidence_resolution = require_evidence_resolution or config.get("require_evidence_resolution", False)
        official_only = official_only or config.get("official_only", False)
        if config.get("enable_autonomous_repair"):
            enable_autonomous_repair = True
            max_repair_rounds = config["max_repair_rounds"]
        history = {e.idempotency_key: e for e in events if e.idempotency_key.startswith(f"{rid}:a{attempt}:")}

        # Step 1: Check mandatory profile fields; suspend cleanly with wait_token if missing.
        missing: list[str] = []
        if not profile.subject_group:
            missing.append("subject_group")
        if profile.rank is None:
            missing.append("rank")
        if missing:
            wait_token = f"wt_{rid}_a{attempt}_profile"
            return self._emit(
                rid,
                EventType.WAIT_SUSPENDED,
                {
                    "pending_wait": PendingWait(
                        wait_token=wait_token,
                        wait_type="WAITING_USER_INPUT",
                        required_fields=missing,
                        prompt=f"请补充考生关键信息以继续定量评估：{', '.join(missing)}",
                    ).model_dump(mode="json")
                },
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:wait_profile",
                wait_token=wait_token,
            )

        as_of = profile.as_of or utc_now_iso()
        if profile.as_of is None:
            profile = profile.model_copy(update={"as_of": as_of})
            state = self._emit(
                rid,
                EventType.PROFILE_UPDATED,
                {"profile": profile.model_dump(mode="json")},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:inject_as_of",
            )

        # Step 2: Two-Phase Intent -> Quant Recall & Evaluation
        quant_intent_id = f"intent_quant_a{attempt}"
        state = self._emit(
            rid,
            EventType.INTENT_RECORDED,
            {
                "intent_id": quant_intent_id,
                "action": "quant_recall_and_evaluate",
                "args_hash": _args_hash({"rank": profile.rank, "subject": profile.subject_group, "as_of": as_of}),
                "attempt": attempt,
            },
            expected_version=state.version,
            idempotency_key=f"{rid}:a{attempt}:{quant_intent_id}:rec",
            intent_id=quant_intent_id,
        )

        units = self.province_adapter.recall_units(
            profile,
            as_of=as_of,
            allow_provisional=not official_only,
        )
        if f"{rid}:a{attempt}:quant_computed" not in history:
            admitted_cards = [c for c in state.evidence_cards if c.status == "admitted"]
            quant_res = self._evaluate_quant(
                profile=profile,
                units=units,
                admitted_evidence=admitted_cards,
                as_of=as_of,
                allow_provisional=not official_only,
            )

            state = self._emit(
                rid,
                EventType.OUTCOME_RECORDED,
                {
                    "intent_id": quant_intent_id,
                    "trace": {
                        "role": "QuantEngine",
                        "admission_tier": quant_res.admission_tier,
                        "recalled": quant_res.candidate_recall_count,
                        "selected": len(quant_res.choices),
                        "mode": "deterministic",
                    },
                },
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:{quant_intent_id}:out",
                intent_id=quant_intent_id,
            )
            state = self._emit(
                rid,
                EventType.QUANT_COMPUTED,
                {"quant_result": quant_res.model_dump(mode="json")},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:quant_computed",
            )

        # Recovery uses the last persisted ranking, including any subsequent replan.
        assert state.quant_result is not None
        quant_res = state.quant_result

        # Short-circuit immediately on Tier-1 hard block (zero wasted downstream calls!)
        adapter_prov = str(getattr(self.province_adapter, "province_name", "") or "").strip()
        if profile.province and adapter_prov and profile.province.strip() != adapter_prov:
            return self._emit(
                rid,
                EventType.RUN_BLOCKED,
                {"reasons": ["province_mismatch"]},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:blocked",
            )
        if quant_res.admission_tier == "BLOCKED" or not quant_res.choices:
            reasons = quant_res.blocked_reasons or ["no_eligible_candidates_after_hard_filter"]
            return self._emit(
                rid,
                EventType.RUN_BLOCKED,
                {"reasons": reasons},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:blocked",
            )

        # Step 3: supervisor proposes targets. Only the harness can spend budget or apply evidence.
        researched = self._research_until_audit(
            state, profile=profile, units=units, as_of=as_of, official_only=official_only,
            policy=policy, budget=budget, history=history,
        )
        if researched is None:
            return self.store.get_state(rid)
        state = researched
        if state.status in (RunStatus.BLOCKED, RunStatus.FAILED):
            return state
        assert state.quant_result is not None
        quant_res = state.quant_result
        unresolved_p0 = [g for g in quant_res.evidence_gaps if g.severity == "P0" and not g.resolved]
        if require_evidence_resolution and unresolved_p0:
            wait_token = f"wt_{rid}_a{attempt}_evidence"
            return self._emit(
                rid,
                EventType.WAIT_SUSPENDED,
                {
                    "pending_wait": PendingWait(
                        wait_token=wait_token,
                        wait_type="WAITING_EVIDENCE",
                        required_fields=["counselor_evidence"],
                        prompt=f"存在 {len(unresolved_p0)} 项 P0 关键证据缺口，请核验或补录后再生成交付表。",
                        target_unit_ids=sorted({g.unit_id for g in unresolved_p0}),
                    ).model_dump(mode="json")
                },
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:wait_evidence",
                wait_token=wait_token,
            )

        # Step 4: Independent PlanAuditor
        audit_report, audit_trace = self.plan_auditor.audit(state)
        state = self._emit(
            rid,
            EventType.PLAN_AUDITED,
            {"audit_report": audit_report.model_dump(mode="json"), "trace": audit_trace},
            expected_version=state.version,
            idempotency_key=f"{rid}:a{attempt}:plan_audited",
            mode=audit_report.mode,
        )
        if audit_report.verdict == "BLOCK":
            return self._emit(
                rid,
                EventType.RUN_BLOCKED,
                {"reasons": audit_report.blocking_issues},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:audit_blocked",
            )

        observation = Observation(
            allowed_actions=("repair", "report") if enable_autonomous_repair else ("report",),
            remaining_budget=0,
            warning_count=len(audit_report.warnings),
        )
        try:
            decision = policy.decide(observation)
            validate_decision(observation, decision)
        except InvalidDecision as exc:
            return self._reject_decision(state, exc)
        if decision.action == "repair":
            state, _ = self._run_autonomous_repair_cycle(
                state,
                max_repair_rounds=max_repair_rounds,
                official_only=official_only,
                require_evidence_resolution=require_evidence_resolution,
                preloaded_units=units,
            )
            if state.quant_result is not None:
                quant_res = state.quant_result

        # Step 5: Orchestrator Draft Commit + Grounding Verifier + ActionMask
        if "commit_final_plan" not in ActionMask.allowed_actions(state):
            raise DeliveryBlockedError("report_requires_audit")
        draft_text, orch_mode, orch_trace = self.orchestrator.compose_report(state)
        grounding_errors = ArtifactGroundingVerifier.verify(
            draft_text=draft_text,
            quant_result=quant_res,
            state=state,
        )
        if grounding_errors:
            return self._emit(
                rid,
                EventType.RUN_FAILED,
                {"reasons": grounding_errors},
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:grounding_failed",
            )

        state = self._emit(
            rid,
            EventType.DRAFT_COMMITTED,
            {"draft_report": draft_text, "trace": orch_trace, "supervisor_action": decision.action},
            expected_version=state.version,
            idempotency_key=f"{rid}:a{attempt}:draft_committed",
            mode=orch_mode,
        )

        # Step 6: Dual-mode delivery termination
        if profile.delivery_mode == "counselor_signoff":
            wait_token = f"wt_{rid}_a{attempt}_review"
            return self._emit(
                rid,
                EventType.WAIT_SUSPENDED,
                {
                    "pending_wait": PendingWait(
                        wait_token=wait_token,
                        wait_type="WAITING_REVIEW",
                        required_fields=["counselor_signoff"],
                        prompt="方案草稿与依赖清单已冻结，等待咨询师复核与签署。",
                    ).model_dump(mode="json")
                },
                expected_version=state.version,
                idempotency_key=f"{rid}:a{attempt}:wait_review",
                wait_token=wait_token,
            )

        return self._emit(
            rid,
            EventType.RUN_COMPLETED,
            {"delivery_mode": "self_service_draft"},
            expected_version=state.version,
            idempotency_key=f"{rid}:a{attempt}:completed_draft",
        )

    def resume(
        self,
        run_id: str,
        *,
        action: Literal["user_input", "counselor_evidence", "counselor_signoff"],
        expected_version: int,
        payload: dict[str, Any],
        wait_token: str | None = None,
        actor: str = "user",
        official_only: bool = False,
        enable_autonomous_repair: bool = False,
        max_repair_rounds: int = 2,
    ) -> RunState:
        """Accept a human response and continue under the original policy and evidence requirements."""
        state = self.store.get_state(run_id)
        if state.pending_wait is not None and wait_token is not None:
            if wait_token != state.pending_wait.wait_token:
                raise InvalidWaitTokenError(
                    f"wait_token mismatch: expected={state.pending_wait.wait_token} got={wait_token}"
                )

        if action == "counselor_signoff" and (
            "submit_counselor_signoff" not in ActionMask.allowed_actions(state)
            or not state.draft_report
            or state.manifest is None
            or state.audit_report is None
            or state.audit_report.verdict != "PASS"
        ):
            raise DeliveryBlockedError("cannot_signoff_before_review")

        resume_key = f"{run_id}:v{expected_version}:{action}:{wait_token or 'nowt'}"
        # Verify CAS before making modifications; store.append_event handles idempotent replay too!
        state = self._emit(
            run_id,
            EventType.HUMAN_RESUMED,
            {"action": action, "trace": {"role": "HumanResume", "action": action, "actor": actor}},
            expected_version=expected_version,
            idempotency_key=f"{resume_key}:resumed",
            actor=actor,
            wait_token=wait_token,
        )
        attempt = state.attempt

        if action == "user_input":
            patch = dict(payload)
            if "rank" in patch and patch["rank"] is not None:
                patch["rank"] = int(patch["rank"])
            if "score" in patch and patch["score"] is not None:
                patch["score"] = int(patch["score"])
            state = self._emit(
                run_id,
                EventType.PROFILE_UPDATED,
                {"patch": patch},
                expected_version=state.version,
                idempotency_key=f"{run_id}:a{attempt}:profile_patch",
                actor=actor,
            )
            return self._drive_pipeline(
                state,
                official_only=official_only,
                enable_autonomous_repair=enable_autonomous_repair,
                max_repair_rounds=max_repair_rounds,
            )

        if action == "counselor_evidence":
            raw_cards = payload.get("cards") if "cards" in payload else [payload]
            cards = [EvidenceCard.model_validate(c) for c in raw_cards]
            state = self._emit(
                run_id,
                EventType.EVIDENCE_RECORDED,
                {"cards": [c.model_dump(mode="json") for c in cards]},
                expected_version=state.version,
                idempotency_key=f"{run_id}:a{attempt}:counselor_ev",
                actor=actor,
            )
            return self._drive_pipeline(
                state,
                official_only=official_only,
                enable_autonomous_repair=enable_autonomous_repair,
                max_repair_rounds=max_repair_rounds,
            )

        if action == "counselor_signoff":
            if state.manifest is None:
                raise DeliveryBlockedError("cannot_signoff_without_manifest")
            decision = str(payload.get("decision", "approved"))
            note = str(payload.get("note", ""))
            signoff = SignoffRecord(
                signoff_id=f"so_{uuid.uuid4().hex[:10]}",
                counselor_id=actor,
                decision=decision,  # type: ignore[arg-type]
                note=note,
                manifest_hash=state.manifest.manifest_hash,
                manifest=state.manifest,
                signed_at=utc_now_iso(),
                valid=(decision == "approved"),
            )
            return self._emit(
                run_id,
                EventType.COUNSELOR_SIGNOFF,
                {"signoff": signoff.model_dump(mode="json")},
                expected_version=state.version,
                idempotency_key=f"{run_id}:a{attempt}:signoff:{state.manifest.manifest_hash[:12]}",
                actor=actor,
            )

        raise ValueError(f"Unsupported resume action: {action}")

    def _select_stress_targets(
        self,
        choices: list[RankedChoice],
        warned_unit_ids: set[str],
        *,
        run_id: str,
        attempt: int,
    ) -> MarketShockEvent:
        scored: list[tuple[int, int, float, int, str, bool]] = []
        for ch in choices:
            u = ch.unit
            crit = 0
            rebound = False
            if u.lineage_status in ("regime_break", "new_or_unknown"):
                crit += 3
                rebound = True
            if u.plan_diff is not None and abs(u.plan_diff.plan_change_rate) >= 0.20:
                crit += 2
            if 0 < u.plan_quota <= 8:
                crit += 2
            arb_reb = float(ch.arbitrage.rebound_risk) if ch.arbitrage is not None else 0.0
            if arb_reb >= 0.40:
                crit += 2
                rebound = True
            if ch.intra_unit.excluded_seat_exposure > 0:
                crit += 2
            if u.unit_id in warned_unit_ids:
                crit += 3
            valid_cutoffs = sorted(
                [
                    (int(h["year"]), int(h.get("min_rank") if h.get("min_rank") is not None else h.get("rank")))
                    for h in u.historical_cutoffs
                    if (h.get("min_rank") is not None or h.get("rank") is not None)
                    and int(h.get("min_rank") if h.get("min_rank") is not None else h.get("rank")) > 0
                ],
                key=lambda x: x[0],
            )
            if len(valid_cutoffs) >= 2:
                prior_med = float(statistics.median([rk for _, rk in valid_cutoffs[:-1]]))
                latest_rk = float(valid_cutoffs[-1][1])
                if prior_med > 0 and (latest_rk - prior_med) / prior_med >= 0.15:
                    crit += 2
                    rebound = True
            if (u.tuition_annual or 0) >= 35000 or (
                (u.is_remote_campus or u.is_sino_foreign) and (u.tuition_annual or 0) >= 15000
            ):
                crit += 1

            safe_bonus = 1 if ch.strategy_band == "SAFE" else 0
            scored.append((crit, safe_bonus, arb_reb, -ch.order_index, u.unit_id, rebound))

        scored.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
        top_three = scored[:3]
        target_uids = [item[4] for item in top_three]
        any_rebound = any(item[5] for item in top_three if item[0] > 0)
        shock_type: Literal["rebound_squeeze", "crowding_surge"] = (
            "rebound_squeeze" if any_rebound else "crowding_surge"
        )
        return MarketShockEvent(
            event_id=f"auto_stress_{run_id}_a{attempt}",
            shock_type=shock_type,
            title="自主对抗拥挤踩踏压测",
            description="针对关键或高敏志愿单元执行轻量级平行志愿集中撮合压力测试",
            target_unit_ids=target_uids,
            intensity=0.75,
        )

    def _compute_slate_metrics(
        self,
        quant_res: QuantSlateResult,
        sim_res: MarketSimulationResult | None,
        base_lambda: float,
    ) -> dict[str, float]:
        pm = quant_res.portfolio_metrics
        quant_slip = float(pm.slip_risk_rate) if pm is not None else 1.0
        cvar = float(pm.cvar_90_downside_loss) if pm is not None else 1.0
        exp_u = sum(c.marginal_first_hit_prob * c.robust_utility for c in quant_res.choices)
        raw_rob_obj = float(pm.robust_portfolio_objective) if pm is not None else (exp_u - base_lambda * cvar)
        comp_rob_obj = exp_u - base_lambda * cvar
        shocked_slip = (
            float(sim_res.slate_impact.shocked_slip_risk_rate) if sim_res is not None else quant_slip
        )
        eff_slip = max(quant_slip, shocked_slip) if sim_res is not None else quant_slip
        return {
            "slip_risk_rate": round(quant_slip, 4),
            "shocked_slip_risk_rate": round(shocked_slip, 4),
            "effective_slip_risk": round(eff_slip, 4),
            "cvar_90_downside_loss": round(cvar, 4),
            "expected_utility": round(exp_u, 4),
            "robust_portfolio_objective": round(raw_rob_obj, 4),
            "comparable_robust_objective": round(comp_rob_obj, 4),
        }

    def _evaluate_triggers(
        self,
        quant_res: QuantSlateResult,
        audit_report: AuditReport,
        sim_res: MarketSimulationResult | None,
    ) -> dict[str, Any]:
        slate_uids = {c.unit.unit_id for c in quant_res.choices}
        safe_uids = {c.unit.unit_id for c in quant_res.choices if c.strategy_band == "SAFE"}
        prefix_failed = any(
            d.dimension == "prefix_truncation" and not d.passed for d in audit_report.dimensions
        )
        warned_uids: list[str] = []
        for ch in quant_res.choices:
            uid = ch.unit.unit_id
            if any(uid in w for w in audit_report.warnings):
                warned_uids.append(uid)

        pm = quant_res.portfolio_metrics
        sector_warn = bool(pm is not None and (pm.sector_concentration_warning or "").strip())
        quant_slip = float(pm.slip_risk_rate) if pm is not None else 0.0
        sim_base_slip = float(sim_res.slate_impact.baseline_slip_risk_rate) if sim_res is not None else 0.0
        sim_shocked_slip = float(sim_res.slate_impact.shocked_slip_risk_rate) if sim_res is not None else 0.0
        sim_slip_delta = float(sim_res.slate_impact.slip_risk_delta) if sim_res is not None else 0.0

        vulnerable_safe_uids: list[str] = []
        if sim_res is not None:
            for d in sim_res.unit_deltas:
                if d.in_user_slate and d.unit_id in safe_uids:
                    if d.prob_delta <= -0.15 or d.cutoff_rank_shift <= -1500:
                        vulnerable_safe_uids.append(d.unit_id)

        reasons: list[str] = []
        if prefix_failed:
            reasons.append("prefix_truncation_failed")
        if warned_uids:
            reasons.append("auditor_unit_warning")
        if sector_warn:
            reasons.append("sector_concentration_warning")
        if quant_slip >= 0.15 or sim_base_slip >= 0.15:
            reasons.append("slip_risk_rate_high")
        if sim_res is not None and sim_shocked_slip >= 0.20:
            reasons.append("shocked_slip_risk_rate_high")
        if sim_res is not None and sim_slip_delta >= 0.08:
            reasons.append("slip_risk_delta_high")
        if vulnerable_safe_uids:
            reasons.append("safe_anchor_vulnerable")

        critical_slate_uids = [
            c.unit.unit_id
            for c in quant_res.choices
            if (
                c.unit.lineage_status in ("regime_break", "new_or_unknown")
                or (0 < c.unit.plan_quota <= 8)
                or c.intra_unit.excluded_seat_exposure > 0
                or (c.unit.plan_diff is not None and abs(c.unit.plan_diff.plan_change_rate) >= 0.20)
            )
        ]
        drop_candidates: list[str] = []
        for uid in (
            vulnerable_safe_uids
            + warned_uids
            + ([sim_res.slate_impact.most_vulnerable_unit_id] if sim_res and sim_res.slate_impact.most_vulnerable_unit_id else [])
            + critical_slate_uids
        ):
            if uid in slate_uids and uid not in drop_candidates:
                drop_candidates.append(uid)

        return {
            "triggered": len(reasons) > 0,
            "reasons": reasons,
            "prefix_failed": prefix_failed,
            "warned_uids": warned_uids,
            "sector_warn": sector_warn,
            "vulnerable_safe_uids": vulnerable_safe_uids,
            "drop_candidates": drop_candidates,
        }

    def _run_autonomous_repair_cycle(
        self,
        state: RunState,
        *,
        max_repair_rounds: int = 2,
        official_only: bool = False,
        require_evidence_resolution: bool = False,
        preloaded_units: list[AdmissionUnit] | None = None,
    ) -> tuple[RunState, bool]:
        if (
            state.profile is None
            or state.quant_result is None
            or not state.quant_result.choices
            or state.quant_result.admission_tier == "BLOCKED"
        ):
            return state, False

        profile = self.province_adapter.normalize_profile(state.profile)
        if profile.rank is None:
            return state, False

        rid = state.run_id
        attempt = state.attempt
        prior_cycles = sum(
            1
            for t in state.agent_traces
            if isinstance(t, dict)
            and t.get("role") == "AutonomousRepairStress"
            and t.get("attempt") == attempt
        )
        cycle_num = prior_cycles + 1
        cycle_prefix = f"{rid}:a{attempt}" if prior_cycles == 0 else f"{rid}:a{attempt}:c{cycle_num}"

        as_of = state.quant_result.as_of or profile.as_of or utc_now_iso()
        units = (
            list(preloaded_units)
            if preloaded_units is not None
            else self.province_adapter.recall_units(profile, as_of=as_of, allow_provisional=not official_only)
        )
        if not units:
            units = [c.unit for c in state.quant_result.choices]
        admitted_cards = [c for c in state.evidence_cards if c.status == "admitted"]

        if state.audit_report is None:
            init_audit, init_audit_trace = self.plan_auditor.audit(state)
            state = self._emit(
                rid,
                EventType.PLAN_AUDITED,
                {"audit_report": init_audit.model_dump(mode="json"), "trace": init_audit_trace},
                expected_version=state.version,
                idempotency_key=f"{cycle_prefix}:pre_audit",
                mode=init_audit.mode,
            )
            if init_audit.verdict == "BLOCK":
                return state, False

        assert state.audit_report is not None
        init_warned = {
            c.unit.unit_id
            for c in state.quant_result.choices
            if any(c.unit.unit_id in w for w in state.audit_report.warnings)
        }

        # Step A: Lightweight deterministic adversarial stress test
        shock_event = self._select_stress_targets(
            state.quant_result.choices,
            init_warned,
            run_id=rid,
            attempt=attempt,
        )
        sim_res = self._run_clearinghouse_stress(
            run_id=rid,
            user_rank=profile.rank,
            choices=state.quant_result.choices,
            competing_units=units,
            event=shock_event,
        )
        if sim_res is not None:
            stress_summary = {
                "baseline_slip_risk": sim_res.slate_impact.baseline_slip_risk_rate,
                "shocked_slip_risk": sim_res.slate_impact.shocked_slip_risk_rate,
                "slip_risk_delta": sim_res.slate_impact.slip_risk_delta,
                "most_vulnerable_unit_id": sim_res.slate_impact.most_vulnerable_unit_id,
                "most_vulnerable_label": sim_res.slate_impact.most_vulnerable_label,
                "shock_type": sim_res.event.shock_type,
                "critical_trigger_count": sim_res.slate_impact.critical_trigger_count,
            }
            stress_trace = {
                "role": "AutonomousRepairStress",
                "attempt": attempt,
                "cycle": cycle_num,
                "simulation_id": sim_res.simulation_id,
                "shock_type": sim_res.event.shock_type,
                "target_unit_ids": list(sim_res.event.target_unit_ids),
                "elapsed_ms": sim_res.elapsed_ms,
                "mode": "deterministic",
            }
            state = self._emit(
                rid,
                EventType.AUTONOMOUS_STRESS_TESTED,
                {"summary": stress_summary, "trace": stress_trace},
                expected_version=state.version,
                idempotency_key=f"{cycle_prefix}:stress",
            )

        # Step B: Evaluate deterministic triggers
        trig = self._evaluate_triggers(state.quant_result, state.audit_report, sim_res)
        if not trig["triggered"]:
            return state, False

        # Infer baseline risk_aversion_lambda for comparable robust objective across candidates
        base_pm = state.quant_result.portfolio_metrics
        if hasattr(self.quant_engine, "risk_aversion_lambda"):
            base_lambda = float(getattr(self.quant_engine, "risk_aversion_lambda"))
        elif base_pm is not None and base_pm.cvar_90_downside_loss > 1e-4:
            init_exp_u = sum(c.marginal_first_hit_prob * c.robust_utility for c in state.quant_result.choices)
            base_lambda = max(0.0, (init_exp_u - base_pm.robust_portfolio_objective) / base_pm.cvar_90_downside_loss)
        else:
            base_lambda = 0.35

        # Step C: Bounded Critique-Repair-Verify loop
        active_excluded: list[str] = []
        active_min_safe: int | None = None
        active_max_sector: int | None = None
        active_lambda: float | None = None
        repaired_any = False

        max_choices = profile.max_choices
        current_sim = sim_res

        for r_idx in range(1, max(1, max_repair_rounds) + 1):
            assert state.quant_result is not None and state.audit_report is not None
            base_q = state.quant_result
            base_audit = state.audit_report
            trig = self._evaluate_triggers(base_q, base_audit, current_sim)
            if not trig["triggered"]:
                break

            base_metrics = self._compute_slate_metrics(base_q, current_sim, base_lambda)
            base_choices = base_q.choices
            base_slate_uids = {c.unit.unit_id for c in base_choices}

            candidates: list[dict[str, Any]] = []

            # Candidate 1: exclude_vulnerable_unit
            drop_uid = next(
                (uid for uid in trig["drop_candidates"] if uid not in active_excluded),
                None,
            )
            if drop_uid is not None and len(base_choices) >= 4:
                new_excluded = active_excluded + [drop_uid]
                has_alternative = any(
                    u.unit_id not in base_slate_uids and u.unit_id not in new_excluded
                    for u in units
                )
                if has_alternative:
                    candidates.append(
                        {
                            "cand_id": "exclude_vulnerable_unit",
                            "rationale": f"剔除高风险或预警志愿单元 {drop_uid} 并替换为替代备选单元",
                            "params": {
                                "excluded_unit_ids": new_excluded,
                                "min_safe_anchors": active_min_safe,
                                "max_per_sector": active_max_sector,
                                "risk_aversion_lambda": active_lambda,
                            },
                        }
                    )

            # Candidate 2: add_clean_safe_anchor
            target_safe = min(max(3, max_choices // 4 + 1), max_choices)
            if active_min_safe is None or active_min_safe < target_safe:
                candidates.append(
                    {
                        "cand_id": "add_clean_safe_anchor",
                        "rationale": f"增配纯净保底锚点至不少于 {target_safe} 席以降低尾部滑档风险",
                        "params": {
                            "excluded_unit_ids": list(active_excluded),
                            "min_safe_anchors": target_safe,
                            "max_per_sector": active_max_sector,
                            "risk_aversion_lambda": active_lambda,
                        },
                    }
                )

            # Candidate 3: diversify_sector
            target_sec_cap = max(
                2,
                (max_choices + 1) // 2 if max_choices <= 12 else max(4, int(max_choices * 0.40)),
            )
            if active_max_sector is None or active_max_sector > target_sec_cap:
                candidates.append(
                    {
                        "cand_id": "diversify_sector",
                        "rationale": f"限制单学科板块上限为 {target_sec_cap} 席以分散同向拥挤波动",
                        "params": {
                            "excluded_unit_ids": list(active_excluded),
                            "min_safe_anchors": active_min_safe,
                            "max_per_sector": target_sec_cap,
                            "risk_aversion_lambda": active_lambda,
                        },
                    }
                )

            # Candidate 4: tighten_risk_aversion
            if active_lambda is None or active_lambda < 0.65:
                candidates.append(
                    {
                        "cand_id": "tighten_risk_aversion",
                        "rationale": "将组合尾部风险厌恶系数提升至 0.65 以强化尾部防滑档约束",
                        "params": {
                            "excluded_unit_ids": list(active_excluded),
                            "min_safe_anchors": active_min_safe,
                            "max_per_sector": active_max_sector,
                            "risk_aversion_lambda": 0.65,
                        },
                    }
                )

            if not candidates:
                break

            accepted_results: list[dict[str, Any]] = []
            for cand in candidates:
                cand_id = str(cand["cand_id"])
                c_params = cand["params"]
                prop_id = (
                    f"rep_a{attempt}_r{r_idx}_{cand_id}"
                    if prior_cycles == 0
                    else f"rep_a{attempt}_c{cycle_num}_r{r_idx}_{cand_id}"
                )
                prop_record = RepairAttemptRecord(
                    proposal_id=prop_id,
                    repair_round=r_idx,
                    strategy=cand_id,
                    rationale=str(cand["rationale"]),
                    params={k: v for k, v in c_params.items() if v is not None and v != []},
                    before_metrics=base_metrics,
                    after_metrics={},
                    accepted=False,
                    committed=False,
                )
                state = self._emit(
                    rid,
                    EventType.REPAIR_PROPOSED,
                    {"proposal": prop_record.model_dump(mode="json")},
                    expected_version=state.version,
                    idempotency_key=f"{cycle_prefix}:r{r_idx}:{cand_id}:prop",
                )

                cand_q = self._evaluate_quant(
                    profile=profile,
                    units=units,
                    admitted_evidence=admitted_cards,
                    as_of=as_of,
                    allow_provisional=not official_only,
                    excluded_unit_ids=c_params["excluded_unit_ids"] or None,
                    min_safe_anchors=c_params["min_safe_anchors"],
                    max_per_sector=c_params["max_per_sector"],
                    risk_aversion_lambda=c_params["risk_aversion_lambda"],
                )
                temp_state = state.model_copy(deep=True)
                temp_state.quant_result = cand_q
                temp_state.draft_report = ""
                cand_audit, _ = self.plan_auditor.audit(temp_state)

                cand_sim: MarketSimulationResult | None = None
                if self.clearinghouse is not None and cand_q.choices:
                    cand_crit_uids = [
                        c.unit.unit_id
                        for c in cand_q.choices
                        if (
                            c.unit.lineage_status in ("regime_break", "new_or_unknown")
                            or (0 < c.unit.plan_quota <= 8)
                            or c.intra_unit.excluded_seat_exposure > 0
                            or (c.unit.plan_diff is not None and abs(c.unit.plan_diff.plan_change_rate) >= 0.20)
                        )
                    ]
                    merged_targets = list(shock_event.target_unit_ids)
                    for cuid in cand_crit_uids:
                        if cuid not in merged_targets:
                            merged_targets.append(cuid)
                    cand_event = shock_event.model_copy(update={"target_unit_ids": merged_targets})
                    cand_sim = self._run_clearinghouse_stress(
                        run_id=rid,
                        user_rank=profile.rank,
                        choices=cand_q.choices,
                        competing_units=units,
                        event=cand_event,
                    )

                cand_metrics = self._compute_slate_metrics(cand_q, cand_sim, base_lambda)

                # 3-Gate Strict Pareto Acceptance
                concession_ok = all(
                    d.passed
                    for d in cand_audit.dimensions
                    if d.dimension in ("concession_boundary", "adjustment_floor")
                )
                gate1_ok = (
                    cand_q.admission_tier != "BLOCKED"
                    and len(cand_q.choices) >= min(len(base_choices), 3)
                    and not (require_evidence_resolution and any(
                        gap.severity == "P0" and not gap.resolved for gap in cand_q.evidence_gaps
                    ))
                    and cand_audit.verdict == "PASS"
                    and concession_ok
                )

                base_slip = base_metrics["effective_slip_risk"]
                cand_slip = cand_metrics["effective_slip_risk"]
                base_quant_slip = base_metrics["slip_risk_rate"]
                cand_quant_slip = cand_metrics["slip_risk_rate"]
                base_shock_slip = base_metrics["shocked_slip_risk_rate"]
                cand_shock_slip = cand_metrics["shocked_slip_risk_rate"]
                base_cvar = base_metrics["cvar_90_downside_loss"]
                cand_cvar = cand_metrics["cvar_90_downside_loss"]

                cand_prefix_ok = all(
                    d.passed for d in cand_audit.dimensions if d.dimension == "prefix_truncation"
                )
                cand_slate_uids = {c.unit.unit_id for c in cand_q.choices}
                cand_warned_uids = [
                    uid for uid in cand_slate_uids if any(uid in w for w in cand_audit.warnings)
                ]
                fixed_structural = (trig["prefix_failed"] and cand_prefix_ok) or (
                    len(cand_warned_uids) < len(trig["warned_uids"])
                )
                # Clearinghouse uses CRN (exact 1e-6); QuantEngine hashes unit_ids into 10k Student-t seed (~0.0015 jitter below 0.3%).
                structural_quant_tol = 0.0015 if (base_quant_slip <= 0.003 and cand_quant_slip <= 0.003) else 1e-6
                structural_no_slip_rise = (cand_shock_slip <= base_shock_slip + 1e-6) and (
                    cand_quant_slip <= base_quant_slip + structural_quant_tol
                )

                gate2_ok = (
                    (cand_slip <= base_slip - 0.02)
                    or (cand_cvar <= base_cvar - 0.015 and cand_slip <= base_slip + 1e-6)
                    or (fixed_structural and structural_no_slip_rise)
                )

                base_exp_u = base_metrics["expected_utility"]
                cand_exp_u = cand_metrics["expected_utility"]
                base_rob_obj = base_metrics["comparable_robust_objective"]
                cand_rob_obj = cand_metrics["comparable_robust_objective"]
                gate3_ok = (cand_exp_u >= base_exp_u - 0.03) and (cand_rob_obj >= base_rob_obj - 0.01)

                accepted = gate1_ok and gate2_ok and gate3_ok
                rejection_reason: str | None = None
                if not gate1_ok:
                    rejection_reason = "hard_invariant_failed"
                elif not gate2_ok:
                    rejection_reason = "insufficient_risk_reduction"
                elif not gate3_ok:
                    rejection_reason = "pareto_utility_floor_violated"

                state = self._emit(
                    rid,
                    EventType.REPAIR_VERIFIED,
                    {
                        "proposal_id": prop_id,
                        "after_metrics": cand_metrics,
                        "accepted": accepted,
                        "rejection_reason": rejection_reason,
                    },
                    expected_version=state.version,
                    idempotency_key=f"{cycle_prefix}:r{r_idx}:{cand_id}:ver",
                )
                if accepted:
                    accepted_results.append(
                        {
                            "cand_id": cand_id,
                            "proposal_id": prop_id,
                            "params": c_params,
                            "quant_res": cand_q,
                            "sim_res": cand_sim,
                            "metrics": cand_metrics,
                            "cand_slip": cand_slip,
                            "cand_rob_obj": cand_rob_obj,
                            "cand_cvar": cand_cvar,
                        }
                    )

            if not accepted_results:
                break

            best = min(
                accepted_results,
                key=lambda x: (x["cand_slip"], -x["cand_rob_obj"], x["cand_cvar"]),
            )
            best_cand_id = str(best["cand_id"])
            best_pid = str(best["proposal_id"])
            best_q: QuantSlateResult = best["quant_res"]
            best_metrics: dict[str, float] = best["metrics"]

            state = self._emit(
                rid,
                EventType.REPAIR_COMMITTED,
                {
                    "proposal_id": best_pid,
                    "quant_result": best_q.model_dump(mode="json"),
                    "trace": {
                        "role": "AutonomousRepair",
                        "round": r_idx,
                        "strategy": best_cand_id,
                        "proposal_id": best_pid,
                        "before_slip": base_metrics["effective_slip_risk"],
                        "after_slip": best_metrics["effective_slip_risk"],
                        "mode": "deterministic",
                    },
                },
                expected_version=state.version,
                idempotency_key=f"{cycle_prefix}:r{r_idx}:{best_cand_id}:commit",
            )
            repaired_any = True

            new_audit, new_audit_trace = self.plan_auditor.audit(state)
            state = self._emit(
                rid,
                EventType.PLAN_AUDITED,
                {"audit_report": new_audit.model_dump(mode="json"), "trace": new_audit_trace},
                expected_version=state.version,
                idempotency_key=f"{cycle_prefix}:r{r_idx}:aud",
                mode=new_audit.mode,
            )

            best_params = best["params"]
            active_excluded = list(best_params["excluded_unit_ids"])
            active_min_safe = best_params["min_safe_anchors"]
            active_max_sector = best_params["max_per_sector"]
            active_lambda = best_params["risk_aversion_lambda"]
            current_sim = best["sim_res"]

            post_trig = self._evaluate_triggers(best_q, new_audit, current_sim)
            if not post_trig["triggered"]:
                break

        return state, repaired_any

    def run_autonomous_repair(
        self,
        run_id: str,
        *,
        max_repair_rounds: int = 2,
        official_only: bool = False,
    ) -> tuple[RunState, bool]:
        """Evaluate bounded repairs subject to the run's original constraints."""
        state = self.store.get_state(run_id)
        if (
            state.profile is None
            or state.quant_result is None
            or not state.quant_result.choices
            or state.quant_result.admission_tier == "BLOCKED"
            or state.status
            in (
                RunStatus.BLOCKED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.WAITING_USER_INPUT,
                RunStatus.WAITING_EVIDENCE,
            )
        ):
            return state, False

        rid = state.run_id
        attempt = state.attempt
        prior_cycles = sum(
            1
            for t in state.agent_traces
            if isinstance(t, dict)
            and t.get("role") == "AutonomousRepairStress"
            and t.get("attempt") == attempt
        )
        cycle_prefix = f"{rid}:a{attempt}" if prior_cycles == 0 else f"{rid}:a{attempt}:c{prior_cycles + 1}"

        config = self.store.load_events(run_id)[0].payload
        state, repaired = self._run_autonomous_repair_cycle(
            state,
            max_repair_rounds=max_repair_rounds,
            official_only=official_only or config.get("official_only", False),
            require_evidence_resolution=config.get("require_evidence_resolution", False),
        )
        if repaired and state.quant_result is not None and state.status in (
            RunStatus.WAITING_REVIEW,
            RunStatus.COMPLETED_DRAFT,
            RunStatus.COMPLETED_SIGNED,
        ):
            if "commit_final_plan" not in ActionMask.allowed_actions(state):
                raise DeliveryBlockedError("report_requires_audit")
            draft_text, orch_mode, orch_trace = self.orchestrator.compose_report(state)
            grounding_errors = ArtifactGroundingVerifier.verify(
                draft_text=draft_text,
                quant_result=state.quant_result,
                state=state,
            )
            if grounding_errors:
                failed_state = self._emit(
                    rid,
                    EventType.RUN_FAILED,
                    {"reasons": grounding_errors},
                    expected_version=state.version,
                    idempotency_key=f"{cycle_prefix}:post_repair_grounding_failed",
                )
                return failed_state, False

            state = self._emit(
                rid,
                EventType.DRAFT_COMMITTED,
                {"draft_report": draft_text, "trace": orch_trace},
                expected_version=state.version,
                idempotency_key=f"{cycle_prefix}:post_repair_draft",
                mode=orch_mode,
            )
            if (
                state.profile is not None
                and state.profile.delivery_mode == "counselor_signoff"
                and state.pending_wait is None
            ):
                wait_token = f"wt_{rid}_a{attempt}_review_r{prior_cycles + 1}"
                state = self._emit(
                    rid,
                    EventType.WAIT_SUSPENDED,
                    {
                        "pending_wait": PendingWait(
                            wait_token=wait_token,
                            wait_type="WAITING_REVIEW",
                            required_fields=["counselor_signoff"],
                            prompt="自主攻防修复已更新志愿方案并使原签署失效，请咨询师重新复核与签署。",
                        ).model_dump(mode="json")
                    },
                    expected_version=state.version,
                    idempotency_key=f"{cycle_prefix}:wait_review_post_repair",
                    wait_token=wait_token,
                )
        return state, repaired

    def replay(self, run_id: str) -> ReplayResult:
        """Verify recorded events without rerunning the supervisor, tools or models."""
        return verify_replay(self.store, run_id)

    def recover_unsettled_intents(self, run_id: str, *, official_only: bool = False) -> RunState:
        """Resume in-flight reads, including a crash between evidence commit and requantization."""
        state = self.store.get_state(run_id)
        if not state.pending_intents:
            if state.status != RunStatus.RUNNING:
                return state
            last = self.store.load_events(run_id)[-1]
            if last.event_type not in (
                EventType.QUANT_COMPUTED, EventType.EVIDENCE_RECORDED, EventType.OUTCOME_RECORDED,
                EventType.SUPERVISOR_DECIDED,
            ):
                return state
        return self._drive_pipeline(state, official_only=official_only)

    def export_deliverable(self, run_id: str) -> dict[str, Any]:
        """Export only the draft or signed artifact authorized by the current state."""
        state = self.store.get_state(run_id)
        allowed = ActionMask.allowed_actions(state)
        if "export_deliverable" not in allowed:
            reasons: list[str] = []
            if state.status == RunStatus.BLOCKED:
                reasons.append("run_is_blocked")
            elif state.requires_resignoff:
                reasons.append("signoff_invalidated_requires_resignoff")
            elif state.profile and state.profile.delivery_mode == "counselor_signoff" and state.status != RunStatus.COMPLETED_SIGNED:
                reasons.append("counselor_signoff_required")
            else:
                reasons.append(f"export_not_allowed_in_status:{state.status.value}")
            raise DeliveryBlockedError(", ".join(reasons))

        watermark = (
            "SELF_SERVICE_DRAFT_PROVISIONAL"
            if state.profile and state.profile.delivery_mode == "self_service_draft"
            else "COUNSELOR_SIGNED_OFFICIAL_MANIFEST"
        )
        return {
            "allowed": True,
            "run_id": run_id,
            "status": state.status.value,
            "watermark": watermark,
            "manifest": state.manifest.model_dump(mode="json") if state.manifest else None,
            "signoff": state.signoff.model_dump(mode="json") if state.signoff else None,
            "markdown_report": state.draft_report,
            "quant_digest": state.quant_result.quant_digest if state.quant_result else None,
            "replay_hash": state.state_hash,
        }
