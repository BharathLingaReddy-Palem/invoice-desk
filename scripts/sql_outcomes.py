"""Print current counts and one reconciled SQL outcome per upload."""
import argparse
import sqlite3
from pathlib import Path


COUNTS = """SELECT status, COUNT(*) AS uploads
FROM invoice_outcomes GROUP BY status ORDER BY status"""
AUDIT = """SELECT id, filename, status, reason_codes,
       CASE WHEN total_cents IS NOT NULL THEN printf('%.2f', total_cents / 100.0) END AS total_inr
FROM invoice_outcomes ORDER BY id"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path, nargs="?", default=Path("data/invoices.sqlite3"))
    args = parser.parse_args()
    with sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        counts = db.execute(COUNTS).fetchall()
        items = db.execute(AUDIT).fetchall()
    for status, count in counts:
        print(f"{status:24} {count}")
    print(f"{'TOTAL':24} {len(items)}\n")
    for upload_id, filename, status, reasons, total in items:
        amount = total if total is not None else "NULL"
        print(f"#{upload_id:02}  {filename:35} {status:20} INR {amount:>8}  {reasons}")
    assert sum(count for _, count in counts) == len(items)


if __name__ == "__main__":
    main()
