# Limitations

## Stage 0 (2026-12-10, data supplied by Danial)

- **KSE-100 index data is missing.** Danial's upload contained 15 stock
  CSVs and no index file. Beta, index-relative metrics and KSE-100
  features cannot run until a KSE-100 CSV is supplied in the same format.
  Nothing has been fabricated to fill this gap.
- The data was downloaded by Danial on his own PC with psxdata because
  fetching from this workspace was blocked (PSX portal timeout, then 403).
  Its provenance is psxdata / the PSX data portal, as recorded in
  `data/metadata/sources.md`.
- Large single-day price jumps (8 days >15%, 5 days >20%; worst SYS
  -81.00% on 2025-06-02) are flagged in the data quality report as likely
  splits/bonus issues. No adjustment has been applied yet; Stage 2 must
  detect and record them with `adjusted_flag`.
- Volume spikes >10x median are common in this data (14 of 15 symbols)
  and are flagged, not treated as errors.
- PSX restricts redistribution of its data; the raw files are git-ignored
  and used for a demo only.
- Simulated trading only; no real orders; not investment advice
  (roadmap section 0).

## Stage 1 (2026-12-10)

- Only `GET /health` is implemented. All other backend modules are
  documented stubs for their roadmap stages; the API routes in
  `backend/app/api/` are not wired into the app yet.
- The frontend is a scaffold shell only; the four Tier 1 screens are
  Stage 6.
- Authentication is skipped for the MVP (single demo user), per roadmap
  section 10; this must be stated in the README (it is).
- Pricing in later stages will use the latest available close from the
  local data store — not live quotes.

## Stage 2 (2026-12-10)

- **Returns are stored in a `returns` DB table** (and exported to
  `data/processed/returns.csv` by the ingestion script), computed from
  each symbol's own consecutive rows. A return spanning a flagged
  corporate-action jump (8 days, listed in the data quality report
  addendum) therefore reflects the unadjusted price change, not an
  economic return; later stages must treat those 8 returns with care.
- **No price adjustment for splits/bonus issues.** The 8 flagged jumps
  are recorded, `adjusted_flag` is False everywhere, and no adjustment
  factor is assumed because no reliable adjustment data exists.
- **No forward-filling.** Gaps >10 calendar days are logged in
  `data/metadata/missing_values_report.md` (15 found — one per symbol,
  all 2021-05-06 → 2021-05-17, an 11-day market closure period) and
  left missing; prices are never invented.
- **KSE-100 still missing:** the `index_prices` table is created but
  empty, so beta remains blocked (Stage 3 will have to document or
  defer beta until the index is supplied).
- The raw files' `is_anomaly` column is not stored in the DB (not in
  the roadmap section 4 schema); it remains in the raw CSVs.
- Sector names in `sector_map.csv` are the companies' well-known full
  names; no legal-name verification against PSX listings was performed.
