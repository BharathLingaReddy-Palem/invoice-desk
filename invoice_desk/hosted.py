import csv
import hashlib
import io
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Thread
from uuid import UUID
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import Field

from .accounts import accounts
from .cloud import CloudError, Supabase, extraction_result, serialize
from .domain import REASONS, CategoryUpdate, InvoiceFields
from .extract import FIELDS, MAX_PAGES, MAX_UPLOAD, MODES, SAMPLES, ExtractionUnavailable
from .extract import InvalidDocument, NvidiaExtractor, render_document


STATIC = Path(__file__).with_name("static")
log = logging.getLogger(__name__)


class Review(InvoiceFields):
    note: str = Field(min_length=1, max_length=500)
    reviewer: str | None = None


def file_type(data):
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    raise HTTPException(415, "Upload a PDF, PNG, or JPEG.")


def combine_images(files):
    if len(files) == 1:
        return files[0]
    if len(files) > MAX_PAGES or sum(map(len, files)) > MAX_UPLOAD:
        raise HTTPException(413, "An invoice can have up to six images and 12 MiB total.")
    if any(file_type(raw) == "application/pdf" for raw in files):
        raise HTTPException(415, "Group only images as pages of one invoice.")
    images = []
    try:
        for raw in files:
            rendered = render_document(raw)
            with Image.open(io.BytesIO(rendered.pages[0])) as image:
                images.append(image.convert("RGB"))
        with io.BytesIO() as output:
            images[0].save(output, "PDF", save_all=True, append_images=images[1:],
                           creationDate=time.gmtime(0), modDate=time.gmtime(0))
            return output.getvalue()
    except InvalidDocument as exc:
        raise HTTPException(415, str(exc)) from exc
    finally:
        for image in images:
            image.close()


def process_job(cloud, engine, row, today):
    if row["delete_requested"]:
        cloud.delete(row)
        return
    started = time.perf_counter()
    try:
        if row["attempts"] > 3:
            raise ExtractionUnavailable("Retry limit reached.")
        raw = cloud.document(row)
        fields = engine.extract(render_document(raw), row["sha256"])
    except InvalidDocument as exc:
        cloud.finish(row, {"status": "REJECTED", "intake_status": "REJECTED", "rejection_reason": str(exc)})
        return
    except (ExtractionUnavailable, CloudError, httpx.RequestError):
        if row["attempts"] < 3:
            cloud.retry(row)
        else:
            latency = round((time.perf_counter() - started) * 1000)
            cloud.finish(row, extraction_result(InvoiceFields(), today(), engine.model, latency, failed=True))
        return
    latency = round((time.perf_counter() - started) * 1000)
    cloud.finish(row, extraction_result(fields, today(), engine.model, latency))


def worker(cloud, engine, today, stopping, wake):
    while not stopping.is_set():
        wake.clear()
        try:
            row = cloud.claim()
            if row:
                process_job(cloud, engine, row, today)
                continue
        except (CloudError, httpx.RequestError) as exc:
            log.warning("Invoice worker will retry: %s", type(exc).__name__)
        wake.wait(12)


def create_hosted_app(env, cloud=None, extractor=None, start_workers=True):
    origin = (env.get("PUBLIC_ORIGIN") or env.get("RENDER_EXTERNAL_URL") or "http://127.0.0.1:8000").rstrip("/")
    cloud = cloud or Supabase(env["SUPABASE_URL"], env["SUPABASE_PUBLISHABLE_KEY"], env["SUPABASE_SECRET_KEY"])
    mode = env.get("EXTRACTION_MODE") or "vision"
    key = env.get("NVIDIA_API_KEY") or env.get("api_key")
    engine = extractor or NvidiaExtractor(mode, key)
    zone = ZoneInfo(env.get("BUSINESS_TIMEZONE") or "Asia/Kolkata")
    today = lambda: datetime.now(zone).date()
    google = env.get("GOOGLE_SIGN_IN") == "1"
    email = env.get("EMAIL_SIGN_IN") == "1"
    wake, stopping = Event(), Event()

    @asynccontextmanager
    async def lifespan(_):
        workers = [Thread(target=worker, args=(cloud, engine, today, stopping, wake), daemon=True)
                   for _ in range(2 if start_workers else 0)]
        for running in workers:
            running.start()
        yield
        stopping.set()
        wake.set()
        for running in workers:
            running.join(timeout=1)
        if not any(running.is_alive() for running in workers):
            cloud.client.close()
            engine.client.close()

    app = FastAPI(title="Invoice Desk", version="2.2.0", lifespan=lifespan)
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
    app.mount("/samples", StaticFiles(directory=SAMPLES), name="samples")
    router, account = accounts(cloud, origin, google, email)
    app.include_router(router)

    @app.middleware("http")
    async def headers(request, call_next):
        request_origin = request.headers.get("origin")
        if request.method in ("POST", "PATCH", "DELETE") and (request_origin not in (None, origin) or
                                                      request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse({"detail": "Request must come from Invoice Desk."}, status_code=403)
        if request.method == "POST" and request.url.path == "/api/invoices":
            content_length = request.headers.get("content-length", "")
            if not content_length.isdecimal() or int(content_length) > MAX_UPLOAD + 65536:
                return JSONResponse({"detail": "Upload one invoice of up to 12 MiB."}, status_code=413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(CloudError)
    @app.exception_handler(httpx.RequestError)
    async def cloud_unavailable(_, exc):
        log.warning("Supabase request failed: %s", type(exc).__name__)
        return JSONResponse({"detail": "The invoice service is temporarily unavailable."}, status_code=503)

    @app.get("/healthz", include_in_schema=False)
    def health():
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/login", include_in_schema=False)
    def login():
        return FileResponse(STATIC / "login.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/config")
    def config():
        return {"mode": mode, "model": MODES[mode], "ready": bool(key) or mode == "fixture", "hosted": True,
                "google_sign_in": google, "email_sign_in": email, "business_date": today().isoformat(),
                "business_timezone": zone.key}

    @app.get("/api/invoices")
    def invoices(user=Depends(account)):
        return cloud.snapshot(user["id"])

    @app.post("/api/invoices", status_code=202)
    def upload(file: UploadFile = File(...), pages: list[UploadFile] = File(default=[]),
               request_id: UUID = Form(...), batch_id: UUID | None = Form(None),
               allow_duplicate: bool = Form(False), user=Depends(account)):
        if len(pages) >= MAX_PAGES:
            raise HTTPException(413, "An invoice can have up to six pages.")
        raws = [source.file.read(MAX_UPLOAD + 1) for source in (file, *pages)]
        if not all(raws) or sum(map(len, raws)) > MAX_UPLOAD:
            raise HTTPException(413, "Upload a non-empty invoice of up to 12 MiB.")
        raw = combine_images(raws)
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "The combined invoice exceeds 12 MiB.")
        name = (file.filename or "invoice").replace("\\", "/").rsplit("/", 1)[-1][:180] or "invoice"
        if pages:
            name = Path(name).stem + "-combined.pdf"
        digest = hashlib.sha256(raw).hexdigest()
        reservation = cloud.reserve(user["id"], str(request_id), name, file_type(raw), digest, len(raw),
                                    str(batch_id) if batch_id else None, allow_duplicate)
        outcome = reservation["outcome"]
        if outcome == "duplicate":
            return JSONResponse({"code": "DUPLICATE", "detail": "This file matches an existing invoice.",
                                 "invoice": serialize(reservation["invoice"])}, status_code=409)
        if outcome == "daily_limit":
            raise HTTPException(429, "The account limit is 25 invoices in 24 hours.")
        if outcome == "storage_limit":
            raise HTTPException(429, "The account limit is 50 MiB or 300 invoices. Delete an invoice to free capacity.")
        if outcome == "removed":
            raise HTTPException(409, "This upload was deleted. Select the file again to start a new upload.")
        row = reservation["invoice"]
        if row["sha256"] != digest:
            raise HTTPException(409, "This upload request was already used for a different document.")
        if row["status"] == "STAGING":
            cloud.put_document(row, raw)
            rows = cloud.patch({"owner_id": user["id"], "id": row["id"], "status": "STAGING"}, {"status": "QUEUED"})
            row = rows[0] if rows else cloud.get(user["id"], row["id"])
            wake.set()
        return serialize(row)

    def record(invoice, user):
        row = cloud.get(user["id"], invoice)
        if row is None:
            raise HTTPException(404, "Invoice was not found.")
        return row

    @app.patch("/api/invoices/{invoice_id}/category")
    def categorize(invoice_id: int, edit: CategoryUpdate, user=Depends(account)):
        row = record(invoice_id, user)
        if row["delete_requested"] or row["status"] not in ("AUTO_PROCESSED", "NEEDS_HUMAN_REVIEW", "REVIEW_RESOLVED"):
            raise HTTPException(409, "Only readable bills can be categorized.")
        updated = cloud.set_category(row, edit.category)
        if updated is None:
            raise HTTPException(409, "The invoice changed. Refresh and try again.")
        return serialize(updated)

    @app.get("/api/invoices/{invoice_id}/document")
    @app.get("/api/invoices/{invoice_id}/preview", include_in_schema=False)
    def original(invoice_id: int, request: Request, user=Depends(account)):
        row = record(invoice_id, user)
        if row["delete_requested"] or row["status"] in ("REJECTED", "STAGING"):
            raise HTTPException(404, "Original document is unavailable.")
        raw = cloud.document(row)
        if request.url.path.endswith("/preview"):
            return Response(render_document(raw).pages[0], media_type="image/jpeg")
        return Response(raw, media_type=row["mime"], headers={"Content-Disposition": "inline"})

    @app.post("/api/invoices/{invoice_id}/resolve")
    def resolve(invoice_id: int, edit: Review, user=Depends(account)):
        row = record(invoice_id, user)
        reasons = edit.review_reasons(today())
        if reasons or not edit.note.strip():
            raise HTTPException(422, [REASONS[reason] for reason in reasons] or ["Enter a review note."])
        values = edit.model_dump(mode="json", include=set(FIELDS))
        rows = cloud.patch({"id": row["id"], "owner_id": user["id"], "status": "NEEDS_HUMAN_REVIEW",
                            "delete_requested": "false"}, {
            **values, "status": "REVIEW_RESOLVED", "resolved_at": datetime.now(timezone.utc).isoformat(),
            "reviewer": user.get("email") or user["id"], "review_note": edit.note.strip(),
        })
        if not rows:
            raise HTTPException(409, "Only an open review can be resolved.")
        return serialize(rows[0])

    @app.post("/api/invoices/{invoice_id}/retry", status_code=202)
    def retry_invoice(invoice_id: int, user=Depends(account)):
        row = record(invoice_id, user)
        if "EXTRACTION_UNAVAILABLE" not in row["reason_codes"]:
            raise HTTPException(409, "Only a failed extraction can be retried.")
        rows = cloud.patch({"id": invoice_id, "owner_id": user["id"], "status": "NEEDS_HUMAN_REVIEW",
                            "delete_requested": "false"}, {
            "status": "QUEUED", "attempts": 0, "available_at": datetime.now(timezone.utc).isoformat(),
        })
        if not rows:
            raise HTTPException(409, "This invoice is no longer available to retry.")
        wake.set()
        return serialize(rows[0])

    @app.delete("/api/invoices/{invoice_id}", status_code=202)
    def delete_invoice(invoice_id: int, user=Depends(account)):
        row = record(invoice_id, user)
        if row["status"] in ("STAGING", "QUEUED", "PROCESSING"):
            raise HTTPException(409, "Wait for processing to finish before deleting this invoice.")
        rows = cloud.patch({"id": invoice_id, "owner_id": user["id"], "status": row["status"],
                            "delete_requested": "false"}, {"delete_requested": True})
        if not rows and not row["delete_requested"]:
            raise HTTPException(409, "The invoice changed. Refresh and try again.")
        wake.set()
        return {"id": invoice_id, "status": "DELETING"}

    @app.get("/api/export.csv")
    def export(user=Depends(account)):
        output = io.StringIO()
        columns = ("id", "filename", "status", *FIELDS, "received_at")
        writer = csv.writer(output)
        writer.writerow(columns)
        for row in cloud.snapshot(user["id"])["invoices"]:
            if row["status"] == "DELETING":
                continue
            values = [str(row[key] if row[key] is not None else "") for key in columns]
            writer.writerow(["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value for value in values])
        return Response(output.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=invoice-ledger.csv"})

    return app
