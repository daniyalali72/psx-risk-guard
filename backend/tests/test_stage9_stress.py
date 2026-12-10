"""Stage 9 tests: the portfolio stress-testing engine.

Two layers:
- Pure-engine tests over :func:`app.risk.stress.stress_portfolio`
  with hand-computed arithmetic (including the spec's worked
  example: 100,000 x 0.90 x 0.95 = 85,500, a 14.5% decline).
- API tests over a temporary file database using the Stage 5 fixture
  pattern (four symbols at a constant close of 100, demo portfolio
  OGDC 250k / PPL 200k / MEBL 200k / LUCK 150k, cash 200k, total
  PKR 1,000,000).

Stress testing is read-only: one test proves running scenarios
creates no trades or decisions and changes no holdings.
"""
import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import (
    Base, Decision, DailyReturn, Holding, Portfolio, Price, Stock, Trade,
)
from app.main import create_app
from app.policy.decisions import create_policy
from app.policy.schema import Policy
from app.risk.stress import stress_portfolio, worst_drawdown_window

SECTORS = {
    "OGDC": "Oil & Gas",
    "PPL": "Oil & Gas",
    "MEBL": "Banking",
    "LUCK": "Cement",
}
CLOSE = 100.0
DAYS = 40
START = datetime.date(2024, 1, 1)
POSITIONS_QTY = {"OGDC": 2_500.0, "PPL": 2_000.0,
                 "MEBL": 2_000.0, "LUCK": 1_500.0}


def _pos(symbol, sector, value, quantity=1.0, close=100.0):
    return {"symbol": symbol, "sector": sector, "quantity": quantity,
            "last_close": close, "value": value}


# ---------------------------------------------------------------------------
# Pure engine — hand-computed arithmetic
# ---------------------------------------------------------------------------

def test_uniform_market_shock_hand_computed():
    positions = [_pos("AAA", "Banking", 300_000.0),
                 _pos("BBB", "Cement", 100_000.0)]
    result = stress_portfolio(
        positions, 100_000.0, scenario_id="t", name="t",
        scenario_type="market", assumptions=[], market_shock=0.20)
    # Holdings 400,000 -> 320,000; cash 100,000 unshocked.
    assert result["portfolio_value_before"] == 500_000.0
    assert result["portfolio_value_after"] == 420_000.0
    assert result["loss"] == 80_000.0
    assert result["loss_fraction"] == pytest.approx(0.16)
    assert result["cash"] == 100_000.0
    by_symbol = {h["symbol"]: h for h in result["holdings"]}
    assert by_symbol["AAA"]["value_after"] == 240_000.0
    assert by_symbol["AAA"]["loss"] == 60_000.0
    assert by_symbol["BBB"]["loss_fraction"] == pytest.approx(0.20)


def test_sector_shock_only_hits_that_sector_and_contribution():
    positions = [_pos("AAA", "Banking", 200_000.0),
                 _pos("BBB", "Cement", 200_000.0)]
    result = stress_portfolio(
        positions, 0.0, scenario_id="t", name="t",
        scenario_type="sector", assumptions=[],
        sector_shocks={"Banking": 0.10})
    assert result["loss"] == 20_000.0
    sectors = {s["sector"]: s for s in result["sectors"]}
    assert sectors["Banking"]["loss"] == 20_000.0
    assert sectors["Banking"]["contribution_fraction"] == 1.0
    assert sectors["Cement"]["loss"] == 0.0
    assert sectors["Cement"]["value_after"] == 200_000.0
    assert result["largest_sector_contribution"]["sector"] == "Banking"


def test_stock_shock_only_that_holding():
    positions = [_pos("AAA", "Banking", 250_000.0),
                 _pos("BBB", "Banking", 250_000.0)]
    result = stress_portfolio(
        positions, 0.0, scenario_id="t", name="t",
        scenario_type="stock", assumptions=[],
        stock_shocks={"AAA": 0.50})
    assert result["loss"] == 125_000.0
    assert result["worst_holding"]["symbol"] == "AAA"
    by_symbol = {h["symbol"]: h for h in result["holdings"]}
    assert by_symbol["BBB"]["value_after"] == 250_000.0


def test_combined_shocks_are_multiplicative_not_additive():
    # The spec's worked example: 100,000 x 0.90 x 0.95 = 85,500.
    positions = [_pos("AAA", "Banking", 100_000.0)]
    result = stress_portfolio(
        positions, 0.0, scenario_id="t", name="t",
        scenario_type="combined", assumptions=[],
        market_shock=0.10, sector_shocks={"Banking": 0.05})
    assert result["portfolio_value_after"] == pytest.approx(85_500.0)
    assert result["loss"] == pytest.approx(14_500.0)
    assert result["loss_fraction"] == pytest.approx(0.145)


def test_combined_triple_shock_applies_each_once():
    positions = [_pos("AAA", "Banking", 100_000.0)]
    result = stress_portfolio(
        positions, 0.0, scenario_id="t", name="t",
        scenario_type="combined", assumptions=[],
        market_shock=0.10, sector_shocks={"Banking": 0.10},
        stock_shocks={"AAA": 0.10})
    # 100,000 x 0.9 x 0.9 x 0.9 = 72,900.
    assert result["portfolio_value_after"] == pytest.approx(72_900.0)
    applied = result["holdings"][0]["shocks_applied"]
    assert applied == {"market": 0.10, "sector": 0.10, "stock": 0.10}


def test_zero_value_portfolio_no_division_by_zero():
    result = stress_portfolio(
        [_pos("AAA", "Banking", 0.0, quantity=0.0)], 0.0,
        scenario_id="t", name="t", scenario_type="market",
        assumptions=[], market_shock=0.20)
    assert result["portfolio_value_before"] == 0.0
    assert result["loss"] == 0.0
    assert result["loss_fraction"] == 0.0


def test_empty_positions_zero_loss():
    result = stress_portfolio(
        [], 50_000.0, scenario_id="t", name="t",
        scenario_type="market", assumptions=[], market_shock=0.20)
    assert result["portfolio_value_before"] == 50_000.0
    assert result["portfolio_value_after"] == 50_000.0
    assert result["loss"] == 0.0
    assert result["worst_holding"] is None


def test_missing_sector_grouped_as_unknown():
    result = stress_portfolio(
        [_pos("AAA", None, 100_000.0)], 0.0,
        scenario_id="t", name="t", scenario_type="sector",
        assumptions=[], sector_shocks={"Unknown": 0.10})
    assert result["sectors"][0]["sector"] == "Unknown"
    assert result["loss"] == 10_000.0


def test_invalid_shocks_rejected_by_engine():
    positions = [_pos("AAA", "Banking", 100_000.0)]
    for bad in (-0.05, 1.0, 0.99, float("nan")):
        with pytest.raises(ValueError):
            stress_portfolio(
                positions, 0.0, scenario_id="t", name="t",
                scenario_type="market", assumptions=[],
                market_shock=bad)


def test_negative_quantity_rejected_by_engine():
    with pytest.raises(ValueError):
        stress_portfolio(
            [_pos("AAA", "Banking", -100.0, quantity=-1.0)], 0.0,
            scenario_id="t", name="t", scenario_type="market",
            assumptions=[], market_shock=0.10)


def test_metrics_not_recalculated_are_null_with_note():
    result = stress_portfolio(
        [_pos("AAA", "Banking", 100_000.0)], 0.0,
        scenario_id="t", name="t", scenario_type="market",
        assumptions=[], market_shock=0.10)
    m = result["metrics_not_recalculated"]
    assert m["var_95"] is None and m["cvar_95"] is None
    assert m["max_drawdown"] is None and "Not recalculated" in m["note"]
    # Exposures ARE recomputed arithmetically.
    assert result["exposures_after"]["stocks"]["AAA"] == 1.0


def test_worst_drawdown_window_hand_computed():
    fraction, peak, trough = worst_drawdown_window(
        ["d1", "d2", "d3", "d4"], [100.0, 120.0, 90.0, 110.0])
    assert fraction == pytest.approx(0.25)
    assert peak == "d2" and trough == "d3"


# ---------------------------------------------------------------------------
# API fixtures
# ---------------------------------------------------------------------------

def _build_engine(tmp_path, name="stress.db", *, ogdc_jump=False,
                  extra_stock_no_prices=False, empty=False,
                  unknown_sector=False):
    engine = create_engine(
        f"sqlite:///{tmp_path}/{name}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    with Session(bind=engine) as session:
        sectors = dict(SECTORS)
        priced = list(SECTORS)
        if unknown_sector:
            # sector is NOT NULL in the schema; an empty string is the
            # closest representable "missing classification" and must
            # surface as the explicit "Unknown" grouping.
            sectors["XYZQ"] = ""
            priced.append("XYZQ")
        for symbol, sector in sectors.items():
            session.add(Stock(symbol=symbol, name=symbol, sector=sector))
        if extra_stock_no_prices:
            session.add(Stock(symbol="NOPX", name="NOPX", sector="Power"))
        for i in range(DAYS):
            day = START + datetime.timedelta(days=i)
            for symbol in priced:
                close = CLOSE
                if ogdc_jump and symbol == "OGDC":
                    if i == 20:
                        close = 200.0
                    elif i > 20:
                        close = 100.0
                session.add(Price(
                    symbol=symbol, date=day, open=close, high=close,
                    low=close, close=close, volume=1000,
                    source="test fixture", adjusted_flag=False,
                ))
                if i > 0:
                    ret = 0.0
                    if ogdc_jump and symbol == "OGDC":
                        if i == 20:
                            ret = 1.0
                        elif i == 21:
                            ret = -0.5
                    session.add(DailyReturn(
                        symbol=symbol, date=day, daily_return=ret))
        portfolio = Portfolio(name="Demo Portfolio",
                              cash=0.0 if empty else 200_000.0)
        session.add(portfolio)
        session.flush()
        if not empty:
            quantities = dict(POSITIONS_QTY)
            if extra_stock_no_prices:
                quantities["NOPX"] = 10.0
            if unknown_sector:
                quantities["XYZQ"] = 100.0
            for symbol, qty in quantities.items():
                session.add(Holding(
                    portfolio_id=portfolio.id, symbol=symbol,
                    quantity=qty, avg_cost=CLOSE,
                ))
        session.flush()
        create_policy(session, portfolio.id,
                      Policy(max_var_95=None, max_drawdown=None))
        session.commit()
    return engine


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(db_engine=_build_engine(tmp_path)))


def _assert_error_shape(response, status):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) >= {"code", "message"}


# ---------------------------------------------------------------------------
# API — catalogue, portfolio, runs
# ---------------------------------------------------------------------------

def test_scenarios_catalogue_covers_all_types(client):
    response = client.get("/api/stress/scenarios")
    assert response.status_code == 200
    ids = {s["scenario_id"] for s in response.json()["scenarios"]}
    assert {"market_5", "market_10", "market_15", "market_20"} <= ids
    assert "sector_oil_gas_20" in ids
    assert "stock_OGDC_50" in ids
    assert "combined_a" in ids and "combined_b" in ids
    assert "historical_OGDC" in ids
    assert "not predictions" in response.json()["note"]


def test_stress_portfolio_baseline(client):
    body = client.get("/api/stress/portfolio").json()
    assert body["total_value"] == 1_000_000.0
    assert body["cash"] == 200_000.0
    assert body["sector_allocation"]["Oil & Gas"] == pytest.approx(0.45)
    assert "portfolio_max_drawdown" in body["historical_context"]


def test_run_market_20_matches_hand_arithmetic(client):
    body = client.post("/api/stress/run",
                       json={"scenario_id": "market_20"}).json()
    assert body["portfolio_value_before"] == 1_000_000.0
    assert body["portfolio_value_after"] == 840_000.0
    assert body["loss"] == 160_000.0
    assert body["loss_fraction"] == pytest.approx(0.16)
    assert body["cash"] == 200_000.0


def test_run_sector_oil_and_gas_20(client):
    body = client.post(
        "/api/stress/run",
        json={"type": "sector", "sector": "Oil & Gas",
              "magnitude": 0.20}).json()
    # Oil & Gas is 450,000 of the portfolio; -20% loses 90,000.
    assert body["loss"] == 90_000.0
    assert body["loss_fraction"] == pytest.approx(0.09)
    sectors = {s["sector"]: s for s in body["sectors"]}
    assert sectors["Oil & Gas"]["contribution_fraction"] == 1.0
    assert sectors["Banking"]["loss"] == 0.0


def test_run_stock_shock(client):
    body = client.post(
        "/api/stress/run",
        json={"type": "stock", "symbol": "OGDC",
              "magnitude": 0.50}).json()
    assert body["loss"] == 125_000.0
    assert body["worst_holding"]["symbol"] == "OGDC"


def test_run_combined_a_hand_computed(client):
    body = client.post("/api/stress/run",
                       json={"scenario_id": "combined_a"}).json()
    # OGDC 250k*.9=225k; PPL 200k*.9=180k; MEBL 200k*.9*.95=171k;
    # LUCK 150k*.9*.9=121.5k; holdings 697.5k + cash 200k = 897.5k.
    assert body["portfolio_value_after"] == pytest.approx(897_500.0)
    assert body["loss"] == pytest.approx(102_500.0)
    assert body["loss_fraction"] == pytest.approx(0.1025)


def test_run_combined_custom_multiplicative(client):
    body = client.post("/api/stress/combined", json={
        "market_shock": 0.10, "sector_shocks": {"Banking": 0.05},
    }).json()
    mebl = next(h for h in body["holdings"] if h["symbol"] == "MEBL")
    # 200,000 x 0.90 x 0.95 = 171,000.
    assert mebl["value_after"] == pytest.approx(171_000.0)


def test_historical_scenario_uses_observed_drawdown(tmp_path):
    client = TestClient(create_app(
        db_engine=_build_engine(tmp_path, ogdc_jump=True)))
    body = client.post("/api/stress/run",
                       json={"scenario_id": "historical_OGDC"}).json()
    # OGDC peaked at 200 (day 20) and fell back to 100: drawdown 0.5,
    # replayed on the 250,000 holding -> loss 125,000.
    assert body["type"] == "historical_stock"
    assert body["loss"] == pytest.approx(125_000.0)
    assert any("NOT a market-wide event" in a
               for a in body["assumptions"])


# ---------------------------------------------------------------------------
# API — validation and edge cases
# ---------------------------------------------------------------------------

def test_run_unknown_scenario_404(client):
    _assert_error_shape(
        client.post("/api/stress/run", json={"scenario_id": "nope"}),
        404)


def test_run_stock_not_in_portfolio_422(client):
    _assert_error_shape(
        client.post("/api/stress/run",
                    json={"type": "stock", "symbol": "SYS",
                          "magnitude": 0.20}),
        422)


def test_run_unknown_sector_422(client):
    _assert_error_shape(
        client.post("/api/stress/run",
                    json={"type": "sector", "sector": "Technology",
                          "magnitude": 0.20}),
        422)


def test_run_invalid_magnitudes_422(client):
    for magnitude in (-0.10, 1.0, 0.99):
        _assert_error_shape(
            client.post("/api/stress/run",
                        json={"type": "market", "magnitude": magnitude}),
            422)


def test_combined_invalid_components_422(client):
    _assert_error_shape(
        client.post("/api/stress/combined",
                    json={"sector_shocks": {"Banking": -0.05}}), 422)
    _assert_error_shape(
        client.post("/api/stress/combined",
                    json={"stock_shocks": {"SYS": 0.10}}), 422)
    _assert_error_shape(
        client.post("/api/stress/combined",
                    json={"sector_shocks": {"Technology": 0.10}}), 422)
    _assert_error_shape(
        client.post("/api/stress/combined",
                    json={"market_shock": 1.5}), 422)


def test_empty_portfolio_clean_zero_result(tmp_path):
    client = TestClient(create_app(
        db_engine=_build_engine(tmp_path, empty=True)))
    body = client.get("/api/stress/portfolio").json()
    assert body["total_value"] == 0.0 and body["holdings"] == []
    result = client.post(
        "/api/stress/run", json={"type": "market", "magnitude": 0.20})
    assert result.status_code == 200
    assert result.json()["loss"] == 0.0
    assert result.json()["loss_fraction"] == 0.0


def test_missing_price_is_422(tmp_path):
    client = TestClient(create_app(db_engine=_build_engine(
        tmp_path, extra_stock_no_prices=True)))
    response = client.post("/api/stress/run",
                           json={"scenario_id": "market_10"})
    _assert_error_shape(response, 422)
    assert response.json()["error"]["code"] == "missing_price_data"


def test_unknown_sector_holding_grouped_unknown(tmp_path):
    client = TestClient(create_app(
        db_engine=_build_engine(tmp_path, unknown_sector=True)))
    body = client.get("/api/stress/portfolio").json()
    # XYZQ: 100 shares x 100 = 10,000 of a 1,010,000 portfolio.
    assert body["sector_allocation"]["Unknown"] == pytest.approx(
        10_000.0 / 1_010_000.0)
    result = client.post(
        "/api/stress/run",
        json={"type": "sector", "sector": "Unknown",
              "magnitude": 0.20})
    assert result.status_code == 200
    assert result.json()["loss"] == pytest.approx(2_000.0)


def test_stress_is_read_only(tmp_path):
    engine = _build_engine(tmp_path)
    client = TestClient(create_app(db_engine=engine))
    with Session(bind=engine) as session:
        before = (
            session.query(Trade).count(),
            session.query(Decision).count(),
            session.query(Holding).count(),
        )
    client.get("/api/stress/scenarios")
    client.get("/api/stress/portfolio")
    client.post("/api/stress/run", json={"scenario_id": "market_20"})
    client.post("/api/stress/run", json={"scenario_id": "combined_a"})
    client.post("/api/stress/combined", json={"market_shock": 0.10})
    with Session(bind=engine) as session:
        after = (
            session.query(Trade).count(),
            session.query(Decision).count(),
            session.query(Holding).count(),
        )
    assert before == after == (0, 0, 4)
