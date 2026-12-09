# Data Quality Report — Stage 0 (supplied data)

Generated from `scripts/stage0_quality_checks.py` run on 2026-12-10 against
`data/raw/psx_prices/<SYMBOL>_historical.csv` (full machine-readable results:
`data/metadata/quality_check_results.json`).

**Totals:** 15 symbols, 37,119 rows, 2016-12-13 to 2026-12-09 (~9.99 years) for every symbol.

## Per-symbol results

| Symbol | Rows | Date range | Dup dates | Missing values | Zero/neg prices | Zero-vol days | Vol spikes >10x median | Jumps >15% | Jumps >20% | is_anomaly=True |
|---|---|---|---|---|---|---|---|---|---|---|
| DGKC | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 3 | 0 | 0 | 1 |
| EFERT | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 11 | 0 | 0 | 2 |
| FFC | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 20 | 0 | 0 | 3 |
| HBL | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 23 | 0 | 0 | 1 |
| HUBC | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 38 | 1 | 0 | 4 |
| LUCK | 2472 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 31 | 1 | 1 | 0 |
| MCB | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 13 | 0 | 0 | 4 |
| MEBL | 2459 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 21 | 0 | 0 | 3 |
| MLCF | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 8 | 0 | 0 | 1 |
| OGDC | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 21 | 0 | 0 | 0 |
| POL | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 8 | 1 | 1 | 0 |
| PPL | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 46 | 2 | 0 | 1 |
| SYS | 2464 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 160 | 2 | 2 | 4 |
| TRG | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| UBL | 2477 | 2016-12-13..2026-12-09 | 0 | 0 | 0 | 0 | 15 | 1 | 1 | 2 |

## Worst single-day close jumps (top 2 per symbol, %)

- **DGKC**: 2025-06-24 +10.00%, 2026-03-02 -10.00%
- **EFERT**: 2025-05-12 +10.00%, 2026-04-08 +9.94%
- **FFC**: 2025-05-12 +10.00%, 2026-04-08 +10.00%
- **HBL**: 2026-03-10 +10.00%, 2026-04-08 +10.00%
- **HUBC**: 2022-10-11 -18.79%, 2025-05-12 +10.00%
- **LUCK**: 2025-04-28 -79.51%, 2025-05-12 +10.00%
- **MCB**: 2026-03-02 -10.00%, 2026-04-08 +8.98%
- **MEBL**: 2021-09-09 -11.75%, 2024-11-26 -10.00%
- **MLCF**: 2026-03-09 -10.00%, 2026-03-02 -10.00%
- **OGDC**: 2025-05-12 +10.00%, 2026-03-02 -10.00%
- **POL**: 2018-09-17 -21.10%, 2024-10-09 -12.36%
- **PPL**: 2019-10-16 -15.89%, 2018-10-12 -15.48%
- **SYS**: 2025-06-02 -81.00%, 2022-03-31 -47.21%
- **TRG**: 2026-04-02 +10.01%, 2024-09-18 +10.01%
- **UBL**: 2025-06-23 -50.05%, 2025-05-12 +10.00%

## Findings

- No duplicate dates, no missing values, and no zero/negative prices in any file.
- No zero-volume days in any file. Volume spikes above 10x the symbol median occur in 14 of 15 symbols (TRG is the exception); SYS has the most (160) and the largest worst spike (127.7x median on 2026-01-08). These are flagged, not adjusted.
- 8 single-day close moves exceed 15% and 5 exceed 20% across all symbols. The largest are SYS -81.00% (2025-06-02), LUCK -79.51% (2025-04-28), UBL -50.05% (2025-06-23) and SYS -47.21% (2022-03-31). Moves of this size are consistent with stock splits / bonus issues rather than ordinary trading, but **no adjustment has been applied and none is assumed** — they are flagged here for Stage 2 cleaning to detect and record with `adjusted_flag`, per the roadmap.
- Many ordinary days sit exactly at +/-10.00%, consistent with PSX daily price limits; this is expected, not an error.
- `is_anomaly` (as supplied by psxdata) is True on 27 rows in total across all symbols; per-symbol counts are in the table above.
- Dates are stored descending in the raw files (newest first); Stage 2 ingestion must sort ascending. Raw files are kept unchanged.
- **KSE-100 index: NOT supplied.** No index file exists, so index-relative checks, beta and KSE-100 features cannot run until Danial supplies it. See docs/limitations.md.
