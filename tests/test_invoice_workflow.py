import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from invoice_desk.extract import SAMPLES, NvidiaExtractor, fields_from_ocr
from invoice_desk.main import create_app


TODAY = date(2026, 12, 7)
CASES = json.loads((SAMPLES / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("EXTRACTION_MODE", "fixture")
    path = tmp_path / "invoices.sqlite3"
    with TestClient(create_app(path, clock=lambda: TODAY)) as client:
        yield client, path


def upload(client, filename):
    return client.post("/api/invoices", files={"file": (filename, (SAMPLES / filename).read_bytes())})


def test_five_uploads_reconcile(desk):
    client, path = desk
    for item in CASES:
        response = upload(client, item["file"])
        assert response.status_code == 201
        row = response.json()
        assert row["original_fields"] == item["fields"]
        assert row["status"] == item["status"]
        assert row["reason_codes"] == item["reasons"]
        assert client.get(f"/api/invoices/{row['id']}/document").content == (SAMPLES / item["file"]).read_bytes()
        assert client.get(f"/api/invoices/{row['id']}/preview").headers["content-type"] == "image/jpeg"
    with sqlite3.connect(path) as conn:
        db_counts = dict(conn.execute("SELECT status, count(*) FROM invoice_outcomes GROUP BY status"))
        assert db_counts == {"AUTO_PROCESSED": 3, "NEEDS_HUMAN_REVIEW": 2}
        assert conn.execute("SELECT tax_cents FROM uploads WHERE id = 5").fetchone() == (0,)
    catalog = client.get("/api/invoices").json()
    assert sum(catalog["counts"].values()) == catalog["total"] == 5


def test_human_correction_is_auditable_and_only_applied_once(desk):
    client, path = desk
    invoice = upload(client, CASES[2]["file"]).json()
    url = f"/api/invoices/{invoice['id']}/resolve"
    edit = {**invoice["original_fields"], "reviewer": "Alex", "note": "Verified amount from the replacement."}
    assert client.post(url, json=edit).status_code == 422
    edit.update(total_amount="472.00", invoice_date="2099-01-01")
    assert client.post(url, json=edit).status_code == 422
    edit["invoice_date"] = "2026-11-06"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post(url, json=edit), range(2)))
    assert sorted(response.status_code for response in results) == [200, 409]
    resolved = next(response.json() for response in results if response.status_code == 200)
    assert resolved["status"] == "REVIEW_RESOLVED"
    assert resolved["total_amount"] == "472.00"
    assert resolved["original_fields"]["total_amount"] is None
    assert resolved["reason_codes"] == ["TOTAL_MISSING"]
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT count(*) FROM reviews").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM invoice_outcomes").fetchone() == (1,)


def test_bad_input_is_reconciled_without_retaining_bytes(desk):
    client, path = desk
    response = client.post("/api/invoices", files={"file": ("bad.png", b"not an image", "image/png")})
    assert response.status_code == 415
    assert response.json()["status"] == "REJECTED"
    assert client.get("/api/invoices").json()["counts"]["REJECTED"] == 1
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT document FROM uploads").fetchone() == (None,)


def test_provider_failure_keeps_document_and_routes_to_staff(tmp_path):
    def outage(request):
        return httpx.Response(503, json={"detail": "busy"})

    with httpx.Client(transport=httpx.MockTransport(outage)) as transport:
        engine = NvidiaExtractor("vision", "mock-key", transport)
        with TestClient(create_app(tmp_path / "outage.db", engine, lambda: TODAY)) as client:
            row = upload(client, CASES[0]["file"]).json()
            assert row["status"] == "NEEDS_HUMAN_REVIEW"
            assert {"EXTRACTION_UNAVAILABLE", "TOTAL_MISSING"} <= set(row["reason_codes"])
            assert client.get(f"/api/invoices/{row['id']}/document").status_code == 200


def test_vendor_section_label_regression_and_both_review_rules():
    transcript = """<x_0.10><y_0.03>**Monsoon Office Mart**<x_0.5><y_0.1><class_Title>
<x_0.1><y_0.12>**INVOICE / A001**<x_0.4><y_0.15><class_Section-header>
<x_0.1><y_0.25>**Supplier details**<x_0.2><y_0.26><class_Section-header>
Invoice date: 2099-02-03
Subtotal: 400.00
Tax amount: 72.00
Grand total:"""
    fields = fields_from_ocr(transcript)
    assert fields.vendor_name == "Monsoon Office Mart"
    assert fields.total_amount is None
    assert fields.review_reasons(TODAY) == ["TOTAL_MISSING", "DATE_IN_FUTURE"]
    assert fields_from_ocr("Supplier details\nBill to: Customer").vendor_name is None


def test_auto_processed_invoice_cannot_be_resolved(desk):
    client, _ = desk
    row = upload(client, CASES[0]["file"]).json()
    edit = {**row["original_fields"], "reviewer": "Alex", "note": "Already valid."}
    assert client.post(f"/api/invoices/{row['id']}/resolve", json=edit).status_code == 409
