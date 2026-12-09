"""Portability proof: zero-adjustment Zhejiang single-major ProvinceAdapter running on unmodified core/."""

from __future__ import annotations

from pathlib import Path

from gaokao_v2.core.event_store import EventStore
from gaokao_v2.core.harness import AgentHarness
from gaokao_v2.core.schemas import ConcessionProfile, RunStatus
from gaokao_v2.domains.gaokao.evidence_store import LocalCuratedEvidenceConnector
from gaokao_v2.domains.gaokao.mock_zhejiang_adapter import MockZhejiangAdapter
from gaokao_v2.domains.gaokao.quant_engine import QuantEngine


def test_zhejiang_zero_adjustment_plugin_runs_unmodified_core(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "zhejiang.db")
    harness = AgentHarness(
        store=store,
        province_adapter=MockZhejiangAdapter(),
        quant_engine=QuantEngine(),
        evidence_connector=LocalCuratedEvidenceConnector(),
    )
    state = harness.start_run(
        ConcessionProfile(
            province="浙江",
            subject_group="物理+化学",
            score=655,
            target_year=2026,
            preferred_majors=["计算机"],
            delivery_mode="self_service_draft",
        ),
        run_id="t_zj_1",
    )
    assert state.status == RunStatus.COMPLETED_DRAFT
    assert state.quant_result is not None
    assert len(state.quant_result.choices) >= 2
    first = state.quant_result.choices[0]
    assert first.unit.has_internal_adjustment is False
    assert first.intra_unit.risk_tier == "NO_ADJUSTMENT_SINGLE_MAJOR"

    replay = harness.replay("t_zj_1")
    assert replay.verified is True

    exported = harness.export_deliverable("t_zj_1")
    assert exported["allowed"] is True
    assert "浙江工业大学" in exported["markdown_report"] or "杭州电子科技大学" in exported["markdown_report"]
