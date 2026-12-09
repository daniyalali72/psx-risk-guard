"""Stage 3 smoke run against the real Stage 2 database.

Builds the roadmap section 12 demo portfolio by VALUE (PKR 1,000,000:
OGDC 250,000; PPL 200,000; MEBL 200,000; LUCK 150,000; cash 200,000),
converts values to quantities at the latest closes inside
``portfolio_risk_report_from_db``, and prints the report as JSON.
These are real computed numbers for the build report — they are NOT
test expectations and nothing here asserts them.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.db.session import SessionLocal  # noqa: E402
from app.risk.portfolio import portfolio_risk_report_from_db  # noqa: E402

DEMO_HOLDINGS = [
    {"symbol": "OGDC", "value": 250_000.0},
    {"symbol": "PPL", "value": 200_000.0},
    {"symbol": "MEBL", "value": 200_000.0},
    {"symbol": "LUCK", "value": 150_000.0},
]
DEMO_CASH = 200_000.0


def main() -> None:
    session = SessionLocal()
    try:
        report = portfolio_risk_report_from_db(session, DEMO_HOLDINGS, DEMO_CASH)
    finally:
        session.close()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
