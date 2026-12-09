"""Portfolio risk report (Stage 3, roadmap section 8).

Sign convention (roadmap global rule 7): VaR, CVaR and drawdown in the
report are positive loss fractions (0.12 = 12% loss). Every other ratio
(exposures, weights, cash fraction, HHI, risk contributions) is also a
fraction, never a percentage (global rule 8).

Design: :func:`portfolio_risk_report` is a pure function over plain
data — holdings, cash, a wide price frame and a sector map — so it is
unit-testable without a database. :func:`portfolio_risk_report_from_db`
is the thin wrapper that loads the same inputs from the Stage 2 SQLite
tables (``stocks``, ``prices``, ``returns``).

Lookback window (chosen, and logged in docs/limitations.md): **all
available history, aligned on the common dates of the held symbols**
(inner join — a date is used only if every held symbol has a price /
return on it). Rationale: the supplied history is long (~10 years) and
a fixed shorter window would need an arbitrary cut-off; using all
common dates is reproducible and stated wherever the numbers are used.
Its known cost — old regimes count as much as recent ones — is in
docs/limitations.md.

Pricing: positions are valued at each symbol's *latest available
close* in the price frame (the local data store's last row, not a live
quote — roadmap section 3). No fees are modelled (roadmap section 3).

Beta: the report's ``beta_vs_kse100`` is always None here. No KSE-100
index series was ever supplied (the ``index_prices`` table is empty),
so there is nothing honest to compute beta against; the ``beta``
function itself is implemented and unit-tested with synthetic index
data in ``app.risk.metrics``. No index data is fabricated.
"""
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DailyReturn, Price, Stock
from app.risk import metrics


def _latest_close(prices_df: pd.DataFrame, symbol: str) -> float:
    series = prices_df[symbol].dropna()
    if series.empty:
        raise ValueError("no prices for symbol %r" % (symbol,))
    return float(series.iloc[-1])


def portfolio_risk_report(holdings, cash, prices_df: pd.DataFrame,
                          sector_map: dict, returns_df: pd.DataFrame = None) -> dict:
    """Full risk report for one portfolio, as a JSON-serialisable dict.

    Parameters
    ----------
    holdings:
        Iterable of dicts, one per position, each with ``symbol`` and
        either ``quantity`` (shares; valued at the latest close) or
        ``value`` (market value in PKR; converted to an implied
        quantity at the latest close so the historical value series
        can be rebuilt). ``value`` takes precedence if both are given.
    cash:
        Cash balance in PKR (a fraction of total value, zero return,
        zero variance).
    prices_df:
        Wide DataFrame of closes: index = dates (anything sortable /
        stringifiable), one column per symbol. Sorted by index here,
        so callers need not pre-sort.
    sector_map:
        ``{symbol: sector}`` for every held symbol.
    returns_df:
        Optional wide DataFrame of daily simple returns in the same
        shape. If omitted, returns are computed from ``prices_df``
        with :func:`app.risk.metrics.daily_returns` per symbol. Either
        way, returns are aligned on the common dates of the held
        symbols before any covariance / portfolio-return computation.

    Returns a dict with: total value, cash and its fraction, per-holding
    detail (quantity, last close, value, weight, sector), exposures by
    stock and sector, annualised portfolio volatility, VaR 95 and
    CVaR 95 (1-day, on the portfolio daily-return series built with
    today's weights), max drawdown of the reconstructed portfolio
    value series, HHI (sum of squared stock exposures, cash excluded),
    the 0-100 risk score, per-stock variance risk contributions, the
    lookback actually used, the last price date (data version), and
    ``beta_vs_kse100`` = None with an explanatory note. All values are
    plain Python floats / strings / lists / dicts, so ``json.dumps``
    works on the result.
    """
    prices_df = prices_df.sort_index()
    cash = float(cash)

    # --- positions valued at the latest close -------------------------
    positions = []
    for holding in holdings:
        symbol = holding["symbol"]
        last_close = _latest_close(prices_df, symbol)
        if holding.get("value") is not None:
            value = float(holding["value"])
            quantity = value / last_close if last_close != 0 else 0.0
        else:
            quantity = float(holding["quantity"])
            value = quantity * last_close
        positions.append({
            "symbol": symbol,
            "quantity": float(quantity),
            "last_close": float(last_close),
            "value": float(value),
            "sector": sector_map[symbol],
        })
    total_value = cash + sum(p["value"] for p in positions)
    for p in positions:
        p["weight"] = float(p["value"] / total_value) if total_value else 0.0

    exp = metrics.exposures({
        "cash": cash,
        "holdings": [
            {"symbol": p["symbol"], "sector": p["sector"], "value": p["value"]}
            for p in positions
        ],
    })

    symbols = [p["symbol"] for p in positions]
    weights = [p["weight"] for p in positions]  # fractions of TOTAL value

    # --- aligned returns on common dates ------------------------------
    if returns_df is None:
        returns_df = pd.DataFrame(
            {s: metrics.daily_returns(prices_df[s].dropna().to_numpy())
             for s in symbols},
            index=prices_df.index[1:],
        )
    aligned_returns = returns_df[symbols].dropna(how="any")
    observations = int(len(aligned_returns))

    if observations >= 2 and symbols:
        cov = metrics.covariance_matrix(aligned_returns)
        ann_vol = metrics.portfolio_vol(weights, cov)
        contributions = metrics.risk_contribution(weights, cov)
        # Portfolio daily returns with today's weights held fixed;
        # cash contributes a zero return on its fraction.
        port_returns = aligned_returns.to_numpy(dtype=float) @ pd.Series(weights).to_numpy(dtype=float)
        var_95 = metrics.historical_var(port_returns, level=0.95)
        cvar_95 = metrics.historical_cvar(port_returns, level=0.95)
    else:
        ann_vol, var_95, cvar_95 = 0.0, 0.0, 0.0
        contributions = [0.0] * len(symbols)

    # --- portfolio value series -> max drawdown -----------------------
    if symbols:
        common_prices = prices_df[symbols].dropna(how="any")
        quantities = pd.Series({p["symbol"]: p["quantity"] for p in positions})
        value_series = common_prices.to_numpy(dtype=float) @ quantities.to_numpy(dtype=float) + cash
        drawdown = metrics.max_drawdown(value_series)
        lookback_start = str(common_prices.index[0]) if len(common_prices) else None
        lookback_end = str(common_prices.index[-1]) if len(common_prices) else None
    else:
        drawdown, lookback_start, lookback_end = 0.0, None, None

    hhi = float(sum(w * w for w in exp["stocks"].values()))
    score = metrics.risk_score(hhi, ann_vol, var_95, drawdown)

    return {
        "total_value": float(total_value),
        "cash": cash,
        "cash_fraction": float(exp["cash"]),
        "holdings": positions,
        "exposures": {
            "stocks": {k: float(v) for k, v in exp["stocks"].items()},
            "sectors": {k: float(v) for k, v in exp["sectors"].items()},
            "cash": float(exp["cash"]),
        },
        "annualized_vol": float(ann_vol),
        "var_95": float(var_95),
        "cvar_95": float(cvar_95),
        "max_drawdown": float(drawdown),
        "hhi": hhi,
        "risk_score": float(score),
        "risk_contributions": {
            s: float(c) for s, c in zip(symbols, contributions)
        },
        "beta_vs_kse100": None,
        "beta_note": (
            "Not computed: no KSE-100 index series has been supplied "
            "(index_prices table is empty). Beta is implemented in "
            "app.risk.metrics and unit-tested with synthetic data; no "
            "index data is fabricated."
        ),
        "lookback": {
            "window": "all available history aligned on common dates of held symbols",
            "start": lookback_start,
            "end": lookback_end,
            "observations": observations,
        },
        "data_version": str(prices_df.index[-1]) if len(prices_df) else None,
    }


def portfolio_risk_report_from_db(session: Session, holdings, cash) -> dict:
    """DB-backed wrapper: load prices/returns/sectors, then report.

    ``session`` is a SQLAlchemy session over the Stage 2 database.
    ``holdings`` / ``cash`` are as in :func:`portfolio_risk_report`.
    Prices and stored returns (``returns`` table, Stage 2) for the held
    symbols are pivoted into wide frames; the stored returns are the
    canonical ones, so the report reflects exactly what ingestion
    stored — including the 8 flagged unadjusted jump returns.
    """
    symbols = [h["symbol"] for h in holdings]
    if not symbols:
        return portfolio_risk_report(holdings, cash, pd.DataFrame(), {})

    sector_map = {
        row.symbol: row.sector
        for row in session.execute(
            select(Stock).where(Stock.symbol.in_(symbols))
        ).scalars()
    }
    missing = [s for s in symbols if s not in sector_map]
    if missing:
        raise ValueError("symbols not in stocks table: %r" % (missing,))

    price_rows = session.execute(
        select(Price.symbol, Price.date, Price.close)
        .where(Price.symbol.in_(symbols))
        .order_by(Price.date)
    ).all()
    prices_df = pd.DataFrame(price_rows, columns=["symbol", "date", "close"])
    prices_df = prices_df.pivot(index="date", columns="symbol", values="close")
    prices_df.index = [str(d) for d in prices_df.index]

    return_rows = session.execute(
        select(DailyReturn.symbol, DailyReturn.date, DailyReturn.daily_return)
        .where(DailyReturn.symbol.in_(symbols))
        .order_by(DailyReturn.date)
    ).all()
    returns_df = pd.DataFrame(return_rows, columns=["symbol", "date", "daily_return"])
    returns_df = returns_df.pivot(index="date", columns="symbol", values="daily_return")
    returns_df.index = [str(d) for d in returns_df.index]

    return portfolio_risk_report(holdings, cash, prices_df, sector_map,
                                 returns_df=returns_df)
