"""Unobserved major assignments cannot become zero-risk audit evidence."""

import pytest

from evaluation.claim_readiness import build_claim_readiness
from evaluation.improvement_audit import build_improvement_audit


def _healthy_backtest():
    return {
        "case_count": 30,
        "success_rate": 1.0,
        "sliding_rate": 0.0,
        "preferred_major_hit_rate": 0.8,
        "blacklist_hit_rate": 0.0,
        "tail_assignment_rate": 0.0,
        "wasted_score_rate": 0.0,
    }


def _incomplete_assignment_metrics():
    return {
        "assignment_metric_version": "resolved-assignment-v2",
        "major_assignment_metrics_comparable": False,
        "major_assignment_metrics_status": "incomplete_assignments",
        "major_assignment_resolved_count": 1,
        "major_assignment_unknown_count": 29,
        "assignment_metric_denominator": "resolved_admitted",
        "assignment_outcome_basis": "cutoff_replay_proxy",
    }


def _complete_assignment_metrics():
    return {
        **_incomplete_assignment_metrics(),
        "major_assignment_metrics_comparable": True,
        "major_assignment_metrics_status": "complete",
        "major_assignment_resolved_count": 30,
        "major_assignment_unknown_count": 0,
    }


def test_improvement_audit_blocks_incomplete_assignment_rates_without_changing_success():
    summary = {**_healthy_backtest(), **_incomplete_assignment_metrics()}
    summary["blacklist_hit_rate"] = summary["tail_assignment_rate"] = None

    result = build_improvement_audit(backtest_summary=summary)

    assert result["status"] == "blocked_for_agency_grade_claims"
    blocker = next(row for row in result["findings"] if row["area"] == "major_assignment_observability")
    assert blocker["severity"] == "P0"
    assert blocker["evidence"]["major_assignment_unknown_count"] == 29
    assert not any(row["evidence"].get("metric") == "success_rate" for row in result["findings"])
    assert summary["success_rate"] == 1.0
    assert summary["tail_assignment_rate"] is None


def _claim_manifest():
    return {
        "metric_digest": {
            "backtest": _healthy_backtest(),
            "benchmark_coverage": {"status": "ready", "coverage_score": 1.0},
            "calibration": {"brier_score": 0.1},
            "failure_mining": {"failure_case_rate": 0.0},
            "improvement_audit": {"blocker_count": 0},
        },
        "promotion_gate": {"slice_guardrails": {"status": "passed"}},
    }


@pytest.mark.parametrize("risk_value", [None, 0.0])
def test_claim_gate_rejects_incomplete_assignments_even_when_conditional_rates_look_safe(risk_value):
    manifest = _claim_manifest()
    manifest["metric_digest"]["backtest"].update({
        **_incomplete_assignment_metrics(),
        "blacklist_hit_rate": risk_value,
        "tail_assignment_rate": risk_value,
    })

    result = build_claim_readiness(manifest)
    checks = {row["name"]: row for row in result["checks"]}

    assert result["status"] == "blocked_for_agency_grade_claims"
    assert not checks["major_assignment_observability"]["passed"]
    for metric in ("preferred_major_hit_rate", "blacklist_hit_rate", "tail_assignment_rate"):
        assert not checks[metric]["passed"]
    assert checks["tail_assignment_rate"]["evidence"] == risk_value
    assert checks["success_rate"]["passed"]
    assert checks["calibration_brier_score"]["passed"]


def test_claim_gate_checks_calibration_assignment_metadata_without_changing_brier():
    manifest = _claim_manifest()
    manifest["metric_digest"]["calibration"].update(_incomplete_assignment_metrics())

    result = build_claim_readiness(manifest)
    checks = {row["name"]: row for row in result["checks"]}

    assert result["status"] == "blocked_for_agency_grade_claims"
    assert checks["calibration_brier_score"]["passed"]


def test_unversioned_historical_snapshot_keeps_existing_claim_semantics():
    assert build_claim_readiness(_claim_manifest())["status"] == "agency_candidate_claim"
    assert build_improvement_audit(backtest_summary=_healthy_backtest())["status"] == "on_track"


def test_improvement_audit_blocks_calibration_assignment_gap_but_retains_calibration_findings():
    result = build_improvement_audit(calibration_summary={"overall": {
        **_incomplete_assignment_metrics(), "brier_score": 0.5,
    }})

    assert result["status"] == "blocked_for_agency_grade_claims"
    assert any(row["evidence"].get("metric") == "brier_score" for row in result["findings"])


@pytest.mark.parametrize("incomplete_variant", ["full", "candidate"])
def test_ablation_cannot_call_null_risk_deltas_an_improvement(incomplete_variant):
    complete = {**_healthy_backtest(), **_complete_assignment_metrics()}
    summaries = {"full": dict(complete), "candidate": dict(complete)}
    summaries[incomplete_variant].update(_incomplete_assignment_metrics())
    ablation = {
        "summaries": summaries,
        "deltas_vs_full": {"candidate": {
            "success_rate": 0.04, "preferred_major_hit_rate": None,
            "tail_assignment_rate": None, "blacklist_hit_rate": None,
        }},
    }

    result = build_improvement_audit(ablation_summary=ablation)

    assert result["status"] == "blocked_for_agency_grade_claims"
    assert not any(row["area"] == "ablation" for row in result["findings"])
    assert ablation["deltas_vs_full"]["candidate"]["success_rate"] == 0.04


def test_complete_versioned_metrics_remain_eligible_for_existing_checks():
    manifest = _claim_manifest()
    manifest["metric_digest"]["backtest"].update(_complete_assignment_metrics())
    assert build_claim_readiness(manifest)["status"] == "agency_candidate_claim"
    assert build_improvement_audit(backtest_summary=manifest["metric_digest"]["backtest"])["status"] == "on_track"


def test_comparable_flag_cannot_override_unknown_assignment_count():
    manifest = _claim_manifest()
    manifest["metric_digest"]["backtest"].update({
        **_incomplete_assignment_metrics(), "major_assignment_metrics_comparable": True,
    })
    assert build_claim_readiness(manifest)["status"] == "blocked_for_agency_grade_claims"
    assert build_improvement_audit(backtest_summary=manifest["metric_digest"]["backtest"])["status"] == "blocked_for_agency_grade_claims"


def test_ablation_rejects_comparison_between_old_and_new_assignment_denominators():
    result = build_improvement_audit(ablation_summary={
        "summaries": {
            "full": _healthy_backtest(),
            "candidate": {**_healthy_backtest(), **_complete_assignment_metrics()},
        },
        "deltas_vs_full": {"candidate": {
            "success_rate": 0.04, "preferred_major_hit_rate": 0.1,
            "blacklist_hit_rate": 0.0, "tail_assignment_rate": 0.0,
        }},
    })
    assert result["status"] == "blocked_for_agency_grade_claims"
    assert not any(row["area"] == "ablation" for row in result["findings"])
