"""Data cleaning for Stage 2 ingestion (roadmap section 7).

Rules implemented here — prices are NEVER invented and NEVER adjusted:

- **Duplicates:** rows with an exact duplicate ``date`` are dropped,
  keeping the first occurrence in file order; the number dropped is
  counted and reported.
- **Missing days:** there is NO forward-filling at all, across gaps of
  any length. A gap of more than ``GAP_THRESHOLD_DAYS`` (10) calendar
  days between consecutive rows is *logged* (see
  ``data/metadata/missing_values_report.md``); the missing days are left
  missing. Shorter gaps are ordinary weekends / holidays.
- **Corporate-action jumps:** a single-day close move whose absolute
  simple return exceeds ``JUMP_THRESHOLD`` (0.15, i.e. 15%) is flagged.
  The threshold sits above the PSX daily price limit (~10%), so flagged
  days are outside ordinary limit moves and are consistent with splits /
  bonus issues — Stage 0 found exactly 8 such days. Flagged jumps are
  listed in the data quality report; prices are NOT adjusted and
  ``adjusted_flag`` stays False, because no reliable adjustment data
  exists.
- **Missing values:** counted per column and reported. Stage 2 does not
  impute; a row with a missing OHLCV value would be dropped and counted
  (the supplied data has none — see the missing-values report).

Returns are daily simple returns, (P_t - P_{t-1}) / P_{t-1}, stored as
signed fractions (0.10 = +10%), per roadmap global rule 8.
"""
from dataclasses import dataclass, field

import pandas as pd

GAP_THRESHOLD_DAYS = 10
JUMP_THRESHOLD = 0.15

PRICE_COLUMNS = ["date", "open", "high", "low", "close", "volume"]


@dataclass
class JumpFlag:
    symbol: str
    date: str  # ISO date of the jump day
    prev_close: float
    close: float
    daily_return: float  # signed fraction, e.g. -0.81 = -81%


@dataclass
class Gap:
    symbol: str
    prev_date: str
    next_date: str
    gap_days: int  # calendar days between the two consecutive rows


@dataclass
class CleaningReport:
    symbol: str
    rows_in: int
    rows_out: int
    duplicates_dropped: int
    rows_dropped_missing_values: int
    missing_values: dict  # column -> count, counted on the raw frame
    gaps: list = field(default_factory=list)  # list[Gap]
    jumps: list = field(default_factory=list)  # list[JumpFlag]


def compute_daily_returns(closes) -> list:
    """Daily simple returns of a close-price sequence, as fractions.

    Hand-computed example (roadmap section 8): closes 100, 110, 99 give
    returns [+0.10, -0.10]. Accepts a list, tuple or pandas Series in
    chronological order and returns a list of floats of length n-1.
    """
    values = [float(c) for c in closes]
    return [
        (curr - prev) / prev
        for prev, curr in zip(values, values[1:])
        if prev != 0
    ]


def returns_frame(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """Per-date simple returns for a cleaned, ascending price frame.

    Returns a DataFrame with columns symbol, date, daily_return, where
    ``date`` is the date of the *second* price of each pair (the day the
    return is realised). The first date of a symbol has no return.
    """
    closes = df["close"].tolist()
    rets = compute_daily_returns(closes)
    return pd.DataFrame(
        {
            "symbol": symbol,
            "date": list(df["date"].iloc[1:]),
            "daily_return": rets,
        }
    )


def detect_jumps(df: pd.DataFrame, symbol: str,
                 threshold: float = JUMP_THRESHOLD) -> list:
    """Flag single-day close moves with |return| > threshold (fraction)."""
    flags = []
    dates = list(df["date"])
    closes = [float(c) for c in df["close"]]
    for i, ret in enumerate(compute_daily_returns(closes), start=1):
        if abs(ret) > threshold:
            flags.append(
                JumpFlag(
                    symbol=symbol,
                    date=str(dates[i]),
                    prev_close=closes[i - 1],
                    close=closes[i],
                    daily_return=ret,
                )
            )
    return flags


def detect_gaps(df: pd.DataFrame, symbol: str,
                threshold_days: int = GAP_THRESHOLD_DAYS) -> list:
    """Log calendar gaps > threshold_days between consecutive rows."""
    gaps = []
    dates = list(pd.to_datetime(df["date"]))
    for prev, curr in zip(dates, dates[1:]):
        delta = (curr - prev).days
        if delta > threshold_days:
            gaps.append(
                Gap(
                    symbol=symbol,
                    prev_date=prev.date().isoformat(),
                    next_date=curr.date().isoformat(),
                    gap_days=delta,
                )
            )
    return gaps


def clean_prices(raw: pd.DataFrame, symbol: str):
    """Clean one symbol's raw frame. Returns (clean_df, CleaningReport).

    Input columns: date, open, high, low, close, volume (an extra
    ``is_anomaly`` column, as supplied, is ignored here — it stays in the
    raw file and is not part of the roadmap section 4 prices schema).
    The output is sorted ascending by date with duplicates removed and
    dates normalised to ISO ``YYYY-MM-DD`` strings.
    """
    rows_in = len(raw)
    missing = {c: int(raw[c].isna().sum()) for c in raw.columns}

    df = raw.copy()
    # Duplicates: keep the first occurrence in file order, count the rest.
    dup_mask = df.duplicated(subset=["date"], keep="first")
    duplicates_dropped = int(dup_mask.sum())
    df = df.loc[~dup_mask]

    # Missing values: never impute; drop (and count) incomplete OHLCV rows.
    before = len(df)
    df = df.dropna(subset=PRICE_COLUMNS)
    rows_dropped_missing = before - len(df)

    df["date"] = pd.to_datetime(df["date"]).dt.date.astype(str)
    df = df.sort_values("date").reset_index(drop=True)
    df = df[PRICE_COLUMNS]

    report = CleaningReport(
        symbol=symbol,
        rows_in=rows_in,
        rows_out=len(df),
        duplicates_dropped=duplicates_dropped,
        rows_dropped_missing_values=rows_dropped_missing,
        missing_values=missing,
        gaps=detect_gaps(df, symbol),
        jumps=detect_jumps(df, symbol),
    )
    return df, report
