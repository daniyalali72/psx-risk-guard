"""Stage 10 real-data evaluation: SHAP explanations, all symbols.

Computes local + global SHAP explanations for every stored symbol at
both horizons (1d/5d) against the real database, measuring cold and
warm timings and additivity errors. Writes
docs/stage10_evaluation_results.json. Read-only: explanation
endpoints never write to the database.

Timing semantics (stated honestly): the shared model bundle contains
both horizons' production models, so the first ("cold") local call
per symbol includes model training; the global call that follows is
explanation-cold but bundle-warm. Warm calls hit the explanation
payload cache. Run from the project root:

    .venv/bin/python scripts/stage10_evaluate.py
"""
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from sqlalchemy import select  # noqa: E402

from app.db.models import Stock  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.ml import explainability, volatility  # noqa: E402


def _timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


def main() -> None:
    results = {"symbols": {}}
    with SessionLocal() as session:
        symbols = session.execute(
            select(Stock.symbol).order_by(Stock.symbol)
        ).scalars().all()
        for symbol in symbols:
            volatility.clear_cache()
            explainability.clear_cache()
            entry = {}
            for horizon in (1, 5):
                local, local_cold = _timed(
                    lambda: explainability.get_local_explanation(
                        session, symbol, horizon))
                _, local_warm = _timed(
                    lambda: explainability.get_local_explanation(
                        session, symbol, horizon))
                glob, global_cold = _timed(
                    lambda: explainability.get_global_explanation(
                        session, symbol, horizon))
                _, global_warm = _timed(
                    lambda: explainability.get_global_explanation(
                        session, symbol, horizon))
                entry[str(horizon)] = {
                    "as_of": local["as_of"],
                    "model_version": local["model_version"],
                    "shap_version": local["shap_version"],
                    "predicted_volatility": local["predicted_volatility"],
                    "base_value": local["base_value"],
                    "clipping_applied": local["clipping_applied"],
                    "local_additivity_error": local["additivity_error"],
                    "global_max_additivity_error":
                        glob["max_additivity_error"],
                    "global_sample": glob["sample"],
                    "local_top_contributors": [
                        {
                            "feature": c["feature"],
                            "shap_value": c["shap_value"],
                            "feature_value": c["feature_value"],
                        }
                        for c in local["contributions"][:3]
                    ],
                    "global_top_features": [
                        {
                            "feature": f["feature"],
                            "mean_absolute_shap": f["mean_absolute_shap"],
                            "importance_share": f["importance_share"],
                        }
                        for f in glob["features"][:3]
                    ],
                    "timings_seconds": {
                        "local_cold": local_cold,
                        "local_warm": local_warm,
                        "global_explanation_cold_bundle_warm": global_cold,
                        "global_warm": global_warm,
                    },
                    "payload_bytes": {
                        "local": len(json.dumps(local)),
                        "global": len(json.dumps(glob)),
                    },
                }
            results["symbols"][symbol] = entry
            print(symbol, "done")

    out = PROJECT_ROOT / "docs" / "stage10_evaluation_results.json"
    out.write_text(json.dumps(results, indent=1, sort_keys=True))
    print("wrote", out)


if __name__ == "__main__":
    main()
