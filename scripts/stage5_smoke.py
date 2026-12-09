"""Stage 5 smoke run against a COPY of the real database.

Copies data/psx_riskguard.db to /tmp/stage5_smoke.db, seeds the demo
portfolio on the copy (the real DB still has only the Stage 2 tables;
the seed creates the Stage 4 tables), then exercises the API through
FastAPI's TestClient: market stocks, portfolio, risk report, and the
demo OGDC rejection through POST /api/trades/evaluate + verify.

The real database file is never mutated. Run from the project root:

    .venv/bin/python scripts/stage5_smoke.py
"""
import json
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.seed import seed_demo  # noqa: E402
from app.main import create_app  # noqa: E402

REAL_DB = PROJECT_ROOT / "data" / "psx_riskguard.db"
COPY_DB = Path("/tmp/stage5_smoke.db")


def main() -> None:
    shutil.copyfile(REAL_DB, COPY_DB)
    engine = create_engine(
        f"sqlite:///{COPY_DB}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    with Session(bind=engine) as session:
        portfolio_id = seed_demo(session)
        session.commit()
    print(f"seeded demo portfolio id={portfolio_id} on the copy")

    client = TestClient(create_app(db_engine=engine))

    stocks = client.get("/api/market/stocks")
    assert stocks.status_code == 200, stocks.text
    stocks = stocks.json()
    print(f"\nGET /api/market/stocks -> {len(stocks)} stocks")
    for s in stocks:
        print(f"  {s['symbol']:6s} {s['sector']:12s} "
              f"last_close={s['last_close']} on {s['last_date']}")

    portfolio = client.get("/api/portfolio")
    assert portfolio.status_code == 200, portfolio.text
    portfolio = portfolio.json()
    print(f"\nGET /api/portfolio -> total_value={portfolio['total_value']:.2f} "
          f"cash={portfolio['cash']:.2f} "
          f"cash_fraction={portfolio['cash_fraction']:.4f}")
    for h in portfolio["holdings"]:
        print(f"  {h['symbol']:6s} qty={h['quantity']:.6f} "
              f"last_close={h['last_close']} value={h['value']:.2f} "
              f"weight={h['weight']:.4f}")
    print(f"  sector_allocation={portfolio['sector_allocation']}")

    risk = client.get("/api/risk/portfolio")
    assert risk.status_code == 200, risk.text
    risk = risk.json()
    print(f"\nGET /api/risk/portfolio -> annualized_vol={risk['annualized_vol']:.6f} "
          f"var_95={risk['var_95']:.6f} cvar_95={risk['cvar_95']:.6f} "
          f"max_drawdown={risk['max_drawdown']:.6f} "
          f"risk_score={risk['risk_score']:.2f} "
          f"beta_vs_kse100={risk['beta_vs_kse100']}")

    ogdc_close = next(s["last_close"] for s in stocks
                      if s["symbol"] == "OGDC")
    quantity = 150_000.0 / ogdc_close
    result = client.post("/api/trades/evaluate", json={
        "symbol": "OGDC", "side": "BUY", "quantity": quantity,
    })
    assert result.status_code == 200, result.text
    result = result.json()
    print(f"\nPOST /api/trades/evaluate BUY {quantity:.6f} OGDC "
          f"(~150,000 PKR at {ogdc_close})")
    print(f"  decision={result['decision']} reasons={result['reasons']} "
          f"decision_id={result['decision_id']}")
    for rule in result["rules"]:
        print(f"  rule {rule['rule']}/{rule.get('subject')}: "
              f"current={rule['current_value']} post={rule['post_trade_value']} "
              f"limit={rule['limit']} passed={rule['passed']} "
              f"status={rule['status']}")
    print(f"  explanation: {result['explanation']}")

    verify = client.get(f"/api/trades/{result['decision_id']}/verify")
    assert verify.status_code == 200, verify.text
    print(f"\nGET /api/trades/{result['decision_id']}/verify -> "
          f"{json.dumps(verify.json())}")

    history = client.get("/api/trades/history")
    assert history.status_code == 200, history.text
    print(f"\nGET /api/trades/history -> {len(history.json())} decision(s); "
          f"latest: {history.json()[0]['decision']} "
          f"{history.json()[0]['symbol']}")

    print("\nSMOKE OK — the real database was not mutated.")


if __name__ == "__main__":
    main()
