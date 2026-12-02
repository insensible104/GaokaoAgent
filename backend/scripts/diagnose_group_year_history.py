"""Reproduce the local 51-row counterexample; no model efficacy evaluation."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
import platform
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from engines.group_year_history import HistoryAdmissionError, build_group_year_history
from engines.monte_carlo_sim import monte_carlo_admission_probability
from engines.probability import calculate_admission_probability
from engines.quant_engine import GaokaoQuantEngine


def diagnose(data_dir: Path) -> dict:
    with redirect_stdout(io.StringIO()):
        engine = GaokaoQuantEngine(str(data_dir))
        history = engine.get_major_group_history("长沙理工大学", "205", years=[2024], target_year=2025)
        past_years = engine.get_historical_years(target_year=2022)
        no_history = engine.get_historical_years(target_year=2021)
        earlier_target = engine.get_major_group_history(
            "长沙理工大学", "205", years=[2022, 2024], target_year=2024,
        )
    legacy = engine.df[
        (engine.df.school == "长沙理工大学")
        & (engine.df.major_group.astype(str) == "205") & (engine.df.year == 2024)
    ].sort_values("year")

    def removed_tail3_formula(rows):
        return int(np.average(rows.tail(3).min_rank.to_numpy(), weights=[0.2, 0.3, 0.5]))

    raw = pd.DataFrame(history.iloc[0].raw_rows)
    reordered = build_group_year_history(raw.iloc[::-1], target_year=2025)
    blocked = {}
    for name, consumer in [("main_mc", monte_carlo_admission_probability), ("fallback", calculate_admission_probability)]:
        try:
            consumer(50000, history)
            blocked[name] = "UNEXPECTED_ACCEPTANCE"
        except HistoryAdmissionError as exc:
            blocked[name] = str(exc)
    return {
        "scope": "local data-integrity counterexample; no efficacy or calibration claim",
        "runtime": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__},
        "source_file": str(data_dir.resolve() / "2024_physics.csv"),
        "source_sha256": raw._source_sha256.iloc[0],
        "group": {"school": "长沙理工大学", "school_code": "10536", "major_group": "205"},
        "before": {
            "valid_major_rows": len(legacy), "unique_years": sorted(legacy.year.unique().tolist()),
            "tail3_years": legacy.tail(3).year.tolist(),
            "removed_fallback_formula_forward": removed_tail3_formula(legacy),
            "removed_fallback_formula_reversed": removed_tail3_formula(legacy.iloc[::-1]),
            "removed_year_selector_target_2022": engine.available_years[-4:],
        },
        "after": {
            **history.attrs["history_admission"],
            "years": history.year.tolist(), "annual_rank_kinds": history.rank_kind.tolist(),
            "retained_source_records": len(raw),
            "row_order_invariant": history.equals(reordered) and history.attrs == reordered.attrs,
            "consumer_rejections": blocked, "year_selector_target_2022": past_years,
            "year_selector_target_2021": no_history,
            "explicit_years_2022_2024_target_2024": earlier_target.year.tolist(),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[1] / "data")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = diagnose(args.data_dir)
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
