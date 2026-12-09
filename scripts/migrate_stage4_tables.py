"""Safe migration: create the missing Stage 4 tables in an existing DB.

Stage 7 Stabilization (2026-12-10). The real database
``data/psx_riskguard.db`` was built by Stage 2 ingestion and contains
only the Stage 2 tables (``stocks``, ``prices``, ``returns``,
``index_prices``). The Stage 4 tables defined in
``backend/app/db/models.py`` (``portfolios``, ``holdings``,
``policies``, ``trades``, ``decisions``) were only ever created inside
seeded test/demo copies, so the portfolio/risk/trade endpoints fail
against the real database.

This script fixes that WITHOUT touching existing data:

- It inspects the live database and computes which model tables are
  missing.
- It creates ONLY those missing tables, using the SQLAlchemy models
  themselves (so the schema always matches the application).
- It NEVER drops, deletes, alters or recreates an existing table, and
  never recreates the database file.
- It snapshots the row count of every pre-existing table before the
  migration and verifies afterwards that every count is identical.
- It is idempotent: running it when nothing is missing is a no-op
  that changes nothing.

Prerequisite (operational rule, not enforced here): back up the
database file first, e.g.::

    cp data/psx_riskguard.db \
       data/backups/psx_riskguard_<timestamp>_pre_stage4_migration.db

Run with (uses the configured DATABASE_URL, defaulting to
``data/psx_riskguard.db``)::

    cd backend && ../.venv/bin/python ../scripts/migrate_stage4_tables.py

Exit code 0 on success (including the no-op case), 1 if verification
fails — in which case restore from the backup and investigate; this
script itself never attempts a destructive repair.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import inspect, text  # noqa: E402

from app.db.models import Base  # noqa: E402
from app.db.session import engine  # noqa: E402


def _row_counts(connection, tables):
    counts = {}
    for name in tables:
        counts[name] = connection.execute(
            text('SELECT COUNT(*) FROM "%s"' % name)
        ).scalar_one()
    return counts


def main() -> int:
    expected = set(Base.metadata.tables.keys())

    with engine.connect() as conn:
        before_tables = set(inspect(conn).get_table_names())
        before_counts = _row_counts(conn, sorted(before_tables))

    missing = sorted(expected - before_tables)
    print(f"Database: {engine.url}")
    print("Tables before : %s" % ", ".join(sorted(before_tables)))
    for name in sorted(before_counts):
        print("  rows before: %-14s %d" % (name, before_counts[name]))

    if not missing:
        print("Nothing to do: all model tables already exist (no-op).")
        return 0

    print("Missing tables to create: %s" % ", ".join(missing))
    tables_to_create = [Base.metadata.tables[name] for name in missing]
    # create_all with an explicit table list creates ONLY those tables
    # (checkfirst is on by default); existing tables are never touched.
    Base.metadata.create_all(engine, tables=tables_to_create)

    with engine.connect() as conn:
        after_tables = set(inspect(conn).get_table_names())
        after_counts = _row_counts(conn, sorted(after_tables))

    print("Tables after  : %s" % ", ".join(sorted(after_tables)))
    for name in sorted(after_counts):
        print("  rows after : %-14s %d" % (name, after_counts[name]))

    ok = True
    if not expected.issubset(after_tables):
        print("FAIL: expected tables still missing: %s"
              % ", ".join(sorted(expected - after_tables)))
        ok = False
    for name, count in before_counts.items():
        if after_counts.get(name) != count:
            print("FAIL: row count changed for pre-existing table %s: "
                  "%d -> %s" % (name, count, after_counts.get(name)))
            ok = False
    if ok:
        print("OK: created %d table(s); all pre-existing row counts "
              "unchanged." % len(missing))
        return 0
    print("VERIFICATION FAILED — restore from backup and investigate.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
