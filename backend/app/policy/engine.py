"""Policy engine (Stage 4, roadmap sections 3 and 9).

``evaluate_trade`` is a pure function: it takes plain data, mutates
nothing, and returns a JSON-serialisable dict. Persistence and the
applying of approved trades live in ``app.policy.decisions``.

Representations (consistent with ``app.risk.metrics.exposures``)
----------------------------------------------------------------
portfolio:
    ``{"cash": float, "holdings": [{"symbol", "quantity" and/or
    "value", "sector"?}, ...]}``. A holding's market value is its
    explicit ``value`` if given, else ``quantity`` x the symbol's price
    from ``prices``. ``sector`` may be on the holding or supplied via
    the ``sector_map`` argument.
trade:
    ``{"symbol": str, "side": "BUY"|"SELL"}`` plus exactly one of
    ``quantity`` (shares, priced at the trade price) or ``value``
    (PKR amount; the implied quantity is value / price). The trade
    price is ``trade["price"]`` if given, else ``prices[symbol]``.
    Trades are simulated; no fees are modelled (roadmap section 3).
policy:
    an ``app.policy.schema.Policy`` (a plain dict is accepted and
    validated into one).
prices:
    either a dict ``{symbol: latest close}``, or a wide pandas
    DataFrame of closes (index = dates, one column per symbol) — in
    that case the latest close is each column's last row *and* the
    history is available to the VaR / drawdown rules. A separate
    ``returns_df`` (wide daily simple returns, same shape) may be
    passed instead of deriving returns from the price history.
warnings:
    soft warnings (strings or dicts) from ML / statistics. They are
    carried into the result verbatim and can NEVER change the decision
    (roadmap section 3: hard rules reject, soft warnings only warn).

Rules
-----
Only the *post-trade* portfolio is evaluated (roadmap section 3), so a
SELL that reduces a violated exposure is allowed. The checks, in
order:

1. Sufficiency (short-circuit): a BUY whose value exceeds the cash
   available is REJECTED with reason ``INSUFFICIENT_CASH``; a SELL of
   more shares than held is REJECTED with ``INSUFFICIENT_SHARES``.
   The post-trade portfolio is meaningless in those cases (negative
   cash / negative holding), so no further rules are evaluated and
   the result's rule list contains only the sufficiency check.
2. ``max_stock_exposure`` — one result per symbol held post-trade.
3. ``max_sector_exposure`` — one result per sector held post-trade.
4. ``min_cash`` — post-trade cash fraction must be >= the limit
   (the boundary passes, roadmap section 9).
5. ``max_var_95`` / ``max_drawdown`` — computed with the Stage 3
   functions on the post-trade portfolio (weights / quantities, all
   available history aligned on common dates, as in Stage 3). VaR and
   drawdown are positive loss fractions (global rule 7). If the
   policy limit is None the rule is *skipped* (status ``skipped``).
   If the limit is set but no usable history was supplied, the rule
   is *not evaluated* and fails closed (status ``not_evaluated``,
   passed False): a risk firewall must not silently pass a rule it
   could not compute.

Every rule result carries: rule, subject (symbol / sector / None),
current value (pre-trade), post-trade value, limit, passed, excess
(how far beyond the limit, 0 when passed) and status. The explanation
is built only from those computed values and the trade's own price /
value, so it contains no number that is not in the structured result.
"""
import numpy as np
import pandas as pd

from app.policy.schema import Policy
from app.risk import metrics

_EPS = 1e-12


def _fmt(value: float) -> str:
    return "%.4f" % float(value)


def _rule(rule, subject, current, post, limit, passed, status="evaluated"):
    if passed is None or post is None or limit is None:
        excess = None
    elif rule == "min_cash":
        excess = max(0.0, float(limit) - float(post))
    else:
        excess = max(0.0, float(post) - float(limit))
    return {
        "rule": rule,
        "subject": subject,
        "current_value": None if current is None else float(current),
        "post_trade_value": None if post is None else float(post),
        "limit": None if limit is None else float(limit),
        "passed": passed,
        "excess": excess,
        "status": status,
    }


def _holdings_values(portfolio: dict, price_of) -> list[dict]:
    """Normalise holdings to symbol/sector/quantity/value rows."""
    rows = []
    for holding in portfolio.get("holdings", []):
        symbol = holding["symbol"]
        if holding.get("value") is not None:
            value = float(holding["value"])
            price = price_of(symbol)
            quantity = value / price if price else 0.0
        else:
            quantity = float(holding.get("quantity", 0.0))
            value = quantity * price_of(symbol)
        rows.append({
            "symbol": symbol,
            "sector": holding.get("sector"),
            "quantity": float(quantity),
            "value": float(value),
        })
    return rows


def _exposure_maps(rows: list[dict], cash: float) -> tuple[dict, dict, float, float]:
    total = cash + sum(r["value"] for r in rows)
    stocks: dict[str, float] = {}
    sectors: dict[str, float] = {}
    for r in rows:
        stocks[r["symbol"]] = stocks.get(r["symbol"], 0.0) + r["value"]
        if r["sector"] is not None:
            sectors[r["sector"]] = sectors.get(r["sector"], 0.0) + r["value"]
    if total == 0:
        return ({s: 0.0 for s in stocks}, {s: 0.0 for s in sectors}, 0.0, 0.0)
    return (
        {s: v / total for s, v in stocks.items()},
        {s: v / total for s, v in sectors.items()},
        cash / total,
        float(total),
    )


def _history_metrics(pre_rows, post_rows, pre_cash, post_cash,
                     prices_df, returns_df):
    """(var, drawdown) for pre- and post-trade portfolios, or None.

    Returns None when no usable price/return history was supplied.
    Uses the Stage 3 conventions: all available history aligned on the
    common dates of the held symbols, today's weights held fixed for
    the return series, quantities for the value series.
    """
    if prices_df is None and returns_df is None:
        return None
    symbols = sorted({r["symbol"] for r in post_rows if r["quantity"] != 0})
    if not symbols:
        return ((0.0, 0.0), (0.0, 0.0))

    def _compute(rows, cash):
        total = cash + sum(r["value"] for r in rows)
        if total == 0:
            return (0.0, 0.0)
        weights = []
        quantities = {}
        for s in symbols:
            value = sum(r["value"] for r in rows if r["symbol"] == s)
            weights.append(value / total)
            quantities[s] = sum(r["quantity"] for r in rows if r["symbol"] == s)
        if returns_df is not None:
            aligned = returns_df[symbols].dropna(how="any")
            if len(aligned) < 2:
                return None
            port_returns = aligned.to_numpy(dtype=float) @ np.array(weights)
        elif prices_df is not None:
            common = prices_df[symbols].dropna(how="any")
            if len(common) < 3:
                return None
            port_returns = (
                common.pct_change().dropna(how="any").to_numpy(dtype=float)
                @ np.array(weights)
            )
        else:
            return None
        var = metrics.historical_var(port_returns, level=0.95)
        if prices_df is not None:
            common = prices_df[symbols].dropna(how="any")
            value_series = (
                common.to_numpy(dtype=float)
                @ np.array([quantities[s] for s in symbols])
                + cash
            )
            drawdown = metrics.max_drawdown(value_series)
        elif returns_df is not None:
            # Rebuild a value series from the returns: start at the
            # current total and walk the portfolio returns backwards —
            # simpler and equivalent for drawdown ratios: compound the
            # returns forward from 1.0 (cash fraction earns 0, already
            # inside the weights used for port_returns).
            growth = np.cumprod(1.0 + port_returns)
            value_series = np.concatenate([[1.0], growth])
            drawdown = metrics.max_drawdown(value_series)
        else:
            drawdown = 0.0
        return (float(var), float(drawdown))

    post = _compute(post_rows, post_cash)
    if post is None:
        return None
    pre = _compute(pre_rows, pre_cash)
    if pre is None:
        pre = post
    return (pre, post)


def evaluate_trade(portfolio: dict, trade: dict, policy, prices,
                   warnings: list | None = None,
                   sector_map: dict | None = None,
                   returns_df: pd.DataFrame | None = None) -> dict:
    """Evaluate one proposed trade against the hard rules.

    See the module docstring for the representations, the rule list
    and the fail-closed / skipped semantics of the VaR and drawdown
    rules. Returns a JSON-serialisable dict; mutates nothing.
    """
    if not isinstance(policy, Policy):
        policy = Policy(**dict(policy))
    soft_warnings = list(warnings or [])

    # --- prices: dict of latest closes, or a wide close-price frame --
    prices_df = prices if isinstance(prices, pd.DataFrame) else None
    latest: dict[str, float] = {}
    if prices_df is not None:
        for symbol in prices_df.columns:
            series = prices_df[symbol].dropna()
            if not series.empty:
                latest[str(symbol)] = float(series.iloc[-1])

    def price_of(symbol: str) -> float:
        if trade.get("price") is not None and symbol == trade["symbol"]:
            return float(trade["price"])
        if symbol in latest:
            return latest[symbol]
        if isinstance(prices, dict) and symbol in prices:
            return float(prices[symbol])
        raise ValueError("no price supplied for symbol %r" % (symbol,))

    sector_map = dict(sector_map or {})

    def sector_of(symbol: str, holding: dict | None = None) -> str | None:
        if holding is not None and holding.get("sector") is not None:
            return holding["sector"]
        return sector_map.get(symbol)

    # --- normalise the pre-trade portfolio ---------------------------
    pre_rows = []
    for holding in portfolio.get("holdings", []):
        row_symbol = holding["symbol"]
        normalised = dict(holding)
        normalised["sector"] = sector_of(row_symbol, holding)
        pre_rows.append(normalised)
    pre_rows = _holdings_values({"holdings": pre_rows}, price_of)
    pre_cash = float(portfolio.get("cash", 0.0))

    # --- the trade ----------------------------------------------------
    symbol = trade["symbol"]
    side = str(trade["side"]).upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("trade side must be BUY or SELL, got %r" % (trade["side"],))
    price = price_of(symbol)
    if trade.get("value") is not None:
        trade_value = float(trade["value"])
        quantity = trade_value / price if price else 0.0
    else:
        quantity = float(trade["quantity"])
        trade_value = quantity * price

    base = {
        "symbol": symbol,
        "side": side,
        "quantity": float(quantity),
        "price": float(price),
        "trade_value": float(trade_value),
        "warnings": soft_warnings,
    }

    def _finish(decision, reasons, rules, post_rows, post_cash, explanation):
        post_stocks, post_sectors, post_cash_fraction, post_total = (
            _exposure_maps(post_rows, post_cash)
        )
        result = dict(base)
        result.update({
            "decision": decision,
            "reasons": reasons,
            "rules": rules,
            "explanation": explanation,
            "post_trade": {
                "total_value": float(post_total),
                "cash": float(post_cash),
                "cash_fraction": float(post_cash_fraction),
                "exposures": {
                    "stocks": {k: float(v) for k, v in post_stocks.items()},
                    "sectors": {k: float(v) for k, v in post_sectors.items()},
                },
                "holdings": [
                    {"symbol": r["symbol"], "sector": r["sector"],
                     "quantity": float(r["quantity"]), "value": float(r["value"])}
                    for r in post_rows
                ],
            },
        })
        return result

    # --- 1. sufficiency (short-circuit) -------------------------------
    held_qty = sum(r["quantity"] for r in pre_rows if r["symbol"] == symbol)
    if side == "BUY":
        passed = trade_value <= pre_cash + _EPS
        check = _rule("insufficient_cash", None, pre_cash,
                      pre_cash - trade_value, trade_value, passed)
        if not passed:
            explanation = (
                "REJECTED: insufficient cash — the trade value %s exceeds "
                "the cash available %s." % (_fmt(trade_value), _fmt(pre_cash))
            )
            return _finish("REJECTED", ["INSUFFICIENT_CASH"], [check],
                           pre_rows, pre_cash, explanation)
    else:
        passed = quantity <= held_qty + _EPS
        check = _rule("insufficient_shares", symbol, held_qty,
                      held_qty - quantity, quantity, passed)
        if not passed:
            explanation = (
                "REJECTED: insufficient shares — the trade quantity %s "
                "exceeds the quantity held %s."
                % (_fmt(quantity), _fmt(held_qty))
            )
            return _finish("REJECTED", ["INSUFFICIENT_SHARES"], [check],
                           pre_rows, pre_cash, explanation)

    # --- post-trade portfolio -----------------------------------------
    post_rows = [dict(r) for r in pre_rows]
    post_cash = pre_cash
    signed_qty = quantity if side == "BUY" else -quantity
    signed_value = trade_value if side == "BUY" else -trade_value
    existing = next((r for r in post_rows if r["symbol"] == symbol), None)
    if existing is None:
        post_rows.append({
            "symbol": symbol,
            "sector": sector_of(symbol),
            "quantity": float(signed_qty),
            "value": float(signed_value),
        })
    else:
        existing["quantity"] = float(existing["quantity"] + signed_qty)
        existing["value"] = float(existing["value"] + signed_value)
    if side == "BUY":
        post_cash = pre_cash - trade_value
    else:
        post_cash = pre_cash + trade_value
    # Drop flat positions so exposure rules only cover real holdings.
    post_rows = [r for r in post_rows if abs(r["quantity"]) > 1e-12]

    pre_stocks, pre_sectors, pre_cash_fraction, _ = _exposure_maps(pre_rows, pre_cash)
    post_stocks, post_sectors, post_cash_fraction, _ = _exposure_maps(post_rows, post_cash)

    rules: list[dict] = [check]
    reasons: list[str] = []

    # --- 2. max single-stock exposure (per symbol held post-trade) ----
    for sym in sorted(post_stocks):
        post = post_stocks[sym]
        passed = post <= policy.max_stock_exposure + _EPS
        rules.append(_rule("max_stock_exposure", sym,
                           pre_stocks.get(sym, 0.0), post,
                           policy.max_stock_exposure, passed))
        if not passed:
            reasons.append("MAX_STOCK_EXPOSURE")

    # --- 3. max sector exposure (per sector held post-trade) ----------
    for sector in sorted(post_sectors):
        post = post_sectors[sector]
        passed = post <= policy.max_sector_exposure + _EPS
        rules.append(_rule("max_sector_exposure", sector,
                           pre_sectors.get(sector, 0.0), post,
                           policy.max_sector_exposure, passed))
        if not passed:
            reasons.append("MAX_SECTOR_EXPOSURE")

    # --- 4. min cash (boundary passes: post >= limit) ------------------
    passed = post_cash_fraction >= policy.min_cash - _EPS
    rules.append(_rule("min_cash", None, pre_cash_fraction,
                       post_cash_fraction, policy.min_cash, passed))
    if not passed:
        reasons.append("MIN_CASH")

    # --- 5. VaR / drawdown on the post-trade portfolio -----------------
    history = _history_metrics(pre_rows, post_rows, pre_cash, post_cash,
                               prices_df, returns_df)
    for rule_name, limit, idx in (
        ("max_var_95", policy.max_var_95, 0),
        ("max_drawdown", policy.max_drawdown, 1),
    ):
        if limit is None:
            rules.append(_rule(rule_name, None, None, None, None, True,
                               status="skipped"))
            continue
        if history is None:
            rules.append(_rule(rule_name, None, None, None, limit, False,
                               status="not_evaluated"))
            reasons.append(rule_name.upper() + "_NOT_EVALUATED")
            continue
        (pre_pair, post_pair) = history
        post_value = post_pair[idx]
        passed = post_value <= limit + _EPS
        rules.append(_rule(rule_name, None, pre_pair[idx], post_value,
                           limit, passed))
        if not passed:
            reasons.append(rule_name.upper())

    decision = "REJECTED" if reasons else "APPROVED"

    # --- explanation, built only from computed values -------------------
    failed = [r for r in rules if r["passed"] is False]
    if decision == "APPROVED":
        explanation = (
            "APPROVED: the %s of %s at price %s (trade value %s) passes "
            "every hard rule; post-trade cash fraction is %s."
            % (side, symbol, _fmt(price), _fmt(trade_value),
               _fmt(post_cash_fraction))
        )
    else:
        parts = []
        for r in failed:
            if r["status"] == "not_evaluated":
                parts.append(
                    "%s could not be evaluated from the supplied history "
                    "and fails closed (limit %s)"
                    % (r["rule"], _fmt(r["limit"]))
                )
            elif r["rule"] in ("max_stock_exposure", "max_sector_exposure"):
                parts.append(
                    "%s for %s rises from %s to %s, exceeding the limit "
                    "%s by %s"
                    % (r["rule"], r["subject"], _fmt(r["current_value"]),
                       _fmt(r["post_trade_value"]), _fmt(r["limit"]),
                       _fmt(r["excess"]))
                )
            elif r["rule"] == "min_cash":
                parts.append(
                    "min_cash falls from %s to %s, below the limit %s by %s"
                    % (_fmt(r["current_value"]), _fmt(r["post_trade_value"]),
                       _fmt(r["limit"]), _fmt(r["excess"]))
                )
            else:
                parts.append(
                    "%s rises from %s to %s, exceeding the limit %s by %s"
                    % (r["rule"], _fmt(r["current_value"]),
                       _fmt(r["post_trade_value"]), _fmt(r["limit"]),
                       _fmt(r["excess"]))
                )
        explanation = "REJECTED: " + "; ".join(parts) + "."

    return _finish(decision, reasons, rules, post_rows, post_cash, explanation)
