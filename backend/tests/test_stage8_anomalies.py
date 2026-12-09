"""Stage 8 tests: Isolation Forest anomaly detection (docs/STAGE8_PLAN.md §10).

Feature tests use small hand-computed series. Model and API tests
use a synthetic seeded random-walk fixture (deterministic, no real
market data): two symbols with 600 trading days — enough scorable
rows for the 250-row minimum — plus one deliberately short symbol
(60 days) for the insufficient-history path.
"""
import datetime

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, Price, Stock
from app.main import create_app
from app.ml import anomaly, features

BANNED_WORDS = ["fraud", "manipulation", "insider", "suspicious", "probability"]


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


def _random_walk_frame(n=600, seed=7, start=datetime.date(2020, 1, 1)):
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.015, n)
    closes = 100.0 * np.cumprod(1 + returns)
    volumes = rng.integers(10_000, 100_000, n)
    return _frame(list(closes), list(volumes), start=start)


def _zmap(**overrides):
    z = {c: 0.0 for c in anomaly.ANOMALY_FEATURE_COLUMNS}
    z.update(overrides)
    return z


# --- feature construction (hand-computed) ------------------------------


def test_new_feature_values_hand_computed():
    frame = _pattern_frame(40)
    feats = anomaly.build_anomaly_features(frame)
    t = 25
    volumes = np.array([1000 + 10 * i for i in range(40)], dtype=float)
    window = volumes[t - 20:t + 1]
    expected_ratio = volumes[t] / window.mean()
    assert feats.loc[t, "volume_ratio_21"] == pytest.approx(expected_ratio)
    expected_z = (volumes[t] - window.mean()) / window.std(ddof=1)
    assert feats.loc[t, "volume_z21"] == pytest.approx(expected_z)

    rets = feats["ret"].to_numpy()
    ret_window = rets[t - 20:t + 1]
    expected_ret_z = (
        (rets[t] - ret_window.mean()) / ret_window.std(ddof=1)
    )
    assert feats.loc[t, "ret_z21"] == pytest.approx(expected_ret_z)
    assert feats.loc[t, "pv_interaction"] == pytest.approx(
        rets[t] * expected_ratio
    )
    # gap_days: consecutive calendar days in the fixture
    assert feats.loc[t, "gap_days"] == 1


def test_reused_stage7_columns_identical():
    frame = _pattern_frame(60)
    base = features.build_features(frame)
    ours = anomaly.build_anomaly_features(frame)
    for col in ["ret", "abs_ret", "hl_range", "roll_vol_21",
                "vol_change", "roll_volmean_21"]:
        pd.testing.assert_series_equal(base[col], ours[col])


def test_no_look_ahead_features_and_deviations():
    frame = _random_walk_frame(200, seed=21)
    base_feats = anomaly.build_anomaly_features(frame)
    base_usable = base_feats.dropna(
        subset=anomaly.ANOMALY_FEATURE_COLUMNS).reset_index(drop=True)
    base_z = anomaly.deviation_zscores(base_usable)

    mutated = frame.copy()
    mask = mutated.index > 100
    mutated.loc[mask, ["open", "high", "low", "close"]] = 999_999.0
    mutated.loc[mask, "volume"] = 1
    mut_feats = anomaly.build_anomaly_features(mutated)
    mut_usable = mut_feats.dropna(
        subset=anomaly.ANOMALY_FEATURE_COLUMNS).reset_index(drop=True)
    mut_z = anomaly.deviation_zscores(mut_usable)

    target_date = frame.loc[100, "date"]
    b = base_usable.index[base_usable["date"] == target_date][0]
    m = mut_usable.index[mut_usable["date"] == target_date][0]
    assert b == m and b >= anomaly.MIN_REFERENCE_ROWS
    cols = anomaly.ANOMALY_FEATURE_COLUMNS
    pd.testing.assert_series_equal(
        base_usable.loc[b, cols], mut_usable.loc[m, cols])
    pd.testing.assert_series_equal(base_z.loc[b], mut_z.loc[m])


def test_missing_data_rows_dropped_not_filled():
    clean = _random_walk_frame(400, seed=31)
    broken = clean.copy()
    broken.loc[30, "close"] = np.nan
    # must not raise, and the poisoned rows drop out (never filled)
    clean_scorable = anomaly.build_scorable_frame(clean)
    broken_scorable = anomaly.build_scorable_frame(broken)
    assert len(broken_scorable) < len(clean_scorable)
    assert not broken_scorable[
        anomaly.ANOMALY_FEATURE_COLUMNS].isna().any().any()


# --- pure helpers --------------------------------------------------------


def test_severity_band_boundaries():
    assert anomaly.classify_severity(0.995) == "HIGH"
    assert anomaly.classify_severity(0.999) == "HIGH"
    assert anomaly.classify_severity(0.9949) == "MEDIUM"
    assert anomaly.classify_severity(0.990) == "MEDIUM"
    assert anomaly.classify_severity(0.9899) == "LOW"
    assert anomaly.classify_severity(0.50) == "LOW"


def test_category_assignment():
    assert anomaly.assign_category(_zmap(vol_change=8.0)) == "volume_spike"
    assert anomaly.assign_category(_zmap(volume_z21=6.0)) == "volume_spike"
    assert anomaly.assign_category(_zmap(ret=-9.0)) == "price_move"
    assert anomaly.assign_category(_zmap(abs_ret=7.5)) == "price_move"
    assert anomaly.assign_category(
        _zmap(roll_vol_21=6.5)) == "volatility_spike"
    assert anomaly.assign_category(
        _zmap(pv_interaction=-8.0)) == "price_volume"
    # two moderate features from different groups, within 10% -> combination
    assert anomaly.assign_category(
        _zmap(ret=5.0, volume_z21=4.8)) == "combination"
    # nothing reaches the dominance floor -> combination
    assert anomaly.assign_category(_zmap(ret=2.5)) == "combination"
    # dominant feature with a much weaker second feature keeps its group
    assert anomaly.assign_category(
        _zmap(ret=-9.0, volume_z21=2.0)) == "price_move"


def test_explanation_content_and_banned_words():
    feats = {c: 0.0 for c in anomaly.ANOMALY_FEATURE_COLUMNS}
    feats.update({"ret": -0.472, "abs_ret": 0.472, "hl_range": 0.004})
    z = _zmap(ret=-11.3, hl_range=2.0)
    text = anomaly.explain_anomaly(feats, z, "price_move")
    assert "Daily return" in text
    assert "-47.2%" in text
    for word in BANNED_WORDS:
        assert word not in text.lower()


# --- model / service -----------------------------------------------------


def test_insufficient_history_raises():
    with pytest.raises(anomaly.InsufficientHistoryError):
        anomaly.detect_for_frame("SHORT", _random_walk_frame(60, seed=3))
    with pytest.raises(anomaly.InsufficientHistoryError):
        anomaly.score_history("SHORT", _random_walk_frame(60, seed=3))


def test_flag_contract_on_random_walk():
    scored = anomaly.score_history("SYNTH", _random_walk_frame(600, seed=41))
    rate = float(scored["is_anomaly"].mean())
    # near the contamination quota by construction (in-sample fit);
    # this checks the wiring, not accuracy
    assert 0.005 <= rate <= 0.04
    assert np.isfinite(scored["anomaly_score"]).all()
    flagged_scores = scored.loc[scored["is_anomaly"], "anomaly_score"]
    unflagged_scores = scored.loc[~scored["is_anomaly"], "anomaly_score"]
    assert flagged_scores.min() >= unflagged_scores.max() - 1e-12
    # every flagged row carries severity/category/explanation
    flagged = scored[scored["is_anomaly"]]
    assert (flagged["severity"] != "").all()
    assert flagged["category"].isin(anomaly.CATEGORIES).all()
    assert (flagged["explanation"] != "").all()


def test_reproducibility_identical_flags_and_scores():
    frame = _random_walk_frame(600, seed=43)
    first = anomaly.detect_for_frame("SYNTH", frame)
    anomaly.clear_cache()
    second = anomaly.detect_for_frame("SYNTH", frame)
    assert [a["date"] for a in first["anomalies"]] == \
        [a["date"] for a in second["anomalies"]]
    np.testing.assert_allclose(
        [a["anomaly_score"] for a in first["anomalies"]],
        [a["anomaly_score"] for a in second["anomalies"]],
        rtol=0, atol=1e-12,
    )
    assert first["summary"] == second["summary"]


def test_explanations_have_no_banned_words_on_fixture():
    result = anomaly.detect_for_frame("SYNTH", _random_walk_frame(600, seed=47))
    assert result["summary"]["total_anomalies"] > 0
    for item in result["anomalies"]:
        for word in BANNED_WORDS:
            assert word not in item["explanation"].lower()
        assert set(item["features"]) == set(anomaly.ANOMALY_FEATURE_COLUMNS)
        assert item["severity"] in ("LOW", "MEDIUM", "HIGH")
        assert item["category"] in anomaly.CATEGORIES


# --- API ------------------------------------------------------------------

LONG_A, LONG_B, SHORT = "AAA", "BBB", "SHRT"


@pytest.fixture()
def client(tmp_path):
    anomaly.clear_cache()
    engine = create_engine(
        f"sqlite:///{tmp_path}/anom.db",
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
    anomaly.clear_cache()


def test_api_anomalies_known_symbol(client):
    resp = client.get("/api/ml/anomalies/AAA")
    assert resp.status_code == 200
    body = resp.json()
    assert body["symbol"] == "AAA"
    assert body["model_version"] == "iforest-anom-v1"
    assert body["model"] == "isolation-forest"
    assert body["parameters"]["contamination"] == 0.02
    assert body["parameters"]["features"] == anomaly.ANOMALY_FEATURE_COLUMNS
    assert body["trained_on"]["observations"] == 600
    assert "not probabilities" in body["score_note"]
    total = body["summary"]["total_anomalies"]
    assert total > 0
    full = client.get("/api/ml/anomalies/AAA?limit=200")
    assert full.status_code == 200
    assert len(full.json()["anomalies"]) == total
    item = body["anomalies"][0]
    for field in ("date", "anomaly_score", "score_percentile", "severity",
                  "category", "features", "context", "explanation"):
        assert field in item
    # newest first
    dates = [a["date"] for a in body["anomalies"]]
    assert dates == sorted(dates, reverse=True)


def test_api_anomalies_filters(client):
    body = client.get("/api/ml/anomalies/AAA?limit=200").json()
    assert len(body["anomalies"]) > 1
    one = client.get("/api/ml/anomalies/AAA?limit=1").json()
    assert len(one["anomalies"]) == 1

    high = client.get("/api/ml/anomalies/AAA?severity=HIGH&limit=200").json()
    assert all(a["severity"] == "HIGH" for a in high["anomalies"])
    assert len(high["anomalies"]) == body["summary"]["by_severity"]["HIGH"]
    # filters never change the summary counts
    assert high["summary"]["total_anomalies"] == body["summary"]["total_anomalies"]

    day = body["anomalies"][0]["date"]
    ranged = client.get(
        f"/api/ml/anomalies/AAA?start={day}&end={day}&limit=200").json()
    assert len(ranged["anomalies"]) >= 1
    assert all(a["date"] == day for a in ranged["anomalies"])


def test_api_anomalies_unknown_symbol_404(client):
    resp = client.get("/api/ml/anomalies/NOPE")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "unknown_symbol"


def test_api_anomalies_insufficient_history_422(client):
    resp = client.get("/api/ml/anomalies/SHRT")
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "insufficient_history"


def test_api_anomalies_summary(client):
    resp = client.get("/api/ml/anomalies")
    assert resp.status_code == 200
    body = resp.json()
    symbols = {item["symbol"] for item in body["symbols"]}
    # the short symbol is omitted from the summary (explained by its
    # own endpoint); both long symbols are present
    assert symbols == {"AAA", "BBB"}
    assert body["totals"]["anomalies"] == sum(
        item["total_anomalies"] for item in body["symbols"])
    assert body["by_year"], "by_year must be present and non-empty"
    assert all(
        set(entry) == {"year", "anomalies"} for entry in body["by_year"])
    assert body["recent_anomalies"], "recent_anomalies must be non-empty"
    assert len(body["recent_anomalies"]) <= 10
    for item in body["recent_anomalies"]:
        assert item["explanation"]
        assert item["symbol"] in ("AAA", "BBB")
    assert "not probabilities" in body["score_note"]
    assert body["model_version"] == "iforest-anom-v1"
