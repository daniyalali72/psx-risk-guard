"""SQLAlchemy models.

Stage 1 defined only the declarative Base. Stage 2 adds the market-data
tables from roadmap section 4: ``stocks``, ``prices`` and
``index_prices``, plus a ``returns`` table for the daily simple returns
computed in Stage 2 (roadmap section 7: "Compute daily simple returns and
store them" — stored here, reproducible from ``prices``; see
``data/metadata/data_dictionary.md``).

Stage 4 adds the portfolio / policy / trade / decision tables of
section 4 (see the Stage 4 classes below). Decisions are append-only:
no application code updates or deletes decision rows.

Sign convention (roadmap global rule 7): wherever loss metrics are stored
in later stages, VaR, CVaR and drawdown are positive loss fractions.
Prices and returns here are plain values / signed fractions.
"""
import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class Base(DeclarativeBase):
    pass


class Stock(Base):
    """One row per listed symbol in the universe (roadmap section 4)."""

    __tablename__ = "stocks"

    symbol: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    sector: Mapped[str] = mapped_column(String, nullable=False)


class Price(Base):
    """Daily OHLCV for one symbol on one date.

    The composite primary key (symbol, date) is the unique constraint that
    makes duplicate (symbol, date) rows impossible and loading idempotent.
    ``adjusted_flag`` is False for every Stage 2 row: large jumps are
    flagged in the quality reports but never adjusted, because no reliable
    adjustment data exists (roadmap section 7).
    """

    __tablename__ = "prices"

    symbol: Mapped[str] = mapped_column(
        ForeignKey("stocks.symbol"), primary_key=True
    )
    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source: Mapped[str] = mapped_column(String, nullable=False)
    adjusted_flag: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )


class IndexPrice(Base):
    """Daily KSE-100 index level (roadmap section 4).

    Created in Stage 2 but left EMPTY: no KSE-100 file was supplied and
    none is fabricated. See docs/limitations.md.
    """

    __tablename__ = "index_prices"

    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)


class DailyReturn(Base):
    """Daily simple return of a symbol's close: (P_t - P_{t-1}) / P_{t-1}.

    Stored as a signed fraction (0.10 = +10%), never a percentage
    (roadmap global rule 8). One row per price row except each symbol's
    first date, which has no previous close. Reproducible from ``prices``
    with ``app.data.cleaning.compute_daily_returns``.
    """

    __tablename__ = "returns"

    symbol: Mapped[str] = mapped_column(
        ForeignKey("stocks.symbol"), primary_key=True
    )
    date: Mapped[datetime.date] = mapped_column(Date, primary_key=True)
    daily_return: Mapped[float] = mapped_column(Float, nullable=False)


# ---------------------------------------------------------------------------
# Stage 4 tables (roadmap section 4): portfolios, holdings, policies,
# trades, decisions.
# ---------------------------------------------------------------------------


class Portfolio(Base):
    """A simulated portfolio: a cash balance plus holdings."""

    __tablename__ = "portfolios"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    cash: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )


class Holding(Base):
    """One position: quantity of a symbol held by a portfolio.

    ``quantity`` is a float because the Stage 4 seed derives quantities
    from target market values at the latest close (roadmap section 12
    note), which rarely yields whole shares.
    """

    __tablename__ = "holdings"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "symbol", name="uq_holding_portfolio_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(
        ForeignKey("portfolios.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(ForeignKey("stocks.symbol"), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    avg_cost: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class PolicyRow(Base):
    """One immutable version of a portfolio's policy (roadmap section 3).

    Editing a policy inserts a NEW row with ``version`` incremented;
    existing rows are never mutated by application code. The policy
    itself is stored as JSON text in ``json`` (validated by
    ``app.policy.schema.Policy`` before it is stored).
    """

    __tablename__ = "policies"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "version", name="uq_policy_portfolio_version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(
        ForeignKey("portfolios.id"), nullable=False
    )
    version: Mapped[int] = mapped_column(nullable=False)
    json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )


class Trade(Base):
    """A proposed simulated trade that was evaluated (roadmap section 4).

    A row is written for every evaluation, approved or rejected; the
    holdings/cash changes are applied only when the decision is
    APPROVED (see ``app.policy.decisions``). Trades are simulated —
    never real orders (roadmap section 0).
    """

    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(
        ForeignKey("portfolios.id"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    side: Mapped[str] = mapped_column(String, nullable=False)  # BUY | SELL
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )


class Decision(Base):
    """Append-only decision record (roadmap sections 3 and 4).

    Stores the exact inputs of one evaluation — portfolio snapshot,
    proposed trade, policy version + policy JSON, data version (last
    price date), model version — plus the hard-rule results, the soft
    warnings (kept separate: they can never reject), the final decision
    and the plain-language explanation. Application code provides NO
    update or delete path for decisions.
    """

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    trade_id: Mapped[int] = mapped_column(ForeignKey("trades.id"), nullable=False)
    policy_id: Mapped[int] = mapped_column(
        ForeignKey("policies.id"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String, nullable=False)  # APPROVED | REJECTED
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    rules_json: Mapped[str] = mapped_column(Text, nullable=False)
    warnings_json: Mapped[str] = mapped_column(Text, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    data_version: Mapped[str] = mapped_column(String, nullable=False)
    model_version: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, nullable=False, default=_utcnow
    )
