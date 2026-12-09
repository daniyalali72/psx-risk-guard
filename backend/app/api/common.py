"""Shared helpers for the Stage 5 API (roadmap section 10).

Error format (one shape for every API error, documented in the
README): ``{"error": {"code": <str>, "message": <str>}}`` — validation
errors add a ``details`` list inside the ``error`` object. Handlers are
registered in :mod:`app.main`.

Portfolio selection: the MVP has a single demo user (roadmap section
10), so every portfolio endpoint operates on *the* demo portfolio —
the portfolio named :data:`app.db.seed.DEMO_PORTFOLIO_NAME` when it
exists, otherwise the lowest-id portfolio. That choice is stated here
once and used by all routes; it is not a multi-user lookup.

All numbers the API returns are fractions, never percentages (roadmap
global rule 8); VaR / CVaR / drawdown are positive loss fractions
(global rule 7).
"""
from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Portfolio, Price, Stock
from app.db.seed import DEMO_PORTFOLIO_NAME


class ApiError(Exception):
    """An error that maps directly onto the consistent error format."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def get_session(request: Request):
    """FastAPI dependency: a session from the app's session factory.

    The factory is bound in :func:`app.main.create_app` (the configured
    database by default; tests bind a temporary database instead).
    """
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def get_demo_portfolio(session: Session) -> Portfolio:
    """The single demo portfolio (see module docstring for the rule)."""
    portfolio = session.execute(
        select(Portfolio)
        .where(Portfolio.name == DEMO_PORTFOLIO_NAME)
        .order_by(Portfolio.id)
        .limit(1)
    ).scalar_one_or_none()
    if portfolio is None:
        portfolio = session.execute(
            select(Portfolio).order_by(Portfolio.id).limit(1)
        ).scalar_one_or_none()
    if portfolio is None:
        raise ApiError(
            404, "no_portfolio",
            "no portfolio exists yet; run the Stage 4 seed first",
        )
    return portfolio


def get_stock_or_404(session: Session, symbol: str) -> Stock:
    """Look a stock up by symbol (case-insensitive); 404 if unknown."""
    stock = session.get(Stock, symbol.upper())
    if stock is None:
        raise ApiError(
            404, "unknown_symbol", "unknown symbol: %s" % symbol.upper()
        )
    return stock


def latest_close(session: Session, symbol: str) -> tuple[float, object]:
    """(close, date) of a symbol's most recent price row."""
    row = session.execute(
        select(Price.close, Price.date)
        .where(Price.symbol == symbol)
        .order_by(Price.date.desc())
        .limit(1)
    ).one_or_none()
    if row is None:
        raise ApiError(
            404, "no_price_data", "no price data for symbol: %s" % symbol
        )
    return float(row[0]), row[1]
