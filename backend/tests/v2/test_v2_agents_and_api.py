"""Tests for 3-agent context isolation, grounding verifier, VCR replay, and FastAPI endpoints."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from gaokao_v2.api.app import create_app
from gaokao_v2.core.agents import ActionMask, ArtifactGroundingVerifier, PlanAuditor
from gaokao_v2.core.context_compiler import compile_context
from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.harness import AgentHarness
from gaokao_v2.core.model_client import OpenAICompatibleModelClient, _parse_json_object
from gaokao_v2.core.schemas import ConcessionProfile, ModelResponse
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


def test_context_isolation_grounding_and_vcr_replay(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "iso.db")
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    state = harness.start_run(
        ConcessionProfile(
            province="广东",
            subject_group="物理",
            score=611,
            rank=18888,
            target_year=2026,
            preferred_majors=["数理基础科学"],
            excluded_cities=["珠海"],
            delivery_mode="self_service_draft",
        ),
        run_id="t_iso_1",
    )
    assert state.quant_result is not None
    uid = state.quant_result.choices[0].unit.unit_id

    ev_ctx = compile_context(state, "evidence_subagent", unit_id=uid)
    ev_txt = json.dumps(ev_ctx, ensure_ascii=False)
    assert "18888" not in ev_txt
    assert "611" not in ev_txt
    assert "珠海" not in ev_txt
    assert "choices" not in ev_ctx

    aud_ctx = compile_context(state, "plan_auditor")
    assert set(aud_ctx.keys()) == {"hard_constraints", "quant_summary", "admitted_evidence", "draft_report"}

    assert ArtifactGroundingVerifier.verify(draft_text=state.draft_report, quant_result=state.quant_result, state=state) == []
    bad_errs = ArtifactGroundingVerifier.verify(
        draft_text="进组后有92%的概率录取到目标专业",
        quant_result=state.quant_result,
        state=state,
    )
    assert "unauthorized_exact_intra_unit_probability_claim" in bad_errs

    # VCR deterministic replay & honest fallback
    prompt = "verify deterministic vcr"
    sys_msg = "JSON"
    ph = hashlib.sha256(f"{sys_msg}\n---\n{prompt}".encode("utf-8")).hexdigest()
    store.put_vcr(ph, "demo_schema", "deepseek:chat", json.dumps({"content": '{"x": 1}', "parsed": {"x": 1}, "tokens_used": 10}))
    vcr = OpenAICompatibleModelClient(store=store, vcr_mode="replay")
    r1 = vcr.complete_json(prompt=prompt, system=sys_msg, schema_name="demo_schema")
    r2 = vcr.complete_json(prompt=prompt, system=sys_msg, schema_name="demo_schema")
    assert r1.parsed == r2.parsed == {"x": 1}
    assert r1.mode == "llm"

    old_prov = os.environ.pop("LLM_PROVIDER", None)
    try:
        fb = OpenAICompatibleModelClient(store=store, vcr_mode="off").complete_json(
            prompt="hello", system="sys", schema_name="demo_schema"
        )
        assert fb.mode == "fallback"
        assert fb.fallback_reason == "api_key_not_configured_or_disabled"
    finally:
        if old_prov is not None:
            os.environ["LLM_PROVIDER"] = old_prov


def test_fastapi_e2e_lifecycle_sse_and_delivery_gate(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "api_e2e.db")
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    # 1. Start with missing rank -> WAITING_USER_INPUT
    r_create = client.post(
        "/api/runs",
        json={
            "profile": {
                "province": "广东",
                "subject_group": "物理",
                "target_year": 2026,
                "preferred_majors": ["计算机"],
                "delivery_mode": "counselor_signoff",
            }
        },
    )
    assert r_create.status_code == 200
    data_create = r_create.json()
    run_id = data_create["run_id"]
    st = data_create["state"]
    assert st["status"] == "WAITING_USER_INPUT"
    wt = st["pending_wait"]["wait_token"]

    # Wrong wait_token -> 400
    r_bad_wt = client.post(
        f"/api/runs/{run_id}/resume",
        json={
            "action": "user_input",
            "expected_version": st["version"],
            "wait_token": "wrong_token",
            "payload": {"rank": 12000},
        },
    )
    assert r_bad_wt.status_code == 400

    # Wrong version -> 409
    r_bad_ver = client.post(
        f"/api/runs/{run_id}/resume",
        json={
            "action": "user_input",
            "expected_version": max(0, st["version"] - 1),
            "wait_token": wt,
            "payload": {"rank": 12000},
        },
    )
    assert r_bad_ver.status_code == 409

    # Valid resume -> WAITING_REVIEW
    r_res = client.post(
        f"/api/runs/{run_id}/resume",
        json={
            "action": "user_input",
            "expected_version": st["version"],
            "wait_token": wt,
            "payload": {"rank": 12000},
        },
    )
    assert r_res.status_code == 200
    st_rev = r_res.json()["state"]
    assert st_rev["status"] == "WAITING_REVIEW"

    # Unsigned export -> 403
    r_exp_403 = client.get(f"/api/runs/{run_id}/export")
    assert r_exp_403.status_code == 403

    # Signoff -> COMPLETED_SIGNED
    r_sign = client.post(
        f"/api/runs/{run_id}/resume",
        json={
            "action": "counselor_signoff",
            "expected_version": st_rev["version"],
            "payload": {"decision": "approved", "note": "确认签发"},
            "actor": "李咨询师",
        },
    )
    assert r_sign.status_code == 200
    assert r_sign.json()["state"]["status"] == "COMPLETED_SIGNED"

    # Replay -> verified True
    r_rep = client.post(f"/api/runs/{run_id}/replay")
    assert r_rep.status_code == 200
    assert r_rep.json()["verified"] is True

    # Export -> 200
    r_exp_200 = client.get(f"/api/runs/{run_id}/export")
    assert r_exp_200.status_code == 200
    assert r_exp_200.json()["watermark"] == "COUNSELOR_SIGNED_OFFICIAL_MANIFEST"

    # SSE stream & history work
    r_hist = client.get(f"/api/runs/{run_id}/events/history")
    assert r_hist.status_code == 200
    assert len(r_hist.json()["events"]) >= 8

    r_sse = client.get(f"/api/runs/{run_id}/events?after_seq=0")
    assert r_sse.status_code == 200
    assert "text/event-stream" in r_sse.headers["content-type"]
    assert "event: stream_end" in r_sse.text

    # Province mismatch via API -> BLOCKED
    r_bj = client.post(
        "/api/runs",
        json={"profile": {"province": "北京", "subject_group": "物理", "rank": 5000}},
    )
    assert r_bj.status_code == 200
    assert r_bj.json()["state"]["status"] == "BLOCKED"
    assert "province_mismatch" in r_bj.json()["state"]["blocked_reasons"]


def test_local_ollama_reasoning_effort_and_think_tag_stripping(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    assert _parse_json_object('<think>reasoning step</think>\n```json\n{"ok": true}\n```') == {"ok": True}

    captured_payloads: list[dict] = []

    class _FakeResponse:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{"message": {"content": '<think>chain</think>\n{"ok": true}'}}],
                "usage": {"total_tokens": 12},
            }

    def _fake_post(self, url, **kwargs):  # type: ignore[no-untyped-def]
        captured_payloads.append(dict(kwargs.get("json") or {}))
        return _FakeResponse()

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

    # Local Ollama sets reasoning_effort='none' by default and strips <think> tags
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen4")
    monkeypatch.delenv("OLLAMA_REASONING_EFFORT", raising=False)

    mc_local = OpenAICompatibleModelClient(vcr_mode="off")
    resp_local = mc_local.complete_json(prompt="hi", system="sys", schema_name="unit_local")
    assert resp_local.mode == "llm"
    assert resp_local.model_name == "local:qwen4"
    assert resp_local.parsed == {"ok": True}
    assert captured_payloads[-1].get("reasoning_effort") == "none"

    # Cloud providers must NOT receive Ollama's reasoning_effort field
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-dummy-test")
    resp_cloud = OpenAICompatibleModelClient(vcr_mode="off").complete_json(
        prompt="hi", system="sys", schema_name="unit_cloud"
    )
    assert resp_cloud.mode == "llm"
    assert resp_cloud.model_name.startswith("deepseek:")
    assert "reasoning_effort" not in captured_payloads[-1]


def test_reasoning_tiering_vision_warmup_and_auditor_crossexam(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # 1. Explicit reasoning_effort='low' overrides env default on local Ollama, still ignored on cloud
    captured: list[tuple[str, dict]] = []
    orig_post = httpx.Client.post
    orig_get = httpx.Client.get

    class _MockHttpResp:
        def __init__(self, status_code: int, payload: dict) -> None:
            self.status_code = status_code
            self._payload = payload

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                req = httpx.Request("POST", "http://127.0.0.1:11434/v1/chat/completions")
                raise httpx.HTTPStatusError("err", request=req, response=httpx.Response(self.status_code, request=req))

        def json(self) -> dict:
            return self._payload

    def _mock_post(self, url, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(self, TestClient) or "11434" not in str(url):
            return orig_post(self, url, **kwargs)
        body = dict(kwargs.get("json") or {})
        captured.append((str(url), body))
        if "/v1/chat/completions" in str(url) and isinstance(body.get("messages", [{}])[-1].get("content"), list):
            # Simulate OpenAI vision returning 400 so native /api/chat image fallback path is exercised
            return _MockHttpResp(400, {"error": "unsupported image_url"})
        if "/api/chat" in str(url):
            return _MockHttpResp(
                200,
                {
                    "message": {
                        "content": '{"province": "广东", "subject_group": "物理", "score": 612, "rank": 15200, "target_year": 2026, "subject_scores": {"英语": 131}, "foreign_language": "英语", "raw_text_excerpt": "广东 物理 612分 排位15200 外语英语 131", "quotes": ["612分 排位15200"]}'
                    },
                    "prompt_eval_count": 20,
                    "eval_count": 30,
                },
            )
        if "/api/generate" in str(url):
            return _MockHttpResp(200, {"done": True})
        return _MockHttpResp(
            200,
            {"choices": [{"message": {"content": '{"status": "ok"}'}}], "usage": {"total_tokens": 9}},
        )

    def _mock_get(self, url, **kwargs):  # type: ignore[no-untyped-def]
        if isinstance(self, TestClient) or "11434" not in str(url):
            return orig_get(self, url, **kwargs)
        return _MockHttpResp(200, {"models": [{"name": "qwen4:latest"}]})

    monkeypatch.setattr(httpx.Client, "post", _mock_post)
    monkeypatch.setattr(httpx.Client, "get", _mock_get)
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen4")
    monkeypatch.setenv("VISION_MODEL", "qwen4")

    mc = OpenAICompatibleModelClient(vcr_mode="off")
    r_deep = mc.complete_json(prompt="p", system="s", schema_name="tier_test", reasoning_effort="low")
    assert r_deep.mode == "llm"
    assert captured[-1][1].get("reasoning_effort") == "low"

    assert mc.check_ollama_warm() is True
    warm_res = mc.warmup_ollama()
    assert warm_res["warmed"] is True
    assert warm_res["model"] == "qwen4"

    # 2. FastAPI health, warmup, and vision/extract endpoints (all 3 doc_types)
    app = create_app(db_path=tmp_path / "vision_api.db", model_client=mc, load_env=False)
    client = TestClient(app)

    r_h = client.get("/api/health")
    assert r_h.status_code == 200
    hb = r_h.json()
    assert hb["llm_model"] == "qwen4"
    assert hb["llm_is_local"] is True
    assert hb["vision_configured"] is True
    assert hb["ollama_warm"] is True

    r_w = client.post("/api/health/warmup")
    assert r_w.status_code == 200 and r_w.json()["warmed"] is True

    r_v1 = client.post(
        "/api/vision/extract",
        json={"doc_type": "score_report", "images_base64": ["iVBORw0KGgoAAAANSUhEUg=="]},
    )
    assert r_v1.status_code == 200, r_v1.text
    v1 = r_v1.json()
    assert v1["mode"] == "llm"
    assert v1["requires_human_confirmation"] is True
    assert v1["extracted_fields"]["score"] == 612
    assert v1["extracted_fields"]["rank"] == 15200

    # Mock charter_scan and physical_exam responses via stub model client
    class _DocStubClient(OpenAICompatibleModelClient):
        def complete_vision_json(self, **kwargs):  # type: ignore[override]
            if kwargs.get("schema_name") == "vision_physical_exam_v1":
                return ModelResponse(
                    mode="llm",
                    model_name="local:qwen4",
                    parsed={
                        "color_vision": "色弱",
                        "vision_left": "4.8",
                        "vision_right": "4.9",
                        "height_cm": 172,
                        "charter_restriction_flags": ["色弱"],
                        "suggested_excluded_majors": ["化学工程", "医学影像"],
                        "notes": "考生色弱，回避化学及医学受限专业",
                        "raw_text_excerpt": "辨色力检查：色弱。",
                        "quotes": ["辨色力检查：色弱"],
                    },
                )
            return ModelResponse(
                mode="llm",
                model_name="local:qwen4",
                parsed={
                    "institution_name": "示例高校",
                    "major_name": "中外合作计算机",
                    "target_year": 2026,
                    "tuition_annual": 68000,
                    "single_subject_requirements": {"英语": 115},
                    "foreign_language_req": "仅限英语语种",
                    "charter_restrictions": ["色盲不录"],
                    "transfer_policy": "入学后原则上不得转出至普通专业",
                    "raw_text_excerpt": "学费68000元/学年，英语不低于115分，仅限英语语种，色盲不录。",
                    "quotes": ["学费68000元/学年"],
                },
            )

    app_doc = create_app(db_path=tmp_path / "vision_doc.db", model_client=_DocStubClient(vcr_mode="off"), load_env=False)
    client_doc = TestClient(app_doc)
    r_phys = client_doc.post("/api/vision/extract", json={"doc_type": "physical_exam", "images_base64": ["/9j/4AAQ"]})
    assert r_phys.status_code == 200
    assert r_phys.json()["extracted_fields"]["color_vision"] == "色弱"

    r_ch = client_doc.post("/api/vision/extract", json={"doc_type": "charter_scan", "images_base64": ["iVBORw0KGgo="]})
    assert r_ch.status_code == 200
    ch_json = r_ch.json()
    assert ch_json["requires_human_confirmation"] is True
    assert ch_json["draft_evidence_card"]["status"] == "candidate"
    assert ch_json["extracted_fields"]["tuition_annual"] == 68000

    # 3. PlanAuditor keeps deterministic verdict AND filters disallowed intra-group percentages
    class _AuditStubClient:
        def complete_json(self, **kwargs):  # type: ignore[no-untyped-def]
            return ModelResponse(
                mode="llm",
                model_name="local:qwen4",
                parsed={
                    "warnings": [
                        {"unit_id": "GD-10141-204", "warning": "需重点核对异地校区培养模式与学费波动风险"},
                        {"unit_id": "GD-10141-204", "warning": "进组后有95%的概率录取到目标专业"},
                        {"unit_id": "FAKE-99999-999", "warning": "不存在的组不应混入"},
                    ]
                },
            )

        def complete_vision_json(self, **kwargs):  # type: ignore[no-untyped-def]
            return ModelResponse(mode="fallback")

    store = EventStore(tmp_path / "aud_llm.db")
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    st = harness.start_run(
        ConcessionProfile(province="广东", subject_group="物理", rank=18888, preferred_majors=["数理基础科学"])
    )
    real_uid = st.quant_result.choices[0].unit.unit_id if st.quant_result and st.quant_result.choices else ""
    assert real_uid

    class _AuditRealClient(_AuditStubClient):
        def complete_json(self, **kwargs):  # type: ignore[no-untyped-def]
            return ModelResponse(
                mode="llm",
                model_name="local:qwen4",
                parsed={
                    "warnings": [
                        {"unit_id": real_uid, "warning": "需重点核对异地校区培养模式与学费波动风险"},
                        {"unit_id": real_uid, "warning": "进组后有95%的概率录取到目标专业"},
                        {"unit_id": "FAKE-99999-999", "warning": "不存在的组不应混入"},
                    ]
                },
            )

    rep, trace = PlanAuditor(model_client=_AuditRealClient()).audit(st)
    assert rep.verdict == "PASS"
    assert rep.mode == "llm"
    assert any(real_uid in w and "培养模式" in w for w in rep.warnings)
    assert not any("95%" in w for w in rep.warnings)
    assert not any("FAKE-99999-999" in w for w in rep.warnings)
    assert trace["verdict"] == "PASS"


def test_45_slot_what_if_autonomous_repair_and_equilibrium_api(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "hardcore_api.db", load_env=False)
    client = TestClient(app)

    # 1. Full 45-slot run with Layer-2 recommended_major_order & complete Markdown export
    r_run = client.post(
        "/api/runs",
        json={
            "profile": {
                "province": "广东",
                "subject_group": "物理",
                "score": 595,
                "rank": 26500,
                "target_year": 2026,
                "preferred_majors": ["计算机", "软件工程"],
                "delivery_mode": "counselor_signoff",
                "max_choices": 45,
            },
            "enable_autonomous_repair": False,
        },
    )
    assert r_run.status_code == 200, r_run.text
    run_body = r_run.json()
    rid = run_body["run_id"]
    st = run_body["state"]
    qr = st["quant_result"]
    assert qr["requested_max_choices"] == 45
    assert qr["optimizer_mode"] == "correlated_ru_cvar_2opt"
    assert len(qr["choices"]) == 45
    assert any(ch["intra_unit"]["recommended_major_order"] for ch in qr["choices"])
    # Ensure draft report contains tail slot 45 (not truncated at 12!)
    assert "45" in st["draft_report"]

    before_version = st["version"]
    before_hash = st["state_hash"]

    # 2. What-If structured patch AND NL Chinese question (strictly non-mutating on EventStore!)
    r_wi_struct = client.post(
        f"/api/runs/{rid}/what_if",
        json={
            "patch": {"score_delta": 8, "accept_remote_campus": False, "max_choices": 12},
            "use_llm": False,
        },
    )
    assert r_wi_struct.status_code == 200, r_wi_struct.text
    wi_s = r_wi_struct.json()
    assert wi_s["parse_mode"] == "structured"
    assert len(wi_s["after_choices"]) == 12
    assert len(wi_s["metric_diffs"]) >= 3

    r_wi_nl = client.post(
        f"/api/runs/{rid}/what_if",
        json={
            "question": "如果多考10分且不接受异地校区，预算降到2万会怎么样？",
            "use_llm": False,
        },
    )
    assert r_wi_nl.status_code == 200, r_wi_nl.text
    wi_n = r_wi_nl.json()
    assert wi_n["parse_mode"] == "deterministic_regex"
    assert wi_n["applied_patch"]["score_delta"] == 10
    assert wi_n["applied_patch"]["accept_remote_campus"] is False
    assert wi_n["applied_patch"]["max_annual_tuition"] == 20000

    # Verify EventStore snapshot was strictly untouched by What-If
    st_after_wi = client.get(f"/api/runs/{rid}").json()["state"]
    assert st_after_wi["version"] == before_version
    assert st_after_wi["state_hash"] == before_hash

    # 3. On-demand autonomous repair endpoint
    r_rep = client.post(f"/api/runs/{rid}/autonomous_repair", json={"max_repair_rounds": 1})
    assert r_rep.status_code == 200, r_rep.text
    rep_body = r_rep.json()
    assert rep_body["stress_summary"] is not None
    assert rep_body["state"]["version"] > before_version

    # 4. Multi-timestep market equilibrium API (n_timesteps=5)
    uid0 = rep_body["state"]["quant_result"]["choices"][0]["unit"]["unit_id"]
    r_ms = client.post(
        f"/api/runs/{rid}/market_sim",
        json={
            "shock_type": "rebound_squeeze",
            "title": "断档反弹冲击平衡测试",
            "target_unit_ids": [uid0],
            "intensity": 0.65,
            "n_applicants": 1200,
            "n_rounds": 4,
            "n_timesteps": 5,
            "equilibrium_damping": 0.45,
            "enable_deadline_panic": True,
            "use_llm_personas": False,
        },
    )
    assert r_ms.status_code == 200, r_ms.text
    ms = r_ms.json()
    assert ms["n_timesteps"] == 5
    assert len(ms["trajectory"]) == 5
    assert ms["trajectory"][0]["phase"] == "initial_shock"
    assert ms["trajectory"][-1]["phase"] == "deadline_panic"
