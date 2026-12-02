"""Unknown assignment is an evidence gap, never a resolved tail improvement."""
import pytest

from evaluation.failure_mining import (
    build_markdown_failure_mining, mine_ablation_failure_deltas, mine_backtest_failures,
)


def outcome(status="unresolved", **updates):
    row = {"case_id": "case", "variant": "full", "success": True, "sliding": False,
           "assignment_metric_version": "resolved-assignment-v2",
           "major_assignment_status": status, "tail_assignment_hit": None,
           "preferred_major_hit": False, "assigned_major_utility": None}
    row.update(updates)
    return row


@pytest.mark.parametrize("utility", [None, 0.0])
def test_unknown_is_visible_without_being_a_confirmed_bad_major(utility):
    result = mine_backtest_failures([outcome(assigned_major_utility=utility)])
    assert result["worst_cases"][0]["failure_reasons"] == ["unresolved_major"]
    assert result["major_assignment_unknown_count"] == 1
    assert result["major_assignment_metrics_comparable"] is False
    assert "N/A" in build_markdown_failure_mining(result)
    assert "preferred_major_miss" not in str(result["failure_buckets"])


@pytest.mark.parametrize("unknown_variant", [False, True])
def test_assignment_change_is_not_compared_when_one_side_is_unknown(unknown_variant):
    known = outcome("resolved", tail_assignment_hit=True, assigned_major_utility=0.1)
    unknown = outcome()
    baseline, variant = (known, unknown) if unknown_variant else (unknown, known)
    variant["variant"] = "candidate"
    result = mine_ablation_failure_deltas([baseline, variant])
    buckets = result["variant_failure_deltas"].get("candidate", [])
    assert not any("tail_assignment" in row["bucket"] for row in buckets)
    assert result["assignment_comparison_skipped"] == [{"case_id": "case", "variant": "candidate"}]
    assert result["major_assignment_metrics_comparable"] is False


def test_independent_sliding_failure_is_still_compared():
    baseline = outcome()
    variant = outcome("not_admitted", variant="candidate", success=False, sliding=True)
    result = mine_ablation_failure_deltas([baseline, variant])
    assert {"bucket": "new_sliding", "case_count": 1} in result["variant_failure_deltas"]["candidate"]


def test_unversioned_history_retains_original_mining_behavior():
    row = {"case_id": "historical", "success": True, "preferred_major_hit": False,
           "tail_assignment_hit": True, "assigned_major_utility": 0.1}
    result = mine_backtest_failures([row])
    assert result["worst_cases"][0]["failure_reasons"] == ["tail_assignment", "preferred_major_miss"]


def test_changed_metric_version_does_not_claim_resolved_tail_failure():
    baseline = {"case_id": "case", "variant": "full", "success": True,
                "tail_assignment_hit": True, "preferred_major_hit": False}
    candidate = outcome("resolved", variant="candidate", tail_assignment_hit=False,
                        preferred_major_hit=True, assigned_major_utility=1.0)
    result = mine_ablation_failure_deltas([baseline, candidate])
    assert result["variant_failure_deltas"] == {}
    assert result["major_assignment_metrics_comparable"] is False
