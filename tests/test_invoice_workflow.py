import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from invoice_desk.extract import PARSE_URL, SAMPLES, NvidiaExtractor, fields_from_ocr, gst_summary_fields
from invoice_desk.domain import InvoiceFields
from invoice_desk.main import create_app
from invoice_desk.store import InvoiceStore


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


def test_category_overrides_persist_on_existing_bills(desk):
    client, path = desk
    bill = upload(client, CASES[0]["file"]).json()
    assert bill["category"] == "shopping"
    category_url = f"/api/invoices/{bill['id']}/category"
    assert client.patch(category_url, json={"category": "invalid"}).status_code == 422
    changed = client.patch(category_url, json={"category": "groceries"})
    assert changed.json()["category"] == "groceries"
    assert changed.json()["original_fields"] == bill["original_fields"]
    assert InvoiceStore(path).snapshot()["invoices"][0]["category"] == "groceries"
    assert client.patch("/api/invoices/-1/category", json={"category": "travel"}).status_code == 404
    rejected = client.post("/api/invoices", files={"file": ("bad.txt", b"invalid")}).json()
    assert client.patch(f"/api/invoices/{rejected['id']}/category", json={"category": "travel"}).status_code == 409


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


@pytest.mark.parametrize(("model_fields", "expected_date", "expected_total", "expected_reasons"), [
    ({"tax_label": "CGST"}, "2026-11-03", "1180.00", ["TAX_MISSING"]),
    ({"indian_gst_invoice": True, "invoice_date": "03-11-26", "total_in_words": "1180.00", "total_amount": "11880.00"},
     "2026-11-03", None, ["TOTAL_MISSING"]),
    ({"indian_gst_invoice": False, "total_in_words": "1180.00"}, None, "1180.00", ["DATE_MISSING"]),
    ({"indian_gst_invoice": True, "tax_amount": "0.00", "total_in_words": "1,180.00", "taxable_subtotal": None},
     "2026-11-03", "1180.00", []),
    ({"taxable_subtotal": "1000.10"}, "2026-11-03", "1180.00", []),
    ({"taxable_subtotal": "1000.10", "total_amount": "11,180.00"}, "2026-11-03", None, ["TOTAL_MISSING"]),
    ({"taxable_subtotal": None, "total_amount": "11,180.00"}, "2026-11-03", "11180.00", ["TOTAL_UNVERIFIED"]),
    ({"vendor_name": "ಲಕ್ಷ್ಮೀ Traders"}, "2026-11-03", "1180.00", ["VENDOR_SCRIPT_REVIEW"]),
])
def test_vision_requires_printed_tax_and_verifies_dates_and_totals(tmp_path, model_fields, expected_date,
                                                                 expected_total, expected_reasons):
    def model(_):
        fields = {"vendor_name": "Harbor Stationery LLP", "invoice_date": "03/11/2026", "total_amount": "1,180.00",
                  "tax_amount": "180.00", "indian_gst_invoice": True, "tax_label": "Total tax", "total_in_words": None,
                  "taxable_subtotal": "1000.00"}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({**fields, **model_fields}),
        }}]})

    with httpx.Client(transport=httpx.MockTransport(model)) as transport:
        with TestClient(create_app(tmp_path / "vision.db", NvidiaExtractor("vision", "mock-key", transport), lambda: TODAY)) as client:
            row = upload(client, CASES[0]["file"]).json()
            if "VENDOR_SCRIPT_REVIEW" in expected_reasons:
                manual = client.post(f"/api/invoices/{row['id']}/resolve", json={**row["original_fields"],
                                     "reviewer": "Alex", "note": "Verified the printed seller name."})
                assert manual.status_code == 200
                assert manual.json()["status"] == "REVIEW_RESOLVED"
    fields = row["original_fields"]
    assert fields["invoice_date"] == expected_date
    assert fields["total_amount"] == expected_total
    assert fields["tax_amount"] == (None if "TAX_MISSING" in expected_reasons else model_fields.get("tax_amount", "180.00"))
    assert row["reason_codes"] == expected_reasons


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


GST_TRANSCRIPT = """<class_Title><x_0>**Harbor Stationery LLP**<y_0.09>
TAX INVOICE
GSTIN: 27SOWCZ7572W1Z4
Bill To: Harbor Customer
Taxable ValueRs. 1,002.44
CGST & 90.11\\\\
SGST & 90.11\\\\
Round Off Rs. -0.27
Grand Total Rs. 1,182.39
"""


@pytest.mark.parametrize("change", [
    ("SGST & 90.11", ""),
    ("-0.27", "-0.02"),
    ("CGST & 90.11", "CGST & 90.11\nCGST & 91.11"),
    ("GSTIN: 27SOWCZ7572W1Z4", "GSTIN: unavailable"),
])
def test_gst_fallback_retains_uncertain_tax_when_printed_summary_does_not_reconcile(change):
    fields = InvoiceFields(vendor_name="Harbor Stationery LLP", invoice_date="2026-11-03", total_amount="1182.39")
    checked = gst_summary_fields(GST_TRANSCRIPT.replace(*change), fields)
    assert checked.tax_amount is None
    assert checked.intake_reasons(TODAY) == ["TAX_MISSING"]


def test_gst_fallback_keeps_unconfirmed_supplier_in_review():
    fields = InvoiceFields(vendor_name="Harbor Customer", invoice_date="2026-11-03", total_amount="1182.39")
    checked = gst_summary_fields(GST_TRANSCRIPT, fields)
    assert checked.tax_amount == "180.22"
    assert checked.intake_reasons(TODAY) == ["VENDOR_UNVERIFIED"]
    assert checked.review_reasons(TODAY) == []


@pytest.mark.parametrize("needs_crop", [False, True])
def test_upload_uses_independent_gst_summary_to_fill_tax_and_printed_total(tmp_path, needs_crop):
    parse_calls = 0

    def model(request):
        nonlocal parse_calls
        if str(request.url) == PARSE_URL:
            parse_calls += 1
            transcript = GST_TRANSCRIPT.replace("GSTIN: 27SOWCZ7572W1Z4", "123 Main Bazaar GSTIN: 27SOWCZ7572W1Z4")
            if needs_crop and parse_calls == 1:
                transcript = transcript.split("Taxable Value", 1)[0] + "<y_0.41>Amount in words"
            return httpx.Response(200, json={"finish_reason": "stop", "content": transcript})
        fields = {"vendor_name": "Harbor Stationery LLP", "invoice_date": "03/11/2026", "total_amount": None,
                  "tax_amount": None, "indian_gst_invoice": True, "tax_label": None, "total_in_words": None,
                  "taxable_subtotal": None}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(fields),
        }}]})

    with httpx.Client(transport=httpx.MockTransport(model)) as transport:
        with TestClient(create_app(tmp_path / "gst.db", NvidiaExtractor("vision", "mock-key", transport), lambda: TODAY)) as client:
            row = upload(client, CASES[0]["file"]).json()
    assert row["status"] == "AUTO_PROCESSED"
    assert row["total_amount"] == "1182.39"
    assert row["tax_amount"] == "180.22"
    assert parse_calls == (2 if needs_crop else 1)


def test_auto_processed_invoice_cannot_be_resolved(desk):
    client, _ = desk
    row = upload(client, CASES[0]["file"]).json()
    edit = {**row["original_fields"], "reviewer": "Alex", "note": "Already valid."}
    assert client.post(f"/api/invoices/{row['id']}/resolve", json=edit).status_code == 409
