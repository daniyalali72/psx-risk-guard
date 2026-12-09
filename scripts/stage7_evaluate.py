#!/usr/bin/env python3
"""Stage 7 evaluation — reproducible volatility-forecast metrics.

Trains and evaluates the Stage 7 XGBoost volatility forecaster on the
real stored data for every symbol, exactly as documented in
docs/STAGE7_PLAN.md:

- chronological 70/15/15 train/validation/test split (no shuffling),
- expanding-window walk-forward validation (5 folds),
- MAE / RMSE for XGBoost vs the rolling-21-day volatility baseline,
  per symbol and per horizon (1-day and 5-day targets).

Writes the full results as JSON to ``docs/stage7_evaluation_results.json``
and prints markdown tables (the same numbers that appear in
``docs/STAGE7_EVALUATION.md``).

Usage (from the project root, venv active):

    python scripts/stage7_evaluate.py

Uses the configured database (``DATABASE_URL`` or the default
``data/psx_riskguard.db``). No market data is fetched; everything
comes from the local store built in Stage 2.
"""
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db.models import Stock  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.ml import features  # noqa: E402
from app.ml.volatility import evaluate_dataset, load_price_frame  # noqa: E402

OUT_PATH = PROJECT_ROOT / "docs" / "stage7_evaluation_results.json"


def main() -> int:
    session = SessionLocal()
    try:
        symbols = session.execute(
            select(Stock.symbol).order_by(Stock.symbol)
        ).scalars().all()
        results = {}
        for symbol in symbols:
            frame = load_price_frame(session, symbol)
            dataset = features.build_dataset(frame)
            entry = {
                "observations": int(len(frame)),
                "usable_observations": int(len(dataset)),
                "data_start": str(frame["date"].iloc[0]),
                "data_end": str(frame["date"].iloc[-1]),
                "horizons": {},
            }
            for horizon in (1, 5):
                entry["horizons"][str(horizon)] = evaluate_dataset(
                    dataset, horizon, walk_forward=True
                )
            results[symbol] = entry
            print(f"evaluated {symbol}: {len(dataset)} usable rows",
                  flush=True)
    finally:
        session.close()

    OUT_PATH.write_text(json.dumps(results, indent=2))
    print(f"\nwrote {OUT_PATH}\n")

    # Markdown summary tables (test split, headline).
    for horizon in ("1", "5"):
        print(f"### Horizon {horizon}d — test split\n")
        print("| Symbol | Model MAE | Base MAE | Model RMSE | Base RMSE | Beats baseline |")
        print("|---|---|---|---|---|---|")
        wins = 0
        for symbol in sorted(results):
            ev = results[symbol]["horizons"][horizon]
            tm, tb = ev["test_metrics"]["model"], ev["test_metrics"]["baseline"]
            beats = ev["model_beats_baseline_test"]
            wins += beats
            print(
                f"| {symbol} | {tm['mae']:.4f} | {tb['mae']:.4f} | "
                f"{tm['rmse']:.4f} | {tb['rmse']:.4f} | "
                f"{'yes' if beats else 'no'} |"
            )
        print(f"\nModel beats baseline on {wins}/{len(results)} symbols "
              f"(horizon {horizon}d, test split).\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
