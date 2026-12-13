"""AI volatility forecasting (Stage 7) — XGBoost per symbol/horizon.

Separate ML module: nothing here is imported by the risk engine, the
policy engine or trade evaluation, and forecasts never influence a
trade decision (docs/STAGE7_PLAN.md §8). Decisions keep
``model_version = "none-t1"``; this module's outputs carry their own
``model_version``.

Pipeline per symbol:

1. Load the symbol's stored daily prices (oldest first) from SQLite.
2. Build the supervised dataset (:mod:`app.ml.features`): features at
   day *t* from data <= *t* only; targets are the realised-volatility
   proxies for the next 1 / next 5 trading days.
3. Evaluation: an XGBoost regressor trained on the chronological
   train split only, scored (MAE/RMSE) against the rolling-21-day
   volatility baseline on the validation and test splits; plus
   expanding-window walk-forward folds (used by the evaluation
   script/report).
4. Production forecast: an XGBoost regressor trained on
   train+validation, applied to the latest feature row.

Training happens on first request per symbol and is cached in-process
(keyed by a data fingerprint, so a re-ingest invalidates the cache).
Models are small (~2,400 rows), so this takes well under a few
seconds per symbol; nothing is persisted to disk.

XGBoost is the specified model. If it is not importable, the service
falls back to scikit-learn's GradientBoostingRegressor and says so in
every payload (``model`` field and a different ``model_version``) —
the substitution is never silent.
"""
import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Price
from app.ml import evaluation, features

DISCLAIMER = (
    "Volatility forecasts are statistical estimates based on "
    "historical data, not guaranteed future outcomes."
)

# Risk classification bands on annualised volatility (fractions).
# Heuristic bands for display only — they are NOT policy limits and
# play no part in trade decisions (docs/STAGE7_PLAN.md §6).
RISK_BANDS = {"low_below": 0.20, "high_above": 0.35}

MIN_DATASET_ROWS = 250

HORIZONS = (1, 5)
_TARGET_FOR_HORIZON = {1: features.TARGET_1D, 5: features.TARGET_5D}

_XGB_PARAMS = dict(
    n_estimators=300,
    max_depth=3,
    learning_rate=0.05,
    subsample=0.9,
    colsample_bytree=0.9,
    reg_lambda=1.0,
    random_state=42,
    n_jobs=2,
)


class InsufficientHistoryError(Exception):
    """Raised when a symbol has too few usable rows to forecast."""

    def __init__(self, symbol: str, usable_rows: int):
        super().__init__(
            "insufficient history for %s: %d usable observations "
            "(minimum %d)" % (symbol, usable_rows, MIN_DATASET_ROWS)
        )
        self.symbol = symbol
        self.usable_rows = usable_rows


def classify_volatility(value: float) -> str:
    """LOW / MEDIUM / HIGH by the documented heuristic bands."""
    if value < RISK_BANDS["low_below"]:
        return "LOW"
    if value <= RISK_BANDS["high_above"]:
        return "MEDIUM"
    return "HIGH"


def _make_regressor():
    """(regressor, model_name, model_version) — XGBoost preferred.

    The fallback exists so the stage still works if XGBoost cannot be
    installed in some future environment; the returned version string
    makes the substitution visible in every API response.
    """
    try:
        from xgboost import XGBRegressor

        return XGBRegressor(**_XGB_PARAMS), "xgboost", "xgb-vol-v1"
    except Exception:
        from sklearn.ensemble import GradientBoostingRegressor

        return (
            GradientBoostingRegressor(
                n_estimators=300, max_depth=3, learning_rate=0.05,
                subsample=0.9, random_state=42,
            ),
            "sklearn-gradient-boosting (xgboost unavailable)",
            "gbr-vol-v1",
        )


def load_price_frame(session: Session, symbol: str) -> pd.DataFrame:
    """A symbol's stored prices as a DataFrame, oldest first."""
    rows = session.execute(
        select(Price)
        .where(Price.symbol == symbol)
        .order_by(Price.date)
    ).scalars().all()
    return pd.DataFrame(
        [
            {
                "date": r.date,
                "open": float(r.open),
                "high": float(r.high),
                "low": float(r.low),
                "close": float(r.close),
                "volume": int(r.volume),
            }
            for r in rows
        ],
        columns=["date", "open", "high", "low", "close", "volume"],
    )


def _predict(model, X: pd.DataFrame) -> np.ndarray:
    return np.clip(np.asarray(model.predict(X), dtype=float), 0.0, None)


def _metrics_block(y_true, model_pred, baseline_pred) -> dict:
    return {
        "model": {
            "mae": evaluation.mae(y_true, model_pred),
            "rmse": evaluation.rmse(y_true, model_pred),
        },
        "baseline": {
            "mae": evaluation.mae(y_true, baseline_pred),
            "rmse": evaluation.rmse(y_true, baseline_pred),
        },
    }


def evaluate_dataset(dataset: pd.DataFrame, horizon: int,
                     walk_forward: bool = False) -> dict:
    """Chronological hold-out (+ optional walk-forward) evaluation.

    The evaluation model is trained on the train split only, so the
    test metrics are an untouched estimate. Returns per-horizon
    metrics for model and baseline, split boundary dates, and the
    verdict (model beats baseline on the test split only if *both*
    test MAE and test RMSE are lower).
    """
    target = _TARGET_FOR_HORIZON[horizon]
    X = dataset[features.FEATURE_COLUMNS]
    y = dataset[target]
    baseline = dataset[features.BASELINE_COLUMN]

    train_idx, val_idx, test_idx = evaluation.chronological_split(len(dataset))

    model, model_name, model_version = _make_regressor()
    model.fit(X.iloc[list(train_idx)], y.iloc[list(train_idx)])

    out = {
        "model": model_name,
        "model_version": model_version,
        "split": {
            "train": {
                "start": str(dataset["date"].iloc[train_idx.start]),
                "end": str(dataset["date"].iloc[train_idx.stop - 1]),
                "rows": len(train_idx),
            },
            "validation": {
                "start": str(dataset["date"].iloc[val_idx.start]),
                "end": str(dataset["date"].iloc[val_idx.stop - 1]),
                "rows": len(val_idx),
            },
            "test": {
                "start": str(dataset["date"].iloc[test_idx.start]),
                "end": str(dataset["date"].iloc[test_idx.stop - 1]),
                "rows": len(test_idx),
            },
        },
        "validation_metrics": _metrics_block(
            y.iloc[list(val_idx)],
            _predict(model, X.iloc[list(val_idx)]),
            baseline.iloc[list(val_idx)],
        ),
        "test_metrics": _metrics_block(
            y.iloc[list(test_idx)],
            _predict(model, X.iloc[list(test_idx)]),
            baseline.iloc[list(test_idx)],
        ),
    }
    tm = out["test_metrics"]
    out["model_beats_baseline_test"] = bool(
        tm["model"]["mae"] < tm["baseline"]["mae"]
        and tm["model"]["rmse"] < tm["baseline"]["rmse"]
    )

    if walk_forward:
        folds = evaluation.walk_forward_folds(len(dataset))
        fold_rows = []
        for fold_no, (tr, te) in enumerate(folds, start=1):
            fold_model, _, _ = _make_regressor()
            fold_model.fit(X.iloc[list(tr)], y.iloc[list(tr)])
            fold_rows.append({
                "fold": fold_no,
                "train_rows": len(tr),
                "test_rows": len(te),
                "test_start": str(dataset["date"].iloc[te.start]),
                "test_end": str(dataset["date"].iloc[te.stop - 1]),
                **_metrics_block(
                    y.iloc[list(te)],
                    _predict(fold_model, X.iloc[list(te)]),
                    baseline.iloc[list(te)],
                ),
            })
        out["walk_forward"] = {
            "folds": fold_rows,
            "mean": {
                "model": {
                    "mae": float(np.mean([f["model"]["mae"] for f in fold_rows])),
                    "rmse": float(np.mean([f["model"]["rmse"] for f in fold_rows])),
                },
                "baseline": {
                    "mae": float(np.mean([f["baseline"]["mae"] for f in fold_rows])),
                    "rmse": float(np.mean([f["baseline"]["rmse"] for f in fold_rows])),
                },
            },
        }
    return out


def _train_production(dataset: pd.DataFrame, horizon: int):
    """Final model for the live forecast: trained on train+validation.

    The test split is deliberately excluded so the reported test
    metrics (from :func:`evaluate_dataset`) stay honest.
    """
    target = _TARGET_FOR_HORIZON[horizon]
    train_idx, val_idx, _ = evaluation.chronological_split(len(dataset))
    fit_idx = list(train_idx) + list(val_idx)
    model, _, _ = _make_regressor()
    model.fit(
        dataset[features.FEATURE_COLUMNS].iloc[fit_idx],
        dataset[target].iloc[fit_idx],
    )
    return model


# --- per-symbol forecast service with in-process cache ---------------
#
# Stage 10 (docs/STAGE10_PLAN.md §5.2) added a shared model bundle:
# the fitted production models, dataset and latest feature row are
# retained beside the forecast payload so the explainability module
# explains the *same* fitted object that produced the displayed
# forecast. This is a retention/caching change only — features,
# targets, hyperparameters, training rows and forecast arithmetic
# above are untouched, and ``get_forecast`` returns exactly the same
# payload shape and values as before (proven by the Stage 10
# pre/post-refactor snapshot diff).


@dataclass
class VolatilityModelBundle:
    """Production models + exact inputs + forecast payload, one symbol.

    ``production_models`` maps horizon (1/5) to the fitted estimator
    that produced ``forecast_payload``'s forecast for that horizon.
    ``latest_features`` is the one-row feature frame the production
    models were applied to. ``dataset`` is the supervised dataset
    (features + targets) the models were trained/evaluated on.
    """

    symbol: str
    fingerprint: str
    frame: pd.DataFrame
    dataset: pd.DataFrame
    latest_features: pd.DataFrame
    production_models: dict
    model_name: str
    model_version: str
    forecast_payload: dict
    production_fit: dict = field(default_factory=dict)


def _fingerprint(frame: pd.DataFrame) -> str:
    """Deterministic SHA-256 over ordered dates and OHLCV values.

    Stronger than the original ``(len, last_date)`` key: a historical
    price correction with unchanged row count/last date now also
    invalidates the cache, so a forecast and its SHAP explanation can
    never silently describe different data snapshots.
    """
    digest = hashlib.sha256()
    digest.update(str(len(frame)).encode())
    if not frame.empty:
        digest.update("\n".join(str(d) for d in frame["date"]).encode())
        for column in ("open", "high", "low", "close", "volume"):
            values = frame[column].to_numpy(dtype="<f8")
            digest.update(values.tobytes())
    return digest.hexdigest()


def _build_bundle(symbol: str, frame: pd.DataFrame) -> VolatilityModelBundle:
    """Train production models and assemble payload + bundle.

    This is the original ``forecast_for_frame`` body verbatim, plus
    retention of the production models/dataset/latest row. Raises
    :class:`InsufficientHistoryError` when the usable dataset is
    below :data:`MIN_DATASET_ROWS`.
    """
    dataset = features.build_dataset(frame)
    if len(dataset) < MIN_DATASET_ROWS:
        raise InsufficientHistoryError(symbol, len(dataset))

    feature_frame = features.build_features(frame)
    latest_features = feature_frame.iloc[[-1]]
    if latest_features[features.FEATURE_COLUMNS].isna().any(axis=None):
        raise InsufficientHistoryError(symbol, len(dataset))
    historical_vol = float(latest_features[features.BASELINE_COLUMN].iloc[0])

    train_idx, val_idx, _test_idx = evaluation.chronological_split(len(dataset))
    fit_rows = len(train_idx) + len(val_idx)
    production_fit = {
        "start": str(dataset["date"].iloc[0]),
        "end": str(dataset["date"].iloc[fit_rows - 1]),
        "rows": int(fit_rows),
        "dataset_rows": int(len(dataset)),
    }

    forecasts = []
    evaluations = {}
    production_models = {}
    model_version = None
    for horizon in HORIZONS:
        ev = evaluate_dataset(dataset, horizon, walk_forward=False)
        model_version = ev["model_version"]
        evaluations[str(horizon)] = ev
        production = _train_production(dataset, horizon)
        production_models[horizon] = production
        predicted = float(_predict(production, latest_features[features.FEATURE_COLUMNS])[0])
        forecasts.append({
            "horizon_days": horizon,
            "predicted_volatility": predicted,
            "baseline_volatility": historical_vol,
            "risk_classification": classify_volatility(predicted),
        })

    payload = {
        "symbol": symbol,
        "historical_volatility": historical_vol,
        "historical_risk_classification": classify_volatility(historical_vol),
        "as_of": str(frame["date"].iloc[-1]),
        "forecasts": forecasts,
        "model_version": model_version,
        "model": evaluations["1"]["model"],
        "trained_on": {
            "start": str(frame["date"].iloc[0]),
            "end": str(frame["date"].iloc[-1]),
            "observations": int(len(frame)),
            "usable_observations": int(len(dataset)),
        },
        "evaluation": {
            horizon: {
                "validation": ev["validation_metrics"],
                "test": ev["test_metrics"],
                "model_beats_baseline_test": ev["model_beats_baseline_test"],
                "split": ev["split"],
            }
            for horizon, ev in evaluations.items()
        },
        "risk_bands": {
            "low_below": RISK_BANDS["low_below"],
            "high_above": RISK_BANDS["high_above"],
            "note": "heuristic display bands, not policy limits",
        },
        "disclaimer": DISCLAIMER,
    }
    return VolatilityModelBundle(
        symbol=symbol,
        fingerprint=_fingerprint(frame),
        frame=frame,
        dataset=dataset,
        latest_features=latest_features,
        production_models=production_models,
        model_name=evaluations["1"]["model"],
        model_version=model_version,
        forecast_payload=payload,
        production_fit=production_fit,
    )


def forecast_for_frame(symbol: str, frame: pd.DataFrame) -> dict:
    """Full Stage 7 forecast payload for one symbol from a price frame.

    Raises :class:`InsufficientHistoryError` when the usable dataset
    is below :data:`MIN_DATASET_ROWS`.
    """
    return _build_bundle(symbol, frame).forecast_payload


_MAX_CACHED_BUNDLES = 32
_bundle_cache: "OrderedDict[str, VolatilityModelBundle]" = OrderedDict()
_cache_lock = threading.Lock()
_symbol_locks: dict[str, threading.Lock] = {}


def _symbol_lock(symbol: str) -> threading.Lock:
    with _cache_lock:
        lock = _symbol_locks.get(symbol)
        if lock is None:
            lock = threading.Lock()
            _symbol_locks[symbol] = lock
        return lock


def get_model_bundle(session: Session, symbol: str) -> VolatilityModelBundle:
    """Cached production-model bundle for a symbol in the DB.

    The bundle's ``forecast_payload`` is exactly what
    :func:`get_forecast` returns, and its ``production_models`` are
    the fitted objects that produced that payload (Stage 10 explains
    those objects). Double-checked per-symbol locking: concurrent
    first requests for one symbol build once; unrelated symbols are
    not serialised behind a global lock.
    """
    frame = load_price_frame(session, symbol)
    fingerprint = _fingerprint(frame)
    with _cache_lock:
        cached = _bundle_cache.get(symbol)
        if cached is not None and cached.fingerprint == fingerprint:
            _bundle_cache.move_to_end(symbol)
            return cached
    with _symbol_lock(symbol):
        with _cache_lock:
            cached = _bundle_cache.get(symbol)
            if cached is not None and cached.fingerprint == fingerprint:
                _bundle_cache.move_to_end(symbol)
                return cached
        bundle = _build_bundle(symbol, frame)
        with _cache_lock:
            _bundle_cache[symbol] = bundle
            _bundle_cache.move_to_end(symbol)
            while len(_bundle_cache) > _MAX_CACHED_BUNDLES:
                _bundle_cache.popitem(last=False)
        return bundle


def get_forecast(session: Session, symbol: str) -> dict:
    """Cached forecast for a symbol in the DB (see module docstring)."""
    return get_model_bundle(session, symbol).forecast_payload


def clear_cache() -> None:
    with _cache_lock:
        _bundle_cache.clear()
