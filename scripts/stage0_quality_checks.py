#!/usr/bin/env python3
"""
Stage 0 quality checks for PSX RiskGuard — run on the CSVs Danial supplied.

Data: data/raw/psx_prices/<SYMBOL>_historical.csv
Columns expected: date, open, high, low, close, volume, is_anomaly

Checks per symbol (roadmap section 5):
  - row count and actual date range
  - duplicate dates
  - missing values per column
  - zero / negative prices in open, high, low, close
  - volume anomalies: zero-volume days; extreme spikes defined as
    volume > 10 x median volume (count + worst example)
  - large single-day close jumps: |daily close return| > 15% and > 20%
    (counts, plus the 5 worst examples by absolute return)
  - is_anomaly flag counts (True / False) as supplied by psxdata

Output: prints a per-symbol summary and writes the full results as JSON to
data/metadata/quality_check_results.json

Usage (from project root):
    .venv/bin/python scripts/stage0_quality_checks.py
"""
import glob
import json
import os

import pandas as pd

RAW_GLOB = "data/raw/psx_prices/*_historical.csv"
OUT_JSON = "data/metadata/quality_check_results.json"
PRICE_COLS = ["open", "high", "low", "close"]


def check_file(path: str) -> dict:
    symbol = os.path.basename(path).replace("_historical.csv", "")
    df = pd.read_csv(path, parse_dates=["date"])
    df = df.sort_values("date").reset_index(drop=True)
    out = {"symbol": symbol, "file": path, "rows": int(len(df))}
    if df.empty:
        out["error"] = "empty file"
        return out

    out["date_min"] = str(df["date"].min().date())
    out["date_max"] = str(df["date"].max().date())
    out["years"] = round((df["date"].max() - df["date"].min()).days / 365.25, 2)
    out["duplicate_dates"] = int(df["date"].duplicated().sum())
    out["missing_values"] = {c: int(df[c].isna().sum()) for c in df.columns}

    present_price_cols = [c for c in PRICE_COLS if c in df.columns]
    out["zero_or_negative_prices"] = int((df[present_price_cols] <= 0).sum().sum())

    if "volume" in df.columns:
        out["zero_volume_days"] = int((df["volume"] == 0).sum())
        median_vol = float(df["volume"].median())
        out["median_volume"] = median_vol
        spikes = df[df["volume"] > 10 * median_vol] if median_vol > 0 else df.iloc[0:0]
        out["volume_spikes_gt_10x_median"] = int(len(spikes))
        if len(spikes):
            worst = spikes.loc[spikes["volume"].idxmax()]
            out["worst_volume_spike"] = {
                "date": str(worst["date"].date()),
                "volume": int(worst["volume"]),
                "multiple_of_median": round(float(worst["volume"] / median_vol), 1),
            }

    if "close" in df.columns:
        rets = df["close"].pct_change()
        for label, thr in (("gt_15pct", 0.15), ("gt_20pct", 0.20)):
            out[f"large_jumps_{label}"] = int((rets.abs() > thr).sum())
        worst_idx = rets.abs().nlargest(5).index
        out["worst_jumps"] = [
            {
                "date": str(df.loc[i, "date"].date()),
                "close_return_pct": round(float(rets.loc[i] * 100), 2),
            }
            for i in worst_idx
            if pd.notna(rets.loc[i])
        ]

    if "is_anomaly" in df.columns:
        vals = df["is_anomaly"].astype(str).str.lower()
        out["is_anomaly_true"] = int((vals == "true").sum())
        out["is_anomaly_false"] = int((vals == "false").sum())

    return out


if __name__ == "__main__":
    files = sorted(glob.glob(RAW_GLOB))
    if not files:
        print(f"No raw CSV files found matching {RAW_GLOB}")
        raise SystemExit(1)
    results = [check_file(f) for f in files]
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w") as fh:
        json.dump(results, fh, indent=2)
    for r in results:
        print(
            f"{r['symbol']}: rows={r['rows']} {r.get('date_min')}..{r.get('date_max')} "
            f"dup={r.get('duplicate_dates')} zero/neg={r.get('zero_or_negative_prices')} "
            f"zero_vol={r.get('zero_volume_days')} jumps>15%={r.get('large_jumps_gt_15pct')} "
            f"jumps>20%={r.get('large_jumps_gt_20pct')} anomaly_true={r.get('is_anomaly_true')}"
        )
    print(f"\nWrote {OUT_JSON} ({len(results)} symbols)")
