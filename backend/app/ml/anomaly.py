"""Anomaly detection (Stage 8) — Isolation Forest per symbol.

Separate ML module in the Stage 7 pattern: nothing here is imported
by the risk engine, the policy engine or trade evaluation, and
anomaly flags are **soft information only** — they never enter a
trade decision in this stage (docs/STAGE8_PLAN.md §9; the soft-warning
integration is deferred to Stage 13 by Danial's decision).

Pipeline per symbol:

1. Load the symbol's stored daily prices (oldest first) from SQLite
   via Stage 7's :func:`app.ml.volatility.load_price_frame`.
2. Build features **on top of** Stage 7's
   :func:`app.ml.features.build_features` (one place in the codebase
   computes daily returns and rolling volatility) plus four
   anomaly-specific columns. Every feature at day *t* uses data
   ``<= t`` only — the no-look-ahead contract is inherited and
   extended, never weakened.
3. Fit one ``sklearn.ensemble.IsolationForest`` per symbol on the
   scorable rows (unsupervised; the production fit is in-sample by
   design and disclosed as such — see docs/STAGE8_EVALUATION.md).
4. Flagged days get a severity band, an interpreted category and a
   templated explanation, all derived from robust z-scores against
   the trailing 252 feature-complete rows ending at *t-1*.
   **Stage 8.2 refinement:** the z-score of ``pv_interaction``
   alone uses the trailing *std* as its scale instead of the MAD
   scale (audit R1, docs/STAGE8_1_QUALITY_AUDIT.md Q1 — its calm-
   period MAD understates the feature's dispersion ~4x, so the
   MAD z won the category competition by construction). This
   affects category labels and explanations **only**: the z layer
   never feeds the model, the scores, the flags or the severities.

Scores are **relative outlier rankings, not probabilities** (see
:data:`SCORE_NOTE`). Detection is computed on demand and cached
in-process, keyed by the same data fingerprint Stage 7 uses;
nothing is persisted to the database (docs/STAGE8_PLAN.md §11).
"""
import threading

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sqlalchemy.orm import Session

from app.ml import features
from app.ml.volatility import load_price_frame

MODEL_VERSION = "iforest-anom-v1"
MODEL_NAME = "isolation-forest"

# Fixed hyperparameters (docs/STAGE8_PLAN.md §3) — no per-symbol
# tuning. Contamination is a chosen operating point (the model flags
# roughly the 2% most unusual days); it is NOT a measured accuracy.
CONTAMINATION = 0.02
N_ESTIMATORS = 200
RANDOM_STATE = 42
N_JOBS = 2

# A row is scorable once at least this many prior feature-complete
# rows exist to form its reference window; a symbol needs at least
# MIN_SCORABLE_ROWS scorable rows (≈1 trading year, mirroring
# Stage 7's MIN_DATASET_ROWS) or the API answers 422.
REFERENCE_WINDOW = 252
MIN_REFERENCE_ROWS = 60
MIN_SCORABLE_ROWS = 250

# Severity bands on score_percentile (docs/STAGE8_PLAN.md §4).
# Heuristic display bands only — not risk limits, not policy.
SEVERITY_HIGH_AT = 0.995
SEVERITY_MEDIUM_AT = 0.990

# Below this robust |z|, no single feature is said to dominate a day
# (docs/STAGE8_PLAN.md §5, category rule 5).
COMBINATION_Z_FLOOR = 3.0
COMBINATION_Z_RATIO = 0.9

SCORE_NOTE = (
    "Anomaly scores are relative outlier rankings from an Isolation "
    "Forest fit on this stock's own history. They are not "
    "probabilities, and a flag is not evidence of fraud, manipulation "
    "or any wrongdoing."
)

DISCLAIMER = (
    "Anomaly detection is a statistical screen over historical data "
    "only. Flags identify days that were unusual relative to the "
    "stock's own history; they are not predictions and not "
    "investment advice."
)

# The model feature vector: six columns reused verbatim from Stage 7
# plus four computed here (docs/STAGE8_PLAN.md §2), in fixed order.
ANOMALY_FEATURE_COLUMNS = [
    "ret",
    "abs_ret",
    "hl_range",
    "roll_vol_21",
    "vol_change",
    "roll_volmean_21",
    "ret_z21",
    "volume_ratio_21",
    "volume_z21",
    "pv_interaction",
]

CATEGORIES = [
    "price_move",
    "volume_spike",
    "volatility_spike",
    "price_volume",
    "combination",
]

# Which spec category each feature speaks for when it is the dominant
# deviating feature (docs/STAGE8_PLAN.md §5). The category is an
# interpretation layered on the model's flag — the model itself
# outputs only a score.
_FEATURE_GROUPS = {
    "ret": "price_move",
    "abs_ret": "price_move",
    "ret_z21": "price_move",
    "hl_range": "price_move",
    "vol_change": "volume_spike",
    "volume_z21": "volume_spike",
    "volume_ratio_21": "volume_spike",
    "roll_volmean_21": "volume_spike",
    "roll_vol_21": "volatility_spike",
    "pv_interaction": "price_volume",
}


class InsufficientHistoryError(Exception):
    """Raised when a symbol has too few scorable rows to scan.

    Mirrors Stage 7's error of the same name (same message shape) so
    the API maps both to 422 ``insufficient_history``; defined here
    rather than imported so the two ML modules stay decoupled
    (docs/STAGE8_PLAN.md §1).
    """

    def __init__(self, symbol: str, scorable_rows: int):
        super().__init__(
            "insufficient history for %s: %d scorable observations "
            "(minimum %d)" % (symbol, scorable_rows, MIN_SCORABLE_ROWS)
        )
        self.symbol = symbol
        self.scorable_rows = scorable_rows


# --- feature construction (plan §2) -----------------------------------


def build_anomaly_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Stage 7 features plus the four anomaly-specific columns.

    Input: a per-symbol OHLCV frame (oldest first) as produced by
    :func:`app.ml.volatility.load_price_frame`. Output: the
    :func:`app.ml.features.build_features` frame with ``ret_z21``,
    ``volume_ratio_21``, ``volume_z21``, ``pv_interaction`` and the
    context column ``gap_days`` added. All new columns are built with
    backward-looking operations only (rolling windows ending at *t*),
    so the no-look-ahead contract is preserved. Nothing is filled:
    rows with incomplete windows carry NaN and drop out downstream.
    """
    df = features.build_features(frame)

    volume = df["volume"].astype(float)
    roll_vol_mean = volume.rolling(21).mean()
    roll_vol_std = volume.rolling(21).std(ddof=1)
    df["volume_ratio_21"] = volume / roll_vol_mean
    df["volume_z21"] = (volume - roll_vol_mean) / roll_vol_std

    # Today's return in units of the trailing 21-day return std:
    # roll_vol_21 is annualised, so divide by sqrt(252) to get back
    # to the daily scale Stage 7's roll_mean_21 lives on.
    daily_std_21 = df["roll_vol_21"] / features.SQRT_252
    df["ret_z21"] = (df["ret"] - df["roll_mean_21"]) / daily_std_21

    df["pv_interaction"] = df["ret"] * df["volume_ratio_21"]

    # Calendar context only — deliberately NOT a model feature
    # (docs/STAGE8_PLAN.md §2): routine weekend gaps are noise.
    df["gap_days"] = pd.to_datetime(df["date"]).diff().dt.days

    # A constant window makes a denominator 0 and yields inf; that is
    # missing information, not an extreme value — mark it NaN so the
    # row drops out like any other incomplete row.
    new_cols = ["ret_z21", "volume_ratio_21", "volume_z21", "pv_interaction"]
    df[new_cols] = df[new_cols].replace([np.inf, -np.inf], np.nan)
    return df


def build_scorable_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Feature-complete rows that have a full reference history.

    A row is *scorable* when all 10 model features are present and
    at least :data:`MIN_REFERENCE_ROWS` prior feature-complete rows
    exist to compare it against (docs/STAGE8_PLAN.md §2).
    """
    feats = build_anomaly_features(frame)
    usable = feats.dropna(subset=ANOMALY_FEATURE_COLUMNS).reset_index(drop=True)
    if len(usable) <= MIN_REFERENCE_ROWS:
        return usable.iloc[0:0].copy()
    return usable.iloc[MIN_REFERENCE_ROWS:].reset_index(drop=True)


# --- deviation statistics (plan §4) -----------------------------------


def deviation_zscores(usable: pd.DataFrame) -> pd.DataFrame:
    """Robust z-scores of every usable row vs its trailing reference.

    For row *i*, the reference is the trailing
    :data:`REFERENCE_WINDOW` feature-complete rows **ending at
    i-1** (minimum :data:`MIN_REFERENCE_ROWS`), so a day never
    contaminates its own yardstick. ``z = (x - median) / (1.4826 *
    MAD)``; if the MAD is 0 the reference std is used instead, and
    if that is also 0 the z is 0. Rows before the minimum reference
    exists carry NaN. Returns a frame of ``z_<feature>`` columns
    aligned with ``usable``.

    **Stage 8.2 (audit R1, method A — labels only):**
    ``pv_interaction`` is the one exception — its z uses the
    trailing std as the scale whenever the std is positive. The
    Stage 8.1 audit (Q1) measured pv's trailing std at a median
    3.94x its MAD scale: the product feature is heavy-tailed with
    its mass at ~0 on calm days, so the MAD yardstick made its z
    an order of magnitude larger than any other feature's and it
    "won" the category assignment on 74% of flagged days by
    construction. The std scale is the same yardstick the MAD=0
    fallback already used for every feature. Method B (rank-based
    deviation) was evaluated and rejected — see
    docs/STAGE8_2_REFINEMENT_REPORT.md. These z-scores feed only
    :func:`assign_category` and :func:`explain_anomaly`; the
    Isolation Forest never sees them.
    """
    X = usable[ANOMALY_FEATURE_COLUMNS].to_numpy(dtype=float)
    n_rows, n_feats = X.shape
    pv_idx = ANOMALY_FEATURE_COLUMNS.index("pv_interaction")
    Z = np.full((n_rows, n_feats), np.nan)
    for i in range(MIN_REFERENCE_ROWS, n_rows):
        ref = X[max(0, i - REFERENCE_WINDOW):i]
        med = np.median(ref, axis=0)
        mad = np.median(np.abs(ref - med), axis=0)
        scale = 1.4826 * mad
        std = ref.std(axis=0, ddof=1)
        scale = np.where(scale > 0, scale, std)
        z = np.zeros(n_feats)
        np.divide(X[i] - med, scale, out=z, where=scale > 0)
        if std[pv_idx] > 0:
            z[pv_idx] = (X[i, pv_idx] - med[pv_idx]) / std[pv_idx]
        Z[i] = z
    return pd.DataFrame(
        Z,
        columns=["z_" + c for c in ANOMALY_FEATURE_COLUMNS],
        index=usable.index,
    )


# --- pure classification helpers (plan §4/§5) --------------------------


def classify_severity(score_percentile: float) -> str:
    """HIGH / MEDIUM / LOW by the documented heuristic bands."""
    if score_percentile >= SEVERITY_HIGH_AT:
        return "HIGH"
    if score_percentile >= SEVERITY_MEDIUM_AT:
        return "MEDIUM"
    return "LOW"


def assign_category(zscores: dict) -> str:
    """Spec category from a day's robust z-scores (pure function).

    The dominant deviating feature (|z| largest) names the category,
    except that the day is a ``combination`` when no feature reaches
    :data:`COMBINATION_Z_FLOOR`, or when the top two deviating
    features come from different groups with |z| within
    :data:`COMBINATION_Z_RATIO` of each other (docs/STAGE8_PLAN.md
    §5).

    Stage 8.2: the z-scores this consumes come from
    :func:`deviation_zscores`, where ``pv_interaction`` is scaled
    by its trailing std instead of its MAD scale (audit R1,
    method A — chosen over the rank-based method B on measured
    evidence, docs/STAGE8_2_REFINEMENT_REPORT.md). This function
    and that scaling affect category labels only.
    """
    ranked = sorted(
        zscores.items(), key=lambda kv: abs(kv[1]), reverse=True
    )
    top_name, top_z = ranked[0]
    if abs(top_z) < COMBINATION_Z_FLOOR:
        return "combination"
    if len(ranked) > 1:
        second_name, second_z = ranked[1]
        if (
            _FEATURE_GROUPS[second_name] != _FEATURE_GROUPS[top_name]
            and abs(second_z) >= COMBINATION_Z_RATIO * abs(top_z)
        ):
            return "combination"
    return _FEATURE_GROUPS[top_name]


def _format_feature(name: str, value: float, z: float,
                    feature_values: dict = None) -> str:
    """One human-readable fragment describing a deviating feature."""
    ztxt = "robust z %+.1f vs the trailing year" % z
    if name == "ret":
        return "daily return %+.1f%% (%s)" % (value * 100, ztxt)
    if name == "abs_ret":
        return "absolute daily move of %.1f%% (%s)" % (value * 100, ztxt)
    if name == "hl_range":
        return "intraday range %.1f%% of close (%s)" % (value * 100, ztxt)
    if name == "roll_vol_21":
        return "rolling 21-day volatility at %.1f%% annualised (%s)" % (
            value * 100, ztxt)
    if name == "vol_change":
        return "volume change of %+.0f%% day over day (%s)" % (
            value * 100, ztxt)
    if name == "roll_volmean_21":
        return "21-day average volume at %.1fx its long-run level (%s)" % (
            value, ztxt)
    if name == "ret_z21":
        return "return z-score (21-day) of %+.1f (%s)" % (value, ztxt)
    if name == "volume_ratio_21":
        return "volume %.1fx its 21-day average (%s)" % (value, ztxt)
    if name == "volume_z21":
        return "volume z-score (21-day) of %+.1f (%s)" % (value, ztxt)
    if name == "pv_interaction":
        # Stage 8.2 (audit R2): the raw product value is opaque —
        # decompose it into its two interpretable factors, the
        # day's return and the day's volume relative to its 21-day
        # average (pv_interaction = ret * volume_ratio_21 by
        # construction, so both numbers are the day's own values).
        if feature_values is not None and "ret" in feature_values \
                and "volume_ratio_21" in feature_values:
            return (
                "the stock moved %+.1f%% while trading volume was "
                "%.1fx its 21-day average (%s)"
                % (feature_values["ret"] * 100,
                   feature_values["volume_ratio_21"], ztxt)
            )
        return "signed price-volume interaction of %+.2f (%s)" % (value, ztxt)
    return "%s of %.3f (%s)" % (name, value, ztxt)


def explain_anomaly(feature_values: dict, zscores: dict,
                    category: str) -> str:
    """Templated explanation from the top two deviating features.

    Describes what was unusual in the numbers only. The wording is
    deliberately free of any suggestion of wrongdoing (a unit test
    asserts the banned words never appear).
    """
    ranked = sorted(
        zscores.items(), key=lambda kv: abs(kv[1]), reverse=True
    )
    frags = [
        _format_feature(name, feature_values[name], zscores[name],
                        feature_values)
        for name, _ in ranked[:2]
    ]
    if category == "combination":
        if len(frags) > 1:
            return (
                "Jointly unusual day: %s together with %s; "
                "no single dominant driver." % (frags[0], frags[1])
            )
        return "Jointly unusual day: %s; no single dominant driver." % frags[0]
    text = frags[0][0].upper() + frags[0][1:] + "."
    if len(frags) > 1:
        text = text[:-1] + "; %s." % frags[1]
    return text


# --- fit / score service (plan §1/§3) ----------------------------------


def _make_model() -> IsolationForest:
    return IsolationForest(
        n_estimators=N_ESTIMATORS,
        max_samples="auto",
        contamination=CONTAMINATION,
        random_state=RANDOM_STATE,
        n_jobs=N_JOBS,
    )


def _prepare(frame: pd.DataFrame):
    """(usable, scorable, zscores-for-scorable) for a price frame."""
    feats = build_anomaly_features(frame)
    usable = feats.dropna(subset=ANOMALY_FEATURE_COLUMNS).reset_index(drop=True)
    z = deviation_zscores(usable)
    scorable = usable.iloc[MIN_REFERENCE_ROWS:].reset_index(drop=True)
    z = z.iloc[MIN_REFERENCE_ROWS:].reset_index(drop=True)
    return usable, scorable, z


def score_history(symbol: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Fit the production model and score every scorable row.

    Returns the scorable frame with ``z_<feature>`` columns,
    ``anomaly_score`` (= ``-decision_function``, higher = more
    unusual — a relative ranking, NOT a probability),
    ``score_percentile`` (empirical rank within this symbol's own
    scored history), ``is_anomaly`` and, for flagged rows,
    ``severity`` / ``category`` / ``explanation``.

    Raises :class:`InsufficientHistoryError` below
    :data:`MIN_SCORABLE_ROWS` scorable rows.
    """
    _, scorable, z = _prepare(frame)
    if len(scorable) < MIN_SCORABLE_ROWS:
        raise InsufficientHistoryError(symbol, len(scorable))

    X = scorable[ANOMALY_FEATURE_COLUMNS]
    model = _make_model()
    model.fit(X)
    scores = -np.asarray(model.decision_function(X), dtype=float)
    flagged = np.asarray(model.predict(X)) == -1
    ordered = np.sort(scores)
    percentiles = (
        np.searchsorted(ordered, scores, side="left") / len(scores)
    )

    out = scorable.copy()
    for col in z.columns:
        out[col] = z[col].to_numpy()
    out["anomaly_score"] = scores
    out["score_percentile"] = percentiles
    out["is_anomaly"] = flagged
    out["severity"] = ""
    out["category"] = ""
    out["explanation"] = ""
    for idx in out.index[out["is_anomaly"]]:
        row = out.loc[idx]
        zmap = {c: float(row["z_" + c]) for c in ANOMALY_FEATURE_COLUMNS}
        category = assign_category(zmap)
        out.loc[idx, "severity"] = classify_severity(
            float(row["score_percentile"]))
        out.loc[idx, "category"] = category
        out.loc[idx, "explanation"] = explain_anomaly(
            {c: float(row[c]) for c in ANOMALY_FEATURE_COLUMNS},
            zmap, category,
        )
    return out


def _anomaly_record(symbol: str, row) -> dict:
    return {
        "symbol": symbol,
        "date": str(row["date"]),
        "anomaly_score": float(row["anomaly_score"]),
        "score_percentile": float(row["score_percentile"]),
        "severity": str(row["severity"]),
        "category": str(row["category"]),
        "features": {
            c: float(row[c]) for c in ANOMALY_FEATURE_COLUMNS
        },
        "context": {
            "gap_days": int(row["gap_days"]),
            "close": float(row["close"]),
        },
        "explanation": str(row["explanation"]),
    }


def detect_for_frame(symbol: str, frame: pd.DataFrame) -> dict:
    """Full Stage 8 payload for one symbol from a price frame.

    Raises :class:`InsufficientHistoryError` when the symbol has too
    few scorable rows to scan honestly.
    """
    scored = score_history(symbol, frame)
    flagged = scored[scored["is_anomaly"]].copy()

    by_severity = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    by_category = {c: 0 for c in CATEGORIES}
    for _, row in flagged.iterrows():
        by_severity[str(row["severity"])] += 1
        by_category[str(row["category"])] += 1

    records = [
        _anomaly_record(symbol, row)
        for _, row in flagged.sort_values(
            "date", ascending=False).iterrows()
    ]
    return {
        "symbol": symbol,
        "as_of": str(frame["date"].iloc[-1]),
        "model_version": MODEL_VERSION,
        "model": MODEL_NAME,
        "parameters": {
            "contamination": CONTAMINATION,
            "n_estimators": N_ESTIMATORS,
            "random_state": RANDOM_STATE,
            "features": list(ANOMALY_FEATURE_COLUMNS),
        },
        "trained_on": {
            "start": str(frame["date"].iloc[0]),
            "end": str(frame["date"].iloc[-1]),
            "observations": int(len(frame)),
            "scorable_observations": int(len(scored)),
        },
        "summary": {
            "total_anomalies": int(len(flagged)),
            "by_severity": by_severity,
            "by_category": by_category,
            "first_anomaly_date": (
                str(flagged["date"].iloc[0]) if len(flagged) else None
            ),
            "last_anomaly_date": (
                str(flagged["date"].iloc[-1]) if len(flagged) else None
            ),
        },
        "anomalies": records,
        "score_note": SCORE_NOTE,
        "disclaimer": DISCLAIMER,
    }


def out_of_sample_check(symbol: str, frame: pd.DataFrame) -> dict:
    """Chronological out-of-sample check (plan §7 item 4).

    Fits on the first 70% of scorable rows only and scores the
    remaining 30%, which the fit never saw. Returns the out-of-sample
    flag rate alongside the in-sample (production-fit) flag rate —
    the in-sample rate is ≈ contamination *by construction* and is
    reported only for contrast, never as evidence of accuracy.
    """
    _, scorable, _ = _prepare(frame)
    if len(scorable) < MIN_SCORABLE_ROWS:
        raise InsufficientHistoryError(symbol, len(scorable))
    n_train = int(len(scorable) * 0.70)
    X = scorable[ANOMALY_FEATURE_COLUMNS]
    model = _make_model()
    model.fit(X.iloc[:n_train])
    test = X.iloc[n_train:]
    oos_flagged = int((np.asarray(model.predict(test)) == -1).sum())

    production = score_history(symbol, frame)
    in_sample_rate = float(production["is_anomaly"].mean())
    return {
        "train_rows": int(n_train),
        "train_end": str(scorable["date"].iloc[n_train - 1]),
        "test_rows": int(len(test)),
        "test_start": str(scorable["date"].iloc[n_train]),
        "test_end": str(scorable["date"].iloc[-1]),
        "oos_flagged": oos_flagged,
        "oos_flag_rate": float(oos_flagged / len(test)),
        "in_sample_flag_rate": in_sample_rate,
        "contamination": CONTAMINATION,
    }


# --- per-symbol service with in-process cache (mirrors Stage 7) -------

_cache: dict[str, tuple[tuple, dict]] = {}
_cache_lock = threading.Lock()


def _fingerprint(frame: pd.DataFrame) -> tuple:
    if frame.empty:
        return (0, None)
    return (len(frame), str(frame["date"].iloc[-1]))


def get_anomalies(session: Session, symbol: str) -> dict:
    """Cached anomaly payload for a symbol in the DB."""
    frame = load_price_frame(session, symbol)
    fingerprint = _fingerprint(frame)
    with _cache_lock:
        cached = _cache.get(symbol)
        if cached is not None and cached[0] == fingerprint:
            return cached[1]
    result = detect_for_frame(symbol, frame)
    with _cache_lock:
        _cache[symbol] = (fingerprint, result)
    return result


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
