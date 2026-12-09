"""5 Chaos Fault Injection tests + Walk-Forward Calibration sanity suite."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import httpx
import pytest

from gaokao_v2.core.event_store import EventStore, VersionConflictError
from gaokao_v2.core.harness import AgentHarness, InvalidWaitTokenError
from gaokao_v2.core.model_client import OpenAICompatibleModelClient
from gaokao_v2.core.schemas import ConcessionProfile, EventType, RunStatus
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.guangdong_adapter import GuangdongAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine
from gaokao_v2.eval.walkforward_eval import run_walkforward_calibration


def test_chaos_suite_five_fault_injection_scenarios(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = tmp_path / "chaos.db"
    store = EventStore(db)
    harness = AgentHarness(
        store=store,
        province_adapter=GuangdongAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )

    # Chaos 1: Crash after INTENT_RECORDED -> recovery reconciles cleanly with zero duplicate corruption
    s_wait = harness.start_run(
        ConcessionProfile(province="广东", subject_group="物理", rank=None, delivery_mode="counselor_signoff"),
        run_id="chaos_1",
    )
    assert s_wait.status == RunStatus.WAITING_USER_INPUT
    wt = s_wait.pending_wait.wait_token if s_wait.pending_wait else ""

    store.append_event(
        "chaos_1",
        EventType.INTENT_RECORDED,
        {"intent_id": "crash_before_outcome", "action": "quant_recall_and_evaluate", "args_hash": "00", "attempt": 1},
        expected_version=s_wait.version,
        idempotency_key="chaos_crash_1",
        intent_id="crash_before_outcome",
    )
    recovered = harness.recover_unsettled_intents("chaos_1")
    # Missing rank still cleanly suspends without hallucinating output
    assert recovered.status == RunStatus.WAITING_USER_INPUT

    # Chaos 2: Duplicate / stale wait_token is rejected with InvalidWaitTokenError;
    # stale expected_version with matching wait_token=None raises VersionConflictError
    s_resumed_1 = harness.resume(
        "chaos_1",
        action="user_input",
        expected_version=recovered.version,
        wait_token=recovered.pending_wait.wait_token if recovered.pending_wait else wt,
        payload={"rank": 12000},
    )
    assert s_resumed_1.status == RunStatus.WAITING_REVIEW
    with pytest.raises((InvalidWaitTokenError, VersionConflictError)):
        harness.resume(
            "chaos_1",
            action="user_input",
            expected_version=recovered.version,
            wait_token=recovered.pending_wait.wait_token if recovered.pending_wait else wt,
            payload={"rank": 12000},
        )
    with pytest.raises(VersionConflictError):
        harness.resume(
            "chaos_1",
            action="user_input",
            expected_version=recovered.version,
            wait_token=None,
            payload={"rank": 12000},
        )

    # Chaos 3: Concurrent stale expected_version rejected on counselor signoff
    with pytest.raises(VersionConflictError):
        harness.resume(
            "chaos_1",
            action="counselor_signoff",
            expected_version=s_resumed_1.version - 1,
            payload={"decision": "approved", "note": "stale"},
        )

    # Chaos 4: LLM HTTP timeout/error degrades explicitly to mode='fallback' with fallback_reason (never silent, never raises)
    monkeypatch.setenv("LLM_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-timeout-key")

    def _timeout_post(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise httpx.TimeoutException("simulated timeout")

    monkeypatch.setattr(httpx.Client, "post", _timeout_post)
    mc = OpenAICompatibleModelClient(store=store, vcr_mode="off", timeout_seconds=0.5)
    resp = mc.complete_json(prompt="hi", system="sys", schema_name="chaos_timeout")
    assert resp.mode == "fallback"
    assert "TimeoutException" in (resp.fallback_reason or "")

    # Chaos 5: Snapshot tampering in SQLite caught immediately by chained SHA256 verify_replay
    conn = sqlite3.connect(db)
    conn.execute("UPDATE runs SET status = 'COMPLETED_SIGNED' WHERE run_id = 'chaos_1'")
    conn.commit()
    conn.close()
    replay = harness.replay("chaos_1")
    assert replay.verified is False
    assert any("snapshot_status_mismatch" in m for m in replay.mismatches)


def test_walkforward_point_in_time_calibration_metrics() -> None:
    res = run_walkforward_calibration(save_summary=False)
    assert res["cases"] == 228
    assert res["evaluated_group_pairs"] > 1000
    assert 0.0 <= res["interval_coverage_80pct"] <= 1.0
    assert 0.0 <= res["interval_coverage_90pct"] <= 1.0
    assert res["interval_coverage_90pct"] >= res["interval_coverage_80pct"]
    assert 0.0 <= res["brier_score"] <= 1.0
    assert 0.0 <= res["ece_10bin"] <= 1.0
    assert 0.0 <= res["oracle_regret_mean"] <= 1.0
