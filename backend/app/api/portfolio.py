"""API routes: portfolio (Stage 5, roadmap section 10).

The portfolio shown is the single demo portfolio (see
:mod:`app.api.common` for the selection rule). Values are priced at
each symbol's latest stored close, not live quotes (roadmap
section 3); exposures are fractions of total value (global rule 8).

POST /holdings semantics (kept deliberately simple and honest): it is
a *portfolio edit*, not a trade — it sets a holding's quantity
directly and does NOT move cash, does NOT run the policy engine, and
creates no decision record (use POST /api/trades/evaluate for that).
``quantity = 0`` removes the position. ``avg_cost``: when omitted for
a new holding it defaults to the latest close; when omitted for an
existing holding the stored average cost is kept.
"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import (
    ApiError,
    get_demo_portfolio,
    get_session,
    get_stock_or_404,
    latest_close,
)
from app.db.models import Holding, Stock
from app.risk.portfolio import portfolio_risk_report_from_db

router = APIRouter(prefix="/api/portfolio", tags=["portfolio"])


class HoldingOut(BaseModel):
    symbol: str
    name: str
    sector: str
    quantity: float
    avg_cost: float
    last_close: float
    value: float
    weight: float  # fraction of total portfolio value


class PortfolioOut(BaseModel):
    portfolio_id: int
    name: str
    cash: float
    total_value: float
    cash_fraction: float
    holdings: list[HoldingOut]
    exposures: dict  # {stocks: {...}, sectors: {...}, cash: fraction}
    sector_allocation: dict  # sector -> fraction of total value


class HoldingEditIn(BaseModel):
    symbol: str
    quantity: float = Field(ge=0)
    avg_cost: float | None = Field(default=None, gt=0)


def portfolio_payload(session: Session, portfolio) -> PortfolioOut:
    """Build the portfolio response from the Stage 3 risk report."""
    holding_rows = session.execute(
        select(Holding)
        .where(Holding.portfolio_id == portfolio.id)
        .order_by(Holding.symbol)
    ).scalars().all()
    names = {
        s.symbol: s.name
        for s in session.execute(select(Stock)).scalars()
    }
    report = portfolio_risk_report_from_db(
        session,
        [{"symbol": h.symbol, "quantity": float(h.quantity)}
         for h in holding_rows],
        float(portfolio.cash),
    )
    by_symbol = {p["symbol"]: p for p in report["holdings"]}
    holdings = [
        HoldingOut(
            symbol=h.symbol,
            name=names.get(h.symbol, h.symbol),
            sector=by_symbol[h.symbol]["sector"],
            quantity=float(h.quantity),
            avg_cost=float(h.avg_cost),
            last_close=by_symbol[h.symbol]["last_close"],
            value=by_symbol[h.symbol]["value"],
            weight=by_symbol[h.symbol]["weight"],
        )
        for h in holding_rows
    ]
    return PortfolioOut(
        portfolio_id=portfolio.id,
        name=portfolio.name,
        cash=float(portfolio.cash),
        total_value=report["total_value"],
        cash_fraction=report["cash_fraction"],
        holdings=holdings,
        exposures=report["exposures"],
        sector_allocation=report["exposures"]["sectors"],
    )


@router.get("", response_model=PortfolioOut)
def get_portfolio(session: Session = Depends(get_session)):
    """Holdings, cash, exposures and sector allocation."""
    portfolio = get_demo_portfolio(session)
    return portfolio_payload(session, portfolio)


@router.post("/holdings", response_model=PortfolioOut)
def edit_holding(
    payload: HoldingEditIn, session: Session = Depends(get_session)
):
    """Add or edit a holding (see module docstring for semantics)."""
    portfolio = get_demo_portfolio(session)
    stock = get_stock_or_404(session, payload.symbol)
    holding = session.execute(
        select(Holding).where(
            Holding.portfolio_id == portfolio.id,
            Holding.symbol == stock.symbol,
        )
    ).scalar_one_or_none()
    if payload.quantity == 0:
        if holding is not None:
            session.delete(holding)
    elif holding is None:
        avg_cost = payload.avg_cost
        if avg_cost is None:
            avg_cost, _ = latest_close(session, stock.symbol)
        session.add(Holding(
            portfolio_id=portfolio.id, symbol=stock.symbol,
            quantity=payload.quantity, avg_cost=avg_cost,
        ))
    else:
        holding.quantity = payload.quantity
        if payload.avg_cost is not None:
            holding.avg_cost = payload.avg_cost
    session.commit()
    session.refresh(portfolio)
    return portfolio_payload(session, portfolio)
