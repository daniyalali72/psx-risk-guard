"""Stage 3 tests (roadmap section 8) — hand-computed cases.

Conventions under test (app.risk.metrics module docstring): VaR, CVaR
and drawdown are positive loss fractions; the VaR quantile uses NumPy's
default linear interpolation; covariance matrices are daily and
annualisation (x sqrt(252)) happens only in annualized_vol /
portfolio_vol. All data here is synthetic and hand-checkable — no real
market data is asserted as an expectation.
"""
import json
import math

import numpy as np
import pandas as pd
import pytest

from app.risk.metrics import (
    annualized_vol,
    beta,
    covariance_matrix,
    daily_returns,
    exposures,
    historical_cvar,
    historical_var,
    max_drawdown,
    portfolio_vol,
    risk_contribution,
    risk_score,
)
from app.risk.portfolio import portfolio_risk_report

SQRT252 = math.sqrt(252)


# --- daily_returns / returns example -----------------------------------

def test_daily_returns_hand_computed():
    # Roadmap: prices 100, 110, 99 -> returns +0.10 and -0.10.
    result = daily_returns([100, 110, 99])
    assert list(result) == pytest.approx([0.10, -0.10])


# --- max_drawdown -------------------------------------------------------

def test_max_drawdown_hand_computed():
    # Roadmap: 100, 120, 90, 110; running max 120, trough 90 -> 0.25.
    assert max_drawdown([100, 120, 90, 110]) == pytest.approx(0.25)


def test_max_drawdown_never_falls_is_zero():
    assert max_drawdown([100, 110, 120]) == 0.0
    assert max_drawdown([100]) == 0.0
    assert max_drawdown([]) == 0.0


# --- historical VaR / CVaR ----------------------------------------------

def test_historical_var_documented_quantile_convention():
    # Roadmap case: 100 returns, -0.05 once and 0.01 ninety-nine times.
    # Hand computation under the fixed convention (NumPy linear
    # interpolation): sorted sample is [-0.05, 0.01, ..., 0.01]; the
    # 5% quantile sits at position 0.05 * (100 - 1) = 4.95, between the
    # 5th and 6th sorted values, both 0.01, so quantile = 0.01 and
    # VaR95 = -0.01 (negative: the 5% quantile is a gain here).
    rets = [-0.05] + [0.01] * 99
    var = historical_var(rets, level=0.95)
    assert var == pytest.approx(-0.01)
    # CVaR: returns at or beyond the threshold are ALL 100 returns
    # (every return <= 0.01), mean = (-0.05 + 99*0.01)/100 = 0.0094,
    # so CVaR95 = -0.0094, and CVaR >= VaR as it must be.
    cvar = historical_cvar(rets, level=0.95)
    assert cvar == pytest.approx(-0.0094)
    assert cvar >= var


def test_historical_var_and_cvar_on_a_loss_tail():
    # 20 returns: one -0.20, rest 0.00. 5% quantile position
    # 0.05 * 19 = 0.95 -> between -0.20 and 0.00: -0.20 + 0.95*0.20
    # = -0.01, so VaR95 = 0.01. Tail (<= -0.01) is just [-0.20],
    # so CVaR95 = 0.20 >= VaR.
    rets = [-0.20] + [0.0] * 19
    assert historical_var(rets, level=0.95) == pytest.approx(0.01)
    assert historical_cvar(rets, level=0.95) == pytest.approx(0.20)


# --- volatility / covariance / portfolio vol ----------------------------

def test_annualized_vol_definition():
    rets = [0.01, -0.02, 0.03, -0.01, 0.0]
    expected = float(np.std(rets, ddof=1)) * SQRT252
    assert annualized_vol(rets) == pytest.approx(expected)


def test_covariance_matrix_is_daily_sample_covariance():
    df = pd.DataFrame({"A": [0.01, -0.01, 0.02], "B": [0.02, 0.0, -0.01]})
    cov = covariance_matrix(df)
    # Daily covariance — NOT annualised (no x252 anywhere).
    assert cov.loc["A", "A"] == pytest.approx(float(np.var([0.01, -0.01, 0.02], ddof=1)))
    assert cov.loc["A", "B"] == pytest.approx(
        float(np.cov([0.01, -0.01, 0.02], [0.02, 0.0, -0.01], ddof=1)[0, 1])
    )


def _two_asset_daily_cov(corr: float) -> np.ndarray:
    """Daily cov for two assets each with ANNUALISED vol 0.2."""
    daily_var = (0.2 / SQRT252) ** 2
    return np.array([[daily_var, corr * daily_var],
                     [corr * daily_var, daily_var]])


def test_portfolio_vol_correlation_one():
    # Roadmap: weights 0.5/0.5, vols 0.2/0.2, corr 1.0 -> vol 0.2.
    assert portfolio_vol([0.5, 0.5], _two_asset_daily_cov(1.0)) == pytest.approx(0.2)


def test_portfolio_vol_correlation_zero():
    # Roadmap: corr 0 -> approx 0.1414.
    assert portfolio_vol([0.5, 0.5], _two_asset_daily_cov(0.0)) == pytest.approx(
        0.1414, abs=1e-4
    )


def test_portfolio_vol_single_asset_matches_annualized_vol():
    rets = [0.01, -0.02, 0.03, -0.01, 0.0, 0.02]
    cov = covariance_matrix(pd.DataFrame({"A": rets}))
    assert portfolio_vol([1.0], cov) == pytest.approx(annualized_vol(rets))


def test_risk_contribution_sums_to_one_and_splits_evenly():
    cov = np.array([[0.04, 0.0], [0.0, 0.04]])
    contrib = risk_contribution([0.5, 0.5], cov)
    assert list(contrib) == pytest.approx([0.5, 0.5])
    assert float(np.sum(contrib)) == pytest.approx(1.0)


# --- beta -----------------------------------------------------------------

def test_beta_hand_case_stock_is_twice_index():
    index = [0.01, -0.02, 0.03, -0.005, 0.015]
    stock = [2 * r for r in index]
    assert beta(stock, index) == pytest.approx(2.0)


def test_beta_of_index_against_itself_is_one():
    index = [0.01, -0.02, 0.03, -0.005, 0.015]
    assert beta(index, index) == pytest.approx(1.0)


# --- exposures --------------------------------------------------------------

def test_exposures_hand_case_fractions_sum_to_one():
    portfolio = {
        "cash": 200_000.0,
        "holdings": [
            {"symbol": "AAA", "sector": "Banking", "value": 300_000.0},
            {"symbol": "BBB", "sector": "Cement", "value": 500_000.0},
        ],
    }
    exp = exposures(portfolio)
    assert exp["total_value"] == pytest.approx(1_000_000.0)
    assert exp["stocks"] == pytest.approx({"AAA": 0.30, "BBB": 0.50})
    assert exp["sectors"] == pytest.approx({"Banking": 0.30, "Cement": 0.50})
    assert exp["cash"] == pytest.approx(0.20)
    assert sum(exp["stocks"].values()) + exp["cash"] == pytest.approx(1.0)


def test_exposures_from_quantity_and_price():
    portfolio = {
        "cash": 0.0,
        "holdings": [
            {"symbol": "AAA", "sector": "Banking", "quantity": 10, "price": 100.0},
        ],
    }
    exp = exposures(portfolio)
    assert exp["stocks"]["AAA"] == pytest.approx(1.0)
    assert exp["cash"] == pytest.approx(0.0)


# --- risk_score ---------------------------------------------------------------

def test_risk_score_bounds():
    assert risk_score(0.0, 0.0, 0.0, 0.0) == pytest.approx(0.0)
    assert risk_score(1.0, 1.0, 1.0, 1.0) == pytest.approx(100.0)
    mid = risk_score(0.25, 0.30, 0.05, 0.25)
    assert 0.0 < mid < 100.0


def test_risk_score_monotonic_concentrated_volatile_scores_higher():
    calm_diversified = risk_score(
        concentration_hhi=0.10, annualized_vol_value=0.15,
        var_95=0.02, max_drawdown_value=0.10,
    )
    risky_concentrated = risk_score(
        concentration_hhi=0.90, annualized_vol_value=0.55,
        var_95=0.09, max_drawdown_value=0.45,
    )
    assert risky_concentrated > calm_diversified


# --- portfolio_risk_report -----------------------------------------------------

def _synthetic_prices() -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=5, freq="D").strftime("%Y-%m-%d")
    return pd.DataFrame(
        {
            "AAA": [100.0, 110.0, 99.0, 108.9, 108.9],
            "BBB": [50.0, 50.0, 50.0, 50.0, 50.0],
        },
        index=list(dates),
    )


def test_portfolio_risk_report_json_serialisable_and_consistent():
    prices = _synthetic_prices()
    holdings = [
        {"symbol": "AAA", "quantity": 1000},   # value at last close 108.9 -> 108,900
        {"symbol": "BBB", "quantity": 2000},   # 2000 * 50 -> 100,000
    ]
    report = portfolio_risk_report(
        holdings, cash=41_100.0, prices_df=prices,
        sector_map={"AAA": "Banking", "BBB": "Cement"},
    )
    # Total = 108,900 + 100,000 + 41,100 = 250,000 by construction.
    assert report["total_value"] == pytest.approx(250_000.0)
    assert report["cash_fraction"] == pytest.approx(41_100.0 / 250_000.0)
    assert report["exposures"]["stocks"]["AAA"] == pytest.approx(108_900.0 / 250_000.0)
    assert sum(report["exposures"]["stocks"].values()) + report["cash_fraction"] == pytest.approx(1.0)
    assert report["hhi"] == pytest.approx(
        (108_900.0 / 250_000.0) ** 2 + (100_000.0 / 250_000.0) ** 2
    )
    # BBB never moves, AAA ends where it dipped: drawdown from the
    # reconstructed value series is a real, positive fraction here.
    assert report["max_drawdown"] > 0.0
    assert 0.0 <= report["risk_score"] <= 100.0
    assert report["beta_vs_kse100"] is None
    assert float(sum(report["risk_contributions"].values())) == pytest.approx(1.0)
    json.dumps(report)  # must not raise


def test_portfolio_risk_report_value_based_holdings():
    prices = _synthetic_prices()
    report = portfolio_risk_report(
        [{"symbol": "AAA", "value": 108_900.0}],
        cash=0.0, prices_df=prices, sector_map={"AAA": "Banking"},
    )
    assert report["total_value"] == pytest.approx(108_900.0)
    assert report["holdings"][0]["quantity"] == pytest.approx(1000.0)
    json.dumps(report)
