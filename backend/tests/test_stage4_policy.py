"""Stage 4 tests (roadmap section 9): policy schema, engine, decision
log, policy versioning and the demo seed.

The engine cases use the roadmap's hand-computed demo portfolio —
total 1,000,000: OGDC 250,000, PPL 200,000, MEBL 200,000, LUCK 150,000,
cash 200,000 — expressed with an explicit price of 1.0 per share for
every symbol, so a *value* of X is also a *quantity* of X and every
expected number below is exact hand arithmetic, not a re-derivation
from the code. Pure-arithmetic cases use a policy with the VaR and
drawdown rules disabled (None), exactly as roadmap section 9 allows.

Database tests use small temporary file databases (a file, not
:memory:, because the concurrency path relies on BEGIN IMMEDIATE
across connections, which is a file-database behaviour).
"""
import json
import re
import threading

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    Base,
    Decision,
    Holding,
    PolicyRow,
    Portfolio,
    Price,
    Stock,
)
from app.db.seed import seed_demo
from app.policy.decisions import (
    create_policy,
    evaluate_and_persist_decision,
    get_latest_policy,
    get_policy_history,
    verify_decision,
)
from app.policy.engine import evaluate_trade
from app.policy.schema import Policy

ARITHMETIC_POLICY = Policy(max_var_95=None, max_drawdown=None)

SECTORS = {
    "OGDC": "Oil & Gas",
    "PPL": "Oil & Gas",
    "MEBL": "Banking",
    "LUCK": "Cement",
}


def demo_portfolio():
    """The roadmap demo portfolio, value-based, price 1.0 everywhere."""
    return {
        "cash": 200_000.0,
        "holdings": [
            {"symbol": "OGDC", "value": 250_000.0, "sector": "Oil & Gas"},
            {"symbol": "PPL", "value": 200_000.0, "sector": "Oil & Gas"},
            {"symbol": "MEBL", "value": 200_000.0, "sector": "Banking"},
            {"symbol": "LUCK", "value": 150_000.0, "sector": "Cement"},
        ],
    }


PRICES_AT_ONE = {"OGDC": 1.0, "PPL": 1.0, "MEBL": 1.0, "LUCK": 1.0}


def _rule(result, name, subject=None):
    matches = [
        r for r in result["rules"]
        if r["rule"] == name and (subject is None or r["subject"] == subject)
    ]
    assert len(matches) == 1, (name, subject, result["rules"])
    return matches[0]


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------


def test_policy_defaults_and_fraction_validation():
    policy = Policy()
    assert policy.max_stock_exposure == 0.30
    assert policy.max_sector_exposure == 0.50
    assert policy.min_cash == 0.05
    assert policy.max_var_95 == 0.05
    assert policy.max_drawdown == 0.15
    with pytest.raises(Exception):
        Policy(max_stock_exposure=1.5)
    with pytest.raises(Exception):
        Policy(min_cash=-0.1)


def test_policy_sector_below_stock_warns_but_is_valid():
    policy = Policy(max_stock_exposure=0.40, max_sector_exposure=0.30,
                    max_var_95=None, max_drawdown=None)
    warnings = policy.policy_warnings()
    assert len(warnings) == 1 and "max_sector_exposure" in warnings[0]


# ---------------------------------------------------------------------------
# Engine — the roadmap's hand-computed cases
# ---------------------------------------------------------------------------


def test_buy_150k_ogdc_rejected_with_exactly_two_violations():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "OGDC", "side": "BUY", "value": 150_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert result["decision"] == "REJECTED"

    stock = _rule(result, "max_stock_exposure", "OGDC")
    assert stock["current_value"] == pytest.approx(0.25)
    assert stock["post_trade_value"] == pytest.approx(0.40)
    assert stock["limit"] == pytest.approx(0.30)
    assert stock["excess"] == pytest.approx(0.10)
    assert stock["passed"] is False

    sector = _rule(result, "max_sector_exposure", "Oil & Gas")
    assert sector["current_value"] == pytest.approx(0.45)
    assert sector["post_trade_value"] == pytest.approx(0.60)
    assert sector["limit"] == pytest.approx(0.50)
    assert sector["excess"] == pytest.approx(0.10)
    assert sector["passed"] is False

    # Cash lands exactly on the minimum: the boundary passes (>=).
    cash = _rule(result, "min_cash")
    assert cash["current_value"] == pytest.approx(0.20)
    assert cash["post_trade_value"] == pytest.approx(0.05)
    assert cash["passed"] is True

    failed = [r for r in result["rules"] if r["passed"] is False]
    assert len(failed) == 2
    assert sorted(result["reasons"]) == [
        "MAX_SECTOR_EXPOSURE", "MAX_STOCK_EXPOSURE",
    ]


def test_explanation_numbers_all_appear_in_rule_results():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "OGDC", "side": "BUY", "value": 150_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    allowed = set()
    for r in result["rules"]:
        for key in ("current_value", "post_trade_value", "limit", "excess"):
            if r[key] is not None:
                allowed.add(round(float(r[key]), 4))
    for key in ("price", "trade_value", "quantity"):
        allowed.add(round(float(result[key]), 4))
    allowed.add(round(float(result["post_trade"]["cash_fraction"]), 4))
    numbers = [float(x) for x in re.findall(r"\d+\.\d+", result["explanation"])]
    assert numbers, result["explanation"]
    for n in numbers:
        assert round(n, 4) in allowed, (n, result["explanation"])


def test_buy_50k_luck_approved():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "LUCK", "side": "BUY", "value": 50_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert result["decision"] == "APPROVED"
    assert _rule(result, "max_stock_exposure", "LUCK")[
        "post_trade_value"] == pytest.approx(0.20)
    assert _rule(result, "min_cash")["post_trade_value"] == pytest.approx(0.15)
    assert all(r["passed"] for r in result["rules"])


def test_buy_more_than_cash_rejected_insufficient_cash():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "LUCK", "side": "BUY", "value": 250_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert result["decision"] == "REJECTED"
    assert result["reasons"] == ["INSUFFICIENT_CASH"]


def test_sell_more_than_owned_rejected_insufficient_shares():
    # LUCK holding is 150,000 shares at price 1.0.
    result = evaluate_trade(
        demo_portfolio(),
        {"symbol": "LUCK", "side": "SELL", "quantity": 200_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert result["decision"] == "REJECTED"
    assert result["reasons"] == ["INSUFFICIENT_SHARES"]


def test_sell_reducing_a_violated_exposure_is_allowed():
    portfolio = demo_portfolio()
    # Push OGDC to 400,000 (exposure 0.40, already over the 0.30 limit)
    # by moving the LUCK value into it; total stays 1,000,000.
    portfolio["holdings"][0]["value"] = 400_000.0
    portfolio["holdings"][3]["value"] = 0.0
    del portfolio["holdings"][3]
    pre = evaluate_trade(
        portfolio, {"symbol": "PPL", "side": "BUY", "value": 1_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert _rule(pre, "max_stock_exposure", "OGDC")["passed"] is False

    result = evaluate_trade(
        portfolio, {"symbol": "OGDC", "side": "SELL", "value": 150_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert result["decision"] == "APPROVED"
    assert _rule(result, "max_stock_exposure", "OGDC")[
        "post_trade_value"] == pytest.approx(0.25)


def test_soft_warnings_never_reject():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "LUCK", "side": "BUY", "value": 50_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
        warnings=[{"type": "anomaly_flag", "symbol": "LUCK"}],
    )
    assert result["decision"] == "APPROVED"
    assert result["warnings"] == [{"type": "anomaly_flag", "symbol": "LUCK"}]


def test_var_rule_fails_closed_without_history():
    # Default policy has VaR/drawdown enabled; dict prices carry no
    # history, so those rules are not evaluated and fail closed.
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "LUCK", "side": "BUY", "value": 50_000.0},
        Policy(), PRICES_AT_ONE,
    )
    assert result["decision"] == "REJECTED"
    assert _rule(result, "max_var_95")["status"] == "not_evaluated"
    assert _rule(result, "max_drawdown")["status"] == "not_evaluated"


def test_disabled_rules_are_reported_skipped():
    result = evaluate_trade(
        demo_portfolio(), {"symbol": "LUCK", "side": "BUY", "value": 50_000.0},
        ARITHMETIC_POLICY, PRICES_AT_ONE,
    )
    assert _rule(result, "max_var_95")["status"] == "skipped"
    assert _rule(result, "max_drawdown")["status"] == "skipped"


# ---------------------------------------------------------------------------
# Database fixtures
# ---------------------------------------------------------------------------


def _make_engine(tmp_path, name="test.db"):
    engine = create_engine(
        f"sqlite:///{tmp_path}/{name}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    return engine


def _seed_market_data(session: Session, days=40, close=100.0):
    """Small price history: the demo symbols at a constant close."""
    import datetime

    for symbol, sector in SECTORS.items():
        session.add(Stock(symbol=symbol, name=symbol, sector=sector))
    start = datetime.date(2024, 1, 1)
    for i in range(days):
        day = start + datetime.timedelta(days=i)
        for symbol in SECTORS:
            session.add(Price(
                symbol=symbol, date=day, open=close, high=close, low=close,
                close=close, volume=1000, source="test fixture",
                adjusted_flag=False,
            ))
    session.flush()


def _make_portfolio(session: Session, ogdc_qty=2_000.0, cash=200_000.0):
    """Portfolio at close 100, total 1,000,000: OGDC 200k, PPL 200k,
    MEBL 250k, LUCK 150k, cash 200k by default — plus a
    VaR/drawdown-disabled policy so the DB tests stay pure arithmetic
    on the constant-price fixture."""
    portfolio = Portfolio(name="Test Portfolio", cash=cash)
    session.add(portfolio)
    session.flush()
    quantities = {"OGDC": ogdc_qty, "PPL": 2_000.0, "MEBL": 2_500.0,
                  "LUCK": 1_500.0}
    for symbol, qty in quantities.items():
        if qty:
            session.add(Holding(
                portfolio_id=portfolio.id, symbol=symbol,
                quantity=qty, avg_cost=100.0,
            ))
    session.flush()
    create_policy(session, portfolio.id, ARITHMETIC_POLICY)
    session.flush()
    return portfolio.id


@pytest.fixture()
def db_engine(tmp_path):
    engine = _make_engine(tmp_path)
    with Session(bind=engine) as session:
        _seed_market_data(session)
        session.commit()
    return engine


# ---------------------------------------------------------------------------
# Policy versioning
# ---------------------------------------------------------------------------


def test_policy_versioning(db_engine):
    with Session(bind=db_engine) as session:
        portfolio_id = _make_portfolio(session)
        session.commit()
    with Session(bind=db_engine) as session:
        v1 = get_latest_policy(session, portfolio_id)
        assert v1.version == 1
        original_json = v1.json
        updated = Policy(max_stock_exposure=0.45, max_var_95=None,
                         max_drawdown=None)
        v2 = create_policy(session, portfolio_id, updated)
        session.commit()
        assert v2.version == 2
        history = get_policy_history(session, portfolio_id)
        assert [row.version for row in history] == [1, 2]
        assert history[0].json == original_json  # v1 row unchanged
        assert json.loads(history[0].json)["max_stock_exposure"] == 0.30
        assert get_latest_policy(session, portfolio_id).version == 2


# ---------------------------------------------------------------------------
# Split orders, persistence and verification (through the locked path)
# ---------------------------------------------------------------------------


def test_split_order_second_buy_rejected_on_updated_holdings(db_engine):
    with Session(bind=db_engine) as session:
        portfolio_id = _make_portfolio(session)  # OGDC starts at 0.20
        session.commit()

    trade = {"symbol": "OGDC", "side": "BUY", "quantity": 800.0}  # 80,000
    first = evaluate_and_persist_decision(db_engine, portfolio_id, trade)
    assert first["decision"] == "APPROVED"  # OGDC 0.20 -> 0.28, sector 0.48

    second = evaluate_and_persist_decision(db_engine, portfolio_id, trade)
    assert second["decision"] == "REJECTED"  # would be 0.36 / sector 0.56
    assert "MAX_STOCK_EXPOSURE" in second["reasons"]

    with Session(bind=db_engine) as session:
        holding = session.execute(
            select(Holding).where(
                Holding.portfolio_id == portfolio_id,
                Holding.symbol == "OGDC",
            )
        ).scalar_one()
        assert holding.quantity == pytest.approx(2_800.0)  # only buy 1 applied
        decisions = session.execute(
            select(Decision).order_by(Decision.id)
        ).scalars().all()
        assert [d.decision for d in decisions] == ["APPROVED", "REJECTED"]


def test_concurrent_buys_cannot_both_pass(db_engine):
    """Two threads race the same 80,000 OGDC buy; BEGIN IMMEDIATE
    serialises them, so exactly one is approved. This proves the
    transactional behaviour on a file DB — it does not prove anything
    about multi-process or non-SQLite deployments."""
    with Session(bind=db_engine) as session:
        portfolio_id = _make_portfolio(session)
        session.commit()

    trade = {"symbol": "OGDC", "side": "BUY", "quantity": 800.0}
    results, errors = {}, {}

    def worker(key):
        try:
            results[key] = evaluate_and_persist_decision(
                db_engine, portfolio_id, dict(trade))
        except Exception as exc:  # pragma: no cover - failure path
            errors[key] = exc

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not errors
    decisions = sorted(r["decision"] for r in results.values())
    assert decisions == ["APPROVED", "REJECTED"]


def test_verify_match_then_tampered_snapshot_mismatch(db_engine):
    with Session(bind=db_engine) as session:
        portfolio_id = _make_portfolio(session)
        session.commit()

    out = evaluate_and_persist_decision(
        db_engine, portfolio_id,
        {"symbol": "OGDC", "side": "BUY", "quantity": 1_500.0},  # rejected
    )
    assert out["decision"] == "REJECTED"

    with Session(bind=db_engine) as session:
        check = verify_decision(session, out["decision_id"])
        assert check["status"] == "match"

        # Tamper with the stored snapshot (a test-only direct write —
        # application code has no update path for decisions).
        row = session.get(Decision, out["decision_id"])
        snapshot = json.loads(row.snapshot_json)
        snapshot["portfolio"]["cash"] = 2_000_000.0
        row.snapshot_json = json.dumps(snapshot, sort_keys=True)
        session.commit()

    with Session(bind=db_engine) as session:
        check = verify_decision(session, out["decision_id"])
        assert check["status"] == "mismatch"


def test_rejected_trade_does_not_change_holdings(db_engine):
    with Session(bind=db_engine) as session:
        portfolio_id = _make_portfolio(session)
        session.commit()
    out = evaluate_and_persist_decision(
        db_engine, portfolio_id,
        {"symbol": "OGDC", "side": "BUY", "quantity": 1_500.0},
    )
    assert out["decision"] == "REJECTED"
    with Session(bind=db_engine) as session:
        portfolio = session.get(Portfolio, portfolio_id)
        assert portfolio.cash == pytest.approx(200_000.0)
        holding = session.execute(
            select(Holding).where(
                Holding.portfolio_id == portfolio_id,
                Holding.symbol == "OGDC",
            )
        ).scalar_one()
        assert holding.quantity == pytest.approx(2_000.0)


# ---------------------------------------------------------------------------
# Seed
# ---------------------------------------------------------------------------


def test_seed_builds_demo_portfolio_and_is_idempotent(tmp_path):
    engine = _make_engine(tmp_path, "seed.db")
    with Session(bind=engine) as session:
        _seed_market_data(session, days=5, close=100.0)
        session.commit()
    with Session(bind=engine) as session:
        portfolio_id = seed_demo(session)
        session.commit()
    with Session(bind=engine) as session:
        portfolio = session.get(Portfolio, portfolio_id)
        assert portfolio.cash == pytest.approx(200_000.0)
        holdings = {
            h.symbol: h for h in session.execute(
                select(Holding).where(Holding.portfolio_id == portfolio_id)
            ).scalars()
        }
        # At close 100: quantities are value / 100 exactly.
        assert holdings["OGDC"].quantity == pytest.approx(2_500.0)
        assert holdings["PPL"].quantity == pytest.approx(2_000.0)
        assert holdings["MEBL"].quantity == pytest.approx(2_000.0)
        assert holdings["LUCK"].quantity == pytest.approx(1_500.0)
        policy = get_latest_policy(session, portfolio_id)
        assert policy is not None and policy.version == 1
        assert json.loads(policy.json)["max_stock_exposure"] == 0.30

        again = seed_demo(session)
        session.commit()
        assert again == portfolio_id
        count = len(session.execute(
            select(Portfolio).where(Portfolio.name == portfolio.name)
        ).scalars().all())
        assert count == 1
