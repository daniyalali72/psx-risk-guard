# Install first:
# pip install psxdata pandas pyarrow

import psxdata
import pandas as pd
from pathlib import Path

output = Path("data/raw/psx_prices")
output.mkdir(parents=True, exist_ok=True)

symbols = [
    "OGDC", "PPL", "POL",
    "HBL", "MEBL", "UBL", "MCB",
    "LUCK", "MLCF", "DGKC",
    "FFC", "EFERT",
    "SYS", "TRG",
    "HUBC"
]

for symbol in symbols:
    try:
        df = psxdata.stocks(symbol)

        if df is not None and not df.empty:
            df.to_csv(
                output / f"{symbol}.csv",
                index=False
            )
            print(f"Downloaded {symbol}: {len(df)} rows")
        else:
            print(f"No data found: {symbol}")

    except Exception as e:
        print(f"Failed {symbol}: {e}")

print("Download completed.")
