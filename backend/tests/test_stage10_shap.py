"""Stage 10 tests: SHAP explainability (docs/STAGE10_PLAN.md §9).

These tests run the REAL shap.TreeExplainer on real XGBoost models
trained through the Stage 7 pipeline (synthetic seeded random-walk
fixtures, deterministic). SHAP is never mocked for the core
computation tests; monkeypatching is used only to reach failure
paths (fallback model) that cannot occur while XGBoost is installed.
"""
import dataclasses
import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, Price, Stock
from app.main import create_app
from app.ml import evaluation, explainability, features, volatility
from app.ml.explainability import (
    ExplanationUnavailableError,
    global_explanation,
    local_explanation,
)
from app.ml.volatility import _build_bundle, forecast_for_frame

ADDITIVITY_TOL = 1e-6


def _frame(closes, volumes, start=datetime.date(2020, 1, 1)):
    n = len(closes)
    return pd.DataFrame({
        "date": [start + datetime.timedelta(days=i) for i in range(n)],
        "open": [float(c) for c in closes],
        "high": [float(c) * 1.01 for c in closes],
        "low": [float(c) * 0.99 for c in closes],
        "close": [float(c) for c in closes],
        "volume": [int(v) for v in volumes],
    })


def _random_walk_frame(n=600, seed=11):
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.015, n)
    closes = 100.0 * np.cumprod(1 + returns)
    volumes = rng.integers(10_000, 100_000, n)
    return _frame(list(closes), list(volumes))


@pytest.fixture(scope="module")
def bundle():
    return _build_bundle("SYNTH", _random_walk_frame(600, seed=11))


@pytest.fixture(autouse=True)
def _clear_caches():
    volatility.clear_cache()
    explainability.clear_cache()
    yield
    volatility.clear_cache()
    explainability.clear_cache()


# --- metadata / alignment ---------------------------------------------


def test_feature_metadata_covers_exactly_model_inputs():
    assert list(explainability.FEATURE_METADATA) == features.FEATURE_COLUMNS
    assert len(features.FEATURE_COLUMNS) == 18
    for label, description in explainability.FEATURE_METADATA.values():
        assert label and description


def test_local_explanation_real_shap(bundle):
    payload = local_explanation(bundle, 1)
    assert payload["model_version"] == "xgb-vol-v1"
    assert payload["explainer"] == "shap-tree-path-dependent"
    contributions = payload["contributions"]
    assert len(contributions) == 18
    # feature-name alignment: exactly the model inputs, no renaming
    assert {c["feature"] for c in contributions} == set(features.FEATURE_COLUMNS)
    # feature values are the exact latest row supplied to the model
    latest = bundle.latest_features[features.FEATURE_COLUMNS].iloc[0]
    for c in contributions:
        assert c["feature_value"] == pytest.approx(float(latest[c["feature"]]))
    # sorted by |shap| descending, ranks 1..18
    magnitudes = [abs(c["shap_value"]) for c in contributions]
    assert magnitudes == sorted(magnitudes, reverse=True)
    assert [c["rank"] for c in contributions] == list(range(1, 19))
    # shares of absolute contribution sum to 1
    assert sum(c["share_of_absolute_contribution"]
               for c in contributions) == pytest.approx(1.0)
    # local additivity: base + sum(shap) reconstructs raw output
    reconstructed = payload["base_value"] + sum(
        c["shap_value"] for c in contributions)
    tolerance = max(ADDITIVITY_TOL,
                    ADDITIVITY_TOL * abs(payload["raw_model_output"]))
    assert abs(reconstructed - payload["raw_model_output"]) <= tolerance
    assert payload["additivity_error"] <= tolerance
    # explained forecast is the displayed Stage 7 forecast
    displayed = next(f["predicted_volatility"]
                     for f in bundle.forecast_payload["forecasts"]
                     if f["horizon_days"] == 1)
    assert payload["predicted_volatility"] == displayed
    assert "not causation" in payload["interpretation"]


def test_local_explanation_both_horizons(bundle):
    for horizon in (1, 5):
        payload = local_explanation(bundle, horizon)
        assert payload["horizon_days"] == horizon
        assert len(payload["contributions"]) == 18


def test_global_explanation_real_shap(bundle):
    payload = global_explanation(bundle, 1)
    assert len(payload["features"]) == 18
    assert {f["feature"] for f in payload["features"]} == set(
        features.FEATURE_COLUMNS)
    # sample is the chronological test split
    _tr, _va, test_idx = evaluation.chronological_split(len(bundle.dataset))
    assert payload["sample"]["rows"] == len(test_idx)
    assert payload["sample"]["start"] == str(
        bundle.dataset["date"].iloc[test_idx.start])
    assert payload["sample"]["end"] == str(
        bundle.dataset["date"].iloc[test_idx.stop - 1])
    assert payload["sample"]["excluded_from_production_training"] is True
    # importance shares sum to 1; ranked by mean |shap| descending
    assert sum(f["importance_share"]
               for f in payload["features"]) == pytest.approx(1.0)
    means = [f["mean_absolute_shap"] for f in payload["features"]]
    assert means == sorted(means, reverse=True)
    assert payload["max_additivity_error"] <= max(
        ADDITIVITY_TOL, ADDITIVITY_TOL * abs(payload["mean_raw_model_output"]))
    # summary points: top-8 features only, capped rows
    top8 = {f["feature"] for f in payload["features"][:8]}
    assert {p["feature"] for p in payload["summary_points"]} == top8
    assert len(payload["summary_points"]) <= 8 * 200
    for point in payload["summary_points"][:50]:
        assert 0.0 <= point["feature_percentile"] <= 1.0


def test_global_statistics_match_independent_shap(bundle):
    """Recompute SHAP directly and compare aggregated statistics."""
    import shap

    _tr, _va, test_idx = evaluation.chronological_split(len(bundle.dataset))
    sample = bundle.dataset.iloc[list(test_idx)]
    X = sample[features.FEATURE_COLUMNS]
    explainer = shap.TreeExplainer(
        bundle.production_models[1],
        feature_perturbation="tree_path_dependent",
        model_output="raw",
        feature_names=features.FEATURE_COLUMNS,
    )
    values = np.asarray(explainer(X).values, dtype=float)
    assert values.shape == (len(X), 18)
    payload = global_explanation(bundle, 1)
    by_feature = {f["feature"]: f for f in payload["features"]}
    for idx, name in enumerate(features.FEATURE_COLUMNS):
        column = values[:, idx]
        assert by_feature[name]["mean_absolute_shap"] == pytest.approx(
            float(np.abs(column).mean()), rel=1e-9)
        assert by_feature[name]["mean_signed_shap"] == pytest.approx(
            float(column.mean()), rel=1e-9, abs=1e-12)


def test_explanations_reproducible(bundle):
    first = local_explanation(bundle, 5)
    second = local_explanation(bundle, 5)
    assert first == second
    g_first = global_explanation(bundle, 5)
    g_second = global_explanation(bundle, 5)
    assert g_first == g_second


def test_bundle_forecast_matches_forecast_for_frame(bundle):
    """Bundle refactor preservation on the fixture (Stage 7 outputs)."""
    direct = forecast_for_frame("SYNTH", _random_walk_frame(600, seed=11))
    assert bundle.forecast_payload == direct


def test_clipping_disclosed_not_rescaled(bundle):
    """Negative raw output: SHAP reconstructs raw, display floors at 0."""
    from xgboost import XGBRegressor

    X = bundle.dataset[features.FEATURE_COLUMNS]
    model = XGBRegressor(n_estimators=10, max_depth=2, random_state=42)
    model.fit(X, np.full(len(X), -0.05))
    payload = dict(bundle.forecast_payload)
    payload["forecasts"] = [
        {**f, "predicted_volatility": 0.0} if f["horizon_days"] == 1 else f
        for f in payload["forecasts"]
    ]
    clipped_bundle = dataclasses.replace(
        bundle,
        production_models={**bundle.production_models, 1: model},
        forecast_payload=payload,
    )
    result = local_explanation(clipped_bundle, 1)
    assert result["raw_model_output"] < 0
    assert result["predicted_volatility"] == 0.0
    assert result["clipping_applied"] is True
    reconstructed = result["base_value"] + sum(
        c["shap_value"] for c in result["contributions"])
    assert reconstructed == pytest.approx(
        result["raw_model_output"], abs=1e-5)


def test_fallback_model_unavailable(bundle):
    fallback = dataclasses.replace(
        bundle, model_name="sklearn-gradient-boosting (xgboost unavailable)",
        model_version="gbr-vol-v1")
    with pytest.raises(ExplanationUnavailableError):
        local_explanation(fallback, 1)
    with pytest.raises(ExplanationUnavailableError):
        global_explanation(fallback, 1)


# --- API ----------------------------------------------------------------

LONG, SHORT = "AAA", "SHRT"


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/shap.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    frames = {
        LONG: _random_walk_frame(600, seed=11),
        SHORT: _random_walk_frame(60, seed=13),
    }
    with Session(bind=engine) as session:
        for symbol, frame in frames.items():
            session.add(Stock(symbol=symbol, name=symbol, sector="Test"))
            for _, row in frame.iterrows():
                session.add(Price(
                    symbol=symbol, date=row["date"], open=row["open"],
                    high=row["high"], low=row["low"], close=row["close"],
                    volume=int(row["volume"]), source="test fixture",
                    adjusted_flag=False,
                ))
        session.commit()
    with TestClient(create_app(db_engine=engine)) as test_client:
        yield test_client


def test_api_local_explanation(client):
    for horizon in (1, 5):
        resp = client.get(
            f"/api/ml/volatility/{LONG}/explanation",
            params={"horizon_days": horizon})
        assert resp.status_code == 200
        body = resp.json()
        assert body["symbol"] == LONG
        assert body["horizon_days"] == horizon
        assert len(body["contributions"]) == 18
        assert "not causation" in body["interpretation"]
        reconstructed = body["base_value"] + sum(
            c["shap_value"] for c in body["contributions"])
        assert reconstructed == pytest.approx(
            body["raw_model_output"], abs=1e-5)


def test_api_global_explanation(client):
    resp = client.get(f"/api/ml/volatility/{LONG}/explanation/global")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["features"]) == 18
    assert body["sample"]["kind"] == "chronological_test_split"
    assert body["summary_points"]


def test_api_unknown_symbol_404(client):
    for suffix in ("explanation", "explanation/global"):
        resp = client.get(f"/api/ml/volatility/NOPE/{suffix}")
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "unknown_symbol"


def test_api_insufficient_history_422(client):
    resp = client.get(f"/api/ml/volatility/{SHORT}/explanation")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "insufficient_history"


def test_api_invalid_horizon_422(client):
    resp = client.get(
        f"/api/ml/volatility/{LONG}/explanation",
        params={"horizon_days": 3})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_api_fallback_model_503(client, bundle, monkeypatch):
    fallback = dataclasses.replace(
        bundle, symbol=LONG,
        model_name="sklearn-gradient-boosting (xgboost unavailable)",
        model_version="gbr-vol-v1")
    monkeypatch.setattr(
        explainability, "get_model_bundle",
        lambda session, symbol: fallback)
    resp = client.get(f"/api/ml/volatility/{LONG}/explanation")
    assert resp.status_code == 503
    assert resp.json()["error"]["code"] == "explanation_unavailable"
    assert "gbr-vol-v1" in resp.json()["error"]["message"]


def test_api_stage7_contract_unchanged_and_cache(client):
    first = client.get(f"/api/ml/volatility/{LONG}/explanation")
    second = client.get(f"/api/ml/volatility/{LONG}/explanation")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()  # cached, identical
    forecast = client.get(f"/api/ml/volatility/{LONG}")
    assert forecast.status_code == 200
    body = forecast.json()
    assert set(body) == {
        "symbol", "historical_volatility",
        "historical_risk_classification", "as_of", "forecasts",
        "model_version", "model", "trained_on", "evaluation",
        "risk_bands", "disclaimer",
    }
    explained = first.json()
    displayed = next(f["predicted_volatility"] for f in body["forecasts"]
                     if f["horizon_days"] == 1)
    assert explained["predicted_volatility"] == displayed


def test_policy_modules_do_not_import_explainability():
    """Explanations can never reach trade approval (source scan)."""
    import pathlib

    app_dir = pathlib.Path(__file__).resolve().parents[1] / "app"
    for path in list((app_dir / "policy").glob("*.py")) + [
        app_dir / "api" / "trades.py"
    ]:
        source = path.read_text()
        assert "explainability" not in source, path
        assert "import shap" not in source, path
        assert "from shap" not in source, path
