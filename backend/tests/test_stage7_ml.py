"""Stage 7 tests: AI volatility forecasting (docs/STAGE7_PLAN.md §7).

Feature/target tests use small hand-computed series. Model and API
tests use a synthetic seeded random-walk fixture (deterministic, no
real market data): two symbols with 600 trading days — enough for the
250-row minimum usable dataset — plus one deliberately short symbol
(60 days) for the insufficient-history path.
"""
import datetime
import math

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, Price, Stock
from app.main import create_app
from app.ml import evaluation, features
from app.ml.volatility import (
    InsufficientHistoryError,
    classify_volatility,
    forecast_for_frame,
)

SQRT252 = math.sqrt(252)


def _frame(closes, volumes=None, start=datetime.date(2024, 1, 1)):
    n = len(closes)
    volumes = volumes if volumes is not None else [1000] * n
    return pd.DataFrame({
        "date": [start + datetime.timedelta(days=i) for i in range(n)],
        "open": [float(c) for c in closes],
        "high": [float(c) * 1.01 for c in closes],
        "low": [float(c) * 0.99 for c in closes],
        "close": [float(c) for c in closes],
        "volume": [int(v) for v in volumes],
    })


def _pattern_frame(n=40):
    """Deterministic closes: +1%, +1%, -0.5% repeating from 100."""
    closes = [100.0]
    for i in range(1, n):
        closes.append(closes[-1] * (1 + (0.01 if i % 3 else -0.005)))
    volumes = [1000 + 10 * i for i in range(n)]
    return _frame(closes, volumes)


# --- feature calculations (hand-computed) -----------------------------


def test_feature_values_hand_computed():
    frame = _pattern_frame(40)
    feats = features.build_features(frame)
    rets = feats["ret"].to_numpy()
    t = 25
    # rolling 21d vol at t: std of r_{t-20..t} * sqrt(252)
    expected_vol = float(np.std(rets[t - 20:t + 1], ddof=1)) * SQRT252
    assert feats.loc[t, "roll_vol_21"] == pytest.approx(expected_vol)
    # lags
    assert feats.loc[t, "ret_lag1"] == pytest.approx(rets[t - 1])
    assert feats.loc[t, "ret_lag5"] == pytest.approx(rets[t - 5])
    # rolling mean return
    assert feats.loc[t, "roll_mean_5"] == pytest.approx(
        float(np.mean(rets[t - 4:t + 1]))
    )
    # high-low range: (1.01c - 0.99c) / c = 0.02
    assert feats.loc[t, "hl_range"] == pytest.approx(0.02)
    # volume change: v_t / v_{t-1} - 1 with v_i = 1000 + 10i
    assert feats.loc[t, "vol_change"] == pytest.approx(
        (1000 + 10 * t) / (1000 + 10 * (t - 1)) - 1
    )


def test_targets_hand_computed():
    frame = _pattern_frame(40)
    feats = features.build_features(frame)
    ds = features.add_targets(feats)
    rets = feats["ret"].to_numpy()
    t = 25
    assert ds.loc[t, "target_1d"] == pytest.approx(abs(rets[t + 1]) * SQRT252)
    expected_5d = float(np.std(rets[t + 1:t + 6], ddof=1)) * SQRT252
    assert ds.loc[t, "target_5d"] == pytest.approx(expected_5d)


def test_dataset_drops_incomplete_rows():
    # 40 rows: features complete from index 21 (21 returns for the
    # longest rolling window), 5d target needs 5 future returns, so
    # usable indices are 21..34 inclusive = 14 rows.
    ds = features.build_dataset(_pattern_frame(40))
    assert len(ds) == 14
    assert not ds[features.FEATURE_COLUMNS + ["target_1d", "target_5d"]].isna().any().any()


def test_no_look_ahead():
    frame = _pattern_frame(60)
    baseline = features.build_features(frame)
    mutated = frame.copy()
    mask = mutated.index > 30
    mutated.loc[mask, ["open", "high", "low", "close"]] = 999_999.0
    mutated.loc[mask, "volume"] = 1
    after = features.build_features(mutated)
    cols = features.FEATURE_COLUMNS
    pd.testing.assert_series_equal(
        baseline.loc[30, cols], after.loc[30, cols]
    )
    # and every earlier row too
    pd.testing.assert_frame_equal(
        baseline.loc[:30, cols], after.loc[:30, cols]
    )


def test_missing_data_rows_dropped_not_filled():
    frame = _pattern_frame(60)
    frame.loc[30, "close"] = np.nan
    ds = features.build_dataset(frame)  # must not raise
    # the NaN close poisons its own return and neighbours' windows;
    # those rows are dropped, never forward-filled: the dataset is
    # strictly smaller than the clean one.
    clean = features.build_dataset(_pattern_frame(60))
    assert len(ds) < len(clean)
    assert not ds[features.FEATURE_COLUMNS].isna().any().any()


# --- evaluation helpers ------------------------------------------------


def test_metrics_hand_computed():
    assert evaluation.mae([1.0, 2.0], [1.0, 4.0]) == pytest.approx(1.0)
    assert evaluation.rmse([1.0, 2.0], [1.0, 4.0]) == pytest.approx(math.sqrt(2.0))


def test_chronological_split_is_ordered_and_sized():
    train, val, test = evaluation.chronological_split(1000)
    assert (len(train), len(val), len(test)) == (700, 150, 150)
    assert train.stop == val.start and val.stop == test.start
    assert test.stop == 1000


def test_walk_forward_folds_chronological_non_overlapping():
    folds = evaluation.walk_forward_folds(1000, n_folds=5)
    assert len(folds) == 5
    test_starts = []
    for train_idx, test_idx in folds:
        assert train_idx.stop == test_idx.start  # train strictly before test
        assert train_idx.start == 0               # expanding window
        test_starts.append(test_idx.start)
    assert test_starts == sorted(test_starts)
    assert folds[-1][1].stop == 1000


def test_risk_classification_bands():
    assert classify_volatility(0.10) == "LOW"
    assert classify_volatility(0.20) == "MEDIUM"
    assert classify_volatility(0.35) == "MEDIUM"
    assert classify_volatility(0.50) == "HIGH"


# --- model / forecast service ------------------------------------------

_rng = np.random.default_rng(7)


def _random_walk_frame(n=600, seed=7, start=datetime.date(2020, 1, 1)):
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.015, n)
    closes = 100.0 * np.cumprod(1 + returns)
    volumes = rng.integers(10_000, 100_000, n)
    return _frame(list(closes), list(volumes), start=start)


def test_insufficient_history_raises():
    with pytest.raises(InsufficientHistoryError):
        forecast_for_frame("SHORT", _random_walk_frame(60, seed=3))


def test_forecast_generation_shape_and_ranges():
    result = forecast_for_frame("SYNTH", _random_walk_frame(600))
    assert result["symbol"] == "SYNTH"
    assert result["model_version"] in ("xgb-vol-v1", "gbr-vol-v1")
    assert result["historical_volatility"] >= 0
    assert {f["horizon_days"] for f in result["forecasts"]} == {1, 5}
    for f in result["forecasts"]:
        assert np.isfinite(f["predicted_volatility"])
        assert 0 <= f["predicted_volatility"] <= 3.0
        assert f["risk_classification"] in ("LOW", "MEDIUM", "HIGH")
    for horizon in ("1", "5"):
        ev = result["evaluation"][horizon]
        split = ev["split"]
        assert split["train"]["end"] < split["validation"]["start"]
        assert split["validation"]["end"] < split["test"]["start"]
        assert ev["test"]["model"]["rmse"] >= 0
        assert ev["test"]["baseline"]["rmse"] >= 0
    assert "not guaranteed" in result["disclaimer"]


# --- API ----------------------------------------------------------------

LONG_A, LONG_B, SHORT = "AAA", "BBB", "SHRT"


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/ml.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    frames = {
        LONG_A: _random_walk_frame(600, seed=11),
        LONG_B: _random_walk_frame(600, seed=12),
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


def test_api_forecast_known_symbol(client):
    resp = client.get("/api/ml/volatility/AAA")
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAA"
    assert body["model_version"] in ("xgb-vol-v1", "gbr-vol-v1")
    assert len(body["forecasts"]) == 2
    assert body["trained_on"]["observations"] == 600
    assert "not guaranteed" in body["disclaimer"]


def test_api_forecast_unknown_symbol_404(client):
    resp = client.get("/api/ml/volatility/NOPE")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "unknown_symbol"


def test_api_forecast_insufficient_history_422(client):
    resp = client.get("/api/ml/volatility/SHRT")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "insufficient_history"


def test_api_all_symbols_summary(client):
    resp = client.get("/api/ml/volatility")
    assert resp.status_code == 200
    body = resp.json()
    symbols = {item["symbol"] for item in body["symbols"]}
    # the short symbol is omitted from the summary (explained by its
    # own endpoint); both long symbols are present
    assert symbols == {"AAA", "BBB"}
    for item in body["symbols"]:
        assert 0 <= item["predicted_volatility_1d"] <= 3.0
        assert 0 <= item["predicted_volatility_5d"] <= 3.0
        assert item["risk_classification"] in ("LOW", "MEDIUM", "HIGH")
