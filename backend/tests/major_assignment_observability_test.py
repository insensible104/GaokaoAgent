"""M01: unresolved in-group outcomes are missing labels, not safe/tail outcomes."""

import pytest

from evaluation.backtest_2025 import run_plan_backtest, summarize_backtests
from evaluation import ablation_2025
from evaluation.calibration import build_markdown_calibration_report, run_quant_calibration_records
from evaluation.schemas import ActualMajorGroupOutcome
from evaluation.slice_scoreboard import build_markdown_slice_scoreboard, build_slice_scoreboard
from evaluation.quant_lab import build_quant_lab_experiment, build_markdown_quant_lab_report
from evaluation.experiment_leaderboard import build_quant_lab_leaderboard
from models.game_matrix import MajorOption, VolunteerChoice, VolunteerPlan


def _case(name, *, major_ranks=None, utility=0.9, obey=True, rank=12000):
    plan = VolunteerPlan(
        user_rank=rank,
        choices=[VolunteerChoice(
            choice_index=1, school_code=name, school_name=name,
            major_group_code="201", major_choices=[MajorOption(major_name="CS", user_utility=utility)],
            obey_adjustment=obey, group_admission_prob=0.8,
            expected_major_utility=utility, tail_assignment_risk=0.1,
        )],
    )
    actual = ActualMajorGroupOutcome(
        school_code=name, school_name=name, major_group_code="201",
        actual_group_min_rank=15000, major_min_ranks=major_ranks or {},
    )
    result = run_plan_backtest(plan=plan, actual_outcomes=[actual], user_rank=rank, case_id=name)
    record = {"case_id": name, "user_rank": rank, "plan": plan.model_dump()}
    return result, record, actual


@pytest.mark.parametrize("major_ranks,obey", [({}, True), ({"CS": 11000}, True), ({"Other": 14000}, False)])
def test_admitted_but_unresolved_major_is_neither_safe_nor_confirmed_tail(major_ranks, obey):
    result, _, _ = _case("unknown", major_ranks=major_ranks, obey=obey)
    assert result.success is True  # Layer 1 is still a group-cutoff replay.
    assert result.tail_assignment_hit is None
    assert result.major_assignment_status == "unresolved"
    assert result.choice_outcomes[0].tail_assignment_hit is None
    assert result.choice_outcomes[0].major_assignment_status == "unresolved"
    assert result.metrics["major_assignment_unknown"] == 1
    assert result.metrics["tail_assignment_hit"] is None


def test_resolved_tail_and_acceptable_outcomes_retain_their_meaning():
    safe, _, _ = _case("acceptable", major_ranks={"CS": 15000})
    tail, _, _ = _case("tail", major_ranks={"CS": 15000}, utility=0.1)
    for result in (safe, tail):
        assert result.major_assignment_status == "resolved"
    assert safe.tail_assignment_hit is False
    assert tail.tail_assignment_hit is True
    missed, _, _ = _case("not_admitted", rank=16000)
    assert missed.major_assignment_status == "not_admitted"
    assert missed.tail_assignment_hit is False


def _mixed_cases():
    return [
        _case("unknown"),
        _case("acceptable", major_ranks={"CS": 15000}),
        _case("tail", major_ranks={"CS": 15000}, utility=0.1),
    ]


def test_plan_summary_exposes_unknown_and_resolved_denominators():
    summary = summarize_backtests([case[0] for case in _mixed_cases()])
    assert summary["case_count"] == 3
    assert summary["group_admitted_count"] == 3
    assert summary["major_assignment_resolved_count"] == 2
    assert summary["major_assignment_unknown_count"] == 1
    assert summary["tail_assignment_count"] == 1
    assert summary["tail_assignment_denominator"] == 2
    assert summary["tail_assignment_rate"] == 0.5
    assert summary["average_assigned_major_utility"] == 0.5
    assert summary["major_assignment_metrics_comparable"] is False


def test_all_unknown_summary_is_missing_not_zero_risk():
    summary = summarize_backtests([_case("unknown")[0]])
    assert summary["tail_assignment_denominator"] == 0
    assert summary["tail_assignment_rate"] is None
    assert summary["average_assigned_major_utility"] is None
    assert summary["blacklist_hit_rate"] is None
    assert summary["major_assignment_metrics_comparable"] is False


def test_calibration_preserves_assignment_unknowns_without_changing_group_labels():
    cases = _mixed_cases()
    report = run_quant_calibration_records(records=[case[1] for case in cases], actual_outcomes=[case[2] for case in cases])
    overall = report["overall"]
    assert overall["observed_admit_rate"] == 1.0
    assert overall["major_assignment_unknown_count"] == 1
    assert overall["tail_assignment_denominator"] == 2
    assert overall["tail_assignment_rate"] == 0.5
    assert report["choice_rows"][0]["tail_assignment_hit"] is None
    one = run_quant_calibration_records(records=[cases[0][1]], actual_outcomes=[cases[0][2]])
    assert one["overall"]["tail_assignment_rate"] is None
    assert "N/A" in build_markdown_calibration_report(one)


def test_slices_keep_unknown_out_of_assignment_rates_and_show_denominators():
    rows = [dict(case[0].model_dump(), variant="full", slice_tags=["fixture"]) for case in _mixed_cases()]
    summary = build_slice_scoreboard(rows)["rows"][0]
    assert summary["major_assignment_unknown_count"] == 1
    assert summary["tail_assignment_denominator"] == 2
    assert summary["tail_assignment_hit_rate"] == 0.5
    assert summary["average_assigned_major_utility"] == 0.5
    assert summary["major_assignment_metrics_comparable"] is False
    unknown = build_slice_scoreboard(rows[:1])
    assert unknown["rows"][0]["tail_assignment_hit_rate"] is None
    assert "N/A" in build_markdown_slice_scoreboard(unknown)


def test_legacy_rows_without_assignment_evidence_stay_unknown():
    row = {"variant": "full", "success": True, "tail_assignment_hit": False, "assigned_major_utility": 0.0}
    summary = build_slice_scoreboard([row])["rows"][0]
    assert summary["major_assignment_unknown_count"] == 1
    assert summary["tail_assignment_hit_rate"] is None


def test_all_unknown_ablation_exports_missing_rates_and_comparisons(monkeypatch):
    _, record, actual = _case("unknown")
    monkeypatch.setattr(ablation_2025, "_build_variant_plan", lambda **kwargs: kwargs["full_plan"])
    report = ablation_2025.run_ablation_backtest_records(
        records=[record], actual_outcomes=[actual], variants=["full", "same_plan_probe"],
    )
    assert report["summaries"]["full"]["tail_assignment_rate"] is None
    assert report["deltas_vs_full"]["same_plan_probe"]["tail_assignment_rate"] is None
    assert report["deltas_vs_full"]["same_plan_probe"]["success_rate"] == 0
    assert "N/A" in ablation_2025.build_markdown_ablation_report(report)
    assert report["summaries"]["full"]["legacy_assignment_consumers_require_migration"] is True


def test_unknown_first_hit_does_not_borrow_later_resolved_assignment():
    unknown, record, actual = _case("first_unknown")
    _, later_record, later_actual = _case("later_resolved", major_ranks={"CS": 15000})
    plan = VolunteerPlan.model_validate(record["plan"])
    later_choice = VolunteerPlan.model_validate(later_record["plan"]).choices[0]
    later_choice.choice_index = 2
    plan.choices.append(later_choice)
    result = run_plan_backtest(plan=plan, actual_outcomes=[actual, later_actual], user_rank=12000)
    assert result.first_hit_index == 1
    assert result.major_assignment_status == "unresolved"
    assert result.tail_assignment_hit is None
    assert result.choice_outcomes[1].major_assignment_status == "resolved"
    assert summarize_backtests([result])["major_assignment_unknown_count"] == 1


def test_nonadmitted_cases_do_not_dilute_resolved_assignment_denominator():
    tail, _, _ = _case("tail", major_ranks={"CS": 15000}, utility=0.1)
    missed, _, _ = _case("missed", rank=16000)
    summary = summarize_backtests([tail, missed])
    assert summary["success_rate"] == 0.5
    assert summary["tail_assignment_denominator"] == 1
    assert summary["tail_assignment_rate"] == 1.0
    assert summary["major_assignment_unknown_count"] == 0


def test_empty_summary_exposes_zero_observations_not_zero_assignment_risk():
    summary = summarize_backtests([])
    assert summary["case_count"] == 0
    assert summary["tail_assignment_denominator"] == 0
    assert summary["tail_assignment_rate"] is None


def test_quant_lab_cannot_promote_an_incomplete_assignment_candidate():
    baseline = summarize_backtests([_case("known", major_ranks={"CS": 15000})[0]])
    candidate = summarize_backtests([_case("unknown")[0]])
    candidate.update(preferred_major_hit_rate=1.0, average_assigned_major_utility=1.0)
    manifest = build_quant_lab_experiment(experiment_id="unknown-probe", ablation_summary={
        "summaries": {"full": baseline, "candidate": candidate},
    })
    assert manifest["promotion_gate"]["winners"] == []
    assert manifest["promotion_gate"]["candidates"][0]["passes_shadow_gate"] is False
    assert manifest["promotion_gate"]["candidates"][0]["tail_assignment_delta"] is None
    assert "N/A" in build_markdown_quant_lab_report(manifest)


def test_quant_lab_digest_preserves_unknown_gate_and_leaderboard_has_no_winner():
    summary = summarize_backtests([_case("unknown")[0]])
    manifest = build_quant_lab_experiment(experiment_id="unknown-only", backtest_summary=summary)
    assert manifest["metric_digest"]["backtest"]["assignment_metric_version"] == "resolved-assignment-v2"
    leaderboard = build_quant_lab_leaderboard([manifest])
    assert leaderboard["rows"][0]["composite_score"] is None
    assert leaderboard["rows"][0]["rank"] is None
    assert leaderboard["best_experiment_id"] is None
    assert leaderboard["rows"][0]["recommendation"] == "incomplete_assignment_labels"


def test_incomplete_critical_slice_blocks_otherwise_complete_aggregate():
    complete = summarize_backtests([_case("known", major_ranks={"CS": 15000})[0]])
    candidate = dict(complete, preferred_major_hit_rate=1.0)
    unknown_slice = build_slice_scoreboard([dict(_case("unknown")[0].model_dump(), variant="candidate", slice_tags=["rank_boundary_or_lower"])])["rows"][0]
    baseline_slice = dict(unknown_slice, variant="full", major_assignment_metrics_comparable=True)
    manifest = build_quant_lab_experiment(experiment_id="slice-probe", ablation_summary={
        "summaries": {"full": complete, "candidate": candidate},
        "slice_scoreboard": {"rows": [baseline_slice, unknown_slice]},
    })
    assert manifest["promotion_gate"]["winners"] == []
    assert manifest["promotion_gate"]["slice_guardrails"]["status"] == "blocked"
    assert "N/A" in build_markdown_quant_lab_report(manifest)


def test_v2_and_legacy_assignment_denominators_cannot_be_compared_or_ranked():
    complete = summarize_backtests([_case("known", major_ranks={"CS": 15000})[0]])
    complete["preferred_major_hit_rate"] = 1.0
    legacy = {key: complete[key] for key in ("case_count", "success_rate", "blacklist_hit_rate", "tail_assignment_rate", "preferred_major_hit_rate", "average_assigned_major_utility")}
    legacy["preferred_major_hit_rate"] = 0.5
    report = build_quant_lab_experiment(experiment_id="mixed", ablation_summary={"summaries": {"full": legacy, "new": complete}})
    assert report["promotion_gate"]["winners"] == []
    assert report["promotion_gate"]["candidates"][0]["preferred_major_delta"] is None
    leaderboard = build_quant_lab_leaderboard([
        build_quant_lab_experiment(experiment_id="legacy", backtest_summary=legacy),
        build_quant_lab_experiment(experiment_id="new", backtest_summary=complete),
    ], baseline_experiment_id="legacy")
    assert leaderboard["best_experiment_id"] is None
    assert all(row["rank"] is None for row in leaderboard["rows"])
    assert next(row for row in leaderboard["rows"] if row["experiment_id"] == "new")["preferred_major_hit_rate_delta_vs_baseline"] is None
