"""Fail-closed admission of group-year observations for rank forecasting.

Major ranks are retained as raw evidence, never averaged into official cutoffs.
Only explicit, sourced ``same`` lineage to the frozen target year is supported
by this minimal boundary. Recode/split/merge need a separately reviewed mapping.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Any

import pandas as pd


KEY = ["province", "subject_group", "school_code", "major_group", "year"]
VERSION = "group-year-admission-v1"
OFFICIAL = "official_group_cutoff"
ALIASES = {
    "省份": "province", "科类": "subject_group", "院校名称": "school",
    "院校代码": "school_code", "代码": "school_code", "专业组": "major_group",
    "major_group_code": "major_group", "年份": "year",
    "最低分平均排位": "min_rank",
}


class HistoryAdmissionError(ValueError):
    """Input cannot support the requested group-cutoff forecast."""


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    return value if isinstance(value, (str, int, float, bool)) else str(value)


def _text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value) and int(value) == value:
        return str(int(value))
    return str(value).strip() or None


def _positive_integer(value: Any) -> bool:
    try:
        number = float(value)
        return math.isfinite(number) and number > 0 and number.is_integer()
    except (TypeError, ValueError):
        return False


def _identity_value(column: str, value: Any) -> str | None:
    value = _text(value)
    if column == "subject_group":
        return {"physics": "物理", "物理类": "物理", "history": "历史", "历史类": "历史"}.get(value, value)
    if column == "year" and value is not None:
        numeric = pd.to_numeric(value, errors="coerce")
        return _text(numeric) if pd.notna(numeric) else value
    return value


def _timestamp(value: Any) -> pd.Timestamp | None:
    """Require explicit timezone; a date-only guess is not a frozen cutoff."""
    if value is None or not isinstance(value, (str, pd.Timestamp)):
        return None
    try:
        timestamp = pd.Timestamp(value)
        if pd.isna(timestamp) or timestamp.tzinfo is None:
            return None
        return timestamp.tz_convert("UTC")
    except (TypeError, ValueError):
        return None


def history_key_matches(rows: pd.DataFrame, column: str, value: Any, *, keep_missing: bool = False) -> pd.Series:
    """Match all source aliases so a contradictory row cannot evade admission."""
    wanted = _identity_value(column, value)
    matches = pd.Series(False, index=rows.index)
    for source in [column] + [old for old, new in ALIASES.items() if new == column]:
        if source in rows:
            matches |= rows[source].map(lambda item: _identity_value(column, item)) == wanted
    if keep_missing:
        matches |= rows[column].isna()
    return matches


def normalize_history_rows(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalize keys without dropping source columns or changing label meaning."""
    rows = raw.copy()
    rows.columns = [str(column).strip().replace("\r", "").replace("\n", "") for column in rows.columns]
    issue_lists = [list(value) if isinstance(value, (list, tuple)) else [] for value in rows["_normalization_issues"]] if "_normalization_issues" in rows else [[] for _ in range(len(rows))]
    for old, new in ALIASES.items():
        if old not in rows:
            continue
        if new not in rows:
            rows[new] = None
        canonical = rows[new].map(lambda value: _identity_value(new, value))
        alias = rows[old].map(lambda value: _identity_value(new, value))
        if new in KEY + ["school"]:
            conflict = canonical.notna() & alias.notna() & (canonical != alias)
            for index, has_conflict in enumerate(conflict):
                if has_conflict:
                    issue_lists[index].append(f"conflicting_alias:{new}")
        rows[new] = rows[new].where(canonical.notna(), rows[old])
    rows["_normalization_issues"] = [tuple(sorted(set(issues))) for issues in issue_lists]
    for column in KEY[:-1]:
        rows[column] = rows[column].map(lambda value: _identity_value(column, value)) if column in rows else None
    if "year" not in rows:
        rows["year"] = None
    return rows


def build_group_year_history(raw: pd.DataFrame, *, target_year: int, as_of: str | None = None) -> pd.DataFrame:
    """Collect one annual bucket per full key, including rejected evidence.

    Rows lacking identity are diagnostic buckets only, separated by source file
    when known. No numeric proxy aggregation is defined or admitted here.
    """
    if not _positive_integer(target_year):
        raise HistoryAdmissionError("missing_or_invalid_target_year")
    target_year = int(target_year)
    frozen_as_of = _timestamp(as_of if as_of is not None else raw.attrs.get("forecast_as_of"))
    rows = normalize_history_rows(raw)
    normalization_reasons = {issue for issues in rows._normalization_issues for issue in issues}
    numeric_year = pd.to_numeric(rows.year, errors="coerce")
    valid_year = numeric_year.map(_positive_integer).astype(bool)
    future = valid_year & (numeric_year >= target_year)
    excluded = {}
    if (~valid_year).any():
        excluded["invalid_year"] = int((~valid_year).sum())
    if future.any():
        excluded["not_before_target"] = int(future.sum())
    rows = rows[valid_year & ~future].copy()
    rows["year"] = numeric_year[valid_year & ~future].astype(int)
    # Do not connect anonymous observations from unrelated source files.
    missing_identity = rows[KEY[:-1]].isna().any(axis=1)
    source_files = rows.get("_source_file", pd.Series("unknown", index=rows.index))
    rows["_unresolved_source"] = source_files.where(missing_identity, "").fillna("unknown")
    observations = []
    for key, group in rows.groupby(KEY + ["_unresolved_source"], dropna=False, sort=True):
        observation = dict(zip(KEY, [_plain(value) for value in key[:len(KEY)]]))
        issues = [f"missing_identity:{column}" for column in KEY[:-1] if observation[column] is None]
        issues.extend(issue for items in group._normalization_issues for issue in items)
        raw_records = [_plain(record) for record in group.drop(columns="_unresolved_source").to_dict("records")]
        raw_records.sort(key=lambda record: json.dumps(record, sort_keys=True, ensure_ascii=False))
        observation.update(raw_rows=raw_records, raw_row_count=len(raw_records))

        official = group[
            group.get("rank_kind", pd.Series(None, index=group.index, dtype=object)) == OFFICIAL
        ]
        rank = None
        kind = "missing"
        if "min_rank" in group and group.min_rank.notna().any():
            kind = "major_rank_proxy"
        if not official.empty and "official_cutoff_rank" in official:
            kind = OFFICIAL
            ranks = official.official_cutoff_rank
            if not ranks.map(_positive_integer).all():
                issues.append("invalid_official_cutoff")
            elif len(set(ranks.astype(float))) != 1:
                issues.append("conflicting_official_cutoff")
            else:
                rank = int(float(ranks.iloc[0]))
            if "rank_source" not in official or not official.rank_source.map(_text).notna().all():
                issues.append("missing_rank_source")
        else:
            issues.append("rank_proxy_only" if kind == "major_rank_proxy" else "missing_official_cutoff")

        # Quotas at major level are not group totals. No implicit sum or default.
        quota = None
        if official.empty or "group_quota" not in official:
            issues.append("missing_group_quota")
        elif not official.group_quota.map(_positive_integer).all():
            issues.append("missing_group_quota")
        elif official.group_quota.astype(float).nunique() != 1:
            issues.append("conflicting_group_quota")
        else:
            quota = int(float(official.group_quota.iloc[0]))

        lineage_rows = official if not official.empty else group
        # available_at is the maximum availability time of the cutoff, quota,
        # and lineage evidence in this record; adapters must supply it explicitly.
        available = lineage_rows.get("available_at", pd.Series(None, index=lineage_rows.index, dtype=object)).map(_timestamp)
        if available.isna().any():
            issues.append("missing_or_invalid_available_at")
        elif frozen_as_of is not None and (available > frozen_as_of).any():
            issues.append("unavailable_as_of")
        if ("lineage_status" not in lineage_rows
                or "lineage_source" not in lineage_rows
                or not lineage_rows.lineage_status.map(_text).notna().all()
                or not lineage_rows.lineage_source.map(_text).notna().all()):
            issues.append("unknown_lineage")
        elif set(lineage_rows.lineage_status) != {"same"}:
            issues.append("unsupported_lineage")
        elif ("lineage_target_year" not in lineage_rows
                or not (pd.to_numeric(lineage_rows.lineage_target_year, errors="coerce") == target_year).all()):
            issues.append("lineage_target_year_mismatch")

        observation.update(
            min_rank=rank, quota=quota, rank_kind=kind,
            issues=tuple(sorted(set(issues))), forecast_eligible=not issues,
        )
        observations.append(observation)

    columns = KEY + ["raw_rows", "raw_row_count", "min_rank", "quota", "rank_kind", "issues", "forecast_eligible"]
    history = pd.DataFrame(observations, columns=columns)
    reasons = sorted(normalization_reasons | {issue for row in observations for issue in row["issues"]})
    if frozen_as_of is None:
        reasons.append("missing_or_invalid_as_of")
    elif frozen_as_of.tz_convert("Asia/Shanghai").year > target_year:
        reasons.append("as_of_after_target_year")
    if history.empty:
        reasons.append("no_prior_observations")
    elif len(history[KEY[:-1]].drop_duplicates()) != 1:
        reasons.append("multiple_group_identities")
    # Unknown-year records cannot silently disappear from a forecast input.
    if excluded.get("invalid_year"):
        reasons.append("invalid_year")
    records = [record for row in observations for record in row["raw_rows"]]
    payload = json.dumps(records, sort_keys=True, ensure_ascii=False).encode("utf-8")
    history.attrs["history_admission"] = {
        "version": VERSION, "target_year": target_year,
        "as_of": frozen_as_of.isoformat() if frozen_as_of is not None else None,
        "annual_bucket_count": len(history),
        "annual_observation_count": int(history[KEY].notna().all(axis=1).sum()),
        "admitted_observation_count": len(history) if not reasons else 0,
        "raw_row_count": sum(row["raw_row_count"] for row in observations),
        "years": history.year.tolist(),
        "forecast_eligible": not reasons, "reasons": reasons,
        "excluded_rows": excluded,
        "input_sha256": hashlib.sha256(payload).hexdigest(),
        "rank_kind": OFFICIAL if not reasons else "unadmitted",
        "missing_data_policy": "reject_without_numeric_fallback",
        "lineage_policy": "sourced_same_to_target_only",
        "rank_sources": sorted({_text(row.get("rank_source")) for row in records if _text(row.get("rank_source"))}),
        "lineage_sources": sorted({_text(row.get("lineage_source")) for row in records if _text(row.get("lineage_source"))}),
        "source_files": sorted({(str(row.get("_source_file")), str(row.get("_source_sha256"))) for row in records if row.get("_source_file")}),
        "calibration_status": "not_validated",
    }
    return history


def require_forecast_history(hist_data: pd.DataFrame, *, target_year: int | None = None, as_of: str | None = None) -> pd.DataFrame:
    """The shared MC/fallback boundary; never trust a numeric-only dataframe."""
    previous = hist_data.attrs.get("history_admission", {})
    frozen_target = previous.get("target_year")
    if target_year is not None and frozen_target is not None and target_year != frozen_target:
        raise HistoryAdmissionError("target_year_mismatch")
    target_year = target_year if target_year is not None else frozen_target
    if target_year is None:
        raise HistoryAdmissionError("missing_target_year")
    frozen_as_of = previous.get("as_of", hist_data.attrs.get("forecast_as_of"))
    if as_of is not None and frozen_as_of is not None and _timestamp(as_of) != _timestamp(frozen_as_of):
        raise HistoryAdmissionError("as_of_mismatch")
    as_of = as_of if as_of is not None else frozen_as_of
    if "raw_rows" in hist_data:
        raw = pd.DataFrame([record for records in hist_data.raw_rows for record in records])
    else:
        raw = hist_data
    admitted = build_group_year_history(raw, target_year=target_year, as_of=as_of)
    metadata = admitted.attrs["history_admission"]
    # Preserve exclusion diagnostics on already-built history (raw future rows
    # are intentionally absent), including invalid-year rejection.
    if previous.get("excluded_rows"):
        metadata["excluded_rows"] = previous["excluded_rows"].copy()
        if previous["excluded_rows"].get("invalid_year"):
            metadata["reasons"] = sorted(set(metadata["reasons"] + ["invalid_year"]))
            metadata["forecast_eligible"] = False
            metadata["admitted_observation_count"] = 0
    prior_conflicts = [reason for reason in previous.get("reasons", []) if reason.startswith("conflicting_alias:")]
    if prior_conflicts:
        metadata["reasons"] = sorted(set(metadata["reasons"] + prior_conflicts))
        metadata["forecast_eligible"] = False
        metadata["admitted_observation_count"] = 0
    if not metadata["forecast_eligible"]:
        raise HistoryAdmissionError("history_not_admitted: " + ", ".join(metadata["reasons"]))
    return admitted.sort_values("year").reset_index(drop=True)
