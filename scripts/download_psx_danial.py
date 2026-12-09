
import psxdata
from pathlib import Path

folder = Path.home() / "Desktop" / "PSX_RiskGuard_Datasets"
folder.mkdir(parents=True, exist_ok=True)

stocks = [
    "OGDC", "PPL", "POL",
    "HBL", "MEBL", "UBL", "MCB",
    "LUCK", "MLCF", "DGKC",
    "FFC", "EFERT", "SYS", "TRG", "HUBC"
]

for stock in stocks:
    try:
        print(f"Downloading {stock}...")

        df = psxdata.stocks(stock)

        if df is not None and not df.empty:
            df.to_csv(
                folder / f"{stock}_historical.csv",
                index=False
            )
            print(f"SUCCESS: {stock} - {len(df)} rows")
        else:
            print(f"NO DATA: {stock}")

    except Exception as error:
        print(f"FAILED: {stock} - {error}")

print("\nDownload process finished.")
print("Files saved at:", folder)
