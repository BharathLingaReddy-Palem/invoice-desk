from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx

from .domain import REASONS, InvoiceFields


class CloudError(RuntimeError):
    def __init__(self, status):
        super().__init__(f"Supabase returned HTTP {status}.")
        self.status = status


class Supabase:
    table = "/rest/v1/desk_invoices"
    bucket = "/storage/v1/object/invoice-desk-private/"

    def __init__(self, url, publishable, secret):
        self.url = url.rstrip("/")
        self.publishable = publishable
        self.secret = secret
        self.client = httpx.Client(base_url=self.url, timeout=httpx.Timeout(20, connect=5))

    def request(self, method, path, *, user_auth=False, token=None, headers=None, **options):
        key = self.publishable if user_auth else self.secret
        auth = {"apikey": key, **(headers or {})}
        if token or key.startswith("eyJ"):
            auth["Authorization"] = f"Bearer {token or key}"
        response = self.client.request(method, path, headers=auth, **options)
        if not response.is_success:
            raise CloudError(response.status_code)
        return response

    def auth(self, method, path, *, token=None, **kwargs):
        response = self.request(method, "/auth/v1/" + path, user_auth=True, token=token, **kwargs)
        return response.json() if response.content else {}

    def rows(self, method, path=None, **kwargs):
        response = self.request(method, path or self.table, headers={"Prefer": "return=representation"}, **kwargs)
        return response.json() if response.content else []

    def patch(self, conditions, fields):
        return self.rows("PATCH", params={key: f"eq.{value}" for key, value in conditions.items()}, json=fields)

    def reserve(self, owner, request_id, name, mime, digest, size):
        result = self.rows("POST", "/rest/v1/rpc/desk_reserve", json={
            "p_owner": owner, "p_request": request_id, "p_name": name, "p_path": f"{owner}/{uuid4()}",
            "p_mime": mime, "p_hash": digest, "p_size": size,
        })
        return result[0] if result else None

    def get(self, owner, invoice):
        rows = self.rows("GET", params={"owner_id": f"eq.{owner}", "id": f"eq.{invoice}", "limit": 1})
        return rows[0] if rows else None

    def snapshot(self, owner):
        rows = self.rows("GET", params={"owner_id": f"eq.{owner}", "order": "id.desc", "limit": 300})
        counts = {}
        for row in rows:
            status = serialize(row)["status"]
            counts[status] = counts.get(status, 0) + 1
        return {"total": len(rows), "counts": counts, "invoices": [serialize(row) for row in rows]}

    def put_document(self, row, raw):
        try:
            self.request("POST", self.bucket + row["path"], content=raw, headers={"Content-Type": row["mime"]})
        except CloudError as exc:
            if exc.status not in (400, 409):
                raise
            # An idempotent retry may find that the original upload already committed.
            if self.document(row) != raw:
                raise

    def document(self, row):
        return self.request("GET", self.bucket + row["path"]).content

    def claim(self):
        rows = self.rows("POST", "/rest/v1/rpc/desk_claim", json={"p_lease": str(uuid4())})
        return rows[0] if rows else None

    def retry(self, row):
        delay = 5 * 2 ** (row["attempts"] - 1)
        when = datetime.now(timezone.utc) + timedelta(seconds=delay)
        self.finish(row, {"status": "QUEUED", "available_at": when.isoformat()})

    def finish(self, row, fields):
        self.patch({"id": row["id"], "lease_id": row["lease_id"], "status": "PROCESSING"},
                   {**fields, "lease_id": None, "lease_until": None})


def serialize(row):
    keys = ("id", "filename", "received_at", "intake_status", "original_fields", "reason_codes",
            "rejection_reason", "status", "model", "latency_ms", "vendor_name", "invoice_date",
            "total_amount", "tax_amount", "reviewer", "review_note", "resolved_at")
    result = {key: row.get(key) for key in keys}
    if result["status"] == "STAGING":
        result["status"] = "QUEUED"
    result["reasons"] = [REASONS[code] for code in result["reason_codes"]]
    return result


def extraction_result(fields: InvoiceFields, today, model, latency, failed=False):
    reasons = fields.review_reasons(today, failed)
    status = "NEEDS_HUMAN_REVIEW" if reasons else "AUTO_PROCESSED"
    values = fields.model_dump(mode="json")
    return {**values, "intake_status": status, "status": status, "original_fields": values,
            "reason_codes": reasons, "latency_ms": latency, "model": model}
