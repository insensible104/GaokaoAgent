"""Harness micro-benchmark: VoI subagent budget efficiency, VCR determinism, and 3-agent context isolation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from gaokao_v2.core.agents import ArtifactGroundingVerifier
from gaokao_v2.core.context_compiler import compile_context
from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.harness import AgentHarness
from gaokao_v2.core.model_client import OpenAICompatibleModelClient
from gaokao_v2.core.schemas import ConcessionProfile, EvidenceCard
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


def run_harness_benchmark() -> dict[str, Any]:
    adapter = GuangdongAdapter()
    quant = QuantEngine()
    connector = LocalCuratedEvidenceConnector()

    with tempfile.TemporaryDirectory() as td:
        db_path = Path(td) / "bench.db"
        store = EventStore(db_path)

        # 1. VoI budget=3 vs exhaustive all-choice research comparison
        harness_voi = AgentHarness(
            store=store,
            province_adapter=adapter,
            quant_engine=quant,
            evidence_connector=connector,
            model_client=OpenAICompatibleModelClient(store=store, vcr_mode="off"),
            research_budget=3,
        )
        profile = ConcessionProfile(
            province="广东",
            subject_group="物理",
            score=611,
            rank=18888,
            target_year=2026,
            preferred_majors=["数理基础科学"],
            delivery_mode="self_service_draft",
        )
        state_voi = harness_voi.start_run(profile, run_id="bench_voi_3")

        events_voi = store.load_events("bench_voi_3")
        tool_events = [e for e in events_voi if e.event_type.value == "TOOL_BATCH_EXECUTED"]
        voi_tool_calls = sum(len(e.payload.get("calls", [])) for e in tool_events)
        choice_count = len(state_voi.quant_result.choices) if state_voi.quant_result else 0
        exhaustive_est_calls = choice_count * 2  # 2 read-parallel tools per unit if unbudgeted

        # 2. Context isolation verification
        first_uid = state_voi.quant_result.choices[0].unit.unit_id if (state_voi.quant_result and state_voi.quant_result.choices) else ""
        ev_ctx = compile_context(state_voi, "evidence_subagent", unit_id=first_uid)
        ev_ctx_str = json.dumps(ev_ctx, ensure_ascii=False)
        ev_isolated = (
            "18888" not in ev_ctx_str
            and "611" not in ev_ctx_str
            and "excluded_cities" not in ev_ctx_str
            and "choices" not in ev_ctx
        )

        auditor_ctx = compile_context(state_voi, "plan_auditor")
        auditor_isolated = (
            set(auditor_ctx.keys()) == {"hard_constraints", "quant_summary", "admitted_evidence", "draft_report"}
            and "events" not in auditor_ctx
            and "history" not in auditor_ctx
        )

        # 3. Grounding verifier check (catches fabricated intra-group probability & out-of-slate code)
        hallucinated = "推荐进组后有87%的概率录取数理基础科学，也可冲99999院校。"
        grounding_errors = ArtifactGroundingVerifier.verify(
            draft_text=hallucinated,
            quant_result=state_voi.quant_result,  # type: ignore[arg-type]
            state=state_voi,
        )
        clean_errors = ArtifactGroundingVerifier.verify(
            draft_text=state_voi.draft_report,
            quant_result=state_voi.quant_result,  # type: ignore[arg-type]
            state=state_voi,
        )

        # 4. VCR record/replay determinism + SHA256 replay verification
        sample_prompt = '{"unit_id": "GD-19141-204", "action": "audit_test"}'
        sample_sys = "Return JSON"
        import hashlib
        ph = hashlib.sha256(f"{sample_sys}\n---\n{sample_prompt}".encode("utf-8")).hexdigest()
        store.put_vcr(ph, "test_schema", "mock-vcr-model", json.dumps({"content": '{"ok": true}', "parsed": {"ok": True}, "tokens_used": 42}))
        vcr_client = OpenAICompatibleModelClient(store=store, vcr_mode="replay")
        r1 = vcr_client.complete_json(prompt=sample_prompt, system=sample_sys, schema_name="test_schema")
        r2 = vcr_client.complete_json(prompt=sample_prompt, system=sample_sys, schema_name="test_schema")
        vcr_identical = (r1.parsed == r2.parsed == {"ok": True}) and ("vcr-replay" in r1.model_name)

        replay_res = harness_voi.replay("bench_voi_3")

    return {
        "benchmark": "gaokao_v2_harness_microbench",
        "voi_budget": {
            "research_budget": 3,
            "investigated_units": len(tool_events),
            "voi_tool_calls": voi_tool_calls,
            "exhaustive_baseline_calls": exhaustive_est_calls,
            "call_reduction_ratio": round(1.0 - (voi_tool_calls / max(1, exhaustive_est_calls)), 4),
            "top_hit_investigated": first_uid in [e.payload.get("unit_id") for e in tool_events],
        },
        "context_isolation": {
            "evidence_subagent_isolated": ev_isolated,
            "plan_auditor_isolated": auditor_isolated,
        },
        "grounding_verifier": {
            "hallucination_caught": len(grounding_errors) >= 1,
            "caught_errors": grounding_errors,
            "clean_draft_zero_errors": len(clean_errors) == 0,
        },
        "vcr_and_replay": {
            "vcr_replay_identical": vcr_identical,
            "sha256_replay_verified": replay_res.verified,
            "events_replayed": replay_res.event_count,
        },
        "passed": bool(
            ev_isolated
            and auditor_isolated
            and len(grounding_errors) >= 1
            and len(clean_errors) == 0
            and vcr_identical
            and replay_res.verified
        ),
    }


if __name__ == "__main__":
    out = run_harness_benchmark()
    print(json.dumps(out, indent=2, ensure_ascii=False))
