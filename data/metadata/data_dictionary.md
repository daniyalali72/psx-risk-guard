# Data Dictionary — Stage 2

Database: SQLite file at the configured `DATABASE_URL`
(default `data/psx_riskguard.db`), built by
`scripts/stage2_ingest.py` / `python -m app.data.loader` from the raw
CSVs. All monetary values are PKR prices as supplied; all returns are
signed fractions (0.10 = +10%), never percentages (roadmap rule 8).

## Table `stocks`

| Column | Type | Notes |
|---|---|---|
| symbol | TEXT, PK | PSX ticker, e.g. `OGDC` |
| name | TEXT | Full company name (see sector_map.csv) |
| sector | TEXT | One of Oil & Gas, Banking, Cement, Fertilizer, Technology, Power |

## Table `prices`

Daily OHLCV, one row per (symbol, date) — that pair is the composite
primary key, so duplicates are impossible.

| Column | Type | Notes |
|---|---|---|
| symbol | TEXT, PK, FK → stocks.symbol | |
| date | DATE, PK | Trading date, stored ascending on load |
| open / high / low / close | REAL | As supplied, unadjusted |
| volume | INTEGER | Shares traded, as supplied |
| source | TEXT | `psxdata (PSX data portal), downloaded by Danial and supplied as CSV` on every Stage 2 row |
| adjusted_flag | BOOLEAN | False on every Stage 2 row: large jumps are flagged in reports, never adjusted (no reliable adjustment data) |

The raw files' extra `is_anomaly` column is **not** stored in this
table (it is not in the roadmap section 4 schema); it remains in the
raw CSVs and its counts are in `data_quality_report.md`.

## Table `index_prices`

| Column | Type | Notes |
|---|---|---|
| date | DATE, PK | |
| close | REAL | KSE-100 closing level |
| change_pct | REAL, nullable | Daily change as a fraction |

**Empty in Stage 2**: no KSE-100 file was supplied and none was
fabricated. See `docs/limitations.md`.

## Table `returns`

Daily simple returns computed in Stage 2 from `prices`:
`daily_return = (close_t - close_{t-1}) / close_{t-1}`, using only the
symbol's own consecutive rows (chronological, no look-ahead).

| Column | Type | Notes |
|---|---|---|
| symbol | TEXT, PK, FK → stocks.symbol | |
| date | DATE, PK | Date of the second price of the pair (the day the return is realised) |
| daily_return | REAL | Signed fraction; the first date of each symbol has no row |

Reproducible at any time by re-running the loader; also exported to
`data/processed/returns.csv` by `scripts/stage2_ingest.py`.

## File `data/processed/sector_map.csv`

Columns: symbol, name, sector — the 15-symbol universe and its sector
groupings (roadmap section 7). Names are the companies' well-known
full names; per the build instruction, a symbol itself would be used
as the name rather than inventing an uncertain legal name (not needed
for these 15).

## Raw files `data/raw/psx_prices/<SYMBOL>_historical.csv`

Unchanged as supplied by Danial. Columns: date (descending),
open, high, low, close, volume, is_anomaly (psxdata's own flag).
Git-ignored; PSX restricts redistribution — demo use only.
