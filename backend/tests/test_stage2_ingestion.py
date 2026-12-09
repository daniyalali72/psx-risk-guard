"""Stage 2 tests (roadmap section 7) on a small temporary database.

Fixture: one symbol (OGDC) with closes 100, 110, 99 — the hand-computed
returns example — plus one exact duplicate date row in the raw CSV to
prove cleaning drops it. No real market data is used here.
"""
import csv

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.data.cleaning import compute_daily_returns
from app.data.loader import load_all, load_sector_map, write_sector_map
from app.db.models import Base, DailyReturn, IndexPrice, Price, Stock

FIXTURE_ROWS = [
    # Deliberately descending, as the supplied raw files are, with a
    # duplicate 2024-01-03 row that cleaning must drop (keep first).
    ("2024-01-04", 99, 101, 98, 99, 3000),
    ("2024-01-03", 110, 112, 108, 110, 2000),
    ("2024-01-03", 110, 112, 108, 110, 2000),
    ("2024-01-02", 100, 102, 99, 100, 1000),
]


def _write_fixture(tmp_path):
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir(exist_ok=True)
    with open(raw_dir / "OGDC_historical.csv", "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["date", "open", "high", "low", "close", "volume", "is_anomaly"]
        )
        for date, o, h, lo, c, v in FIXTURE_ROWS:
            writer.writerow([date, o, h, lo, c, v, False])
    sector_map = tmp_path / "sector_map.csv"
    write_sector_map(sector_map)
    # Keep only the OGDC row so the fixture load is small and fast.
    rows = [r for r in load_sector_map(sector_map) if r["symbol"] == "OGDC"]
    with open(sector_map, "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["symbol", "name", "sector"])
        writer.writeheader()
        writer.writerows(rows)
    return raw_dir, sector_map


@pytest.fixture()
def session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/test.db")
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine)()
    yield sess
    sess.close()


def _load(session, tmp_path):
    raw_dir, sector_map = _write_fixture(tmp_path)
    return load_all(session, raw_dir=raw_dir, sector_map_path=sector_map)


def test_no_duplicate_symbol_date(session, tmp_path):
    _load(session, tmp_path)
    rows = session.execute(
        select(Price.symbol, Price.date, func.count())
        .group_by(Price.symbol, Price.date)
        .having(func.count() > 1)
    ).all()
    assert rows == []
    # 4 raw rows - 1 duplicate = 3 prices.
    assert session.scalar(select(func.count()).select_from(Price)) == 3


def test_all_prices_positive(session, tmp_path):
    _load(session, tmp_path)
    bad = session.scalar(
        select(func.count()).select_from(Price).where(
            (Price.open <= 0) | (Price.high <= 0)
            | (Price.low <= 0) | (Price.close <= 0)
        )
    )
    assert bad == 0


def test_returns_match_hand_computed_example(session, tmp_path):
    # Direct code path: closes 100, 110, 99 -> +0.10, -0.10.
    assert compute_daily_returns([100, 110, 99]) == pytest.approx(
        [0.10, -0.10]
    )
    # And through the loader into the returns table.
    _load(session, tmp_path)
    rets = session.execute(
        select(DailyReturn).order_by(DailyReturn.date)
    ).scalars().all()
    assert [str(r.date) for r in rets] == ["2024-01-03", "2024-01-04"]
    assert [r.daily_return for r in rets] == pytest.approx([0.10, -0.10])


def test_loader_is_idempotent(session, tmp_path):
    _load(session, tmp_path)
    first = (
        session.scalar(select(func.count()).select_from(Price)),
        session.scalar(select(func.count()).select_from(DailyReturn)),
        session.scalar(select(func.count()).select_from(Stock)),
    )
    _load(session, tmp_path)
    second = (
        session.scalar(select(func.count()).select_from(Price)),
        session.scalar(select(func.count()).select_from(DailyReturn)),
        session.scalar(select(func.count()).select_from(Stock)),
    )
    assert first == second == (3, 2, 1)


def test_index_prices_table_exists_and_is_empty(session, tmp_path):
    _load(session, tmp_path)
    assert session.scalar(select(func.count()).select_from(IndexPrice)) == 0


def test_queryable_by_date_range(session, tmp_path):
    _load(session, tmp_path)
    rows = session.execute(
        select(Price).where(
            Price.symbol == "OGDC",
            Price.date >= "2024-01-03",
            Price.date <= "2024-01-04",
        ).order_by(Price.date)
    ).scalars().all()
    assert [r.close for r in rows] == [110.0, 99.0]
    assert all(r.adjusted_flag is False for r in rows)
