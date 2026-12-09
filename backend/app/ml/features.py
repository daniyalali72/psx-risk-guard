"""ML feature engineering for volatility forecasting (Stage 7).

Pure functions over a per-symbol daily OHLCV frame (pandas), oldest
first, with columns ``date, open, high, low, close, volume``. No DB
access and no model code lives here.

**No-look-ahead contract (the central invariant of Stage 7):** the
feature row for day *t* is a function of rows ``<= t`` only. Features
are built exclusively with backward-looking operations (``shift`` with
positive lags, rolling windows ending at *t*, expanding statistics up
to *t*). The only forward-looking columns are the two *targets*, and
targets are never used as features. A unit test mutates every row
after *t* and asserts the feature row at *t* is unchanged.

Definitions (docs/STAGE7_PLAN.md):

- Daily return ``r_t = (close_t - close_{t-1}) / close_{t-1}`` (simple
  returns, matching Stage 3 / the stored ``returns`` table).
- Target horizon 1: ``target_1d = |r_{t+1}| * sqrt(252)`` — annualised
  absolute next-day return, the standard one-day realised-vol proxy.
- Target horizon 5: ``target_5d = std(r_{t+1..t+5}, ddof=1) * sqrt(252)``
  — annualised standard deviation of the next five daily returns.
- Baseline forecast (also a feature): ``roll_vol_21`` — annualised
  rolling 21-day standard deviation of returns up to and including
  day *t*.

Missing data is never filled: rows whose features or targets involve
missing inputs become NaN and are dropped by :func:`build_dataset`,
exactly as Tier 1 refuses to forward-fill prices.
"""
import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252
SQRT_252 = float(np.sqrt(TRADING_DAYS_PER_YEAR))

# Feature columns, in the fixed order the model is trained on.
FEATURE_COLUMNS = [
    "ret",
    "ret_lag1",
    "ret_lag2",
    "ret_lag3",
    "ret_lag5",
    "abs_ret",
    "roll_vol_5",
    "roll_vol_10",
    "roll_vol_21",
    "roll_mean_5",
    "roll_mean_10",
    "roll_mean_21",
    "hl_range",
    "vol_change",
    "roll_volmean_5",
    "roll_volmean_21",
    "roll_volstd_5",
    "roll_volstd_21",
]

TARGET_1D = "target_1d"
TARGET_5D = "target_5d"
BASELINE_COLUMN = "roll_vol_21"


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    """Feature rows for every date in ``frame`` (oldest first).

    Returns a new frame with the original columns plus
    :data:`FEATURE_COLUMNS`. Early rows carry NaN where lags/windows
    are not yet available; nothing is filled. The input is not
    mutated, and the frame is sorted by date defensively (the stored
    data is already chronological).
    """
    df = frame.copy()
    df = df.sort_values("date").reset_index(drop=True)

    close = df["close"].astype(float)
    volume = df["volume"].astype(float)

    # fill_method=None: returns next to a missing close are NaN (and
    # their rows are later dropped), never silently forward-filled —
    # the Tier 1 no-fill rule applies to ML features too.
    ret = close.pct_change(fill_method=None)
    df["ret"] = ret
    df["ret_lag1"] = ret.shift(1)
    df["ret_lag2"] = ret.shift(2)
    df["ret_lag3"] = ret.shift(3)
    df["ret_lag5"] = ret.shift(5)
    df["abs_ret"] = ret.abs()

    for window in (5, 10, 21):
        df[f"roll_vol_{window}"] = ret.rolling(window).std(ddof=1) * SQRT_252
        df[f"roll_mean_{window}"] = ret.rolling(window).mean()

    df["hl_range"] = (df["high"].astype(float) - df["low"].astype(float)) / close

    prev_volume = volume.shift(1)
    df["vol_change"] = np.where(
        prev_volume > 0, volume / prev_volume - 1.0, 0.0
    )
    # The first row has no previous volume; pct-style change is
    # undefined there (not 0), so mark it NaN rather than inventing 0.
    if len(df):
        df.loc[df.index[0], "vol_change"] = np.nan

    expanding_mean_volume = volume.expanding().mean()
    for window in (5, 21):
        df[f"roll_volmean_{window}"] = (
            volume.rolling(window).mean() / expanding_mean_volume
        )
        df[f"roll_volstd_{window}"] = (
            volume.rolling(window).std(ddof=1) / expanding_mean_volume
        )

    return df


def add_targets(features: pd.DataFrame) -> pd.DataFrame:
    """Add the two forward-looking target columns to a feature frame.

    Targets are the *only* columns that look past day *t*; they are
    labels for training/evaluation and are never model inputs.
    """
    df = features.copy()
    ret = df["ret"]
    df[TARGET_1D] = ret.shift(-1).abs() * SQRT_252
    # std of the next five returns r_{t+1..t+5}, computed directly:
    # place those five future returns side by side as columns and take
    # the row-wise sample standard deviation (ddof=1).
    future = pd.concat([ret.shift(-k) for k in range(1, 6)], axis=1)
    target_5d = future.std(axis=1, ddof=1) * SQRT_252
    # pandas std() skips NaNs, which would silently compute the target
    # from fewer than five returns near the end of the series; require
    # all five future returns to be present.
    target_5d = target_5d.where(future.notna().sum(axis=1) == 5)
    df[TARGET_5D] = target_5d
    return df


def build_dataset(frame: pd.DataFrame) -> pd.DataFrame:
    """Supervised dataset: features + targets, NaN rows dropped.

    A row survives only when every feature *and* both targets are
    present, so the 1-day and 5-day models train/evaluate on exactly
    the same rows and splits.
    """
    df = add_targets(build_features(frame))
    needed = FEATURE_COLUMNS + [TARGET_1D, TARGET_5D]
    return df.dropna(subset=needed).reset_index(drop=True)
