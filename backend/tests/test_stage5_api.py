"""Stage 5 tests (roadmap section 10): the Tier 1 API.

A small temporary *file* database (the trades path relies on
BEGIN IMMEDIATE across connections) is seeded with the Stage 4
fixture pattern: the four demo symbols at a constant close of 100 for
40 days, daily returns of 0.0, and a demo-named portfolio with the
roadmap's value positions (OGDC 250k, PPL 200k, MEBL 200k, LUCK 150k,
cash 200k at close 100) under a policy with the VaR / drawdown rules
disabled — so the trade cases are the roadmap's pure-arithmetic ones
(BUY 150,000 of OGDC is rejected on stock + sector exposure).
"""
import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.models import Base, DailyReturn, Holding, Portfolio, Price, Stock
from app.main import create_app
from app.policy.decisions import create_policy
from app.policy.schema import Policy

SECTORS = {
    "OGDC": "Oil & Gas",
    "PPL": "Oil & Gas",
    "MEBL": "Banking",
    "LUCK": "Cement",
}
CLOSE = 100.0
DAYS = 40
START = datetime.date(2024, 1, 1)


@pytest.fixture()
def client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path}/api.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    with Session(bind=engine) as session:
        for symbol, sector in SECTORS.items():
            session.add(Stock(symbol=symbol, name=symbol, sector=sector))
        for i in range(DAYS):
            day = START + datetime.timedelta(days=i)
            for symbol in SECTORS:
                session.add(Price(
                    symbol=symbol, date=day, open=CLOSE, high=CLOSE,
                    low=CLOSE, close=CLOSE, volume=1000,
                    source="test fixture", adjusted_flag=False,
                ))
                if i > 0:
                    session.add(DailyReturn(
                        symbol=symbol, date=day, daily_return=0.0,
                    ))
        portfolio = Portfolio(name="Demo Portfolio", cash=200_000.0)
        session.add(portfolio)
        session.flush()
        for symbol, qty in {"OGDC": 2_500.0, "PPL": 2_000.0,
                            "MEBL": 2_000.0, "LUCK": 1_500.0}.items():
            session.add(Holding(
                portfolio_id=portfolio.id, symbol=symbol,
                quantity=qty, avg_cost=CLOSE,
            ))
        session.flush()
        create_policy(session, portfolio.id,
                      Policy(max_var_95=None, max_drawdown=None))
        session.commit()
    return TestClient(create_app(db_engine=engine))


def _assert_error_shape(response, status):
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) >= {"code", "message"}
    assert isinstance(body["error"]["code"], str)
    assert isinstance(body["error"]["message"], str)


# ---------------------------------------------------------------------------
# Market
# ---------------------------------------------------------------------------


def test_market_stocks_lists_sector_and_last_close(client):
    response = client.get("/api/market/stocks")
    assert response.status_code == 200
    stocks = {s["symbol"]: s for s in response.json()}
    assert set(stocks) == set(SECTORS)
    assert stocks["OGDC"]["sector"] == "Oil & Gas"
    assert stocks["OGDC"]["last_close"] == CLOSE
    assert stocks["OGDC"]["last_date"] == str(
        START + datetime.timedelta(days=DAYS - 1))


def test_market_price_history_defaults_and_range(client):
    response = client.get("/api/market/OGDC")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "OGDC" and body["count"] == DAYS
    assert body["prices"][0]["date"] == str(START)
    assert body["prices"][-1]["close"] == CLOSE

    ranged = client.get(
        "/api/market/OGDC",
        params={"start": "2024-01-10", "end": "2024-01-12"},
    )
    assert ranged.status_code == 200
    assert ranged.json()["count"] == 3


def test_market_unknown_symbol_is_404_in_error_shape(client):
    _assert_error_shape(client.get("/api/market/XXXX"), 404)


def test_market_bad_date_is_422_in_error_shape(client):
    _assert_error_shape(
        client.get("/api/market/OGDC", params={"start": "not-a-date"}), 422)


# ---------------------------------------------------------------------------
# Portfolio
# ---------------------------------------------------------------------------


def test_get_portfolio_holdings_cash_exposures(client):
    response = client.get("/api/portfolio")
    assert response.status_code == 200
    body = response.json()
    assert body["cash"] == 200_000.0
    assert body["total_value"] == 1_000_000.0
    assert body["cash_fraction"] == pytest.approx(0.20)
    holdings = {h["symbol"]: h for h in body["holdings"]}
    assert holdings["OGDC"]["value"] == 250_000.0
    assert holdings["OGDC"]["weight"] == pytest.approx(0.25)
    assert body["exposures"]["stocks"]["OGDC"] == pytest.approx(0.25)
    assert body["sector_allocation"]["Oil & Gas"] == pytest.approx(0.45)


def test_post_holding_adds_then_edits_then_removes(client):
    added = client.post("/api/portfolio/holdings",
                        json={"symbol": "OGDC", "quantity": 100.0})
    # OGDC already held -> edit semantics: quantity is set, not added.
    assert added.status_code == 200
    holdings = {h["symbol"]: h for h in added.json()["holdings"]}
    assert holdings["OGDC"]["quantity"] == 100.0

    removed = client.post("/api/portfolio/holdings",
                          json={"symbol": "OGDC", "quantity": 0})
    assert removed.status_code == 200
    assert "OGDC" not in {h["symbol"] for h in removed.json()["holdings"]}


def test_post_holding_unknown_symbol_404(client):
    _assert_error_shape(
        client.post("/api/portfolio/holdings",
                    json={"symbol": "XXXX", "quantity": 10}), 404)


def test_post_holding_negative_quantity_422(client):
    _assert_error_shape(
        client.post("/api/portfolio/holdings",
                    json={"symbol": "OGDC", "quantity": -5}), 422)


# ---------------------------------------------------------------------------
# Risk
# ---------------------------------------------------------------------------


def test_risk_portfolio_report(client):
    response = client.get("/api/risk/portfolio")
    assert response.status_code == 200
    body = response.json()
    assert body["total_value"] == 1_000_000.0
    # Constant prices -> zero volatility, VaR and drawdown on the fixture.
    assert body["annualized_vol"] == 0.0
    assert body["var_95"] == 0.0
    assert body["max_drawdown"] == 0.0
    assert body["exposures"]["sectors"]["Oil & Gas"] == pytest.approx(0.45)
    assert body["beta_vs_kse100"] is None


# ---------------------------------------------------------------------------
# Policies
# ---------------------------------------------------------------------------


def test_policies_get_current_and_history(client):
    response = client.get("/api/policies")
    assert response.status_code == 200
    body = response.json()
    assert body["current"]["version"] == 1
    assert body["current"]["policy"]["max_stock_exposure"] == 0.30
    assert [h["version"] for h in body["history"]] == [1]


def test_policies_post_creates_new_version(client):
    posted = client.post("/api/policies", json={
        "max_stock_exposure": 0.45, "max_sector_exposure": 0.50,
        "min_cash": 0.05, "max_var_95": None, "max_drawdown": None,
    })
    assert posted.status_code == 201
    assert posted.json()["version"] == 2
    assert posted.json()["policy"]["max_stock_exposure"] == 0.45

    after = client.get("/api/policies").json()
    assert after["current"]["version"] == 2
    assert [h["version"] for h in after["history"]] == [1, 2]
    # Version 1 was not mutated.
    assert after["history"][0]["policy"]["max_stock_exposure"] == 0.30


def test_policies_post_invalid_values_422(client):
    _assert_error_shape(
        client.post("/api/policies", json={"max_stock_exposure": 1.5}),
        422)
    _assert_error_shape(
        client.post("/api/policies", json={"min_cash": -0.1}), 422)


# ---------------------------------------------------------------------------
# Trades: evaluate, history, verify
# ---------------------------------------------------------------------------


def test_evaluate_rejection_is_stored_listed_and_verifies(client):
    response = client.post("/api/trades/evaluate", json={
        "symbol": "OGDC", "side": "BUY", "value": 150_000.0,
    })
    assert response.status_code == 200
    result = response.json()
    assert result["decision"] == "REJECTED"
    assert "MAX_STOCK_EXPOSURE" in result["reasons"]
    assert "MAX_SECTOR_EXPOSURE" in result["reasons"]
    decision_id = result["decision_id"]

    history = client.get("/api/trades/history")
    assert history.status_code == 200
    items = history.json()
    assert len(items) == 1
    assert items[0]["decision_id"] == decision_id
    assert items[0]["decision"] == "REJECTED"
    assert items[0]["symbol"] == "OGDC"

    verify = client.get(f"/api/trades/{decision_id}/verify")
    assert verify.status_code == 200
    assert verify.json()["status"] == "match"


def test_evaluate_by_quantity_approved_and_applied(client):
    response = client.post("/api/trades/evaluate", json={
        "symbol": "LUCK", "side": "BUY", "quantity": 500.0,
    })
    assert response.status_code == 200
    assert response.json()["decision"] == "APPROVED"
    portfolio = client.get("/api/portfolio").json()
    holdings = {h["symbol"]: h for h in portfolio["holdings"]}
    assert holdings["LUCK"]["quantity"] == 2_000.0
    assert portfolio["cash"] == 150_000.0


def test_evaluate_unknown_symbol_404(client):
    _assert_error_shape(
        client.post("/api/trades/evaluate", json={
            "symbol": "XXXX", "side": "BUY", "quantity": 1,
        }), 404)


def test_evaluate_malformed_trades_422(client):
    # Negative quantity.
    _assert_error_shape(
        client.post("/api/trades/evaluate", json={
            "symbol": "OGDC", "side": "BUY", "quantity": -1,
        }), 422)
    # Both quantity and value.
    _assert_error_shape(
        client.post("/api/trades/evaluate", json={
            "symbol": "OGDC", "side": "BUY", "quantity": 1, "value": 100,
        }), 422)
    # Neither quantity nor value.
    _assert_error_shape(
        client.post("/api/trades/evaluate", json={
            "symbol": "OGDC", "side": "BUY",
        }), 422)
    # Invalid side.
    _assert_error_shape(
        client.post("/api/trades/evaluate", json={
            "symbol": "OGDC", "side": "HOLD", "quantity": 1,
        }), 422)


def test_verify_unknown_decision_404(client):
    _assert_error_shape(client.get("/api/trades/9999/verify"), 404)


def test_history_empty_initially(client):
    response = client.get("/api/trades/history")
    assert response.status_code == 200
    assert response.json() == []


# ---------------------------------------------------------------------------
# Cross-cutting: CORS, OpenAPI, unknown route shape
# ---------------------------------------------------------------------------


def test_cors_allows_frontend_origin(client):
    response = client.get(
        "/health", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == \
        "http://localhost:5173"


def test_openapi_generated_and_lists_endpoints(client):
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    for path in ("/api/market/stocks", "/api/portfolio",
                 "/api/risk/portfolio", "/api/policies",
                 "/api/trades/evaluate", "/api/trades/history"):
        assert path in paths


def test_unknown_route_404_in_error_shape(client):
    _assert_error_shape(client.get("/api/nope"), 404)
