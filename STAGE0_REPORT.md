# PSX RiskGuard — Stage 0 Report

Date: 2026-12-10 (supersedes the blocked report of 2026-12-09)
Stage: 0 — data feasibility, using data Danial supplied himself.

## Verdict: ACCEPTED with one unmet item (KSE-100)

Real PSX data is now in the project and has passed quality checks. The one
unmet acceptance item is the KSE-100 index, which Danial's upload did not
include and which has **not** been fabricated.

## What happened

- Fetching from this VM failed on 2026-12-09 (psxdata timeout; then PSX
  auth error 403 for all 15 symbols when Danial's script was run here).
- Danial ran his own psxdata download on his PC (`scripts/download_psx_danial.py`)
  and uploaded the resulting CSVs on 2026-12-10.
- The 15 CSVs were copied unchanged into `data/raw/psx_prices/` and checked
  with `scripts/stage0_quality_checks.py` (full results:
  `data/metadata/quality_check_results.json`,
  summary: `data/metadata/data_quality_report.md`).

## Data obtained

- Symbols (15): OGDC, PPL, POL, HBL, MEBL, UBL, MCB, LUCK, MLCF, DGKC,
  FFC, EFERT, SYS, TRG, HUBC — across energy, banking, cement, fertilizer,
  technology and power.
- Columns: date, open, high, low, close, volume, is_anomaly.
- Rows: 2,459–2,477 per symbol; 37,119 total.
- Range: 2016-12-13 to 2026-12-09 for every symbol (~9.99 years, far above
  the roadmap's 3-year target).

## Quality check results (real, from the script run)

- Duplicate dates: 0 in every file.
- Missing values: 0 in every column of every file.
- Zero/negative prices: 0.
- Zero-volume days: 0. Volume spikes >10x median occur in 14/15 symbols
  (SYS worst: 160 spikes, largest 127.7x median) — flagged, not adjusted.
- Large close jumps: 8 days >15%, 5 days >20% across all symbols. Largest:
  SYS -81.00% (2025-06-02), LUCK -79.51% (2025-04-28), UBL -50.05%
  (2025-06-23), SYS -47.21% (2022-03-31). Consistent with splits/bonus
  issues; flagged for Stage 2 to record via `adjusted_flag`, not adjusted here.
- `is_anomaly=True` on 27 rows total, as supplied by psxdata.

## Acceptance (roadmap section 5)

| Criterion | Status |
|---|---|
| At least 3 stocks + KSE-100 with 3+ years daily data | **Stocks: exceeded** (15 stocks, ~10 years). **KSE-100: NOT met** — not supplied, not fabricated |
| Raw files git-ignored | Met — `.gitignore` contains `data/raw/` |
| Licensing note (PSX restricts redistribution; demo only) | Met — in `data/metadata/sources.md` |
| Data quality report written | Met — `data/metadata/data_quality_report.md` with real results |

## Consequence of the missing KSE-100

Beta and all index-relative features are blocked until Danial supplies a
KSE-100 CSV in the same format. Everything else in Tier 1 can proceed.
Recorded in `docs/limitations.md`.

No network fetching of market data was attempted in this stage, and
nothing was pushed to GitHub.
