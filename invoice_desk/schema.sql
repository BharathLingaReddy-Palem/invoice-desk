PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS uploads (
    id INTEGER PRIMARY KEY,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    received_at TEXT NOT NULL,
    mime TEXT,
    document BLOB,
    mode TEXT NOT NULL,
    model TEXT,
    latency_ms INTEGER CHECK (latency_ms >= 0),
    intake_status TEXT NOT NULL CHECK (intake_status IN ('AUTO_PROCESSED', 'NEEDS_HUMAN_REVIEW', 'REJECTED')),
    original_fields TEXT NOT NULL CHECK (json_valid(original_fields)),
    reason_codes TEXT NOT NULL CHECK (json_valid(reason_codes)),
    rejection_reason TEXT,
    vendor_name TEXT,
    invoice_date TEXT,
    total_cents INTEGER CHECK (total_cents >= 0),
    tax_cents INTEGER CHECK (tax_cents >= 0),
    CHECK ((intake_status = 'REJECTED') = (document IS NULL))
);

CREATE TABLE IF NOT EXISTS reviews (
    upload_id INTEGER PRIMARY KEY REFERENCES uploads(id),
    reviewer TEXT NOT NULL CHECK (length(reviewer) BETWEEN 1 AND 80),
    note TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 500),
    resolved_at TEXT NOT NULL,
    vendor_name TEXT NOT NULL,
    invoice_date TEXT NOT NULL,
    total_cents INTEGER NOT NULL CHECK (total_cents >= 0),
    tax_cents INTEGER NOT NULL CHECK (tax_cents >= 0)
);

CREATE TABLE IF NOT EXISTS upload_categories (
    upload_id INTEGER PRIMARY KEY REFERENCES uploads(id) ON DELETE CASCADE,
    category TEXT NOT NULL CHECK (category IN ('groceries', 'utilities', 'shopping', 'travel', 'other'))
);

CREATE VIEW IF NOT EXISTS invoice_outcomes AS
SELECT u.id, u.filename, u.received_at, u.mode, u.model, u.latency_ms,
       u.intake_status, u.original_fields, u.reason_codes, u.rejection_reason,
       CASE WHEN r.upload_id IS NOT NULL THEN 'REVIEW_RESOLVED' ELSE u.intake_status END AS status,
       coalesce(r.vendor_name, u.vendor_name) AS vendor_name,
       coalesce(r.invoice_date, u.invoice_date) AS invoice_date,
       coalesce(r.total_cents, u.total_cents) AS total_cents,
       coalesce(r.tax_cents, u.tax_cents) AS tax_cents,
       r.reviewer, r.note AS review_note, r.resolved_at
FROM uploads u LEFT JOIN reviews r ON r.upload_id = u.id;
