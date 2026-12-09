"""Cross-year group-package lineage resolver backed by yearly_group_change_ledger."""

from __future__ import annotations

import csv
import gzip
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal


def _repo_root() -> Path:
    # backend/src/gaokao_v2/domains/gaokao/lineage.py -> repo root is parents[5]
    return Path(__file__).resolve().parents[5]


def _normalize_subject(subj: str) -> str:
    s = (subj or "").strip()
    if s in ("physics", "物理", "物理类", "物"):
        return "物理"
    if s in ("history", "历史", "历史类", "历"):
        return "历史"
    return s


def _normalize_group(g: str) -> str:
    s = str(g or "").strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s


@dataclass(frozen=True)
class LineageLink:
    current_year: int
    current_group: str
    previous_year: int
    previous_group: str
    major_overlap: float
    change_type: str
    same_group_code: bool
    plan_delta: int
    added_majors: list[str]
    removed_majors: list[str]


@dataclass
class LineageResolution:
    school_code: str
    subject: str
    target_year: int
    target_group: str
    lineage_status: Literal["official_same", "lineage_matched_recode", "regime_break", "new_or_unknown"]
    links: list[LineageLink] = field(default_factory=list)
    linked_group_years: list[tuple[int, str]] = field(default_factory=list)
    lineage_chain: list[str] = field(default_factory=list)
    regime_break: bool = False
    added_majors: list[str] = field(default_factory=list)
    removed_majors: list[str] = field(default_factory=list)


class GroupLineageResolver:
    """Walks explicit cross-year major-package overlaps instead of blindly joining bare group codes."""

    VERSION = "lineage-ledger-v2"

    def __init__(self, backend_data_dir: Path | None = None) -> None:
        root = _repo_root()
        data_dir = backend_data_dir or (root / "backend" / "data")
        self._matches_gz = data_dir / "lineage" / "yearly_group_change_matches.csv.gz"
        self._matches_csv = root / "analysis_outputs" / "yearly_group_change_ledger" / "yearly_group_change_matches.csv"
        self._by_target: dict[tuple[str, str, int, str], dict] = {}
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        if self._matches_gz.exists():
            fh = gzip.open(self._matches_gz, "rt", encoding="utf-8-sig", errors="replace")
        elif self._matches_csv.exists():
            fh = open(self._matches_csv, "rt", encoding="utf-8-sig", errors="replace")
        else:
            self._loaded = True
            return

        with fh:
            reader = csv.DictReader(fh)
            for row in reader:
                try:
                    cy = int(float(row["current_year"]))
                except (KeyError, TypeError, ValueError):
                    continue
                sc = str(row.get("school_code", "")).strip()
                subj = _normalize_subject(row.get("subject", ""))
                cg = _normalize_group(row.get("current_group", ""))
                if not sc or not subj or not cg:
                    continue
                key = (sc, subj, cy, cg)
                # Keep highest overlap if duplicates exist
                try:
                    ov = float(row.get("major_overlap") or 0.0)
                except ValueError:
                    ov = 0.0
                prev_rec = self._by_target.get(key)
                if prev_rec is None or ov > float(prev_rec.get("major_overlap") or 0.0):
                    self._by_target[key] = row
        self._loaded = True

    def resolve_lineage(
        self,
        school_code: str,
        subject_group: str,
        group_code: str,
        target_year: int,
        *,
        min_overlap: float = 0.60,
        max_hops: int = 5,
    ) -> LineageResolution:
        self._ensure_loaded()
        sc = str(school_code).strip()
        subj = _normalize_subject(subject_group)
        cg = _normalize_group(group_code)

        links: list[LineageLink] = []
        linked_group_years: list[tuple[int, str]] = []
        chain_labels: list[str] = []
        regime_break = False
        all_same_code = True
        latest_added: list[str] = []
        latest_removed: list[str] = []

        cur_year = int(target_year)
        cur_grp = cg
        for hop in range(max_hops):
            row = self._by_target.get((sc, subj, cur_year, cur_grp))
            if row is None:
                break
            prev_year_raw = row.get("previous_year", "")
            prev_grp = _normalize_group(row.get("previous_group", ""))
            if not prev_grp or not prev_year_raw:
                break
            try:
                prev_year = int(float(prev_year_raw))
                overlap = float(row.get("major_overlap") or 0.0)
                plan_delta = int(float(row.get("plan_delta") or 0))
            except ValueError:
                break

            change_type = str(row.get("change_type", "")).strip()
            same_code = str(row.get("same_group_code", "")).strip().lower() == "true"
            added = [x.strip() for x in str(row.get("added_majors", "")).split("；") if x.strip()]
            removed = [x.strip() for x in str(row.get("removed_majors", "")).split("；") if x.strip()]
            if hop == 0:
                latest_added = added
                latest_removed = removed

            # Stop immediately on low overlap or structural split/new group so unrelated
            # historical groups sharing the same bare code (e.g. 2021 Panjin 204) NEVER mix in!
            if overlap < min_overlap or "新增" in change_type or "拆分" in change_type or "未匹配" in change_type:
                regime_break = True
                chain_labels.append(f"{cur_year}-{cur_grp} [结构断点:{change_type or f'overlap={overlap:.2f}'}]")
                break

            link = LineageLink(
                current_year=cur_year,
                current_group=cur_grp,
                previous_year=prev_year,
                previous_group=prev_grp,
                major_overlap=overlap,
                change_type=change_type,
                same_group_code=same_code,
                plan_delta=plan_delta,
                added_majors=added,
                removed_majors=removed,
            )
            links.append(link)
            linked_group_years.append((prev_year, prev_grp))
            if not same_code:
                all_same_code = False
            chain_labels.append(f"{prev_year}-{prev_grp}→{cur_year}-{cur_grp}(重合{overlap:.0%})")
            cur_year = prev_year
            cur_grp = prev_grp

        if not links:
            status: Literal["official_same", "lineage_matched_recode", "regime_break", "new_or_unknown"] = (
                "regime_break" if regime_break else "new_or_unknown"
            )
        elif regime_break:
            status = "regime_break"
        elif all_same_code:
            status = "lineage_matched_recode"
        else:
            status = "lineage_matched_recode"

        return LineageResolution(
            school_code=sc,
            subject=subj,
            target_year=int(target_year),
            target_group=cg,
            lineage_status=status,
            links=links,
            linked_group_years=linked_group_years,
            lineage_chain=chain_labels,
            regime_break=regime_break,
            added_majors=latest_added,
            removed_majors=latest_removed,
        )
