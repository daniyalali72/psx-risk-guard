"""API routes: portfolio risk (Stage 5, roadmap section 10).

Returns the Stage 3 full risk report for the demo portfolio. All
metrics are computed from the stored data on every request — VaR,
CVaR and drawdown are positive loss fractions (global rule 7), every
ratio is a fraction (global rule 8). The Tier 2 stress-test endpoint
is deliberately NOT implemented here (roadmap section 10 marks it
Tier 2).
"""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import get_demo_portfolio, get_session
from app.db.models import Holding
from app.risk.portfolio import portfolio_risk_report_from_db

router = APIRouter(prefix="/api/risk", tags=["risk"])


@router.get("/portfolio")
def get_portfolio_risk(session: Session = Depends(get_session)):
    """Full Stage 3 risk report for the current portfolio."""
    portfolio = get_demo_portfolio(session)
    holding_rows = session.execute(
        select(Holding)
        .where(Holding.portfolio_id == portfolio.id)
        .order_by(Holding.symbol)
    ).scalars().all()
    report = portfolio_risk_report_from_db(
        session,
        [{"symbol": h.symbol, "quantity": float(h.quantity)}
         for h in holding_rows],
        float(portfolio.cash),
    )
    return {"portfolio_id": portfolio.id, "name": portfolio.name, **report}
