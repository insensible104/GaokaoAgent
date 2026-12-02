"""History admission invariants; fixtures are construction evidence only."""
from pathlib import Path

import pandas as pd
import pytest

from engines.group_year_history import (
    HistoryAdmissionError,
    build_group_year_history,
    require_forecast_history,
    normalize_history_rows,
)
from engines.monte_carlo_sim import (
    monte_carlo_admission_probability,
    monte_carlo_with_skewed_distribution,
)
from engines.probability import calculate_admission_probability
from engines.quant_engine import GaokaoQuantEngine


def official_rows():
    rows = pd.DataFrame([
        dict(province="fixture-province", subject_group="物理", school_code="10536",
             school="fixture-school", major_group="205", year=year,
             official_cutoff_rank=rank, rank_kind="official_group_cutoff",
             rank_source=f"fixture://official/{year}", group_quota=50,
             lineage_status="same", lineage_target_year=2025,
             available_at="2025-05-01T00:00:00+08:00",
             lineage_source=f"fixture://lineage/{year}-2025")
        for year, rank in [(2022, 50000), (2023, 52000), (2024, 51000)]
    ])
    rows.attrs["forecast_as_of"] = "2025-06-01T00:00:00+08:00"
    return rows


@pytest.fixture(scope="module")
def real_engine():
    return GaokaoQuantEngine(str(Path(__file__).parents[1] / "data"))


def test_real_51_major_rows_form_one_unusable_annual_bucket(real_engine):
    history = real_engine.get_major_group_history(
        "长沙理工大学", "205", years=[2024], target_year=2025,
    )
    assert history.year.tolist() == [2024]
    assert history.iloc[0].raw_row_count == 51
    assert len(history.iloc[0].raw_rows) == 51
    assert history.iloc[0].rank_kind == "major_rank_proxy"
    assert pd.isna(history.iloc[0].min_rank)
    assert not history.attrs["history_admission"]["forecast_eligible"]
    assert history.attrs["history_admission"]["annual_bucket_count"] == 1
    assert history.attrs["history_admission"]["admitted_observation_count"] == 0
    assert "missing_identity:province" in history.iloc[0].issues
    assert "unknown_lineage" in history.iloc[0].issues
    sources = history.iloc[0].raw_rows
    assert all(row["_source_file"].endswith("2024_physics.csv") for row in sources)
    assert len({row["_source_record"] for row in sources}) == 51
    assert all(len(row["_source_sha256"]) == 64 for row in sources)


def test_row_order_does_not_change_annual_input_or_forecast():
    raw = pd.concat([official_rows()] * 17, ignore_index=True)
    first = build_group_year_history(raw, target_year=2025)
    shuffled = build_group_year_history(raw.sample(frac=1, random_state=42), target_year=2025)
    pd.testing.assert_frame_equal(first, shuffled)
    assert first.attrs == shuffled.attrs
    assert first.year.tolist() == [2022, 2023, 2024]
    assert first.quota.tolist() == [50, 50, 50]  # repeated group quotas are not summed
    assert calculate_admission_probability(50000, first) == calculate_admission_probability(50000, shuffled)


def test_51_repeated_official_group_records_still_count_as_one_year():
    raw = pd.concat([official_rows().tail(1)] * 51, ignore_index=True)
    history = require_forecast_history(raw, target_year=2025)
    assert history.year.tolist() == [2024]
    assert history.attrs["history_admission"]["annual_observation_count"] == 1
    assert history.iloc[0].raw_row_count == 51
    assert history.iloc[0].quota == 50


def test_target_and_future_years_never_enter_history():
    raw = official_rows()
    raw.loc[0, "year"] = 2025
    raw.loc[1, "year"] = 2026
    history = build_group_year_history(raw, target_year=2025)
    assert history.year.tolist() == [2024]
    assert history.attrs["history_admission"]["excluded_rows"] == {"not_before_target": 2}
    engine = GaokaoQuantEngine.__new__(GaokaoQuantEngine)
    engine.available_years = [2021, 2022, 2023, 2024]
    assert engine.get_historical_years(target_year=2022) == [2021]
    assert engine.get_historical_years(target_year=2021) == []
    engine.available_years = []
    assert engine.get_historical_years(target_year=2022) == []


def test_explicit_year_list_cannot_override_target(real_engine):
    history = real_engine.get_major_group_history(
        "长沙理工大学", "205", years=[2022, 2024], target_year=2023,
    )
    assert history.year.tolist() == [2022]


def test_proxy_cannot_be_promoted_by_legacy_min_rank_or_kind():
    raw = official_rows().drop(columns=["official_cutoff_rank"])
    raw["min_rank"] = [50000, 52000, 51000]
    history = build_group_year_history(raw, target_year=2025)
    assert history.min_rank.isna().all()
    assert set(history.rank_kind) == {"major_rank_proxy"}
    with pytest.raises(HistoryAdmissionError, match="proxy"):
        require_forecast_history(history)


@pytest.mark.parametrize("field,value", [
    ("lineage_status", None), ("lineage_source", None),
    ("lineage_status", "split"), ("lineage_target_year", 2024),
])
def test_unproven_or_unsupported_lineage_cannot_connect_years(field, value):
    raw = official_rows()
    raw[field] = value
    history = build_group_year_history(raw, target_year=2025)
    assert history.year.tolist() == [2022, 2023, 2024]
    with pytest.raises(HistoryAdmissionError, match="lineage"):
        require_forecast_history(history)


@pytest.mark.parametrize("consumer", [
    calculate_admission_probability, monte_carlo_admission_probability,
    monte_carlo_with_skewed_distribution,
])
def test_all_probability_paths_reject_raw_proxy_and_missing_target(consumer, real_engine):
    history = real_engine.get_major_group_history("长沙理工大学", "205", years=[2024], target_year=2025)
    with pytest.raises(HistoryAdmissionError):
        consumer(50000, history)
    with pytest.raises(HistoryAdmissionError, match="target_year"):
        consumer(50000, official_rows())


@pytest.mark.parametrize("consumer", [
    calculate_admission_probability, monte_carlo_admission_probability,
    monte_carlo_with_skewed_distribution,
])
def test_valid_official_fixture_passes_shared_boundary(consumer):
    result = consumer(50000, official_rows(), target_year=2025)
    metadata = result["history_admission"] if isinstance(result, dict) else result.history_admission
    assert metadata["annual_observation_count"] == 3
    assert metadata["target_year"] == 2025
    assert metadata["rank_kind"] == "official_group_cutoff"
    assert metadata["calibration_status"] == "not_validated"


def test_full_key_separates_province_subject_school_and_group():
    raw = official_rows().tail(1)
    variations = [raw]
    for field in ["province", "subject_group", "school_code", "major_group"]:
        other = raw.copy()
        other[field] = "other"
        variations.append(other)
    history = build_group_year_history(pd.concat(variations), target_year=2025)
    assert len(history) == 5
    with pytest.raises(HistoryAdmissionError, match="multiple_group_identities"):
        require_forecast_history(history)


@pytest.mark.parametrize("field,value,reason", [
    ("rank_source", None, "missing_rank_source"),
    ("group_quota", None, "missing_group_quota"),
    ("official_cutoff_rank", float("inf"), "invalid_official_cutoff"),
    ("official_cutoff_rank", -1, "invalid_official_cutoff"),
])
def test_missing_or_invalid_data_is_explicit(field, value, reason):
    raw = official_rows()
    raw[field] = value
    history = build_group_year_history(raw, target_year=2025)
    with pytest.raises(HistoryAdmissionError, match=reason):
        require_forecast_history(history)


def test_conflicting_official_rows_are_not_averaged():
    raw = official_rows().tail(1)
    conflict = raw.copy()
    conflict["official_cutoff_rank"] = 99999
    history = build_group_year_history(pd.concat([raw, conflict]), target_year=2025)
    assert len(history) == 1
    assert pd.isna(history.iloc[0].min_rank)
    with pytest.raises(HistoryAdmissionError, match="conflicting_official_cutoff"):
        require_forecast_history(history)


def test_revalidation_uses_original_rows_and_cannot_hide_bad_input():
    history = build_group_year_history(official_rows(), target_year=2025)
    history.loc[:, "min_rank"] = 1
    admitted = require_forecast_history(history)
    assert admitted.min_rank.tolist() == [50000, 52000, 51000]
    with pytest.raises(HistoryAdmissionError, match="target_year_mismatch"):
        require_forecast_history(history, target_year=2024)


@pytest.mark.parametrize("bad_year", [None, "bad", 2024.5, float("inf"), 0])
def test_invalid_year_is_rejected_even_after_annualization(bad_year):
    raw = official_rows()
    raw["year"] = raw.year.astype(object)
    raw.loc[0, "year"] = bad_year
    history = build_group_year_history(raw, target_year=2025)
    assert history.year.tolist() == [2023, 2024]
    assert history.attrs["history_admission"]["excluded_rows"] == {"invalid_year": 1}
    with pytest.raises(HistoryAdmissionError, match="invalid_year"):
        require_forecast_history(history)


def test_empty_input_has_explicit_rejection():
    history = build_group_year_history(pd.DataFrame(), target_year=2025)
    assert history.empty
    with pytest.raises(HistoryAdmissionError, match="no_prior_observations"):
        require_forecast_history(history)


def test_game_agent_does_not_retry_or_reuse_plan_after_history_rejection(monkeypatch, real_engine):
    from agents import game_agent
    from models.user_profile import UserProfile

    monkeypatch.setenv("GAOKAO_TARGET_YEAR", "2023")
    monkeypatch.setattr(game_agent, "GaokaoQuantEngine", lambda **kwargs: real_engine)
    candidate = pd.DataFrame([{
        "school": "长沙理工大学", "school_code": "10536", "major_group": "205",
        "major": ["计算机类"], "min_rank": 50000, "quota": 10,
    }])
    captured = {}

    def search(**kwargs):
        captured.update(kwargs)
        return candidate

    def forbidden(*args, **kwargs):
        pytest.fail("rejected history reached probability/fallback/portfolio")

    monkeypatch.setattr(real_engine, "search_major_groups", search)
    monkeypatch.setattr(game_agent, "monte_carlo_admission_probability", forbidden)
    monkeypatch.setattr(game_agent, "calculate_admission_probability", forbidden)
    monkeypatch.setattr(game_agent, "_attach_online_plan_changes", forbidden)
    result = game_agent.game_agent_node({
        "user_profile": UserProfile(score=550, rank=50000, subject_group="物理"),
        "game_matrix": object(), "report_draft": object(),
    })
    assert captured["target_year"] == 2023
    assert result["game_matrix"] is None
    assert result["report_draft"] is None
    assert result["quantitative_blocker"]["code"] == "history_not_admitted"
    assert result["quantitative_blocker"]["target_year"] == 2023
    assert not result["audit_result"].is_approved
    assert any("[BLOCKED]" in line for line in result["debug_logs"])
    assert any("rank_proxy_only" in line for line in result["debug_logs"])


def test_mixed_alias_rows_cannot_hide_conflicting_official_cutoff():
    canonical = official_rows().tail(1)
    alias = canonical.rename(columns={
        "province": "省份", "subject_group": "科类", "school": "院校名称",
        "school_code": "代码", "major_group": "专业组", "year": "年份",
    })
    alias["official_cutoff_rank"] = 99999
    engine = GaokaoQuantEngine.__new__(GaokaoQuantEngine)
    engine.raw_df = normalize_history_rows(pd.concat([canonical, alias], ignore_index=True))
    engine.available_years = [2024]
    history = engine.get_major_group_history("fixture-school", "205", target_year=2025)
    assert history.iloc[0].raw_row_count == 2
    with pytest.raises(HistoryAdmissionError, match="conflicting_official_cutoff"):
        require_forecast_history(history)


@pytest.mark.parametrize("canonical_year,alias_year", [(2024, 2025), (2025, 2024)])
def test_conflicting_year_alias_is_never_accepted(canonical_year, alias_year):
    raw = official_rows().tail(1).copy()
    raw["year"] = canonical_year
    raw["年份"] = alias_year
    engine = GaokaoQuantEngine.__new__(GaokaoQuantEngine)
    engine.raw_df = normalize_history_rows(raw)
    engine.available_years = [2024, 2025]
    history = engine.get_major_group_history("fixture-school", "205", target_year=2025)
    with pytest.raises(HistoryAdmissionError, match="conflicting_alias:year"):
        require_forecast_history(history)


def test_conflicting_group_alias_cannot_escape_query():
    raw = official_rows().tail(1).copy()
    raw["major_group"] = "999"
    raw["专业组"] = "205"
    engine = GaokaoQuantEngine.__new__(GaokaoQuantEngine)
    engine.raw_df = normalize_history_rows(raw)
    engine.available_years = [2024]
    history = engine.get_major_group_history("fixture-school", "205", target_year=2025)
    assert len(history) == 1
    with pytest.raises(HistoryAdmissionError, match="conflicting_alias:major_group"):
        require_forecast_history(history)


def test_game_agent_clears_stale_results_when_no_past_candidates(monkeypatch, real_engine):
    from agents import game_agent
    from models.user_profile import UserProfile

    monkeypatch.setenv("GAOKAO_TARGET_YEAR", "2021")
    monkeypatch.setattr(game_agent, "GaokaoQuantEngine", lambda **kwargs: real_engine)
    result = game_agent.game_agent_node({
        "user_profile": UserProfile(score=550, rank=50000, subject_group="物理"),
        "game_matrix": object(), "report_draft": object(),
    })
    assert result["game_matrix"] is None
    assert result["report_draft"] is None
    assert result["quantitative_blocker"]["code"] == "no_historical_candidates"
    assert not result["audit_result"].is_approved
    assert any("未找到" in line for line in result["debug_logs"])


@pytest.mark.parametrize("as_of", [None, "2025-06-01", "invalid", "2026-01-01T00:00:00Z"])
def test_missing_ambiguous_or_post_target_as_of_is_rejected(as_of):
    raw = official_rows()
    raw.attrs.clear()
    history = build_group_year_history(raw, target_year=2025, as_of=as_of)
    with pytest.raises(HistoryAdmissionError, match="as_of"):
        require_forecast_history(history)


@pytest.mark.parametrize("available_at", [None, "2025-05-01", "invalid", "2025-06-02T00:00:00+08:00"])
def test_missing_or_future_evidence_availability_is_rejected(available_at):
    raw = official_rows()
    raw["available_at"] = available_at
    history = build_group_year_history(raw, target_year=2025)
    with pytest.raises(HistoryAdmissionError, match="available_at|unavailable_as_of"):
        require_forecast_history(history)


def test_as_of_cannot_be_changed_after_history_is_built():
    history = build_group_year_history(official_rows(), target_year=2025)
    with pytest.raises(HistoryAdmissionError, match="as_of_mismatch"):
        calculate_admission_probability(50000, history, as_of="2025-07-01T00:00:00Z")


@pytest.mark.parametrize("failure_mode,reason", [
    ("low_probability", "admission_probability_below_threshold"),
    ("blacklist", "all_majors_blacklisted"),
    ("score", "major_scoring_failed"),
    ("numeric", "probability_computation_failed"),
    ("empty_fallback", "probability_fallback_empty"),
    ("success", None),
])
def test_admitted_history_without_eligible_candidates_stays_blocked(monkeypatch, failure_mode, reason):
    from types import SimpleNamespace
    from agents import game_agent
    from models.user_profile import UserProfile

    candidate = pd.DataFrame([{
        "school": "fixture-school", "school_code": "10536", "major_group": "205",
        "major": ["计算机类"], "min_rank": 50000, "quota": 50,
    }])
    history = build_group_year_history(official_rows(), target_year=2025)
    engine = SimpleNamespace(
        search_major_groups=lambda **kwargs: candidate,
        get_major_group_history=lambda **kwargs: history,
    )
    monkeypatch.setenv("GAOKAO_TARGET_YEAR", "2025")
    monkeypatch.setenv("GAOKAO_AS_OF", "2025-06-01T00:00:00+08:00")
    monkeypatch.setattr(game_agent, "GaokaoQuantEngine", lambda **kwargs: engine)
    monkeypatch.setattr(game_agent.EnrollmentPlanLoader, "get_major_group_options", lambda *args, **kwargs: [])
    monkeypatch.setattr(game_agent, "inspect_recommendation_data_vintage", lambda *args, **kwargs:
                        SimpleNamespace(model_dump=lambda: {"target_year": 2025}))

    def fail_numeric(**kwargs):
        raise ValueError("fixture numerical failure")

    mc_result = SimpleNamespace(
        admission_prob=0.1 if failure_mode == "low_probability" else 0.8,
        min_rank_pred=51000, ci_lower=48000, ci_upper=54000,
        volatility_std=1000, z_score=1.0, skewness=0,
    )
    monkeypatch.setattr(game_agent, "monte_carlo_admission_probability",
                        fail_numeric if failure_mode in {"numeric", "empty_fallback"} else lambda **kwargs: mc_result)
    monkeypatch.setattr(game_agent, "calculate_admission_probability",
                        (lambda **kwargs: None) if failure_mode == "empty_fallback" else fail_numeric)
    monkeypatch.setattr(game_agent, "_calibrate_online_probability", lambda prob, *args, **kwargs: (prob, {}))
    monkeypatch.setattr(game_agent, "score_school_major_signal",
                        lambda **kwargs: SimpleNamespace(average_score=0 if failure_mode == "score" else 80,
                                                         tradeoff_label="fixture"))

    def no_portfolio(*args, **kwargs):
        pytest.fail("empty eligible candidates reached portfolio construction")

    monkeypatch.setattr(game_agent, "_attach_online_plan_changes",
                        (lambda *args, **kwargs: 0) if failure_mode == "success" else no_portfolio)
    if failure_mode == "success":
        mix = {"rush": 0, "target": 1, "safe": 0}
        monkeypatch.setattr(game_agent, "RLRuntimePolicy", lambda: SimpleNamespace(
            get_recommendation_mix=lambda *args: mix,
            select_candidates=lambda **kwargs: (kwargs["rows"], {
                "mix": mix, "portfolio": {"generated": False}, "checkpoint_loaded": False,
            }),
            policy_source="fixture", is_loaded=False,
        ))
    result = game_agent.game_agent_node({
        "user_profile": UserProfile(score=550, rank=50000, subject_group="物理",
                                    blacklist_majors=["计算机"] if failure_mode == "blacklist" else []),
        "game_matrix": object(), "report_draft": object(),
        "quantitative_blocker": {"code": "previous_rejection"},
    })
    if failure_mode == "success":
        assert result["quantitative_blocker"] is None
        assert len(result["game_matrix"].major_group_rows) == 1
        assert len(result["game_matrix"].volunteer_plan.choices) == 1
        assert result["audit_result"] is None
        assert result["human_approved"] is False
        return
    assert result["quantitative_blocker"]["code"] == "no_eligible_candidates"
    assert any(reason in item for item in result["quantitative_blocker"]["reasons"])
    assert result["game_matrix"] is None
    assert result["report_draft"] is None
    assert not result["audit_result"].is_approved
