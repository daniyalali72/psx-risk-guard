#!/usr/bin/env python3
"""Stage 8 evaluation — reproducible Isolation Forest anomaly scan.

Runs the Stage 8 anomaly detector (docs/STAGE8_PLAN.md §7) on the
real stored data for every symbol and reports, factually:

- anomaly counts by stock (production fit, full history), by
  severity and by category;
- anomaly frequency over time (per calendar year) and co-occurrence
  days (>= 5 symbols flagged on the same date);
- feature medians on flagged vs unflagged days;
- a chronological out-of-sample check (fit on the first 70% of
  scorable rows, score the last 30%);
- overlap with known reference events in this dataset: the 8
  flagged >15% jump days (Stage 0/2), the 27 psxdata
  ``is_anomaly = True`` rows in the raw CSVs (read directly — that
  column was never ingested), and the first trading day after the
  May 2021 market-closure gap per symbol.

There are NO ground-truth labels for this data, so no precision,
recall or accuracy figure is computed or claimed anywhere in the
output. Writes the full results as JSON to
``docs/stage8_evaluation_results.json`` and prints markdown tables
(the same numbers that appear in ``docs/STAGE8_EVALUATION.md``).

Usage (from the project root, venv active):

    python scripts/stage8_evaluate.py

Uses the configured database (``DATABASE_URL`` or the default
``data/psx_riskguard.db``). No market data is fetched.
"""
import csv
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

import sklearn  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.db.models import Stock  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.ml import anomaly  # noqa: E402
from app.ml.volatility import load_price_frame  # noqa: E402

OUT_PATH = PROJECT_ROOT / "docs" / "stage8_evaluation_results.json"
RAW_CSV_DIR = PROJECT_ROOT / "data" / "raw" / "psx_prices"

# The 8 flagged >15% single-day jumps from Stage 0/2
# (data/metadata/data_quality_report.md). All are adjusted_flag =
# False rows — likely splits/bonus issues left unadjusted.
JUMP_DAYS = [
    ("POL", "2018-09-17", -21.10),
    ("PPL", "2018-10-12", -15.48),
    ("PPL", "2019-10-16", -15.89),
    ("SYS", "2022-03-31", -47.21),
    ("HUBC", "2022-10-11", -18.79),
    ("LUCK", "2025-04-28", -79.51),
    ("SYS", "2025-06-02", -81.00),
    ("UBL", "2025-06-23", -50.05),
]


def _row_for_date(scored, date_str):
    match = scored[scored["date"].astype(str) == date_str]
    if match.empty:
        return None
    return match.iloc[0]


def main() -> int:
    session = SessionLocal()
    try:
        symbols = session.execute(
            select(Stock.symbol).order_by(Stock.symbol)
        ).scalars().all()
        frames = {}
        scored_by_symbol = {}
        for symbol in symbols:
            frame = load_price_frame(session, symbol)
            frames[symbol] = frame
            scored_by_symbol[symbol] = anomaly.score_history(symbol, frame)
            print(f"scored {symbol}: "
                  f"{int(scored_by_symbol[symbol]['is_anomaly'].sum())} "
                  f"flagged of {len(scored_by_symbol[symbol])} scorable",
                  flush=True)
    finally:
        session.close()

    results = {
        "model_version": anomaly.MODEL_VERSION,
        "model": anomaly.MODEL_NAME,
        "sklearn_version": sklearn.__version__,
        "parameters": {
            "contamination": anomaly.CONTAMINATION,
            "n_estimators": anomaly.N_ESTIMATORS,
            "random_state": anomaly.RANDOM_STATE,
            "features": list(anomaly.ANOMALY_FEATURE_COLUMNS),
            "min_scorable_rows": anomaly.MIN_SCORABLE_ROWS,
            "reference_window": anomaly.REFERENCE_WINDOW,
            "min_reference_rows": anomaly.MIN_REFERENCE_ROWS,
        },
        "per_symbol": {},
        "by_year": {},
        "feature_medians": {},
        "cooccurrence_days": [],
        "jump_days": [],
        "is_anomaly_crosscheck": None,
        "resumption_days": [],
    }

    # 1. counts by stock + 2. frequency over time
    year_totals = {}
    for symbol in symbols:
        scored = scored_by_symbol[symbol]
        flagged = scored[scored["is_anomaly"]]
        by_severity = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
        by_category = {c: 0 for c in anomaly.CATEGORIES}
        for _, row in flagged.iterrows():
            by_severity[str(row["severity"])] += 1
            by_category[str(row["category"])] += 1
        oos = anomaly.out_of_sample_check(symbol, frames[symbol])
        results["per_symbol"][symbol] = {
            "observations": int(len(frames[symbol])),
            "scorable_observations": int(len(scored)),
            "flagged": int(len(flagged)),
            "flagged_pct_of_scorable": float(len(flagged) / len(scored)),
            "by_severity": by_severity,
            "by_category": by_category,
            "out_of_sample": oos,
        }
        years = {}
        scored_years = scored["date"].astype(str).str[:4].astype(int)
        flagged_years = flagged["date"].astype(str).str[:4].astype(int)
        for year in sorted(set(scored_years)):
            n_scored = int((scored_years == year).sum())
            n_flagged = int((flagged_years == year).sum())
            years[str(year)] = {
                "scorable": n_scored, "flagged": n_flagged,
                "flagged_pct": float(n_flagged / n_scored) if n_scored else 0.0,
            }
            tot = year_totals.setdefault(
                str(year), {"scorable": 0, "flagged": 0})
            tot["scorable"] += n_scored
            tot["flagged"] += n_flagged
        results["per_symbol"][symbol]["by_year"] = years
    for year, tot in sorted(year_totals.items()):
        tot["flagged_pct"] = (
            float(tot["flagged"] / tot["scorable"]) if tot["scorable"] else 0.0
        )
    results["by_year"] = dict(sorted(year_totals.items()))

    # 3. feature medians: flagged vs unflagged (pooled across symbols)
    import pandas as pd
    pooled = pd.concat(
        [scored_by_symbol[s] for s in symbols], ignore_index=True)
    medians = {}
    for col in anomaly.ANOMALY_FEATURE_COLUMNS:
        medians[col] = {
            "flagged_median": float(
                pooled.loc[pooled["is_anomaly"], col].median()),
            "unflagged_median": float(
                pooled.loc[~pooled["is_anomaly"], col].median()),
        }
    results["feature_medians"] = medians

    # 2b. co-occurrence: dates with >= 5 symbols flagged
    date_counts = {}
    for symbol in symbols:
        scored = scored_by_symbol[symbol]
        for date_str in scored.loc[scored["is_anomaly"], "date"].astype(str):
            entry = date_counts.setdefault(date_str, [])
            entry.append(symbol)
    results["cooccurrence_days"] = [
        {"date": d, "symbols_flagged": len(syms), "symbols": sorted(syms)}
        for d, syms in sorted(date_counts.items()) if len(syms) >= 5
    ]

    # 5a. known jump days
    for symbol, date_str, ret_pct in JUMP_DAYS:
        row = _row_for_date(scored_by_symbol[symbol], date_str)
        entry = {"symbol": symbol, "date": date_str, "return_pct": ret_pct}
        if row is None:
            entry.update({"in_scored_history": False, "flagged": False})
        else:
            entry.update({
                "in_scored_history": True,
                "flagged": bool(row["is_anomaly"]),
                "score_percentile": float(row["score_percentile"]),
                "severity": str(row["severity"]) or None,
                "category": str(row["category"]) or None,
            })
        results["jump_days"].append(entry)

    # 5b. psxdata is_anomaly cross-check (raw CSVs only; the column
    # was never ingested into the DB). Skipped gracefully if absent.
    csv_files = sorted(RAW_CSV_DIR.glob("*_historical.csv"))
    if csv_files:
        reference = []  # (symbol, date)
        for path in csv_files:
            symbol = path.name.split("_")[0]
            with path.open(newline="") as fh:
                for row in csv.DictReader(fh):
                    if str(row.get("is_anomaly", "")).strip().lower() == "true":
                        reference.append((symbol, row["date"]))
        ref_flagged = 0
        ref_details = []
        for symbol, date_str in sorted(reference):
            row = _row_for_date(scored_by_symbol[symbol], date_str)
            is_flagged = bool(row is not None and row["is_anomaly"])
            ref_flagged += is_flagged
            ref_details.append({
                "symbol": symbol, "date": date_str, "flagged_by_stage8": is_flagged,
            })
        our_flag_keys = set()
        for symbol in symbols:
            scored = scored_by_symbol[symbol]
            for date_str in scored.loc[scored["is_anomaly"], "date"].astype(str):
                our_flag_keys.add((symbol, date_str))
        coinciding = sum(
            1 for key in our_flag_keys if key in set(reference))
        results["is_anomaly_crosscheck"] = {
            "reference_rows": len(reference),
            "reference_flagged_by_stage8": int(ref_flagged),
            "stage8_total_flagged": len(our_flag_keys),
            "stage8_flags_coinciding_with_reference": int(coinciding),
            "details": ref_details,
            "note": (
                "psxdata's flagging method is undocumented; this set is "
                "a reference cross-check, not ground truth."
            ),
        }

    # 5c. first trading day after the May 2021 closure gap, per symbol
    for symbol in symbols:
        feats = anomaly.build_anomaly_features(frames[symbol])
        gap_rows = feats[feats["gap_days"] > 10]
        for _, grow in gap_rows.iterrows():
            date_str = str(grow["date"])
            row = _row_for_date(scored_by_symbol[symbol], date_str)
            results["resumption_days"].append({
                "symbol": symbol,
                "date": date_str,
                "gap_days": int(grow["gap_days"]),
                "flagged": bool(row is not None and row["is_anomaly"]),
                "score_percentile": (
                    float(row["score_percentile"]) if row is not None else None
                ),
            })

    OUT_PATH.write_text(json.dumps(results, indent=2))
    print(f"\nwrote {OUT_PATH}\n")

    # ---- markdown tables (same numbers as docs/STAGE8_EVALUATION.md)
    print("### Anomaly counts by stock (production fit)\n")
    print("| Symbol | Scorable | Flagged | Flagged % | HIGH | MEDIUM | LOW |")
    print("|---|---|---|---|---|---|---|")
    for symbol in symbols:
        e = results["per_symbol"][symbol]
        bs = e["by_severity"]
        print(f"| {symbol} | {e['scorable_observations']} | {e['flagged']} | "
              f"{e['flagged_pct_of_scorable']*100:.2f}% | {bs['HIGH']} | "
              f"{bs['MEDIUM']} | {bs['LOW']} |")
    print("\n### Frequency by year (all symbols)\n")
    print("| Year | Scorable | Flagged | Flagged % |")
    print("|---|---|---|---|")
    for year, tot in results["by_year"].items():
        print(f"| {year} | {tot['scorable']} | {tot['flagged']} | "
              f"{tot['flagged_pct']*100:.2f}% |")
    print("\n### Out-of-sample check (fit first 70%, score last 30%)\n")
    print("| Symbol | Train end | Test rows | OOS flagged | OOS rate | In-sample rate |")
    print("|---|---|---|---|---|---|")
    for symbol in symbols:
        o = results["per_symbol"][symbol]["out_of_sample"]
        print(f"| {symbol} | {o['train_end']} | {o['test_rows']} | "
              f"{o['oos_flagged']} | {o['oos_flag_rate']*100:.2f}% | "
              f"{o['in_sample_flag_rate']*100:.2f}% |")
    print("\n### Known jump days\n")
    print("| Symbol | Date | Return | Flagged | Percentile | Severity | Category |")
    print("|---|---|---|---|---|---|---|")
    for e in results["jump_days"]:
        print(f"| {e['symbol']} | {e['date']} | {e['return_pct']:.2f}% | "
              f"{'yes' if e['flagged'] else 'no'} | "
              f"{('%.4f' % e['score_percentile']) if e.get('score_percentile') is not None else '—'} | "
              f"{e.get('severity') or '—'} | {e.get('category') or '—'} |")
    cc = results["is_anomaly_crosscheck"]
    if cc:
        print(f"\npsxdata is_anomaly cross-check: {cc['reference_flagged_by_stage8']}"
              f" of {cc['reference_rows']} reference rows flagged by Stage 8; "
              f"{cc['stage8_flags_coinciding_with_reference']} of "
              f"{cc['stage8_total_flagged']} Stage 8 flags coincide with a "
              f"reference row.")
    else:
        print("\npsxdata is_anomaly cross-check: SKIPPED (raw CSVs absent).")
    n_res = len(results["resumption_days"])
    n_res_flagged = sum(1 for r in results["resumption_days"] if r["flagged"])
    print(f"\nPost-closure resumption days: {n_res_flagged} of {n_res} flagged.")
    print(f"Co-occurrence days (>=5 symbols): "
          f"{len(results['cooccurrence_days'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
