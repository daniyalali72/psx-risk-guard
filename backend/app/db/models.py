"""SQLAlchemy models.

Stage 1 defined only the declarative Base. Stage 2 adds the market-data
tables from roadmap section 4: ``stocks``, ``prices`` and
``index_prices``, plus a ``returns`` table for the daily simple returns
computed in Stage 2 (roadmap section 7: "Compute daily simple returns and
store them" — stored here, reproducible from ``prices``; see
``data/metadata/data_dictionary.md``).

The portfolio / policy / trade / decision tables of section 4 belong to
later stages and are deliberately not built yet.

Sign convention (roadmap global rule 7): wherever loss metrics are stored
in later stages, VaR, CVaR and drawdown are positive loss fractions.
Prices and returns here are plain values / signed fractions.
"""
import datetime

from sqlalchemy import BigInteger, Boolean, Date, Float, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
