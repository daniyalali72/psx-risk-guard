"""Stabilization integration tests (Stage 7 stabilization, 2026-12-10).

These tests run the real application against a **copy** of the real
database (``data/psx_riskguard.db``) — never the real file itself, so
the trade-evaluation test can write decisions without touching the
production log. They exist to prove, in the automated suite, what the
stabilization E2E verification proved by hand: after the Stage 4
table migration, the real data supports the portfolio, risk, trade
and ML endpoints end to end.

They are skipped (not failed) when the real database is absent —
e.g. a fresh clone, where the raw data is not in git — or when it
predates the Stage 4 migration.
"""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.config import PROJECT_ROOT
from app.main import create_app

REAL_DB = PROJECT_ROOT / "data" / "psx_riskguard.db"
STAGE4_TABLES = {"portfolios", "holdings", "policies", "trades", "decisions"}


@pytest.fixture()
def real_copy_client(tmp_path):
    if not REAL_DB.exists():
        pytest.skip("real database not present (data is not in git)")
    copy_path = tmp_path / "psx_riskguard_copy.db"
    shutil.copy(REAL_DB, copy_path)
    engine = create_engine(
        f"sqlite:///{copy_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    tables = set(inspect(engine).get_table_names())
    if not STAGE4_TABLES.issubset(tables):
        pytest.skip("real database predates the Stage 4 table migration")
    return TestClient(create_app(db_engine=engine))


def test_real_db_health_and_market(real_copy_client):
    assert real_copy_client.get("/health").json() == {"status": "ok"}
    stocks = real_copy_client.get("/api/market/stocks")
    assert stocks.status_code == 200
    assert len(stocks.json()) == 15


def test_real_db_portfolio_and_risk(real_copy_client):
    portfolio = real_copy_client.get("/api/portfolio")
    assert portfolio.status_code == 200
    body = portfolio.json()
    assert body["total_value"] == pytest.approx(1_000_000.0)
    assert body["cash"] == pytest.approx(200_000.0)

    risk = real_copy_client.get("/api/risk/portfolio")
    assert risk.status_code == 200
    metrics = risk.json()
    # Tier 1 reference values on the real data (Stage 3/5 reports).
    assert metrics["annualized_vol"] == pytest.approx(0.2119, abs=1e-3)
    assert metrics["var_95"] == pytest.approx(0.0185, abs=1e-3)
    assert metrics["cvar_95"] == pytest.approx(0.0300, abs=1e-3)
    assert metrics["max_drawdown"] == pytest.approx(0.4860, abs=1e-3)
    assert metrics["risk_score"] == pytest.approx(42.90, abs=0.1)
    assert metrics["exposures"]["sectors"]["Oil & Gas"] == pytest.approx(0.45)
    assert metrics["beta_vs_kse100"] is None  # no KSE-100 supplied


def test_real_db_policy_thresholds_unchanged(real_copy_client):
    policies = real_copy_client.get("/api/policies")
    assert policies.status_code == 200
    current = policies.json()["current"]
    assert current["version"] == 1
    assert current["policy"] == {
        "max_stock_exposure": 0.3,
        "max_sector_exposure": 0.5,
        "min_cash": 0.05,
        "max_var_95": 0.05,
        "max_drawdown": 0.15,
    }


def test_real_db_trade_evaluation_and_verify(real_copy_client):
    # Writes only to the copied database.
    result = real_copy_client.post(
        "/api/trades/evaluate",
        json={"symbol": "OGDC", "side": "BUY", "value": 150_000},
    )
    assert result.status_code == 200
    body = result.json()
    assert body["decision"] == "REJECTED"
    assert "MAX_STOCK_EXPOSURE" in body["reasons"]
    assert "MAX_SECTOR_EXPOSURE" in body["reasons"]

    history = real_copy_client.get("/api/trades/history")
    assert history.status_code == 200
    assert any(
        item["decision_id"] == body["decision_id"] for item in history.json()
    )

    verify = real_copy_client.get(f"/api/trades/{body['decision_id']}/verify")
    assert verify.status_code == 200
    assert verify.json()["status"] == "match"


def test_real_db_ml_forecasts(real_copy_client):
    one = real_copy_client.get("/api/ml/volatility/OGDC")
    assert one.status_code == 200
    body = one.json()
    assert body["model_version"] == "xgb-vol-v1"
    assert body["model"] == "xgboost"
    assert {f["horizon_days"] for f in body["forecasts"]} == {1, 5}

    summary = real_copy_client.get("/api/ml/volatility")
    assert summary.status_code == 200
    assert len(summary.json()["symbols"]) == 15

    missing = real_copy_client.get("/api/ml/volatility/XXXX")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "unknown_symbol"
