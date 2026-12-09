"""API routes: trade evaluation and decision history (Stage 5,
roadmap section 10).

POST /evaluate goes through the Stage 4 locked persistence path
(:func:`app.policy.decisions.evaluate_and_persist_decision`): the
decision is stored in the same BEGIN IMMEDIATE transaction that reads
the holdings, and an APPROVED trade is applied in that transaction.
Trades are simulated — never real orders (roadmap section 0).

A trade is ``{symbol, side}`` plus exactly one of ``quantity``
(shares) or ``value`` (PKR) — the Stage 4 engine's representations —
priced at the symbol's latest stored close, not a live quote.
"""
import datetime
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.common import (
    ApiError,
    get_demo_portfolio,
    get_session,
    get_stock_or_404,
    latest_close,
)
from app.db.models import Decision, PolicyRow, Trade
from app.policy.decisions import evaluate_and_persist_decision, verify_decision

router = APIRouter(prefix="/api/trades", tags=["trades"])


class TradeEvaluateIn(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL"]
    quantity: float | None = Field(default=None, gt=0)
    value: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _exactly_one_of_quantity_or_value(self):
        if (self.quantity is None) == (self.value is None):
            raise ValueError(
                "provide exactly one of quantity (shares) or value (PKR)"
            )
        return self


class HistoryItemOut(BaseModel):
    decision_id: int
    trade_id: int
    portfolio_id: int
    symbol: str
    side: str
    quantity: float
    decision: str
    policy_version: int | None
    explanation: str
    data_version: str
    model_version: str
    created_at: datetime.datetime


@router.post("/evaluate")
def evaluate(payload: TradeEvaluateIn, request: Request,
             session: Session = Depends(get_session)):
    """Evaluate a proposed trade, store the decision, return it.

    The response is the Stage 4 engine's structured result — decision,
    per-rule results (value, limit, passed), soft warnings (never
    rejecting) and the plain-language explanation — plus the stored
    ``decision_id``, ``trade_id`` and ``policy_version``.
    """
    portfolio = get_demo_portfolio(session)
    stock = get_stock_or_404(session, payload.symbol)
    latest_close(session, stock.symbol)  # 404 if the symbol has no prices
    trade = {"symbol": stock.symbol, "side": payload.side}
    if payload.quantity is not None:
        trade["quantity"] = payload.quantity
    else:
        trade["value"] = payload.value
    session.close()  # the locked path opens its own connection
    try:
        result = evaluate_and_persist_decision(
            request.app.state.engine, portfolio.id, trade
        )
    except ValueError as exc:
        raise ApiError(400, "evaluation_failed", str(exc)) from exc
    return result


@router.get("/history", response_model=list[HistoryItemOut])
def history(
    limit: int = Query(default=50, ge=1, le=500),
    session: Session = Depends(get_session),
):
    """Stored decisions for the demo portfolio, most recent first."""
    portfolio = get_demo_portfolio(session)
    rows = session.execute(
        select(Decision, Trade, PolicyRow.version)
        .join(Trade, Decision.trade_id == Trade.id)
        .outerjoin(PolicyRow, Decision.policy_id == PolicyRow.id)
        .where(Trade.portfolio_id == portfolio.id)
        .order_by(Decision.id.desc())
        .limit(limit)
    ).all()
    return [
        HistoryItemOut(
            decision_id=decision.id,
            trade_id=trade.id,
            portfolio_id=trade.portfolio_id,
            symbol=trade.symbol,
            side=trade.side,
            quantity=float(trade.quantity),
            decision=decision.decision,
            policy_version=version,
            explanation=decision.explanation,
            data_version=decision.data_version,
            model_version=decision.model_version,
            created_at=decision.created_at,
        )
        for decision, trade, version in rows
    ]


@router.get("/{decision_id}/verify")
def verify(decision_id: int, session: Session = Depends(get_session)):
    """Re-run a stored decision from its stored inputs.

    Returns the Stage 4 verification result: ``status`` is ``match``
    or ``mismatch``, with the stored and recomputed decisions.
    """
    try:
        return verify_decision(session, decision_id)
    except ValueError as exc:
        raise ApiError(404, "unknown_decision", str(exc)) from exc
