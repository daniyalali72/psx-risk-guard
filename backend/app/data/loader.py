"""Data loading for Stage 2 (roadmap section 7).

Reads the raw CSVs in ``data/raw/psx_prices/`` (``<SYMBOL>_historical.csv``,
columns date/open/high/low/close/volume/is_anomaly, dates descending as
supplied) into the ``stocks`` and ``prices`` tables, computes daily simple
returns into the ``returns`` table, and creates the ``index_prices``
table empty (no KSE-100 file was supplied — see docs/limitations.md).

Idempotency: per symbol, the loader deletes that symbol's existing
``prices`` and ``returns`` rows and reloads them, and upserts the
``stocks`` row. The composite primary key (symbol, date) on both tables
also makes duplicate rows impossible. Running the loader twice therefore
yields exactly the same row counts.

``source`` recorded on every price row: ``SOURCE`` below.
``adjusted_flag`` is False for every row: jumps are flagged by
``app.data.cleaning``, never adjusted (no reliable adjustment data).

Runnable entry point (uses the configured DATABASE_URL):

    cd backend && python -m app.data.loader
"""
import csv
from pathlib import Path

import pandas as pd
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT
from app.data.cleaning import clean_prices, returns_frame
from app.db.models import Base, DailyReturn, IndexPrice, Price, Stock

SOURCE = "psxdata (PSX data portal), downloaded by Danial and supplied as CSV"

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "psx_prices"
SECTOR_MAP_PATH = PROJECT_ROOT / "data" / "processed" / "sector_map.csv"

# symbol, name, sector — roadmap section 7 sector groupings.
# Names are the companies' well-known full names; where a name were not
# certain the symbol would be used instead of inventing a legal name
# (all 15 below are names we are confident in).
SECTOR_DATA = [
    ("OGDC", "Oil & Gas Development Company", "Oil & Gas"),
    ("PPL", "Pakistan Petroleum Limited", "Oil & Gas"),
    ("POL", "Pakistan Oilfields Limited", "Oil & Gas"),
    ("HBL", "Habib Bank Limited", "Banking"),
    ("MEBL", "Meezan Bank Limited", "Banking"),
    ("UBL", "United Bank Limited", "Banking"),
    ("MCB", "MCB Bank Limited", "Banking"),
    ("LUCK", "Lucky Cement Limited", "Cement"),
    ("MLCF", "Maple Leaf Cement Factory Limited", "Cement"),
    ("DGKC", "D. G. Khan Cement Company Limited", "Cement"),
    ("FFC", "Fauji Fertilizer Company Limited", "Fertilizer"),
    ("EFERT", "Engro Fertilizers Limited", "Fertilizer"),
    ("SYS", "Systems Limited", "Technology"),
    ("TRG", "TRG Pakistan Limited", "Technology"),
    ("HUBC", "The Hub Power Company Limited", "Power"),
]


def write_sector_map(path: Path = SECTOR_MAP_PATH) -> Path:
    """Write data/processed/sector_map.csv from SECTOR_DATA."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["symbol", "name", "sector"])
        writer.writerows(SECTOR_DATA)
    return path


def load_sector_map(path: Path = SECTOR_MAP_PATH) -> list:
    """Read the sector map CSV, regenerating it from SECTOR_DATA if absent.

    Returns a list of dicts with keys symbol, name, sector.
    """
    if not Path(path).exists():
        write_sector_map(Path(path))
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def load_symbol(session: Session, symbol: str, name: str, sector: str,
                raw_dir: Path = RAW_DIR) -> dict:
    """Load one symbol's raw CSV into stocks/prices/returns.

    Returns the cleaning/loading stats for the symbol (see
    ``app.data.cleaning.CleaningReport`` plus price/return row counts).
    Does not commit — the caller owns the transaction.
    """
    raw_path = Path(raw_dir) / f"{symbol}_historical.csv"
    raw = pd.read_csv(raw_path)
    clean, report = clean_prices(raw, symbol)

    session.merge(Stock(symbol=symbol, name=name, sector=sector))
    session.flush()
    # Delete-and-reload per symbol: the idempotency mechanism.
    session.execute(delete(Price).where(Price.symbol == symbol))
    session.execute(delete(DailyReturn).where(DailyReturn.symbol == symbol))
    session.flush()

    import datetime

    price_rows = [
        Price(
            symbol=symbol,
            date=datetime.date.fromisoformat(str(row.date)),
            open=float(row.open),
            high=float(row.high),
            low=float(row.low),
            close=float(row.close),
            volume=int(row.volume),
            source=SOURCE,
            adjusted_flag=False,
        )
        for row in clean.itertuples()
    ]
    session.add_all(price_rows)

    rets = returns_frame(clean, symbol)
    session.add_all(
        DailyReturn(
            symbol=symbol,
            date=datetime.date.fromisoformat(str(row.date)),
            daily_return=float(row.daily_return),
        )
        for row in rets.itertuples()
    )
    session.flush()

    return {
        "symbol": symbol,
        "prices_loaded": len(price_rows),
        "returns_loaded": len(rets),
        "report": report,
    }


def load_all(session: Session, raw_dir: Path = RAW_DIR,
             sector_map_path: Path = SECTOR_MAP_PATH) -> dict:
    """Create tables (incl. empty index_prices) and load every symbol.

    Commits at the end. Returns aggregate stats:
    {symbols: [...per-symbol dicts...], total_prices, total_returns}.
    """
    Base.metadata.create_all(bind=session.get_bind())
    results = [
        load_symbol(session, row["symbol"], row["name"], row["sector"],
                    raw_dir=raw_dir)
        for row in load_sector_map(sector_map_path)
    ]
    session.commit()
    return {
        "symbols": results,
        "total_prices": sum(r["prices_loaded"] for r in results),
        "total_returns": sum(r["returns_loaded"] for r in results),
    }


def count_rows(session: Session) -> dict:
    """Current row counts per Stage 2 table (for reporting/verification)."""
    return {
        "stocks": session.scalar(select(func.count()).select_from(Stock)),
        "prices": session.scalar(select(func.count()).select_from(Price)),
        "returns": session.scalar(
            select(func.count()).select_from(DailyReturn)
        ),
        "index_prices": session.scalar(
            select(func.count()).select_from(IndexPrice)
        ),
    }


def main() -> None:
    from app.db.session import SessionLocal, engine

    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        stats = load_all(session)
        counts = count_rows(session)
        print(f"Loaded {len(stats['symbols'])} symbols: "
              f"{stats['total_prices']} prices, "
              f"{stats['total_returns']} returns")
        for row in stats["symbols"]:
            rep = row["report"]
            print(f"  {row['symbol']}: {row['prices_loaded']} prices, "
                  f"{row['returns_loaded']} returns, "
                  f"{rep.duplicates_dropped} duplicates dropped, "
                  f"{len(rep.gaps)} gaps >10d, {len(rep.jumps)} jumps >15%")
        print(f"DB row counts: {counts}")
    finally:
        session.close()


if __name__ == "__main__":
    main()
