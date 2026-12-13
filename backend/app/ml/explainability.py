"""Explainable AI (Stage 10) — SHAP explanations of Stage 7 forecasts.

This module explains the *production* XGBoost models from the shared
Stage 7 model bundle (:func:`app.ml.volatility.get_model_bundle`) —
the exact fitted objects that produced the displayed forecasts. It
never retrains, never writes to the database, and is not imported by
the risk engine, the policy engine or trade evaluation: explanations
describe model behaviour and can never influence a trade decision
(docs/STAGE10_PLAN.md).

Method (fixed by the approved plan): ``shap.TreeExplainer`` with
``feature_perturbation="tree_path_dependent"`` and
``model_output="raw"``, so SHAP values are in the model's output
units (annualised volatility fractions) and
``base_value + sum(shap_values)`` reconstructs the raw model output.
The displayed Stage 7 forecast is that raw output clipped at zero;
any clipping is disclosed, never absorbed into the SHAP values.

SHAP values explain **model behaviour, not causation**. Only the
verified XGBoost path (``xgb-vol-v1``) is explained; the
GradientBoosting fallback returns a typed unavailable error that the
API maps to HTTP 503 ``explanation_unavailable`` (Decision D2).
"""
import threading
from collections import OrderedDict

import numpy as np
import pandas as pd
from sqlalchemy.orm import Session

from app.ml import evaluation, features
from app.ml.volatility import VolatilityModelBundle, get_model_bundle

EXPLAINER_NAME = "shap-tree-path-dependent"
EXPLANATION_VERSION = "shap-vol-v1"
SUPPORTED_MODEL_VERSION = "xgb-vol-v1"
HORIZONS = (1, 5)

INTERPRETATION = (
    "Positive values pushed the model output above its base value; "
    "negative values pushed it below. SHAP explains model behaviour, "
    "not causation."
)
GLOBAL_INTERPRETATION = (
    "Features are ranked by mean absolute SHAP value on the stated "
    "test-split sample. This describes model reliance on that sample, "
    "not causation."
)
DISCLAIMER = (
    "Volatility forecasts are statistical estimates based on "
    "historical data, not guaranteed future outcomes. SHAP "
    "contributions explain the model, not future market causes."
)

# Direction epsilon: |shap| at or below this is "negligible"
# (0.0001 annualised-volatility fraction = 0.01 volatility points).
DIRECTION_EPSILON = 1e-4

# Additivity tolerance (plan §5.4). Observed real-data errors are
# reported in docs/STAGE10_EVALUATION.md; this bound is not widened
# silently — an explanation that fails it is not served.
ADDITIVITY_TOLERANCE = 1e-6

MAX_GLOBAL_ROWS = 5000
SUMMARY_TOP_FEATURES = 8
SUMMARY_MAX_ROWS = 200

# Human labels/descriptions for the exact model inputs. The machine
# ``feature`` name is never renamed; these are display fields only.
# Note the naming trap: in roll_volmean_*/roll_volstd_*, "vol" means
# VOLUME, not volatility — labels spell that out.
FEATURE_METADATA = {
    "ret": ("Latest daily return",
            "Simple return of the latest trading day (close vs previous close)."),
    "ret_lag1": ("Daily return, 1 day earlier",
                 "Simple daily return one trading day before the latest day."),
    "ret_lag2": ("Daily return, 2 days earlier",
                 "Simple daily return two trading days before the latest day."),
    "ret_lag3": ("Daily return, 3 days earlier",
                 "Simple daily return three trading days before the latest day."),
    "ret_lag5": ("Daily return, 5 days earlier",
                 "Simple daily return five trading days before the latest day."),
    "abs_ret": ("Absolute latest daily return",
                "Size of the latest daily move, ignoring its direction."),
    "roll_vol_5": ("5-day rolling volatility",
                   "Annualised standard deviation of the latest 5 daily returns."),
    "roll_vol_10": ("10-day rolling volatility",
                    "Annualised standard deviation of the latest 10 daily returns."),
    "roll_vol_21": ("21-day rolling volatility",
                    "Annualised standard deviation of the latest 21 daily returns; also the Stage 7 baseline forecast."),
    "roll_mean_5": ("5-day mean daily return",
                    "Average daily return over the latest 5 trading days."),
    "roll_mean_10": ("10-day mean daily return",
                     "Average daily return over the latest 10 trading days."),
    "roll_mean_21": ("21-day mean daily return",
                     "Average daily return over the latest 21 trading days."),
    "hl_range": ("Latest intraday range",
                 "(High - low) / close on the latest trading day."),
    "vol_change": ("Volume change vs previous day",
                   "Latest trading volume divided by the previous day's volume, minus 1."),
    "roll_volmean_5": ("5-day average volume vs long-run average",
                       "Mean volume over 5 days divided by the expanding mean volume to date."),
    "roll_volmean_21": ("21-day average volume vs long-run average",
                        "Mean volume over 21 days divided by the expanding mean volume to date."),
    "roll_volstd_5": ("5-day volume variability vs long-run average",
                      "Standard deviation of volume over 5 days divided by the expanding mean volume."),
    "roll_volstd_21": ("21-day volume variability vs long-run average",
                       "Standard deviation of volume over 21 days divided by the expanding mean volume."),
}


class ExplanationUnavailableError(Exception):
    """SHAP explanation cannot be served honestly (API: 503)."""


class ExplanationIntegrityError(Exception):
    """SHAP output failed a consistency check (API: 500).

    Raised instead of serving an explanation whose shape, feature
    alignment or additivity does not check out.
    """


def _load_shap():
    """Lazy SHAP import: a broken/missing SHAP install must not stop
    the rest of the app from starting (plan §5.3)."""
    try:
        import shap
    except Exception as exc:  # pragma: no cover - failure path
        raise ExplanationUnavailableError(
            "SHAP is not available in this environment: %s" % exc
        ) from exc
    return shap


def _validate_inputs(bundle: VolatilityModelBundle, horizon: int,
                     X: pd.DataFrame) -> None:
    if list(X.columns) != features.FEATURE_COLUMNS:
        raise ExplanationUnavailableError(
            "feature columns do not match the model inputs exactly; "
            "refusing to reorder or fill values"
        )
    if len(X) == 0:
        raise ExplanationUnavailableError("no rows available to explain")
    values = X.to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ExplanationUnavailableError(
            "explained feature rows contain missing or non-finite "
            "values; refusing to fill them"
        )


def _explain(bundle: VolatilityModelBundle, horizon: int,
             X: pd.DataFrame):
    """(base_value, shap_matrix, raw_outputs, shap_version).

    Runs the real TreeExplainer on the bundle's production model and
    verifies shape, finiteness and per-row additivity before
    returning anything.
    """
    if bundle.model_version != SUPPORTED_MODEL_VERSION:
        raise ExplanationUnavailableError(
            "explanations are available for the XGBoost model "
            "(%s) only; this forecast was produced by %s"
            % (SUPPORTED_MODEL_VERSION, bundle.model_version)
        )
    model = bundle.production_models.get(horizon)
    if model is None:
        raise ExplanationUnavailableError(
            "no fitted production model for horizon %d" % horizon
        )
    _validate_inputs(bundle, horizon, X)

    shap = _load_shap()
    explainer = shap.TreeExplainer(
        model,
        feature_perturbation="tree_path_dependent",
        model_output="raw",
        feature_names=features.FEATURE_COLUMNS,
    )
    explanation = explainer(X)
    values = np.asarray(explanation.values, dtype=float)
    base_values = np.asarray(explanation.base_values, dtype=float).ravel()

    if values.shape != (len(X), len(features.FEATURE_COLUMNS)):
        raise ExplanationIntegrityError(
            "unexpected SHAP value shape %r for %d rows"
            % (values.shape, len(X))
        )
    if base_values.size == 1:
        base_value = float(base_values[0])
    elif base_values.size == len(X) and np.allclose(base_values, base_values[0]):
        base_value = float(base_values[0])
    else:
        raise ExplanationIntegrityError(
            "unexpected SHAP base-value shape %r" % (base_values.shape,)
        )
    if not (np.isfinite(values).all() and np.isfinite(base_value)):
        raise ExplanationIntegrityError("SHAP output contains non-finite values")

    raw_outputs = np.asarray(model.predict(X), dtype=float).ravel()
    reconstructed = base_value + values.sum(axis=1)
    errors = np.abs(reconstructed - raw_outputs)
    tolerance = np.maximum(
        ADDITIVITY_TOLERANCE, ADDITIVITY_TOLERANCE * np.abs(raw_outputs)
    )
    if bool((errors > tolerance).any()):
        raise ExplanationIntegrityError(
            "SHAP additivity check failed: max error %.3g exceeds "
            "tolerance" % float(errors.max())
        )
    return base_value, values, raw_outputs, float(errors.max()), shap.__version__


def _direction(shap_value: float) -> str:
    if shap_value > DIRECTION_EPSILON:
        return "increases_forecast"
    if shap_value < -DIRECTION_EPSILON:
        return "decreases_forecast"
    return "negligible"


def _ranked_indices(magnitudes: np.ndarray) -> list[int]:
    """Indices sorted by magnitude desc; ties keep feature order."""
    return sorted(range(len(magnitudes)),
                  key=lambda i: (-float(magnitudes[i]), i))


def _trained_on(bundle: VolatilityModelBundle) -> dict:
    return {
        "production_fit_start": bundle.production_fit["start"],
        "production_fit_end": bundle.production_fit["end"],
        "production_fit_rows": bundle.production_fit["rows"],
        "dataset_rows": bundle.production_fit["dataset_rows"],
    }


def _base_payload(bundle: VolatilityModelBundle, horizon: int,
                  shap_version: str) -> dict:
    return {
        "symbol": bundle.symbol,
        "horizon_days": horizon,
        "as_of": bundle.forecast_payload["as_of"],
        "model": bundle.model_name,
        "model_version": bundle.model_version,
        "explainer": EXPLAINER_NAME,
        "explanation_version": EXPLANATION_VERSION,
        "shap_version": shap_version,
        "data_fingerprint": bundle.fingerprint,
        "trained_on": _trained_on(bundle),
        "disclaimer": DISCLAIMER,
    }


def local_explanation(bundle: VolatilityModelBundle, horizon: int) -> dict:
    """Explain the latest forecast for one symbol/horizon (uncached)."""
    X = bundle.latest_features[features.FEATURE_COLUMNS]
    base_value, values, raw_outputs, additivity_error, shap_version = \
        _explain(bundle, horizon, X)
    raw_output = float(raw_outputs[0])
    displayed = next(
        f["predicted_volatility"]
        for f in bundle.forecast_payload["forecasts"]
        if f["horizon_days"] == horizon
    )
    # The explained model must be the one behind the displayed
    # forecast: clipped raw output must equal the Stage 7 value.
    if abs(max(raw_output, 0.0) - displayed) > max(
        ADDITIVITY_TOLERANCE, ADDITIVITY_TOLERANCE * abs(displayed)
    ):
        raise ExplanationIntegrityError(
            "explained model output does not match the displayed "
            "Stage 7 forecast; refusing to serve a mismatched "
            "explanation"
        )

    row_values = values[0]
    total_absolute = float(np.abs(row_values).sum())
    contributions = []
    for rank, idx in enumerate(_ranked_indices(np.abs(row_values)), start=1):
        name = features.FEATURE_COLUMNS[idx]
        label, description = FEATURE_METADATA[name]
        shap_value = float(row_values[idx])
        contributions.append({
            "rank": rank,
            "feature": name,
            "label": label,
            "description": description,
            "feature_value": float(X.iloc[0, idx]),
            "shap_value": shap_value,
            "direction": _direction(shap_value),
            "share_of_absolute_contribution": (
                abs(shap_value) / total_absolute if total_absolute > 0 else 0.0
            ),
        })

    payload = _base_payload(bundle, horizon, shap_version)
    payload.update({
        "base_value": base_value,
        "raw_model_output": raw_output,
        "predicted_volatility": displayed,
        "clipping_applied": bool(raw_output < 0.0),
        "additivity_error": additivity_error,
        "contributions": contributions,
        "interpretation": INTERPRETATION,
    })
    return payload


def global_explanation(bundle: VolatilityModelBundle, horizon: int) -> dict:
    """Global importance over the chronological test split (uncached)."""
    dataset = bundle.dataset
    _train, _val, test_idx = evaluation.chronological_split(len(dataset))
    sample = dataset.iloc[list(test_idx)].reset_index(drop=True)
    sampled_from = len(sample)
    if len(sample) > MAX_GLOBAL_ROWS:
        positions = np.linspace(0, len(sample) - 1, MAX_GLOBAL_ROWS)
        positions = sorted({int(round(p)) for p in positions})
        sample = sample.iloc[positions].reset_index(drop=True)

    X = sample[features.FEATURE_COLUMNS]
    base_value, values, raw_outputs, max_error, shap_version = \
        _explain(bundle, horizon, X)

    mean_absolute = np.abs(values).mean(axis=0)
    total_importance = float(mean_absolute.sum())
    feature_rows = []
    for rank, idx in enumerate(_ranked_indices(mean_absolute), start=1):
        name = features.FEATURE_COLUMNS[idx]
        label, description = FEATURE_METADATA[name]
        column = values[:, idx]
        feature_rows.append({
            "rank": rank,
            "feature": name,
            "label": label,
            "description": description,
            "mean_absolute_shap": float(mean_absolute[idx]),
            "mean_signed_shap": float(column.mean()),
            "median_absolute_shap": float(np.median(np.abs(column))),
            "std_shap": float(column.std(ddof=1)) if len(column) > 1 else 0.0,
            "min_shap": float(column.min()),
            "max_shap": float(column.max()),
            "positive_share": float((column > DIRECTION_EPSILON).mean()),
            "importance_share": (
                float(mean_absolute[idx]) / total_importance
                if total_importance > 0 else 0.0
            ),
        })

    # Deterministic summary (beeswarm) points for the top features:
    # evenly spaced chronological rows, never random sampling.
    if len(sample) > SUMMARY_MAX_ROWS:
        positions = np.linspace(0, len(sample) - 1, SUMMARY_MAX_ROWS)
        point_rows = sorted({int(round(p)) for p in positions})
    else:
        point_rows = list(range(len(sample)))
    summary_points = []
    for row in feature_rows[:SUMMARY_TOP_FEATURES]:
        idx = features.FEATURE_COLUMNS.index(row["feature"])
        feature_values = X.iloc[:, idx].to_numpy(dtype=float)
        for r in point_rows:
            value = float(feature_values[r])
            percentile = float((feature_values <= value).mean())
            summary_points.append({
                "feature": row["feature"],
                "date": str(sample["date"].iloc[r]),
                "shap_value": float(values[r, idx]),
                "feature_value": value,
                "feature_percentile": percentile,
            })

    payload = _base_payload(bundle, horizon, shap_version)
    payload.update({
        "sample": {
            "kind": "chronological_test_split",
            "start": str(sample["date"].iloc[0]),
            "end": str(sample["date"].iloc[-1]),
            "rows": int(len(sample)),
            "excluded_from_production_training": True,
        },
        "base_value": base_value,
        "mean_raw_model_output": float(raw_outputs.mean()),
        "max_additivity_error": max_error,
        "features": feature_rows,
        "summary_points": summary_points,
        "summary_points_sampled_from_rows": int(sampled_from),
        "interpretation": GLOBAL_INTERPRETATION,
    })
    return payload


# --- explanation payload cache ---------------------------------------
# Keyed by (kind, symbol, horizon, data fingerprint, model version,
# explanation version) so a data correction (new fingerprint) can
# never serve a stale explanation. Failures are never cached.

_MAX_CACHED_EXPLANATIONS = 64
_explanation_cache: "OrderedDict[tuple, dict]" = OrderedDict()
_explanation_lock = threading.Lock()


def _cached(kind: str, bundle: VolatilityModelBundle, horizon: int,
            compute) -> dict:
    key = (kind, bundle.symbol, horizon, bundle.fingerprint,
           bundle.model_version, EXPLANATION_VERSION)
    with _explanation_lock:
        cached = _explanation_cache.get(key)
        if cached is not None:
            _explanation_cache.move_to_end(key)
            return cached
    payload = compute(bundle, horizon)  # failures propagate, uncached
    with _explanation_lock:
        _explanation_cache[key] = payload
        _explanation_cache.move_to_end(key)
        while len(_explanation_cache) > _MAX_CACHED_EXPLANATIONS:
            _explanation_cache.popitem(last=False)
    return payload


def get_local_explanation(session: Session, symbol: str,
                          horizon: int) -> dict:
    bundle = get_model_bundle(session, symbol)
    return _cached("local", bundle, horizon, local_explanation)


def get_global_explanation(session: Session, symbol: str,
                           horizon: int) -> dict:
    bundle = get_model_bundle(session, symbol)
    return _cached("global", bundle, horizon, global_explanation)


def clear_cache() -> None:
    with _explanation_lock:
        _explanation_cache.clear()
