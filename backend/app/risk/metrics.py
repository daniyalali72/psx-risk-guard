"""Risk metrics (Stage 3, roadmap section 8) — pure functions, no ML.

Conventions used everywhere in this module (roadmap global rules 7-8):

- **Sign convention:** VaR, CVaR and drawdown are reported as *positive
  loss fractions* (0.12 = 12% loss). A metric that comes out negative
  under its formula (e.g. a VaR whose quantile is a gain) is returned
  as-is — the formula defines it, and the sign then means "no loss at
  that level" — it is never silently floored, except inside
  :func:`risk_score`, where negative components are clipped to 0 as
  documented there.
- **Fractions, not percentages:** every return, exposure, volatility,
  VaR, CVaR and drawdown is a fraction (0.30 = 30%). Formatting as a
  percentage happens only in the UI.
- **Returns** are daily simple returns, (P_t - P_{t-1}) / P_{t-1}.
- **Volatility / covariance:** covariance matrices in this module are
  *daily* sample covariances (ddof=1). Annualisation happens in exactly
  one place per function: :func:`annualized_vol` multiplies a daily
  standard deviation by sqrt(252), and :func:`portfolio_vol` multiplies
  the daily portfolio standard deviation sqrt(w^T Sigma w) by
  sqrt(252). Nothing else annualises, so the two are consistent:
  ``portfolio_vol`` of a single asset equals ``annualized_vol`` of its
  returns (up to floating point).
- **VaR quantile convention (fixed):** the quantile is NumPy's default,
  method="linear" (linear interpolation between closest ranks). This is
  stated here once and relied on by the Stage 3 tests; do not change it
  without updating the tests and this docstring.
- **Trading days per year:** 252.

The stored PSX returns include 8 flagged, unadjusted corporate-action
jumps (Stage 2); these functions operate on returns exactly as given.
See docs/limitations.md.
"""
import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252

# --- risk_score scaling thresholds and weights (see risk_score) -------
RISK_SCORE_WEIGHTS = {
    "concentration": 0.25,
    "volatility": 0.30,
    "var": 0.25,
    "drawdown": 0.20,
}
RISK_SCORE_THRESHOLDS = {
    # Component value at (or above) which that component scores its max.
    "concentration_hhi": 0.50,   # HHI of two equal holdings; 1.0 = 1 stock
    "annualized_vol": 0.60,      # 60% annualised volatility
    "var_95": 0.10,              # 10% one-day 95% VaR (~PSX daily limit)
    "max_drawdown": 0.50,        # 50% peak-to-trough loss
}


def _as_float_array(values) -> np.ndarray:
    """Coerce a list / tuple / Series / ndarray to a 1-D float array."""
    if isinstance(values, pd.Series):
        values = values.to_numpy()
    return np.asarray(values, dtype=float).ravel()


def daily_returns(prices) -> np.ndarray:
    """Daily simple returns of a price sequence: (P_t - P_{t-1}) / P_{t-1}.

    ``prices`` is a chronological sequence of closes (list, tuple,
    Series or ndarray). Returns an ndarray of length n-1 of signed
    fractions. Hand-computed example: prices 100, 110, 99 give
    [+0.10, -0.10]. Pairs whose previous price is 0 are skipped,
    matching ``app.data.cleaning.compute_daily_returns``.
    """
    values = _as_float_array(prices)
    out = [
        (curr - prev) / prev
        for prev, curr in zip(values, values[1:])
        if prev != 0
    ]
    return np.asarray(out, dtype=float)


def annualized_vol(returns) -> float:
    """Annualised volatility: std(returns, ddof=1) * sqrt(252).

    ``returns`` are daily simple returns as fractions. With fewer than
    2 observations the sample standard deviation is undefined; 0.0 is
    returned (no measured dispersion) and callers that care should
    check the observation count themselves.
    """
    values = _as_float_array(returns)
    if values.size < 2:
        return 0.0
    return float(np.std(values, ddof=1) * np.sqrt(TRADING_DAYS_PER_YEAR))


def covariance_matrix(returns_df: pd.DataFrame) -> pd.DataFrame:
    """Sample covariance of aligned daily returns (roadmap section 8).

    ``returns_df`` is a DataFrame of daily simple returns, one column
    per symbol, indexed by date. Rows containing any NaN are dropped
    first (inner alignment on common dates — no filling, no invented
    data), then pandas' sample covariance (ddof=1) is computed. The
    result is a *daily* covariance matrix; annualisation is left to
    :func:`portfolio_vol`, never applied here.
    """
    aligned = returns_df.dropna(how="any")
    return aligned.cov(ddof=1)


def portfolio_vol(weights, cov) -> float:
    """Annualised portfolio volatility: sqrt(w^T Sigma w) * sqrt(252).

    ``cov`` is a *daily* covariance matrix (as produced by
    :func:`covariance_matrix`), given as a DataFrame or ndarray, and
    ``weights`` are the asset weights (fractions) in the same order.
    Weights need not sum to 1 — a portfolio that is part cash passes
    stock weights summing to the invested fraction, cash contributing
    zero variance — but that choice is the caller's and is documented
    in ``portfolio_risk_report``. The result is an annualised fraction.
    A negative computed variance (numerical noise) is floored to 0.
    """
    w = _as_float_array(weights)
    sigma = cov.to_numpy(dtype=float) if isinstance(cov, pd.DataFrame) else np.asarray(cov, dtype=float)
    variance_daily = float(w @ sigma @ w)
    return float(np.sqrt(max(variance_daily, 0.0)) * np.sqrt(TRADING_DAYS_PER_YEAR))


def historical_var(port_returns, level: float = 0.95) -> float:
    """Historical VaR at ``level`` as a positive loss fraction.

    VaR = -quantile(port_returns, 1 - level), where the quantile uses
    the fixed convention of this module: NumPy default linear
    interpolation (method="linear"). Sign convention: VaR is a positive
    loss fraction when the quantile is a loss; if the (1-level)
    quantile is itself a gain, VaR is negative, meaning no loss at
    that confidence level over the sample. An empty input gives 0.0.
    """
    values = _as_float_array(port_returns)
    if values.size == 0:
        return 0.0
    q = np.quantile(values, 1.0 - level, method="linear")
    return float(-q)


def historical_cvar(port_returns, level: float = 0.95) -> float:
    """Historical CVaR (expected shortfall) as a positive loss fraction.

    CVaR = -mean of the returns at or beyond the VaR threshold, i.e. of
    returns <= quantile(port_returns, 1 - level) with the module's fixed
    linear-interpolation quantile convention. By construction
    CVaR >= VaR on any sample. Sign convention as in
    :func:`historical_var`. An empty input (or an empty tail, which
    cannot occur for a non-empty input) gives 0.0.
    """
    values = _as_float_array(port_returns)
    if values.size == 0:
        return 0.0
    q = np.quantile(values, 1.0 - level, method="linear")
    tail = values[values <= q]
    if tail.size == 0:
        return float(-q)
    return float(-np.mean(tail))


def max_drawdown(value_series) -> float:
    """Maximum drawdown of a value series, as a positive loss fraction.

    max over t of (1 - V_t / running_max_t), where running_max_t is the
    highest value seen up to and including t. Sign convention: the
    result is a positive loss fraction (0.25 = a 25% peak-to-trough
    fall). Hand-computed example: 100, 120, 90, 110 has running max 120
    and trough 90, so max drawdown = 1 - 90/120 = 0.25. An empty or
    single-point series, or one that never falls, gives 0.0.
    """
    values = _as_float_array(value_series)
    if values.size < 2:
        return 0.0
    running_max = np.maximum.accumulate(values)
    with np.errstate(divide="ignore", invalid="ignore"):
        drawdowns = np.where(running_max > 0, 1.0 - values / running_max, 0.0)
    return float(np.max(drawdowns))


def beta(stock_returns, index_returns) -> float:
    """Beta of a stock against an index: cov(stock, index) / var(index).

    Both inputs are daily simple returns as fractions. They are aligned
    pairwise: positions where either side is NaN are dropped. Sample
    covariance / variance (ddof=1) are used, so the ddof cancels. A
    stock that is exactly k times the index returns has beta k.
    Returns NaN if fewer than 2 aligned observations remain or the
    index variance is 0 — callers must handle NaN (the real KSE-100
    series is not supplied in this project, so beta against the real
    index is reported as None by the portfolio report, never faked).
    """
    stock = _as_float_array(stock_returns)
    index = _as_float_array(index_returns)
    if stock.shape != index.shape:
        raise ValueError("stock_returns and index_returns must have the same length")
    mask = ~np.isnan(stock) & ~np.isnan(index)
    stock, index = stock[mask], index[mask]
    if stock.size < 2:
        return float("nan")
    var_index = float(np.var(index, ddof=1))
    if var_index == 0.0:
        return float("nan")
    cov = float(np.cov(stock, index, ddof=1)[0, 1])
    return cov / var_index


def _holding_value(holding: dict) -> float:
    """Market value of one holding dict.

    A holding carries either an explicit ``value`` (market value in
    PKR) or a ``quantity`` together with a ``price`` (last close);
    ``value`` takes precedence. Anything else is a caller error.
    """
    if "value" in holding and holding["value"] is not None:
        return float(holding["value"])
    if "quantity" in holding and "price" in holding:
        return float(holding["quantity"]) * float(holding["price"])
    raise ValueError(
        "holding must carry 'value', or 'quantity' and 'price': %r" % (holding,)
    )


def exposures(portfolio: dict) -> dict:
    """Stock, sector and cash exposures of a portfolio, as fractions.

    ``portfolio`` is a dict ``{"cash": float, "holdings": [...]}`` where
    each holding is a dict with ``symbol``, a ``sector``, and a market
    value (see :func:`_holding_value`). Following roadmap section 3,
    exposure = position market value / total portfolio value, where
    total value = all holdings at last close + cash, and sector
    exposure is the sum over the sector. All returned exposures are
    fractions (roadmap global rule 8) and the stock fractions plus the
    cash fraction sum to 1 (sectors are an aggregation of the stocks).

    Returns ``{"stocks": {symbol: fraction}, "sectors": {sector:
    fraction}, "cash": fraction, "total_value": float}``. A portfolio
    with total value 0 returns zero fractions rather than dividing by
    zero.
    """
    cash = float(portfolio.get("cash", 0.0))
    stock_values: dict[str, float] = {}
    sector_values: dict[str, float] = {}
    for holding in portfolio.get("holdings", []):
        value = _holding_value(holding)
        symbol = holding["symbol"]
        stock_values[symbol] = stock_values.get(symbol, 0.0) + value
        sector = holding.get("sector")
        if sector is not None:
            sector_values[sector] = sector_values.get(sector, 0.0) + value
    total = cash + sum(stock_values.values())
    if total == 0:
        return {"stocks": {s: 0.0 for s in stock_values},
                "sectors": {s: 0.0 for s in sector_values},
                "cash": 0.0, "total_value": 0.0}
    return {
        "stocks": {s: v / total for s, v in stock_values.items()},
        "sectors": {s: v / total for s, v in sector_values.items()},
        "cash": cash / total,
        "total_value": float(total),
    }


def risk_contribution(weights, cov) -> np.ndarray:
    """Per-asset contribution to portfolio variance, as fractions.

    Component for asset i is w_i (Sigma w)_i / (w^T Sigma w), with
    ``cov`` the daily covariance matrix (DataFrame or ndarray) and
    ``weights`` in the same order. The components are fractions of the
    total portfolio variance and sum to 1 whenever the total variance
    is non-zero (the annualisation factor cancels, so daily covariance
    is correct here). If the total variance is 0, an all-zero array is
    returned.
    """
    w = _as_float_array(weights)
    sigma = cov.to_numpy(dtype=float) if isinstance(cov, pd.DataFrame) else np.asarray(cov, dtype=float)
    total_variance = float(w @ sigma @ w)
    if total_variance == 0.0:
        return np.zeros_like(w)
    return w * (sigma @ w) / total_variance


def risk_score(concentration_hhi: float, annualized_vol_value: float,
               var_95: float, max_drawdown_value: float) -> float:
    """Transparent 0-100 portfolio risk score (roadmap section 8).

    A documented weighted blend of four components, each first scaled
    to [0, 1] by dividing by a fixed threshold and capping at 1
    (negative inputs are clipped to 0 first, so a negative VaR — a
    gain at that level — contributes no risk):

    ====================  ========  ==========================
    component             weight    threshold (scores max at)
    ====================  ========  ==========================
    concentration (HHI)   0.25      0.50
    annualised volatility 0.30      0.60
    VaR 95 (1-day)        0.25      0.10
    max drawdown          0.20      0.50
    ====================  ========  ==========================

    Threshold rationale: HHI 0.50 is two equal holdings (1.0 is a
    single stock); 60% annualised vol is a very volatile single PSX
    stock; a 10% one-day 95% VaR is at the PSX daily price limit, i.e.
    the worst ordinary day; a 50% drawdown is a severe peak-to-trough
    loss. Score = 100 * sum(weight_i * min(max(x_i,0)/threshold_i, 1)).
    0 means every component is at/below zero risk on these scales;
    100 means every component is at or beyond its threshold. The same
    formula and thresholds are recorded in docs/limitations.md.
    VaR, CVaR-style inputs and drawdown follow the module sign
    convention (positive loss fractions).
    """
    components = {
        "concentration": (concentration_hhi, RISK_SCORE_THRESHOLDS["concentration_hhi"]),
        "volatility": (annualized_vol_value, RISK_SCORE_THRESHOLDS["annualized_vol"]),
        "var": (var_95, RISK_SCORE_THRESHOLDS["var_95"]),
        "drawdown": (max_drawdown_value, RISK_SCORE_THRESHOLDS["max_drawdown"]),
    }
    score = 0.0
    for name, (value, threshold) in components.items():
        scaled = min(max(float(value), 0.0) / threshold, 1.0)
        score += RISK_SCORE_WEIGHTS[name] * scaled
    return float(100.0 * score)
