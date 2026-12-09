"""Decision log persistence (Stage 4, roadmap sections 3, 4 and 9).

Append-only: this module creates decision rows and reads them back for
verification. It deliberately provides NO function that updates or
deletes a decision.

Locking / apply semantics (the Stage 4 design decision)
-------------------------------------------------------
:func:`evaluate_and_persist_decision` is the single code path the
Stage 5 API will use, and it works like this:

1. Open a connection and issue ``BEGIN IMMEDIATE`` (SQLite), which
   takes the database write lock *before* any holdings are read. A
   concurrent evaluator on another connection therefore waits (the
   engine used here should set a busy ``timeout``) until this
   transaction commits, and then reads the *updated* holdings. Two
   simultaneous requests cannot both pass when only one fits, and
   split orders are evaluated against the holdings left by the
   previous approved order.
2. Inside that one transaction: read the portfolio, its holdings and
   its latest policy; load the price history from the Stage 2 tables
   (data version = the last price date in the DB); evaluate with
   :func:`app.policy.engine.evaluate_trade`.
3. Still inside the same transaction: insert the proposed ``trades``
   row and the ``decisions`` row. If — and only if — the decision is
   APPROVED, apply the trade: adjust the holding (average cost updated
   on buys as a quantity-weighted average) and the cash balance. A
   rejected trade changes no holdings.
4. Commit. The decision row and any holdings change are atomic.

``model_version`` is the constant :data:`MODEL_VERSION`. Tier 1 has no
ML model in the decision path (ML warnings are Tier 2 soft warnings,
passed in by callers), so the honest value is ``"none-t1"``.

Verification
------------
:func:`verify_decision` re-runs the evaluation from the stored
snapshot (portfolio holdings + cash), the stored policy JSON and the
price history *as of the stored data version* (rows with date <= data
version), and compares the recomputed decision and per-rule results
with the stored ones. Any difference — e.g. a snapshot edited by hand
— returns a mismatch with the reason. Prices are the frozen Stage 2
dataset, so history as of the data version is exactly reproducible.
"""
import json

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    DailyReturn,
    Decision,
    Holding,
    PolicyRow,
    Portfolio,
    Price,
    Stock,
    Trade,
)
from app.policy.engine import evaluate_trade
from app.policy.schema import Policy

#: Tier 1 has no ML model in the decision path; see module docstring.
MODEL_VERSION = "none-t1"

_FLOAT_TOL = 1e-9


# ---------------------------------------------------------------------------
# Policy versioning (functions only — HTTP endpoints are Stage 5)
# ---------------------------------------------------------------------------


def _next_version(session: Session, portfolio_id: int) -> int:
    current = session.execute(
        select(func.max(PolicyRow.version)).where(
            PolicyRow.portfolio_id == portfolio_id
        )
    ).scalar()
    return int(current or 0) + 1


def create_policy(session: Session, portfolio_id: int, policy: Policy) -> PolicyRow:
    """Insert ``policy`` as the next version for a portfolio.

    "Creating" and "updating" a policy are the same operation here
    (roadmap section 3: editing creates a new version row; old
    versions are never changed). The caller owns the transaction.
    """
    if not isinstance(policy, Policy):
        policy = Policy(**dict(policy))
    policy.warn_if_misconfigured()
    row = PolicyRow(
        portfolio_id=portfolio_id,
        version=_next_version(session, portfolio_id),
        json=policy.model_dump_json(),
    )
    session.add(row)
    session.flush()
    return row


#: Updating a policy is creating a new version (roadmap section 3).
update_policy = create_policy


def get_latest_policy(session: Session, portfolio_id: int) -> PolicyRow | None:
    """The highest-version policy row for a portfolio, or None."""
    return session.execute(
        select(PolicyRow)
        .where(PolicyRow.portfolio_id == portfolio_id)
        .order_by(PolicyRow.version.desc())
        .limit(1)
    ).scalar_one_or_none()


def get_policy_history(session: Session, portfolio_id: int) -> list[PolicyRow]:
    """All policy versions for a portfolio, oldest first."""
    return list(
        session.execute(
            select(PolicyRow)
            .where(PolicyRow.portfolio_id == portfolio_id)
            .order_by(PolicyRow.version.asc())
        ).scalars()
    )


# ---------------------------------------------------------------------------
# Loading evaluation inputs from the database
# ---------------------------------------------------------------------------


def _portfolio_snapshot(session: Session, portfolio: Portfolio) -> dict:
    """The portfolio as the engine wants it, plus snapshot metadata."""
    sector_map = {
        row.symbol: row.sector
        for row in session.execute(select(Stock)).scalars()
    }
    holdings = []
    holding_rows = session.execute(
        select(Holding).where(Holding.portfolio_id == portfolio.id)
        .order_by(Holding.symbol)
    ).scalars()
    for h in holding_rows:
        holdings.append({
            "symbol": h.symbol,
            "quantity": float(h.quantity),
            "avg_cost": float(h.avg_cost),
            "sector": sector_map.get(h.symbol),
        })
    return {
        "portfolio_id": portfolio.id,
        "name": portfolio.name,
        "cash": float(portfolio.cash),
        "holdings": holdings,
    }


def _price_frames(session: Session, symbols: list[str],
                  as_of: str | None = None):
    """Wide close-price and stored-return frames for ``symbols``.

    With ``as_of`` (an ISO date string), only rows with date <= as_of
    are loaded — verification re-runs "as of the stored data version".
    Returns (prices_df, returns_df, data_version).
    """
    last_date = session.execute(select(func.max(Price.date))).scalar()
    data_version = str(as_of) if as_of is not None else (
        str(last_date) if last_date is not None else None
    )
    if not symbols or last_date is None:
        return pd.DataFrame(), pd.DataFrame(), data_version
    cutoff = pd.to_datetime(data_version).date()

    price_rows = session.execute(
        select(Price.symbol, Price.date, Price.close)
        .where(Price.symbol.in_(symbols), Price.date <= cutoff)
        .order_by(Price.date)
    ).all()
    prices_df = pd.DataFrame(price_rows, columns=["symbol", "date", "close"])
    if prices_df.empty:
        return pd.DataFrame(), pd.DataFrame(), data_version
    prices_df = prices_df.pivot(index="date", columns="symbol", values="close")
    prices_df.index = [str(d) for d in prices_df.index]

    return_rows = session.execute(
        select(DailyReturn.symbol, DailyReturn.date, DailyReturn.daily_return)
        .where(DailyReturn.symbol.in_(symbols), DailyReturn.date <= cutoff)
        .order_by(DailyReturn.date)
    ).all()
    returns_df = pd.DataFrame(
        return_rows, columns=["symbol", "date", "daily_return"]
    )
    if returns_df.empty:
        returns_df = pd.DataFrame()
    else:
        returns_df = returns_df.pivot(
            index="date", columns="symbol", values="daily_return"
        )
        returns_df.index = [str(d) for d in returns_df.index]
    return prices_df, returns_df, data_version


def _apply_trade(session: Session, portfolio: Portfolio, result: dict) -> None:
    """Apply an APPROVED trade to holdings + cash (same transaction)."""
    symbol = result["symbol"]
    quantity = float(result["quantity"])
    price = float(result["price"])
    holding = session.execute(
        select(Holding).where(
            Holding.portfolio_id == portfolio.id, Holding.symbol == symbol
        )
    ).scalar_one_or_none()
    if result["side"] == "BUY":
        if holding is None:
            session.add(Holding(
                portfolio_id=portfolio.id, symbol=symbol,
                quantity=quantity, avg_cost=price,
            ))
        else:
            new_qty = float(holding.quantity) + quantity
            holding.avg_cost = (
                (float(holding.quantity) * float(holding.avg_cost)
                 + quantity * price) / new_qty
                if new_qty else price
            )
            holding.quantity = new_qty
        portfolio.cash = float(portfolio.cash) - float(result["trade_value"])
    else:  # SELL
        if holding is not None:
            holding.quantity = float(holding.quantity) - quantity
            if abs(holding.quantity) <= 1e-12:
                session.delete(holding)
        portfolio.cash = float(portfolio.cash) + float(result["trade_value"])


# ---------------------------------------------------------------------------
# Evaluate + persist (single locked transaction)
# ---------------------------------------------------------------------------


def evaluate_and_persist_decision(engine, portfolio_id: int, trade: dict,
                                  warnings: list | None = None) -> dict:
    """Evaluate a trade and persist the decision, atomically.

    ``engine`` is a SQLAlchemy engine over the project SQLite database
    (a file database; BEGIN IMMEDIATE serialises evaluators). Returns
    a dict with the engine result plus ``decision_id``, ``trade_id``
    and ``policy_id``. See the module docstring for the transaction
    design. Raises ValueError if the portfolio or its policy is
    missing.
    """
    connection = engine.connect()
    try:
        # Take the write lock BEFORE reading holdings.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        session = Session(bind=connection)
        try:
            portfolio = session.get(Portfolio, portfolio_id)
            if portfolio is None:
                raise ValueError("no portfolio with id %r" % (portfolio_id,))
            policy_row = get_latest_policy(session, portfolio_id)
            if policy_row is None:
                raise ValueError(
                    "portfolio %r has no policy" % (portfolio_id,)
                )
            policy = Policy(**json.loads(policy_row.json))
            snapshot = _portfolio_snapshot(session, portfolio)
            symbols = sorted(
                {h["symbol"] for h in snapshot["holdings"]} | {trade["symbol"]}
            )
            prices_df, returns_df, data_version = _price_frames(session, symbols)
            if prices_df.empty:
                raise ValueError("no price data in the database")

            engine_portfolio = {
                "cash": snapshot["cash"],
                "holdings": [
                    {"symbol": h["symbol"], "quantity": h["quantity"],
                     "sector": h["sector"]}
                    for h in snapshot["holdings"]
                ],
            }
            result = evaluate_trade(
                engine_portfolio, trade, policy, prices_df,
                warnings=warnings,
                returns_df=returns_df if not returns_df.empty else None,
            )

            trade_row = Trade(
                portfolio_id=portfolio_id,
                symbol=result["symbol"],
                side=result["side"],
                quantity=float(result["quantity"]),
            )
            session.add(trade_row)
            session.flush()

            snapshot_doc = {
                "portfolio": snapshot,
                "trade": {
                    "symbol": result["symbol"],
                    "side": result["side"],
                    "quantity": float(result["quantity"]),
                    "price": float(result["price"]),
                    "trade_value": float(result["trade_value"]),
                },
                "policy": policy.model_dump(),
                "policy_version": policy_row.version,
            }
            decision_row = Decision(
                trade_id=trade_row.id,
                policy_id=policy_row.id,
                decision=result["decision"],
                snapshot_json=json.dumps(snapshot_doc, sort_keys=True),
                rules_json=json.dumps(result["rules"], sort_keys=True),
                warnings_json=json.dumps(result["warnings"], sort_keys=True),
                explanation=result["explanation"],
                data_version=str(data_version),
                model_version=MODEL_VERSION,
            )
            session.add(decision_row)
            session.flush()

            if result["decision"] == "APPROVED":
                _apply_trade(session, portfolio, result)
            session.flush()

            out = dict(result)
            out.update({
                "decision_id": decision_row.id,
                "trade_id": trade_row.id,
                "policy_id": policy_row.id,
                "policy_version": policy_row.version,
                "data_version": str(data_version),
                "model_version": MODEL_VERSION,
            })
            connection.commit()
            return out
        except Exception:
            connection.rollback()
            raise
        finally:
            session.close()
    finally:
        connection.close()


#: The roadmap names the persistence entry point ``persist_decision``;
#: in this design persisting is inseparable from evaluating under the
#: write lock, so this is the same function.
persist_decision = evaluate_and_persist_decision


# ---------------------------------------------------------------------------
# Verification (read-only — no update/delete path exists for decisions)
# ---------------------------------------------------------------------------


def _rules_match(stored: list, recomputed: list) -> tuple[bool, str]:
    if len(stored) != len(recomputed):
        return False, "rule count differs: stored %d, recomputed %d" % (
            len(stored), len(recomputed))
    for s, r in zip(stored, recomputed):
        for key in ("rule", "subject", "status", "passed"):
            if s.get(key) != r.get(key):
                return False, "%s %s differs: stored %r, recomputed %r" % (
                    s.get("rule"), key, s.get(key), r.get(key))
        for key in ("current_value", "post_trade_value", "limit", "excess"):
            sv, rv = s.get(key), r.get(key)
            if (sv is None) != (rv is None):
                return False, "%s %s differs: stored %r, recomputed %r" % (
                    s.get("rule"), key, sv, rv)
            if sv is not None and abs(float(sv) - float(rv)) > _FLOAT_TOL:
                return False, "%s %s differs: stored %r, recomputed %r" % (
                    s.get("rule"), key, sv, rv)
    return True, "match"


def verify_decision(session: Session, decision_id: int) -> dict:
    """Re-run a stored decision from its stored inputs and compare.

    Returns ``{"decision_id", "status": "match"|"mismatch", "reason",
    "stored_decision", "recomputed_decision"}``. Read-only.
    """
    row = session.get(Decision, decision_id)
    if row is None:
        raise ValueError("no decision with id %r" % (decision_id,))
    snapshot_doc = json.loads(row.snapshot_json)
    snap_portfolio = snapshot_doc["portfolio"]
    trade_doc = snapshot_doc["trade"]
    # Policy comes from the policy JSON stored inside the snapshot,
    # which is the same content the policies row held at evaluation
    # time (the policies row itself is also never mutated).
    policy = Policy(**snapshot_doc["policy"])

    symbols = sorted(
        {h["symbol"] for h in snap_portfolio["holdings"]} | {trade_doc["symbol"]}
    )
    prices_df, returns_df, _ = _price_frames(
        session, symbols, as_of=row.data_version
    )
    engine_portfolio = {
        "cash": snap_portfolio["cash"],
        "holdings": [
            {"symbol": h["symbol"], "quantity": h["quantity"],
             "sector": h.get("sector")}
            for h in snap_portfolio["holdings"]
        ],
    }
    trade = {
        "symbol": trade_doc["symbol"],
        "side": trade_doc["side"],
        "quantity": trade_doc["quantity"],
        "price": trade_doc["price"],
    }
    recomputed = evaluate_trade(
        engine_portfolio, trade, policy, prices_df,
        warnings=json.loads(row.warnings_json),
        returns_df=returns_df if not returns_df.empty else None,
    )
    if recomputed["decision"] != row.decision:
        return {
            "decision_id": decision_id,
            "status": "mismatch",
            "reason": "decision differs: stored %s, recomputed %s" % (
                row.decision, recomputed["decision"]),
            "stored_decision": row.decision,
            "recomputed_decision": recomputed["decision"],
        }
    ok, reason = _rules_match(json.loads(row.rules_json), recomputed["rules"])
    if not ok:
        return {
            "decision_id": decision_id,
            "status": "mismatch",
            "reason": reason,
            "stored_decision": row.decision,
            "recomputed_decision": recomputed["decision"],
        }
    if recomputed["explanation"] != row.explanation:
        return {
            "decision_id": decision_id,
            "status": "mismatch",
            "reason": "explanation differs from the recomputed explanation",
            "stored_decision": row.decision,
            "recomputed_decision": recomputed["decision"],
        }
    return {
        "decision_id": decision_id,
        "status": "match",
        "reason": "recomputed decision and rule results match the stored record",
        "stored_decision": row.decision,
        "recomputed_decision": recomputed["decision"],
    }
