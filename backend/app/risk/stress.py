"""Portfolio stress testing (Stage 9).

A **deterministic scenario-analysis engine** — not a forecasting
model. It answers one question: "if prices fell by these explicitly
stated amounts, what would this portfolio be worth?" Every scenario
is a hypothetical assumption chosen by the user (or predefined in the
catalogue); nothing here is a prediction of future market
performance, and results are never read by the policy engine and
never influence a trade decision.

Combination rule (documented in the README and pinned by tests):
shocks combine **sequentially and multiplicatively**, never additively:

    stressed value = current value
                     x (1 - market shock)
                     x (1 - sector shock)
                     x (1 - stock shock)

so 100,000 with a -10% market shock and an additional -5% sector
shock becomes 100,000 x 0.90 x 0.95 = 85,500 — a 14.5% decline, not
15%. Each holding receives the market shock at most once, its own
sector's shock at most once, and its own stock shock at most once
(no double counting).

Valuation: positions are valued by the existing Stage 3 machinery
(:func:`app.risk.portfolio.portfolio_risk_report_from_db` — quantity
x latest stored close). This module deliberately does not implement
a second valuation. Cash is **not** shocked (stated assumption).

Metrics honesty: post-shock exposures are pure arithmetic on the
stressed values, so they are recomputed. VaR, CVaR and max drawdown
are properties of a historical return series; an instantaneous
hypothetical price shock does not create a new history, so they are
returned as ``None`` with a ``not_recalculated`` note rather than
invented numbers.

Historical scenarios: there is no KSE-100 index series in this
system (none was ever supplied), so no market-wide historical event
is claimed. The historical scenarios replay one held stock's own
worst observed peak-to-trough decline (computed from its stored
prices with the Stage 3 :func:`app.risk.metrics.max_drawdown`) as a
shock on that holding, and are labelled exactly that — an observed
individual-stock decline, not a market-wide crash.

This module performs **no database writes**: scenarios are computed
on read and discarded. There is deliberately no scenario-history
persistence (that would need a justified schema change).
"""
import datetime
import re

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Holding, Price
from app.risk import metrics
from app.risk.portfolio import portfolio_risk_report_from_db

MAX_SHOCK = 0.95  # a single shock component may not exceed a 95% fall

MARKET_SHOCKS = (0.05, 0.10, 0.15, 0.20)
SECTOR_SHOCKS = (0.10, 0.15, 0.20)
STOCK_SHOCKS = (0.10, 0.20, 0.30, 0.40, 0.50)

UNKNOWN_SECTOR = "Unknown"

NOT_RECALCULATED_NOTE = (
    "Not recalculated: VaR, CVaR and max drawdown describe a "
    "historical return series. An instantaneous hypothetical price "
    "shock does not create a new history, so no post-shock value is "
    "invented for them. Post-shock exposures ARE recomputed, because "
    "they are pure arithmetic on the stressed values."
)


# ---------------------------------------------------------------------------
# Pure scenario engine (no database) — unit-tested with hand-computed cases
# ---------------------------------------------------------------------------

def validate_shock(value, name="shock"):
    """A shock component is a decline size: a fraction in [0, 0.95]."""
    value = float(value)
    if not np.isfinite(value) or value < 0.0 or value > MAX_SHOCK:
        raise ValueError(
            "%s must be a fraction between 0 and %.2f (got %r)"
            % (name, MAX_SHOCK, value)
        )
    return value


def stress_portfolio(positions, cash, *, scenario_id, name, scenario_type,
                     assumptions, market_shock=0.0, sector_shocks=None,
                     stock_shocks=None):
    """Apply shocks to valued positions and return the full result.

    ``positions`` is an iterable of dicts with ``symbol``, ``sector``
    (may be None -> grouped as "Unknown"), ``quantity``, ``last_close``
    and ``value`` (current market value in PKR, from the caller's
    valuation). ``cash`` is unshocked. All shock sizes are validated
    decline fractions. The result follows the Stage 9 output contract
    (see module docstring and README): amounts in PKR, ratios as
    fractions.
    """
    market_shock = validate_shock(market_shock, "market shock")
    sector_shocks = {
        str(k): validate_shock(v, "sector shock for %s" % k)
        for k, v in (sector_shocks or {}).items()
    }
    stock_shocks = {
        str(k).upper(): validate_shock(v, "stock shock for %s" % k)
        for k, v in (stock_shocks or {}).items()
    }
    cash = float(cash)
    if cash < 0:
        raise ValueError("cash must not be negative")

    holdings = []
    for p in positions:
        value = float(p["value"])
        quantity = float(p["quantity"])
        if value < 0 or quantity < 0:
            raise ValueError(
                "holding values and quantities must not be negative "
                "(symbol %r)" % (p.get("symbol"),)
            )
        sector = p.get("sector") or UNKNOWN_SECTOR
        s_sector = sector_shocks.get(sector, 0.0)
        s_stock = stock_shocks.get(str(p["symbol"]).upper(), 0.0)
        factor = (1.0 - market_shock) * (1.0 - s_sector) * (1.0 - s_stock)
        stressed = value * factor
        holdings.append({
            "symbol": p["symbol"],
            "sector": sector,
            "quantity": quantity,
            "last_close": float(p["last_close"]),
            "value_before": value,
            "value_after": float(stressed),
            "loss": float(value - stressed),
            "loss_fraction": float(1.0 - factor),
            "shocks_applied": {
                "market": market_shock,
                "sector": s_sector,
                "stock": s_stock,
            },
        })

    total_before = cash + sum(h["value_before"] for h in holdings)
    total_after = cash + sum(h["value_after"] for h in holdings)
    total_loss = total_before - total_after

    for h in holdings:
        h["weight_before"] = (
            h["value_before"] / total_before if total_before > 0 else 0.0
        )
        h["weight_after"] = (
            h["value_after"] / total_after if total_after > 0 else 0.0
        )

    sector_rows = {}
    for h in holdings:
        row = sector_rows.setdefault(h["sector"], {
            "sector": h["sector"], "value_before": 0.0,
            "value_after": 0.0, "loss": 0.0,
        })
        row["value_before"] += h["value_before"]
        row["value_after"] += h["value_after"]
        row["loss"] += h["loss"]
    sectors = []
    for row in sector_rows.values():
        row["contribution_fraction"] = (
            row["loss"] / total_loss if total_loss > 0 else 0.0
        )
        row["exposure_before"] = (
            row["value_before"] / total_before if total_before > 0 else 0.0
        )
        row["exposure_after"] = (
            row["value_after"] / total_after if total_after > 0 else 0.0
        )
        sectors.append(row)
    sectors.sort(key=lambda r: r["sector"])

    worst = None
    if holdings:
        w = max(holdings, key=lambda h: h["loss"])
        worst = {"symbol": w["symbol"], "sector": w["sector"],
                 "loss": w["loss"], "loss_fraction": w["loss_fraction"]}
    largest_sector = None
    if sectors:
        s = max(sectors, key=lambda r: r["loss"])
        largest_sector = {
            "sector": s["sector"], "loss": s["loss"],
            "contribution_fraction": s["contribution_fraction"],
        }

    return {
        "scenario_id": scenario_id,
        "name": name,
        "type": scenario_type,
        "assumptions": list(assumptions),
        "parameters": {
            "market_shock": market_shock,
            "sector_shocks": sector_shocks,
            "stock_shocks": stock_shocks,
        },
        "portfolio_value_before": float(total_before),
        "portfolio_value_after": float(total_after),
        "loss": float(total_loss),
        "loss_fraction": (
            float(total_loss / total_before) if total_before > 0 else 0.0
        ),
        "cash": cash,
        "holdings": holdings,
        "sectors": sectors,
        "exposures_after": {
            "stocks": {
                h["symbol"]: h["weight_after"] for h in holdings
            },
            "sectors": {s["sector"]: s["exposure_after"] for s in sectors},
            "cash": (cash / total_after if total_after > 0 else 0.0),
        },
        "worst_holding": worst,
        "largest_sector_contribution": largest_sector,
        "metrics_not_recalculated": {
            "var_95": None,
            "cvar_95": None,
            "max_drawdown": None,
            "note": NOT_RECALCULATED_NOTE,
        },
        "calculated_at": datetime.datetime.now(
            datetime.timezone.utc
        ).isoformat(),
    }


def worst_drawdown_window(dates, values):
    """(fraction, peak_date, trough_date) of the worst peak-to-trough fall.

    The fraction is the Stage 3 :func:`app.risk.metrics.max_drawdown`
    of the series; the dates locate that same window (the trough is
    the point of maximum drawdown, the peak the highest value at or
    before it). Dates are returned as strings (or None).
    """
    values = np.asarray(values, dtype=float)
    fraction = metrics.max_drawdown(values)
    if values.size < 2 or fraction <= 0:
        return 0.0, None, None
    running_max = np.maximum.accumulate(values)
    with np.errstate(divide="ignore", invalid="ignore"):
        drawdowns = np.where(
            running_max > 0, 1.0 - values / running_max, 0.0
        )
    trough_idx = int(np.argmax(drawdowns))
    peak_idx = int(np.argmax(values[: trough_idx + 1]))
    return (
        float(fraction),
        str(dates[peak_idx]) if dates is not None else None,
        str(dates[trough_idx]) if dates is not None else None,
    )


# ---------------------------------------------------------------------------
# DB-backed layer — valuation always via the Stage 3 report machinery
# ---------------------------------------------------------------------------

def load_portfolio_state(session: Session, portfolio):
    """(report, positions, cash) for the portfolio, valued as Stage 3.

    Raises ValueError (from the valuation layer) when a held symbol
    has no prices — the API maps that to a 422 ``missing_price_data``.
    """
    holding_rows = session.execute(
        select(Holding)
        .where(Holding.portfolio_id == portfolio.id)
        .order_by(Holding.symbol)
    ).scalars().all()
    for h in holding_rows:
        has_price = session.execute(
            select(Price.symbol).where(Price.symbol == h.symbol).limit(1)
        ).first()
        if has_price is None:
            raise ValueError("no prices for symbol %r" % (h.symbol,))
    report = portfolio_risk_report_from_db(
        session,
        [{"symbol": h.symbol, "quantity": float(h.quantity)}
         for h in holding_rows],
        float(portfolio.cash),
    )
    positions = [
        {
            "symbol": p["symbol"],
            "sector": p["sector"],
            "quantity": p["quantity"],
            "last_close": p["last_close"],
            "value": p["value"],
        }
        for p in report["holdings"]
    ]
    return report, positions, float(portfolio.cash)


def historical_drawdowns(session: Session, symbols):
    """{symbol: {max_drawdown, peak_date, trough_date, observations}}.

    Computed from each symbol's own stored close series. A symbol
    with no prices maps to None (callers surface that honestly).
    """
    out = {}
    for symbol in symbols:
        rows = session.execute(
            select(Price.date, Price.close)
            .where(Price.symbol == symbol)
            .order_by(Price.date)
        ).all()
        if not rows:
            out[symbol] = None
            continue
        dates = [str(r[0]) for r in rows]
        closes = [float(r[1]) for r in rows]
        fraction, peak, trough = worst_drawdown_window(dates, closes)
        out[symbol] = {
            "max_drawdown": fraction,
            "peak_date": peak,
            "trough_date": trough,
            "observations": len(rows),
        }
    return out


def _pct(fraction):
    return "%g%%" % (fraction * 100.0)


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def scenario_catalogue(positions, drawdowns):
    """The predefined scenario catalogue for the current holdings.

    Each entry: {scenario_id, name, type, assumptions, parameters}.
    Sector and stock scenarios exist only for sectors / symbols
    actually held — nothing is invented for holdings that don't
    exist.
    """
    catalogue = []
    for shock in MARKET_SHOCKS:
        catalogue.append({
            "scenario_id": "market_%d" % int(round(shock * 100)),
            "name": "Market-wide uniform shock -%s" % _pct(shock),
            "type": "market",
            "assumptions": [
                "Every holding falls by %s (uniform shock applied "
                "equally to all stocks)." % _pct(shock),
                "Cash is not shocked.",
                "This is a hypothetical scenario, not a prediction; "
                "it does not claim every stock moves exactly with "
                "any index.",
            ],
            "parameters": {"market_shock": shock,
                           "sector_shocks": {}, "stock_shocks": {}},
        })
    sectors = sorted({p["sector"] or UNKNOWN_SECTOR for p in positions})
    for sector in sectors:
        for shock in SECTOR_SHOCKS:
            catalogue.append({
                "scenario_id": "sector_%s_%d" % (
                    _slug(sector), int(round(shock * 100))),
                "name": "%s sector shock -%s" % (sector, _pct(shock)),
                "type": "sector",
                "assumptions": [
                    "Only holdings in the %s sector fall, by %s."
                    % (sector, _pct(shock)),
                    "All other holdings and cash are unchanged.",
                ],
                "parameters": {"market_shock": 0.0,
                               "sector_shocks": {sector: shock},
                               "stock_shocks": {}},
            })
    for p in sorted(positions, key=lambda x: x["symbol"]):
        for shock in STOCK_SHOCKS:
            catalogue.append({
                "scenario_id": "stock_%s_%d" % (
                    p["symbol"], int(round(shock * 100))),
                "name": "%s single-stock shock -%s"
                        % (p["symbol"], _pct(shock)),
                "type": "stock",
                "assumptions": [
                    "Only %s falls, by %s." % (p["symbol"], _pct(shock)),
                    "All other holdings and cash are unchanged.",
                ],
                "parameters": {"market_shock": 0.0, "sector_shocks": {},
                               "stock_shocks": {p["symbol"]: shock}},
            })
    catalogue.append({
        "scenario_id": "combined_a",
        "name": "Combined A: market -10%, Banking -5% extra, "
                "Cement -10% extra",
        "type": "combined",
        "assumptions": [
            "Market-wide -10% on every holding.",
            "Banking holdings fall an additional -5% and Cement "
            "holdings an additional -10%, applied multiplicatively "
            "after the market shock (e.g. a Cement holding: "
            "x0.90 x0.90).",
            "Cash is not shocked.",
        ],
        "parameters": {"market_shock": 0.10,
                       "sector_shocks": {"Banking": 0.05, "Cement": 0.10},
                       "stock_shocks": {}},
    })
    if positions:
        largest = max(positions, key=lambda p: p["value"])
        catalogue.append({
            "scenario_id": "combined_b",
            "name": "Combined B: market -15%%, Oil & Gas -10%% extra, "
                    "%s -15%% extra" % largest["symbol"],
            "type": "combined",
            "assumptions": [
                "Market-wide -15% on every holding.",
                "Oil & Gas holdings fall an additional -10%, applied "
                "multiplicatively after the market shock.",
                "%s (the largest holding) falls an additional -15%%, "
                "applied multiplicatively after the market and sector "
                "shocks." % largest["symbol"],
                "Cash is not shocked.",
            ],
            "parameters": {
                "market_shock": 0.15,
                "sector_shocks": {"Oil & Gas": 0.10},
                "stock_shocks": {largest["symbol"]: 0.15},
            },
        })
    for p in sorted(positions, key=lambda x: x["symbol"]):
        dd = drawdowns.get(p["symbol"])
        if dd is None:
            continue
        catalogue.append({
            "scenario_id": "historical_%s" % p["symbol"],
            "name": "Historical: %s worst observed decline -%s"
                    % (p["symbol"], _pct(dd["max_drawdown"])),
            "type": "historical_stock",
            "assumptions": [
                "%s fell %s from peak (%s) to trough (%s) in its own "
                "stored price history; that observed decline is "
                "replayed as a shock on the current holding."
                % (p["symbol"], _pct(dd["max_drawdown"]),
                   dd["peak_date"], dd["trough_date"]),
                "This is an observed individual-stock historical "
                "decline, NOT a market-wide event; no KSE-100 index "
                "history exists in this system and none is claimed.",
                "All other holdings and cash are unchanged.",
            ],
            "parameters": {"market_shock": 0.0, "sector_shocks": {},
                           "stock_shocks": {p["symbol"]:
                                            dd["max_drawdown"]}},
        })
    return catalogue


def run_parameters(positions, cash, *, scenario_id, name, scenario_type,
                   assumptions, parameters):
    """Run one parameterised scenario through the pure engine."""
    return stress_portfolio(
        positions, cash,
        scenario_id=scenario_id, name=name, scenario_type=scenario_type,
        assumptions=assumptions,
        market_shock=parameters.get("market_shock", 0.0),
        sector_shocks=parameters.get("sector_shocks") or {},
        stock_shocks=parameters.get("stock_shocks") or {},
    )
