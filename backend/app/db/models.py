"""SQLAlchemy models.

Stage 1 defines only the declarative Base. The tables from roadmap
section 4 (stocks, prices, index_prices, portfolios, holdings, policies,
trades, decisions) are created in Stages 2 and 4.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
