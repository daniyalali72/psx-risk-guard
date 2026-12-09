#!/usr/bin/env python3
"""
Stage 0 fetch attempt for PSX RiskGuard.

What was actually run on 2026-12-09 (inline equivalent of the psxdata branch
below, for OGDC only, start=2023-01-01, end=2026-12-09):

    import psxdata
    df = psxdata.stocks("OGDC", start="2023-01-01", end="2026-12-09")

Result: FAILED.
    psxdata.exceptions.PSXConnectionError:
    PSX unreachable after 3 attempts: https://dps.psx.com.pk/historical
    caused by requests.exceptions.ReadTimeout:
    HTTPSConnectionPool(host='dps.psx.com.pk', port=443): Read timed out.
    (read timeout=30)

A follow-up permission prompt for that exec action was declined by the user,
so this script was NOT re-run, and the pyPSX, manual-PSX-portal and
alternative-source branches were NOT executed in this run. Do not treat this
file as evidence that any source works.

Intended order when re-run with explicit approval (roadmap section 5):
  1. psxdata            -> psxdata.stocks(symbol, start, end)
  2. pyPSX              -> pypsx.download(symbol, ...)  # current pyPSX docs
                           state an API key is required; no key was available
                           or tested in this run
  3. Manual CSV         -> official PSX data portal https://dps.psx.com.pk/
  4. Labelled alternative (only if the above fail, and never presented as
     official PSX portal data), e.g. Yahoo Finance tickers OGDC.KA etc.

Raw files, if a future approved run succeeds, must be saved unchanged under
data/raw/ and recorded in data/metadata/sources.md.
Licensing: PSX restricts redistribution; data is used for a demo only.
"""
import sys

SYMBOLS = ["OGDC", "MEBL", "LUCK"]
INDEX = "KSE100"  # KSE-100
START = "2023-01-01"
END = "2026-12-09"


def try_psxdata(symbol: str):
    import psxdata  # installed version tested: 1.2.0

    return psxdata.stocks(symbol, start=START, end=END)


if __name__ == "__main__":
    print(
        "Stage 0 fetch was blocked after a declined permission prompt on "
        "2026-12-09. Re-run only with explicit approval.",
        file=sys.stderr,
    )
    raise SystemExit(2)
