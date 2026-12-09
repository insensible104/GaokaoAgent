"""Minimal Zhejiang zero-adjustment single-major ProvinceAdapter stub proving core portability."""

from __future__ import annotations

from gaokao_v2.core.schemas import AdmissionUnit, ConcessionProfile, MajorItem


class MockZhejiangAdapter:
    """50-line single-major-unit ProvinceAdapter (3+3, has_internal_adjustment=False)."""

    province_name = "浙江"

    def score_to_rank(self, subject_group: str, score: int) -> int | None:
        return max(1, (700 - score) * 350)

    def rank_to_score(self, subject_group: str, rank: int) -> int | None:
        return max(400, 700 - rank // 350)

    def normalize_profile(self, profile: ConcessionProfile) -> ConcessionProfile:
        rank = profile.rank or (self.score_to_rank(profile.subject_group, profile.score) if profile.score else None)
        return profile.model_copy(update={"province": "浙江", "subject_group": profile.subject_group or "物理+化学", "rank": rank})

    def recall_units(self, profile: ConcessionProfile, *, as_of: str, allow_provisional: bool = True) -> list[AdmissionUnit]:
        samples = [
            ("ZJ-10248-01", "10248", "浙江工业大学", "01", "计算机科学与技术", "杭州", 14500, 5300, 20),
            ("ZJ-10336-01", "10336", "杭州电子科技大学", "01", "计算机科学与技术", "杭州", 11800, 5500, 25),
            ("ZJ-10337-02", "10337", "浙江理工大学", "02", "软件工程", "杭州", 18500, 5300, 18),
        ]
        pref = [k.lower() for k in profile.preferred_majors]
        excl = [k.lower() for k in profile.excluded_majors]
        units: list[AdmissionUnit] = []
        for uid, sc, name, gc, mname, city, rk, tuition, quota in samples:
            maj = MajorItem(
                major_code=gc, major_name=mname, plan_quota=quota, tuition_annual=tuition,
                historical_min_rank=rk, historical_year=2025,
                is_target_match=any(k in mname.lower() for k in pref),
                is_excluded=any(k in mname.lower() for k in excl),
            )
            units.append(
                AdmissionUnit(
                    unit_id=uid, province="浙江", subject_group=profile.subject_group,
                    institution_code=sc, institution_name=name, unit_code=gc,
                    target_year=profile.target_year, plan_quota=quota,
                    has_internal_adjustment=False, city=city, tuition_annual=tuition,
                    majors=[maj], lineage_status="official_same",
                    historical_cutoffs=[{"year": 2025, "rank": rk, "kind": "official_major_cutoff"}],
                    annual_bucket_count=1, official_observation_count=1, data_status="OFFICIAL",
                )
            )
        return units
