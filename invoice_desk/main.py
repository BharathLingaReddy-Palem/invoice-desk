import hashlib
import logging
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import Field

from .domain import REASONS, CategoryUpdate, InvoiceFields
from .extract import MAX_UPLOAD, MODES, ROOT, SAMPLES, ExtractionUnavailable, InvalidDocument
from .extract import NvidiaExtractor, render_document, settings
from .store import InvoiceStore


STATIC = Path(__file__).with_name("static")
log = logging.getLogger(__name__)


class Resolution(InvoiceFields):
    reviewer: str = Field(min_length=1, max_length=80)
    note: str = Field(min_length=1, max_length=500)


def create_app(db_path=None, extractor=None, clock=None):
    env = settings()
    mode = env.get("EXTRACTION_MODE") or "vision"
    if extractor is None and mode not in MODES:
        raise ValueError("EXTRACTION_MODE must be vision, parse, or fixture.")
    key = env.get("NVIDIA_API_KEY") or env.get("api_key")
    zone = ZoneInfo(env.get("BUSINESS_TIMEZONE") or "Asia/Kolkata")
    today = clock or (lambda: datetime.now(zone).date())

    @asynccontextmanager
    async def lifespan(app):
        app.state.store = InvoiceStore(db_path or env.get("INVOICE_DB") or ROOT / "data" / "invoices.sqlite3")
        app.state.extractor = extractor or NvidiaExtractor(mode, key)
        try:
            yield
        finally:
            if extractor is None:
                app.state.extractor.client.close()

    app = FastAPI(title="Invoice Desk", version="1.0.0", lifespan=lifespan)
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
    app.mount("/samples", StaticFiles(directory=SAMPLES), name="samples")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/config")
    def config(request: Request):
        engine = request.app.state.extractor
        return {"mode": engine.mode, "model": engine.model, "ready": bool(key) or engine.mode == "fixture",
                "business_date": today().isoformat(), "business_timezone": zone.key}

    @app.get("/api/invoices")
    def list_invoices(request: Request):
        return request.app.state.store.snapshot()

    @app.patch("/api/invoices/{invoice_id}/category")
    def categorize(invoice_id: int, edit: CategoryUpdate, request: Request):
        changed, row = request.app.state.store.set_category(invoice_id, edit.category)
        if row is None:
            raise HTTPException(404, "Invoice was not found.")
        if not changed:
            raise HTTPException(409, "Only readable bills can be categorized.")
        return row

    @app.post("/api/invoices", status_code=201)
    def upload(request: Request, file: UploadFile = File(...)):
        store = request.app.state.store
        engine = request.app.state.extractor
        name = (file.filename or "unnamed").replace("\\", "/").rsplit("/", 1)[-1][:200] or "unnamed"
        digest = hashlib.sha256()
        data = bytearray()
        length = 0
        while chunk := file.file.read(64 * 1024):
            length += len(chunk)
            digest.update(chunk)
            if length <= MAX_UPLOAD:
                data.extend(chunk)

        hexdigest = digest.hexdigest()
        fields = InvoiceFields()
        try:
            if length > MAX_UPLOAD:
                raise InvalidDocument("Files must be no larger than 12 MiB.")
            raw = bytes(data)
            document = render_document(raw)
        except InvalidDocument as exc:
            row = store.record(name, hexdigest, engine.mode, fields, "REJECTED", [], rejection=str(exc))
            return JSONResponse(status_code=413 if length > MAX_UPLOAD else 415, content=row)

        extraction_failed = False
        started = time.perf_counter()
        try:
            fields = engine.extract(document, hexdigest)
        except ExtractionUnavailable as exc:
            extraction_failed = True
            log.warning("Extraction unavailable (%s): %s", engine.mode, exc)
        latency = round((time.perf_counter() - started) * 1000)
        reasons = fields.intake_reasons(today(), extraction_failed)
        status = "NEEDS_HUMAN_REVIEW" if reasons else "AUTO_PROCESSED"
        return store.record(name, hexdigest, engine.mode, fields, status, reasons, document=raw,
                            mime=document.mime, model=engine.model, latency=latency)

    @app.get("/api/invoices/{invoice_id}/document")
    def original(invoice_id: int, request: Request):
        row = request.app.state.store.document(invoice_id)
        if row is None:
            raise HTTPException(404, "Original document is unavailable.")
        return Response(row["document"], media_type=row["mime"], headers={
            "Content-Disposition": "inline", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        })

    @app.get("/api/invoices/{invoice_id}/preview", include_in_schema=False)
    def preview(invoice_id: int, request: Request):
        row = request.app.state.store.document(invoice_id)
        if row is None:
            raise HTTPException(404, "Original document is unavailable.")
        document = render_document(row["document"])
        return Response(document.pages[0], media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.post("/api/invoices/{invoice_id}/resolve")
    def resolve(invoice_id: int, edit: Resolution, request: Request):
        reviewer, note = edit.reviewer.strip(), edit.note.strip()
        reasons = edit.review_reasons(today())
        if reasons or not reviewer or not note:
            raise HTTPException(422, [REASONS[code] for code in reasons] + (
                ["Enter your name and a review note."] if not reviewer or not note else []))
        changed, row = request.app.state.store.resolve(invoice_id, edit, reviewer, note)
        if not row:
            raise HTTPException(404, "Invoice was not found.")
        if not changed:
            raise HTTPException(409, "Only an open review can be resolved.")
        return row

    return app


_environment = settings()
if _environment.get("INVOICE_HOSTED") == "1":
    from .hosted import create_hosted_app

    app = create_hosted_app(_environment)
else:
    app = create_app()
