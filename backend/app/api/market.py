"""API routes: market data (Stage 5, roadmap section 10).

Prices are the local data store's daily OHLCV (Stage 2) — the latest
close is the last stored close, *not* a live quote (roadmap section 3).
"""
import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.common import get_session, get_stock_or_404
from app.db.models import Price, Stock

router = APIRouter(prefix="/api/market", tags=["market"])


class StockOut(BaseModel):
    symbol: str
    name: str
    sector: str
    last_close: float | None
    last_date: datetime.date | None


class PriceBarOut(BaseModel):
    date: datetime.date
    open: float
    high: float
    low: float
    close: float
    volume: int


class PriceHistoryOut(BaseModel):
    symbol: str
    name: str
    sector: str
    count: int
    prices: list[PriceBarOut]


@router.get("/stocks", response_model=list[StockOut])
def list_stocks(session: Session = Depends(get_session)):
    """Every stock in the universe, with sector and last close."""
    last_rows = session.execute(
        select(Price.symbol, Price.close, Price.date)
        .where(
            Price.date == (
                select(func.max(Price.date))
                .where(Price.symbol == Stock.symbol)
                .correlate(Stock)
                .scalar_subquery()
            )
        )
    ).all()
    last_by_symbol = {r[0]: (float(r[1]), r[2]) for r in last_rows}
    out = []
    for stock in session.execute(
        select(Stock).order_by(Stock.symbol)
    ).scalars():
        close, date = last_by_symbol.get(stock.symbol, (None, None))
        out.append(StockOut(
            symbol=stock.symbol, name=stock.name, sector=stock.sector,
            last_close=close, last_date=date,
        ))
    return out


@router.get("/{symbol}", response_model=PriceHistoryOut)
def price_history(
    symbol: str,
    start: datetime.date | None = Query(
        default=None,
        description="First date (inclusive); default: earliest available",
    ),
    end: datetime.date | None = Query(
        default=None,
        description="Last date (inclusive); default: latest available",
    ),
    session: Session = Depends(get_session),
):
    """Daily price history for one symbol, oldest first.

    ``start`` / ``end`` are inclusive ISO dates; omitted bounds default
    to the full stored range for the symbol.
    """
    stock = get_stock_or_404(session, symbol)
    query = select(Price).where(Price.symbol == stock.symbol)
    if start is not None:
        query = query.where(Price.date >= start)
    if end is not None:
        query = query.where(Price.date <= end)
    rows = session.execute(query.order_by(Price.date)).scalars().all()
    return PriceHistoryOut(
        symbol=stock.symbol, name=stock.name, sector=stock.sector,
        count=len(rows),
        prices=[
            PriceBarOut(
                date=r.date, open=r.open, high=r.high, low=r.low,
                close=r.close, volume=r.volume,
            )
            for r in rows
        ],
    )
