"""Real-source contract checks; these do not establish forecasting efficacy."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
import zipfile

import pandas as pd
import pytest

from engines.group_year_history import (
    HistoryAdmissionError,
    build_group_year_history,
    require_forecast_history,
)


MANIFEST_PATH = (
    Path(__file__).parents[1]
    / "data/source_manifests/official_group_cutoff_sources.json"
)
MANIFEST = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
RECORDS = MANIFEST["records"]
REPO_ROOT = Path(__file__).parents[2]


@pytest.mark.parametrize("source", MANIFEST["sources"], ids=[row["id"] for row in MANIFEST["sources"]])
def test_stored_official_assets_and_target_pdf_match_recorded_hashes(source):
    for field, hash_field in (("attachment_path", "attachment_sha256"), ("member_path", "member_sha256")):
        relative_path = Path(source[field])
        assert not relative_path.is_absolute()
        path = (REPO_ROOT / relative_path).resolve()
        assert path.is_relative_to(REPO_ROOT / "backend/data/source_manifests/assets")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == source[hash_field]
    if source["member_name"]:
        with zipfile.ZipFile(REPO_ROOT / source["attachment_path"]) as archive:
            matches = []
            for entry in archive.infolist():
                try:
                    name = entry.filename.encode("cp437").decode("gbk")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    name = entry.filename
                if name == source["member_name"]:
                    matches.append(archive.read(entry))
            assert len(matches) == 1
            assert matches[0] == (REPO_ROOT / source["member_path"]).read_bytes()
        landing = (REPO_ROOT / source["landing_snapshot_path"]).read_bytes()
        assert hashlib.sha256(landing).hexdigest() == source["landing_snapshot_sha256"]
        assert source["source_url"] in landing.decode("utf-8")
        assert source["published_at_raw"] in landing.decode("utf-8")
    else:
        assert source["year"] == 2025
        assert source["published_at_raw"] is None
        assert source["published_at_interpretation"] is None


def test_official_2024_target_keeps_rank_plan_and_filing_count_distinct():
    record = next(row for row in RECORDS if row["year"] == 2024 and row["major_group"] == "205")
    assert (record["province"], record["school_code"], record["subject_group"]) == (
        "广东", "10536", "物理"
    )
    assert record["rank_kind"] == "official_group_cutoff"
    assert record["official_cutoff_rank"] == 71043
    assert record["official_cutoff_score"] == 550
    assert record["group_quota"] == 210
    assert record["filed_count"] == 210
    assert record["quota_stage"] == "formal_filing_announced_plan"
    assert record["source_page"] == 20
    assert record["raw_fields"] == ["10536", "长沙理工大学", "205", "210", "210", "550", "71043"]
    assert MANIFEST["local_csv_comparison"]["major_rank_proxy_max"] == 71185


def test_every_official_record_has_resolvable_exact_source_identity():
    sources = {source["id"]: source for source in MANIFEST["sources"]}
    keys = set()
    for record in RECORDS:
        source = sources[record["source_id"]]
        assert record["rank_source"] == record["quota_source"] == source["source_url"]
        assert urlparse(source["source_url"]).hostname == "eea.gd.gov.cn"
        assert len(source["attachment_sha256"]) == len(source["member_sha256"]) == 64
        assert record["source_page"] in source["visual_check_pages"]
        assert record["year"] == source["year"]
        assert record["province"] == source["province"]
        key = tuple(record[field] for field in ("province", "subject_group", "school_code", "major_group", "year"))
        assert key not in keys
        keys.add(key)
    assert len(keys) == 28
    assert all(item["province"] == "湖南" and item["school_code"] == "4308" for item in MANIFEST["counterexamples"])


@pytest.mark.parametrize("record", RECORDS, ids=[f"{row['year']}-{row['major_group']}" for row in RECORDS])
def test_official_labels_alone_do_not_bypass_lineage_and_availability(record):
    target_year = record["year"] + 1
    as_of = f"{target_year}-06-30T12:00:00+08:00"
    history = build_group_year_history(pd.DataFrame([record]), target_year=target_year, as_of=as_of)
    assert history.iloc[0].min_rank == record["official_cutoff_rank"]
    assert history.iloc[0].quota == record["group_quota"]
    assert history.attrs["history_admission"]["admitted_observation_count"] == 0
    assert "unknown_lineage" in history.iloc[0].issues
    assert "missing_or_invalid_available_at" in history.iloc[0].issues
    with pytest.raises(HistoryAdmissionError, match="unknown_lineage"):
        require_forecast_history(history, target_year=target_year, as_of=as_of)


def test_changed_group_codes_are_not_implicitly_connected():
    rows = [record for record in RECORDS if (record["year"], record["major_group"]) in {(2024, "205"), (2025, "218")}]
    history = build_group_year_history(
        pd.DataFrame(rows), target_year=2026, as_of="2026-06-30T12:00:00+08:00"
    )
    assert len(history) == 2
    assert set(history.major_group) == {"205", "218"}
    assert "multiple_group_identities" in history.attrs["history_admission"]["reasons"]
    with pytest.raises(HistoryAdmissionError, match="multiple_group_identities"):
        require_forecast_history(history)
