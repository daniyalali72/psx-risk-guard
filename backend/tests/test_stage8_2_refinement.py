"""Stage 8.2 tests: category & explanation refinement (audit R1/R2).

Stage 8.2 changed ONLY the interpretation layer of
``app.ml.anomaly``:

- R1 (method A): ``pv_interaction``'s deviation z-score uses the
  trailing std as its scale instead of the MAD scale
  (docs/STAGE8_1_QUALITY_AUDIT.md Q1; comparison and rationale in
  docs/STAGE8_2_REFINEMENT_REPORT.md).
- R2: the ``pv_interaction`` explanation fragment decomposes the
  product into the day's return % and volume multiple.

The Isolation Forest, its features, scores, flags, percentiles and
severities are untouched — the preservation tests below encode that
by comparing ``score_history`` against a bare Isolation Forest fit
with the module's own hyperparameters, computed independently here.
"""
import datetime
import re
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.ensemble import IsolationForest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.ml import anomaly
from app.ml.volatility import load_price_frame

BANNED_WORDS = ["fraud", "manipulation", "insider", "suspicious", "probability"]
COLS = anomaly.ANOMALY_FEATURE_COLUMNS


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


def _random_walk_frame(n=600, seed=7, start=datetime.date(2020, 1, 1)):
    rng = np.random.default_rng(seed)
    returns = rng.normal(0.0005, 0.015, n)
    closes = 100.0 * np.cumprod(1 + returns)
    volumes = rng.integers(10_000, 100_000, n)
    return _frame(list(closes), list(volumes), start=start)


def _usable_frame(n_rows, pv_values, ret_values=None):
    """A feature-complete frame with controlled pv_interaction values."""
    data = {c: np.full(n_rows, 0.01) for c in COLS}
    data["pv_interaction"] = np.asarray(pv_values, dtype=float)
    if ret_values is not None:
        data["ret"] = np.asarray(ret_values, dtype=float)
    return pd.DataFrame(data)


# --- R1: pv z uses the trailing std, other features keep MAD ----------


def test_pv_z_uses_trailing_std_not_mad():
    # Reference window (rows 0..99) for the last row: pv is mostly
    # tiny (±0.01) with a few large values (±0.6), so its MAD scale
    # is ~0.01 while its std is ~0.19 — the audit Q1 configuration.
    rng = np.random.default_rng(5)
    pv = rng.normal(0.0, 0.01, 100)
    pv[rng.choice(100, 10, replace=False)] = rng.choice([-0.6, 0.6], 10)
    pv_day = 0.20
    usable = _usable_frame(101, np.append(pv, pv_day))
    z = anomaly.deviation_zscores(usable)
    ref = pv
    med = np.median(ref)
    mad_scale = 1.4826 * np.median(np.abs(ref - med))
    std = ref.std(ddof=1)
    assert mad_scale > 0  # MAD fallback is NOT what produces the z here
    assert std > 5 * mad_scale  # the fixture really is the Q1 shape
    got = z["z_pv_interaction"].iloc[-1]
    assert got == pytest.approx((pv_day - med) / std)
    assert got != pytest.approx((pv_day - med) / mad_scale)


def test_other_features_keep_mad_scale():
    rng = np.random.default_rng(6)
    ret = rng.normal(0.0, 0.01, 100)
    ret_day = 0.05
    usable = _usable_frame(101, np.full(101, 0.01),
                           ret_values=np.append(ret, ret_day))
    z = anomaly.deviation_zscores(usable)
    med = np.median(ret)
    mad_scale = 1.4826 * np.median(np.abs(ret - med))
    assert z["z_ret"].iloc[-1] == pytest.approx((ret_day - med) / mad_scale)


def test_category_flips_when_pv_mad_would_have_dominated():
    # pv day value is extreme against its tiny MAD but unremarkable
    # against its std; a genuinely large return must name the day.
    rng = np.random.default_rng(5)
    pv = rng.normal(0.0, 0.01, 100)
    pv[rng.choice(100, 10, replace=False)] = rng.choice([-0.6, 0.6], 10)
    ret = rng.normal(0.0, 0.01, 100)
    usable = _usable_frame(101, np.append(pv, 0.20),
                           ret_values=np.append(ret, 0.05))
    z = anomaly.deviation_zscores(usable).iloc[-1]
    zmap = {c: float(z["z_" + c]) for c in COLS}
    # under the old MAD scale pv's z would have been ~13; with the
    # std scale it is ~1, and the return (MAD z ~5) names the day
    assert abs(zmap["pv_interaction"]) < 2.0
    assert anomaly.assign_category(zmap) == "price_move"


# --- R2: decomposed pv explanation -------------------------------------


def _zmap(**overrides):
    z = {c: 0.0 for c in COLS}
    z.update(overrides)
    return z


def test_pv_explanation_decomposes_into_return_and_volume():
    feats = {c: 0.0 for c in COLS}
    feats.update({"ret": 0.10, "abs_ret": 0.10,
                  "volume_ratio_21": 2.4, "pv_interaction": 0.24})
    text = anomaly.explain_anomaly(
        feats, _zmap(pv_interaction=4.6), "price_volume")
    assert "moved +10.0%" in text
    assert "2.4x its 21-day average" in text
    assert "price-volume interaction of" not in text
    for word in BANNED_WORDS:
        assert word not in text.lower()


def test_pv_explanation_negative_move_and_low_volume():
    feats = {c: 0.0 for c in COLS}
    feats.update({"ret": -0.472, "abs_ret": 0.472,
                  "volume_ratio_21": 0.5, "pv_interaction": -0.236})
    text = anomaly.explain_anomaly(
        feats, _zmap(pv_interaction=-8.0), "price_volume")
    assert "moved -47.2%" in text
    assert "0.5x its 21-day average" in text


# --- preservation: the interpretation layer cannot move the model ----


def test_scores_flags_severities_match_bare_model():
    frame = _random_walk_frame(600, seed=41)
    scored = anomaly.score_history("SYNTH", frame)

    _, scorable, _ = anomaly._prepare(frame)
    X = scorable[anomaly.ANOMALY_FEATURE_COLUMNS]
    model = IsolationForest(
        n_estimators=anomaly.N_ESTIMATORS,
        max_samples="auto",
        contamination=anomaly.CONTAMINATION,
        random_state=anomaly.RANDOM_STATE,
        n_jobs=anomaly.N_JOBS,
    )
    model.fit(X)
    bare_scores = -np.asarray(model.decision_function(X), dtype=float)
    bare_flags = np.asarray(model.predict(X)) == -1
    np.testing.assert_allclose(
        scored["anomaly_score"].to_numpy(), bare_scores, rtol=0, atol=1e-12)
    np.testing.assert_array_equal(
        scored["is_anomaly"].to_numpy(), bare_flags)
    ordered = np.sort(bare_scores)
    bare_pct = np.searchsorted(ordered, bare_scores, side="left") / len(bare_scores)
    np.testing.assert_allclose(
        scored["score_percentile"].to_numpy(), bare_pct, rtol=0, atol=1e-12)
    expected_sev = [anomaly.classify_severity(p) if f else ""
                    for p, f in zip(bare_pct, bare_flags)]
    assert list(scored["severity"]) == expected_sev


def test_categories_and_explanations_deterministic():
    frame = _random_walk_frame(600, seed=43)
    first = anomaly.detect_for_frame("SYNTH", frame)
    second = anomaly.detect_for_frame("SYNTH", frame)
    assert [(a["date"], a["category"], a["explanation"])
            for a in first["anomalies"]] == \
        [(a["date"], a["category"], a["explanation"])
         for a in second["anomalies"]]


# --- explanation vs independently computed data (real DB copy) ---------

REAL_DB = PROJECT_ROOT / "data" / "psx_riskguard.db"
PV_FRAGMENT = re.compile(
    r"moved ([+-]\d+\.\d+)% while trading volume was (\d+\.\d+)x "
    r"its 21-day average")


@pytest.fixture()
def real_session(tmp_path):
    if not REAL_DB.exists():
        pytest.skip("real database not present (data is not in git)")
    copy_path = tmp_path / "psx_riskguard_copy.db"
    shutil.copy(REAL_DB, copy_path)
    engine = create_engine(
        f"sqlite:///{copy_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    with Session(bind=engine) as session:
        yield session
    anomaly.clear_cache()


def test_real_explanations_match_independent_feature_values(real_session):
    checked = 0
    for symbol in ("OGDC", "SYS", "DGKC"):
        payload = anomaly.get_anomalies(real_session, symbol)
        frame = load_price_frame(real_session, symbol)
        feats = anomaly.build_anomaly_features(frame)
        by_date = {str(d): i for i, d in enumerate(feats["date"])}
        for record in payload["anomalies"]:
            m = PV_FRAGMENT.search(record["explanation"])
            if m is None:
                continue
            row = feats.iloc[by_date[record["date"]]]
            assert float(m.group(1)) == pytest.approx(
                float(row["ret"]) * 100, abs=0.051)
            assert float(m.group(2)) == pytest.approx(
                float(row["volume_ratio_21"]), abs=0.051)
            checked += 1
    assert checked > 0, "expected at least one decomposed pv explanation"
