import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .domain import REASONS, bill_category


STATUSES = ("AUTO_PROCESSED", "NEEDS_HUMAN_REVIEW", "REVIEW_RESOLVED", "REJECTED")
OUTCOMES = """SELECT outcome.*, saved.category FROM invoice_outcomes AS outcome
              LEFT JOIN upload_categories AS saved ON saved.upload_id = outcome.id"""


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def serialize(row):
    result = dict(row)
    for field in ("original_fields", "reason_codes"):
        result[field] = json.loads(result[field])
    result["reasons"] = [REASONS[code] for code in result["reason_codes"]]
    result["category"] = bill_category(result["vendor_name"], result["category"])
    for field in ("total", "tax"):
        cents = result.pop(f"{field}_cents")
        result[f"{field}_amount"] = format(Decimal(cents) / 100, ".2f") if cents is not None else None
    return result


class InvoiceStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def record(self, name, digest, mode, fields, status, reasons, *, document=None,
               mime=None, model=None, latency=None, rejection=None):
        with self.connect() as conn:
            invoice_id = conn.execute(
                """INSERT INTO uploads (filename, sha256, received_at, mime, document,
                       mode, model, latency_ms, intake_status, original_fields, reason_codes,
                       rejection_reason, vendor_name, invoice_date, total_cents, tax_cents)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (name, digest, timestamp(), mime, document, mode, model, latency, status,
                 fields.model_dump_json(), json.dumps(reasons), rejection, *fields.sql_values()),
            ).lastrowid
            return serialize(conn.execute(OUTCOMES + " WHERE outcome.id = ?", (invoice_id,)).fetchone())

    def snapshot(self):
        with self.connect() as conn:
            rows = conn.execute(OUTCOMES + " ORDER BY outcome.id DESC").fetchall()
        counts = dict.fromkeys(STATUSES, 0)
        for row in rows:
            counts[row["status"]] += 1
        return {"total": len(rows), "counts": counts, "invoices": [serialize(row) for row in rows]}

    def document(self, invoice_id):
        with self.connect() as conn:
            return conn.execute("SELECT mime, document FROM uploads WHERE id = ? AND document IS NOT NULL",
                                (invoice_id,)).fetchone()

    def set_category(self, invoice_id, category):
        with self.connect() as conn:
            updated = conn.execute(
                """INSERT INTO upload_categories (upload_id, category)
                   SELECT id, ? FROM uploads WHERE id = ? AND intake_status <> 'REJECTED'
                   ON CONFLICT(upload_id) DO UPDATE SET category = excluded.category""",
                (category, invoice_id),
            ).rowcount
            row = conn.execute(OUTCOMES + " WHERE outcome.id = ?", (invoice_id,)).fetchone()
        return updated == 1, serialize(row) if row else None

    def resolve(self, invoice_id, fields, reviewer, note):
        with self.connect() as conn:
            inserted = conn.execute(
                """INSERT INTO reviews (upload_id, reviewer, note, resolved_at, vendor_name,
                       invoice_date, total_cents, tax_cents)
                   SELECT id, ?, ?, ?, ?, ?, ?, ? FROM uploads
                   WHERE id = ? AND intake_status = 'NEEDS_HUMAN_REVIEW'
                   ON CONFLICT(upload_id) DO NOTHING""",
                (reviewer, note, timestamp(), *fields.sql_values(), invoice_id),
            ).rowcount
            row = conn.execute(OUTCOMES + " WHERE outcome.id = ?", (invoice_id,)).fetchone()
        return inserted == 1, serialize(row) if row else None
