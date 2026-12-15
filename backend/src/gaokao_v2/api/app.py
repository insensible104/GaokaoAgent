"""Unified FastAPI service exposing GaokaoAgent v2 runs, SSE, replay, signoff, Deep Research, and SPA."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any, Literal, get_args

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from gaokao_v2.core.agents import ActionMask
from gaokao_v2.core.deep_research import DeepResearchEngine
from gaokao_v2.core.event_store import EventStore, RunNotFoundError, VersionConflictError
from gaokao_v2.core.harness import AgentHarness, DeliveryBlockedError, InvalidWaitTokenError
from gaokao_v2.core.model_client import OpenAICompatibleModelClient, load_env_files
from gaokao_v2.core.protocols import ProvinceAdapter, SearchClient
from gaokao_v2.core.schemas import (
    ConcessionProfile,
    MarketShockEvent,
    MarketSimulationResult,
    RunStatus,
    WhatIfPatch,
)
from gaokao_v2.core.supervisor import PolicyName, resolve_policy
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.market_clearinghouse import LocalMarketClearinghouse
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.domains.gaokao.vision_intake import extract_vision_document
from gaokao_v2.domains.gaokao.what_if import run_what_if
from gaokao_v2.domains.gaokao.web_research import (
    DEFAULT_CHARTER_KEYWORDS,
    MARKETING_EXCLUDE_DOMAINS,
    OFFICIAL_HARD_DOMAINS,
    HybridEvidenceConnector,
    TavilyWebSearchClient,
    build_gaokao_perspective_queries,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


class CreateRunRequest(BaseModel):
    """Create one run with a named built-in policy. Fixed-batch V2 remains the default."""

    model_config = ConfigDict(extra="forbid")

    profile: ConcessionProfile
    official_only: bool = False
    require_evidence_resolution: bool = False
    enable_web_search: bool = False
    supervisor_policy: PolicyName = "v2_fixed"
    enable_autonomous_repair: bool = False
    run_id: str | None = None


class AutonomousRepairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_repair_rounds: int = Field(default=2, ge=1, le=3)


class WhatIfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str | None = Field(default=None, max_length=400)
    patch: WhatIfPatch | None = None
    use_llm: bool = True
    reasoning_mode: Literal["fast", "deep"] = "fast"


class ResumeRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["user_input", "counselor_evidence", "counselor_signoff"]
    expected_version: int = Field(ge=0)
    payload: dict[str, Any] = Field(default_factory=dict)
    wait_token: str | None = None
    actor: str = "user"
    official_only: bool = False


class DeepResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=2, max_length=400)
    institution_name: str | None = None
    major_name: str | None = None
    target_year: int = 2026
    max_rounds: int = Field(default=2, ge=1, le=3)
    force_refresh: bool = False
    reasoning_mode: Literal["fast", "deep"] = "fast"


class UnitResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_rounds: int = Field(default=2, ge=1, le=3)
    attach_to_run: bool = True
    force_refresh: bool = False
    reasoning_mode: Literal["fast", "deep"] = "fast"


class StressTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    macro_rho: float = Field(default=0.40, ge=0.0, le=0.80)
    sector_rho: float = Field(default=0.30, ge=0.0, le=0.60)
    risk_aversion_lambda: float = Field(default=0.35, ge=0.0, le=1.5)


class MarketSimRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shock_type: Literal[
        "crowding_surge",
        "plan_quota_shock",
        "sector_rotation",
        "deadline_panic",
        "rebound_squeeze",
        "custom",
    ] = "crowding_surge"
    title: str = Field(min_length=2, max_length=160)
    description: str = Field(default="", max_length=600)
    target_unit_ids: list[str] = Field(default_factory=list)
    target_sector: str | None = None
    intensity: float = Field(default=0.60, ge=0.0, le=1.0)
    quota_delta_pct: float = Field(default=0.0, ge=-0.6, le=1.0)
    n_applicants: int = Field(default=4000, ge=500, le=12000)
    n_rounds: int = Field(default=12, ge=3, le=30)
    n_timesteps: int = Field(default=5, ge=1, le=10)
    equilibrium_damping: float = Field(default=0.45, ge=0.1, le=0.9)
    enable_deadline_panic: bool = True
    only_critical_triggers: bool = False
    use_llm_personas: bool = False
    reasoning_mode: Literal["fast", "deep"] = "fast"
    seed: int = 42


class PersonaInterviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    simulation_id: str = Field(min_length=4, max_length=64)
    persona_id: str = Field(min_length=2, max_length=64)
    question: str = Field(min_length=2, max_length=400)
    use_llm: bool = False
    reasoning_mode: Literal["fast", "deep"] = "fast"


class PersonaCrossExamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    simulation_id: str = Field(min_length=4, max_length=64)
    question: str = Field(min_length=2, max_length=400)
    persona_ids: list[str] | None = None
    use_llm: bool = False
    reasoning_mode: Literal["fast", "deep"] = "fast"


class VisionExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: Literal["score_report", "physical_exam", "charter_scan"]
    images_base64: list[str] = Field(min_length=1, max_length=4)
    mime_type: str = Field(default="image/jpeg", max_length=64)
    context_hint: str = Field(default="", max_length=400)


def create_app(
    *,
    db_path: str | Path | None = None,
    province_adapter: ProvinceAdapter | None = None,
    search_client: SearchClient | None = None,
    model_client: OpenAICompatibleModelClient | None = None,
    load_env: bool = True,
) -> FastAPI:
    root = _repo_root()
    if load_env:
        load_env_files()

    resolved_db = Path(db_path) if db_path is not None else Path(
        os.getenv("GAOKAO_V2_DB_PATH") or str(root / "runs" / "gaokao_v2.db")
    )
    resolved_db.parent.mkdir(parents=True, exist_ok=True)

    store = EventStore(resolved_db)
    adapter = province_adapter or GuangdongAdapter()
    quant = QuantEngine()
    local_connector = LocalCuratedEvidenceConnector()
    live_search: SearchClient = search_client or TavilyWebSearchClient()
    resolved_model_client = model_client or OpenAICompatibleModelClient(
        store=store,
        provider_override="none" if not load_env else None,
    )
    clearinghouse = LocalMarketClearinghouse()

    def _build_harness(*, enable_live: bool, policy: PolicyName = "v2_fixed") -> AgentHarness:
        connector = HybridEvidenceConnector(
            local_connector=local_connector,
            search_client=live_search,
            store=store,
            enable_live_search=enable_live,
        )
        return AgentHarness(
            store=store,
            province_adapter=adapter,
            quant_engine=quant,
            evidence_connector=connector,
            model_client=resolved_model_client,
            clearinghouse=clearinghouse,
            supervisor_policy=resolve_policy(policy, model_client=resolved_model_client),
        )

    base_harness = _build_harness(enable_live=False)
    deep_research_engine = DeepResearchEngine(
        search_client=live_search,
        model_client=resolved_model_client,
        store=store,
        max_rounds=2,
    )
    sim_cache: dict[str, MarketSimulationResult] = {}

    api = FastAPI(title="GaokaoAgent v2 API", version="2.5.0-quant-research")
    api.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @api.get("/api/health")
    def health() -> dict[str, Any]:
        cfg = resolved_model_client.configured_provider()
        vis_model = resolved_model_client.configured_vision_model()
        return {
            "status": "ok",
            "version": "2.5.0-quant-research",
            "province": adapter.province_name,
            "db_path": str(resolved_db),
            "llm_configured": cfg is not None,
            "llm_provider": cfg[0] if cfg else "deterministic_fallback",
            "llm_model": cfg[3] if cfg else None,
            "llm_is_local": bool(cfg and cfg[0] == "local"),
            "vision_model": vis_model,
            "vision_configured": bool(vis_model),
            "ollama_warm": resolved_model_client.check_ollama_warm(timeout_seconds=0.8),
            "search_provider": live_search.provider_name,
            "search_configured": live_search.is_configured(),
            "vcr_mode": resolved_model_client.vcr_mode,
        }

    @api.post("/api/health/warmup")
    async def warmup_health_model() -> dict[str, Any]:
        return await asyncio.to_thread(resolved_model_client.warmup_ollama)

    @api.post("/api/vision/extract")
    async def vision_extract(req: VisionExtractRequest) -> dict[str, Any]:
        total_b64_len = sum(len(x) for x in req.images_base64)
        if total_b64_len > 12 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Uploaded image payload exceeds 12 MB limit")
        res = await asyncio.to_thread(
            extract_vision_document,
            resolved_model_client,
            doc_type=req.doc_type,
            images_base64=req.images_base64,
            mime_type=req.mime_type,
            context_hint=req.context_hint,
        )
        return res.model_dump(mode="json")

    def _require_api_policy(run_id: str) -> None:
        # A shared database may also contain offline experiments. Check the saved
        # policy, not just the policy name supplied on a new HTTP request.
        events = store.load_events(run_id)
        if events and events[0].payload.get("supervisor_policy", "v2_fixed") not in get_args(PolicyName):
            raise HTTPException(status_code=403, detail="offline_supervisor_policy")

    @api.post("/api/runs")
    async def create_run(req: CreateRunRequest) -> dict[str, Any]:
        if req.run_id:
            await asyncio.to_thread(_require_api_policy, req.run_id)
        runner = _build_harness(enable_live=req.enable_web_search, policy=req.supervisor_policy)
        state = await asyncio.to_thread(
            runner.start_run,
            req.profile,
            run_id=req.run_id,
            official_only=req.official_only,
            require_evidence_resolution=req.require_evidence_resolution,
            enable_autonomous_repair=req.enable_autonomous_repair,
        )
        return {
            "run_id": state.run_id,
            "state": state.model_dump(mode="json"),
            "allowed_actions": sorted(ActionMask.allowed_actions(state)),
        }

    @api.post("/api/runs/{run_id}/autonomous_repair")
    async def autonomous_repair_run(
        run_id: str,
        req: AutonomousRepairRequest | None = None,
    ) -> dict[str, Any]:
        await asyncio.to_thread(_require_api_policy, run_id)
        options = req or AutonomousRepairRequest()
        try:
            state, repaired = await asyncio.to_thread(
                base_harness.run_autonomous_repair,
                run_id,
                max_repair_rounds=options.max_repair_rounds,
            )
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except DeliveryBlockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "state": state.model_dump(mode="json"),
            "allowed_actions": sorted(ActionMask.allowed_actions(state)),
            "repaired": repaired,
            "repair_history": [r.model_dump(mode="json") for r in state.repair_history],
            "stress_summary": state.autonomous_stress_summary,
        }

    @api.post("/api/runs/{run_id}/what_if")
    async def what_if_run(run_id: str, req: WhatIfRequest) -> dict[str, Any]:
        try:
            state = store.get_state(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if state.profile is None:
            raise HTTPException(status_code=400, detail="Run has no applicant profile for what-if simulation")
        try:
            res = await asyncio.to_thread(
                run_what_if,
                state=state,
                adapter=adapter,
                quant_engine=quant,
                question=req.question,
                patch=req.patch,
                model_client=resolved_model_client if req.use_llm else None,
                use_llm=req.use_llm,
                reasoning_mode=req.reasoning_mode,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return res.model_dump(mode="json")

    @api.get("/api/runs")
    def list_runs(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        return {"runs": store.list_runs(limit=limit)}

    @api.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        try:
            state = store.get_state(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "state": state.model_dump(mode="json"),
            "allowed_actions": sorted(ActionMask.allowed_actions(state)),
        }

    @api.get("/api/runs/{run_id}/events/history")
    def get_run_events_history(run_id: str) -> dict[str, Any]:
        try:
            store.load_snapshot(run_id)
            events = store.load_events(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "run_id": run_id,
            "events": [e.model_dump(mode="json") for e in events],
        }

    @api.get("/api/runs/{run_id}/events")
    async def stream_run_events(run_id: str, after_seq: int = Query(default=0, ge=0)) -> StreamingResponse:
        try:
            store.load_snapshot(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        async def event_generator():
            cursor = after_seq
            for _ in range(120):
                events = store.load_events(run_id)
                for ev in events:
                    if ev.seq > cursor:
                        cursor = ev.seq
                        data = json.dumps(ev.model_dump(mode="json"), ensure_ascii=False)
                        yield f"event: {ev.event_type.value}\nid: {ev.seq}\ndata: {data}\n\n"
                _, status, _, _ = store.load_snapshot(run_id)
                if status not in (RunStatus.PENDING, RunStatus.RUNNING):
                    end_data = json.dumps({"run_id": run_id, "status": status.value}, ensure_ascii=False)
                    yield f"event: stream_end\ndata: {end_data}\n\n"
                    return
                await asyncio.sleep(0.25)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @api.post("/api/runs/{run_id}/resume")
    async def resume_run(run_id: str, req: ResumeRunRequest) -> dict[str, Any]:
        await asyncio.to_thread(_require_api_policy, run_id)
        try:
            state = await asyncio.to_thread(
                base_harness.resume,
                run_id,
                action=req.action,
                expected_version=req.expected_version,
                payload=req.payload,
                wait_token=req.wait_token,
                actor=req.actor,
                official_only=req.official_only,
            )
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except VersionConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except InvalidWaitTokenError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except DeliveryBlockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "state": state.model_dump(mode="json"),
            "allowed_actions": sorted(ActionMask.allowed_actions(state)),
        }

    @api.post("/api/runs/{run_id}/replay")
    def replay_run(run_id: str) -> dict[str, Any]:
        try:
            res = base_harness.replay(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return res.model_dump(mode="json")

    @api.get("/api/runs/{run_id}/export")
    def export_run(run_id: str) -> dict[str, Any]:
        _require_api_policy(run_id)
        try:
            return base_harness.export_deliverable(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except DeliveryBlockedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @api.post("/api/research/deep")
    async def deep_research(req: DeepResearchRequest) -> dict[str, Any]:
        persp_qs = None
        ent_key = None
        if req.institution_name:
            ent_key = f"INST:{req.institution_name.strip()}:{req.major_name.strip() if req.major_name else 'ALL'}"
            persp_qs = build_gaokao_perspective_queries(
                province=adapter.province_name,
                institution_name=req.institution_name,
                unit_code="",
                target_year=req.target_year,
                major_names=[req.major_name] if req.major_name else None,
            )
        res = await asyncio.to_thread(
            deep_research_engine.research,
            req.topic,
            entity_key=ent_key,
            target_year=req.target_year,
            force_refresh=req.force_refresh,
            official_domains=OFFICIAL_HARD_DOMAINS,
            exclude_domains=MARKETING_EXCLUDE_DOMAINS,
            perspective_queries=persp_qs,
            institution_name=req.institution_name,
            fetch_keywords=DEFAULT_CHARTER_KEYWORDS,
            max_rounds=req.max_rounds,
            reasoning_mode=req.reasoning_mode,
        )
        return res.model_dump(mode="json")

    @api.post("/api/runs/{run_id}/research/{unit_id}")
    async def deep_research_unit(
        run_id: str,
        unit_id: str,
        req: UnitResearchRequest | None = None,
    ) -> dict[str, Any]:
        options = req or UnitResearchRequest()
        try:
            state = store.get_state(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        choices = state.quant_result.choices if state.quant_result else []
        choice = next((c for c in choices if c.unit.unit_id == unit_id), None)
        if choice is None:
            raise HTTPException(status_code=404, detail=f"Unit {unit_id} not found in run {run_id}")

        u = choice.unit
        maj_names = [m.major_name for m in u.majors if m.is_target_match] or [m.major_name for m in u.majors[:3]]
        persp_qs = build_gaokao_perspective_queries(
            province=u.province or adapter.province_name,
            institution_name=u.institution_name,
            unit_code=u.unit_code,
            target_year=u.target_year,
            major_names=maj_names,
            gaps=u.evidence_gaps,
        )
        topic = f"{u.institution_name} {u.unit_code}组（{', '.join(maj_names[:3])}）{u.target_year}招生章程与培养风险调研"
        dr_res = await asyncio.to_thread(
            deep_research_engine.research,
            topic,
            unit_id=unit_id,
            entity_key=unit_id,
            target_year=u.target_year,
            force_refresh=options.force_refresh,
            official_domains=OFFICIAL_HARD_DOMAINS,
            exclude_domains=MARKETING_EXCLUDE_DOMAINS,
            perspective_queries=persp_qs,
            institution_name=u.institution_name,
            fetch_keywords=DEFAULT_CHARTER_KEYWORDS,
            max_rounds=options.max_rounds,
            reasoning_mode=options.reasoning_mode,
        )

        # Attach newly discovered non-duplicate evidence cards when state permits counselor_evidence
        updated_state = state
        if options.attach_to_run and dr_res.evidence_cards and "submit_counselor_evidence" in ActionMask.allowed_actions(state):
            existing_urls = {c.source_url for c in state.evidence_cards if c.source_url}
            existing_ids = {c.card_id for c in state.evidence_cards}
            fresh_cards = [
                c.model_dump(mode="json")
                for c in dr_res.evidence_cards[:4]
                if c.card_id not in existing_ids and (not c.source_url or c.source_url not in existing_urls)
            ]
            if fresh_cards:
                updated_state = await asyncio.to_thread(
                    base_harness.resume,
                    run_id,
                    action="counselor_evidence",
                    expected_version=state.version,
                    payload={"cards": fresh_cards},
                    actor="deep_research",
                )

        return {
            "research": dr_res.model_dump(mode="json"),
            "state": updated_state.model_dump(mode="json"),
            "allowed_actions": sorted(ActionMask.allowed_actions(updated_state)),
        }

    @api.get("/api/facts/{entity_key}")
    def get_entity_facts(entity_key: str) -> dict[str, Any]:
        return {
            "entity_key": entity_key,
            "records": store.list_entity_facts(entity_key),
        }

    @api.post("/api/runs/{run_id}/stress_test")
    def stress_test_run(run_id: str, req: StressTestRequest) -> dict[str, Any]:
        try:
            state = store.get_state(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if state.quant_result is None or not state.quant_result.choices or state.profile is None or state.profile.rank is None:
            raise HTTPException(status_code=400, detail="Run has no evaluable slate for stress testing")

        pm, updated_choices = quant.stress_test_slate(
            user_rank=state.profile.rank,
            choices=state.quant_result.choices,
            macro_rho=req.macro_rho,
            sector_rho=req.sector_rho,
            risk_aversion_lambda=req.risk_aversion_lambda,
        )
        return {
            "run_id": run_id,
            "portfolio_metrics": pm.model_dump(mode="json") if pm else None,
            "choices": [
                {
                    "unit_id": c.unit.unit_id,
                    "marginal_first_hit_prob": c.marginal_first_hit_prob,
                    "prefix_cumulative_reach": c.prefix_cumulative_reach,
                }
                for c in updated_choices
            ],
        }

    @api.post("/api/runs/{run_id}/market_sim")
    async def run_market_simulation(run_id: str, req: MarketSimRequest) -> dict[str, Any]:
        try:
            state = store.get_state(run_id)
        except RunNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if (
            state.quant_result is None
            or not state.quant_result.choices
            or state.profile is None
            or state.profile.rank is None
        ):
            raise HTTPException(status_code=400, detail="Run has no evaluable slate for market simulation")

        as_of = state.quant_result.as_of or state.profile.as_of or "2026-06-25T12:00:00Z"
        try:
            competing = await asyncio.to_thread(
                adapter.recall_units,
                state.profile,
                as_of=as_of,
                allow_provisional=True,
            )
        except Exception:
            competing = []
        if not competing:
            competing = [c.unit for c in state.quant_result.choices]

        event = MarketShockEvent(
            event_id=f"shock_{uuid.uuid4().hex[:8]}",
            shock_type=req.shock_type,
            title=req.title,
            description=req.description or req.title,
            target_unit_ids=req.target_unit_ids,
            target_sector=req.target_sector,
            intensity=req.intensity,
            quota_delta_pct=req.quota_delta_pct,
        )
        evidence_snippets: list[str] = []
        for card in state.evidence_cards[:8]:
            evidence_snippets.append(f"[{card.unit_id}] {card.claim} ({card.source_title})")
        for ch in state.quant_result.choices[:6]:
            for rec in store.list_entity_facts(ch.unit.unit_id):
                if rec.get("expired"):
                    continue
                for fact in (rec.get("facts") or [])[:2]:
                    fname = fact.get("field_name", "")
                    fval = fact.get("value", "")
                    fquote = str(fact.get("quote") or "")[:60]
                    evidence_snippets.append(f"[{ch.unit.unit_id}] {fname}={fval} ({fquote})")
        evidence_snippets = evidence_snippets[:12]

        sim_res = await asyncio.to_thread(
            clearinghouse.simulate,
            user_rank=state.profile.rank,
            slate_choices=state.quant_result.choices,
            competing_units=competing,
            event=event,
            n_applicants=req.n_applicants,
            n_rounds=req.n_rounds,
            n_timesteps=req.n_timesteps,
            equilibrium_damping=req.equilibrium_damping,
            enable_deadline_panic=req.enable_deadline_panic,
            only_critical_triggers=req.only_critical_triggers,
            use_llm_personas=req.use_llm_personas,
            model_client=resolved_model_client if req.use_llm_personas else None,
            seed=req.seed,
            run_id=run_id,
            evidence_context=evidence_snippets or None,
            reasoning_mode=req.reasoning_mode,
        )
        sim_cache[sim_res.simulation_id] = sim_res
        if len(sim_cache) > 100:
            oldest_key = next(iter(sim_cache))
            sim_cache.pop(oldest_key, None)
        return sim_res.model_dump(mode="json")

    @api.post("/api/runs/{run_id}/market_sim/interview")
    async def interview_market_persona(run_id: str, req: PersonaInterviewRequest) -> dict[str, Any]:
        sim_res = sim_cache.get(req.simulation_id)
        if sim_res is None or sim_res.run_id != run_id:
            raise HTTPException(status_code=404, detail=f"Simulation {req.simulation_id} not found for run {run_id}")
        res = await asyncio.to_thread(
            clearinghouse.interview_persona,
            sim_result=sim_res,
            persona_id=req.persona_id,
            question=req.question,
            model_client=resolved_model_client if req.use_llm else None,
            use_llm=req.use_llm,
            reasoning_mode=req.reasoning_mode,
        )
        return res.model_dump(mode="json")

    @api.post("/api/runs/{run_id}/market_sim/cross_examine")
    async def cross_examine_market_personas(run_id: str, req: PersonaCrossExamRequest) -> dict[str, Any]:
        sim_res = sim_cache.get(req.simulation_id)
        if sim_res is None or sim_res.run_id != run_id:
            raise HTTPException(status_code=404, detail=f"Simulation {req.simulation_id} not found for run {run_id}")
        res = await asyncio.to_thread(
            clearinghouse.cross_examine_personas,
            sim_result=sim_res,
            question=req.question,
            persona_ids=req.persona_ids,
            model_client=resolved_model_client if req.use_llm else None,
            use_llm=req.use_llm,
            reasoning_mode=req.reasoning_mode,
        )
        return res.model_dump(mode="json")

    @api.get("/api/eval/summary")
    def eval_summary() -> dict[str, Any]:
        fixtures_dir = root / "backend" / "data" / "v2_fixtures"
        gates_fp = fixtures_dir / "promotion_gate_summary.json"
        eval228_fp = fixtures_dir / "eval_228_v2_summary.json"
        wf_fp = fixtures_dir / "walkforward_calibration_summary.json"
        ms_fp = fixtures_dir / "market_sim_backtest_summary.json"
        fc_fp = fixtures_dir / "full_catalog_2025_eval_summary.json"
        if (
            not gates_fp.exists()
            and not eval228_fp.exists()
            and not wf_fp.exists()
            and not ms_fp.exists()
            and not fc_fp.exists()
        ):
            return {
                "available": False,
                "promotion_gates": None,
                "eval_228": None,
                "walkforward_calibration": None,
                "market_sim_backtest": None,
                "full_catalog_2025_eval": None,
            }
        gates_data = json.loads(gates_fp.read_text(encoding="utf-8")) if gates_fp.exists() else None
        eval228_data = json.loads(eval228_fp.read_text(encoding="utf-8")) if eval228_fp.exists() else None
        wf_data = json.loads(wf_fp.read_text(encoding="utf-8")) if wf_fp.exists() else None
        ms_data = json.loads(ms_fp.read_text(encoding="utf-8")) if ms_fp.exists() else None
        fc_data = json.loads(fc_fp.read_text(encoding="utf-8")) if fc_fp.exists() else None
        return {
            "available": True,
            "promotion_gates": gates_data,
            "eval_228": eval228_data,
            "walkforward_calibration": wf_data,
            "market_sim_backtest": ms_data,
            "full_catalog_2025_eval": fc_data,
        }

    dist_dir = root / "frontend" / "dist"
    index_html = dist_dir / "index.html"
    if index_html.is_file():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            api.mount("/app/assets", StaticFiles(directory=assets_dir), name="app-assets")

        @api.get("/app")
        def app_root_redirect() -> RedirectResponse:
            return RedirectResponse(url="/app/")

        @api.get("/app/")
        def app_index() -> FileResponse:
            return FileResponse(index_html)

        @api.get("/app/{full_path:path}")
        def app_spa_fallback(full_path: str) -> FileResponse:
            candidate = (dist_dir / full_path).resolve()
            if candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(candidate)
            return FileResponse(index_html)

        @api.get("/")
        def root_redirect() -> RedirectResponse:
            return RedirectResponse(url="/app/")

    return api


app = create_app(load_env="pytest" not in sys.modules)
