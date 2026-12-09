"""Demo portfolio seed (Stage 4, roadmap sections 4 and 12).

Builds the roadmap demo portfolio reproducibly from a clean database
in which the Stage 2 market data has already been loaded:

- total value PKR 1,000,000 at the latest closes in ``prices``:
  OGDC 250,000, PPL 200,000, MEBL 200,000, LUCK 150,000, cash 200,000;
- the roadmap section 3 default policy as policy version 1.

Value-based positions (roadmap section 12 note): the seed stores
*quantities* derived from the target values — quantity = target value
/ latest close for the symbol — and sets ``avg_cost`` to that latest
close, so each position's market value at seeding is exactly its
target value. Quantities are therefore fractional; that is the
documented choice, also recorded in docs/limitations.md. Prices are
the local store's latest closes, not live quotes (roadmap section 3).

Re-running the seed: if a portfolio named :data:`DEMO_PORTFOLIO_NAME`
already exists, the seed is a no-op and returns the existing
portfolio's id (it never duplicates the demo portfolio and never
resets an existing one's holdings or cash — a non-clean database is
left exactly as it was). Tables are created if missing
(``Base.metadata.create_all``), but market data is NOT loaded here:
if any demo symbol has no prices, the seed raises RuntimeError
explaining that Stage 2 ingestion must run first.

Run with::

    cd backend && python -m app.db.seed
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Holding, Portfolio, Price
from app.db.session import engine
from app.db.models import Base
from app.policy.decisions import create_policy
from app.policy.schema import DEFAULT_POLICY

DEMO_PORTFOLIO_NAME = "Demo Portfolio"

#: Target market values (PKR) at the latest closes; cash on top.
DEMO_TARGETS = {
    "OGDC": 250_000.0,
    "PPL": 200_000.0,
    "MEBL": 200_000.0,
    "LUCK": 150_000.0,
}
DEMO_CASH = 200_000.0


def _latest_close(session: Session, symbol: str) -> float:
    close = session.execute(
        select(Price.close)
        .where(Price.symbol == symbol)
        .order_by(Price.date.desc())
        .limit(1)
    ).scalar_one_or_none()
    if close is None:
        raise RuntimeError(
            "no prices for %s: run Stage 2 ingestion before seeding" % symbol
        )
    return float(close)


def seed_demo(session: Session) -> int:
    """Create the demo portfolio (idempotently) and return its id.

    See the module docstring for the value-based quantity derivation
    and the no-op behaviour when the demo portfolio already exists.
    The caller owns the transaction (this function flushes but does
    not commit).
    """
    # A database built by Stage 2 ingestion predates the Stage 4
    # tables; create any that are missing (no-op when they exist).
    Base.metadata.create_all(session.bind)
    existing = session.execute(
        select(Portfolio).where(Portfolio.name == DEMO_PORTFOLIO_NAME)
    ).scalar_one_or_none()
    if existing is not None:
        return existing.id

    portfolio = Portfolio(name=DEMO_PORTFOLIO_NAME, cash=DEMO_CASH)
    session.add(portfolio)
    session.flush()

    for symbol, target_value in DEMO_TARGETS.items():
        close = _latest_close(session, symbol)
        session.add(Holding(
            portfolio_id=portfolio.id,
            symbol=symbol,
            quantity=target_value / close,
            avg_cost=close,
        ))
    session.flush()

    create_policy(session, portfolio.id, DEFAULT_POLICY)
    session.flush()
    return portfolio.id


def main() -> None:
    Base.metadata.create_all(engine)
    with Session(bind=engine) as session:
        portfolio_id = seed_demo(session)
        session.commit()
        count = session.execute(
            select(func.count()).select_from(Holding).where(
                Holding.portfolio_id == portfolio_id
            )
        ).scalar()
        print(
            "Demo portfolio id=%d with %d holdings (seed is idempotent: "
            "re-running does not duplicate it)." % (portfolio_id, count)
        )


if __name__ == "__main__":
    main()
