# Stage 0 — Sources

Project: PSX RiskGuard
Data received: 2026-12-10 (downloaded by Danial on 2026-12-09/10)

## Licensing note

PSX restricts redistribution of its market data; this data is used for a
demo only. Raw files live under `data/raw/`, which is git-ignored, and must
not be redistributed.

## Source actually used: psxdata / PSX data portal, via Danial's own download

- Fetching from this workspace's VM was blocked earlier on 2026-12-09
  (psxdata timed out, then a run of Danial's script from the VM returned
  PSX auth error 403 for all 15 symbols). Danial therefore downloaded the
  data himself on his own PC and uploaded the CSVs to this project.
- Tool: `psxdata` package (`psxdata.stocks(symbol)`), which reads the PSX
  data portal (https://dps.psx.com.pk/historical).
- Fetch script: `scripts/download_psx_danial.py` (Danial's script, kept as
  supplied; it saved to `~/Desktop/PSX_RiskGuard_Datasets` on his PC).
- Files: `data/raw/psx_prices/<SYMBOL>_historical.csv`, copied unchanged
  from Danial's upload. Columns: date, open, high, low, close, volume,
  is_anomaly. Dates descend from 2026-12-09 to 2016-12-13.
- Symbols (15): OGDC, PPL, POL, HBL, MEBL, UBL, MCB, LUCK, MLCF, DGKC,
  FFC, EFERT, SYS, TRG, HUBC.
- Rows: 2,459–2,477 per symbol, 37,119 total. See
  `data/metadata/data_quality_report.md` for the checked results.

## Missing item: KSE-100 index — NOT SUPPLIED

No KSE-100 index file was included in Danial's upload, and none has been
fabricated. Until it is supplied:
- beta (stock vs index) cannot be computed,
- index-relative / KSE-100 features (Stage 7) cannot run,
- the `index_prices` table stays empty.
This is recorded in `docs/limitations.md` and `STAGE0_REPORT.md`.

## Other routes noted in the roadmap (not used for this dataset)

- pyPSX: not used. Earlier documentation check indicated its data calls
  require a free API key; it was not tested with a key.
- Manual CSV download from the PSX portal: not used; Danial's psxdata
  download superseded it.
