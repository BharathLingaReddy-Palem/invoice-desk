# Invoice Desk

Invoice Desk is a personal bill tracker for INR invoices and receipts. Upload a bill to extract the merchant, date, gross total, and tax. Verify flagged fields beside the original, then explore weekly, monthly, and yearly spending. The extraction workflow was built for the Simpo.ai Forward Deployed Engineering assignment, Option 3.

**[Open Invoice Desk on Render](https://invoice-desk-x7p0.onrender.com/)** · [Google sign-in](https://invoice-desk-x7p0.onrender.com/login) · [Hosting guide](deliverables/HOSTING.md)

[Two-page Pilot Pack](deliverables/Invoice-Desk-Pilot-Pack.pdf) · [Live model comparison](deliverables/model-comparison.json) · [Sample bills](samples/) · [Expected extraction outcomes](samples/expected.json) · [Demo guide](deliverables/DEMO.md)

## Live app screenshots

These screens were captured on the Render deployment using a dedicated demo account and synthetic sample bills. The browser test uploaded 11 bills. Nine processed automatically and two went to review. The test also verified 10-bill pagination, chart filters, a saved review, and a saved category change. Choose any image to view it at full size. [Public sample image dataset](https://huggingface.co/datasets/Divya52/indian-gst-invoices)

| Google sign-in | Upload workspace |
| --- | --- |
| [![Live Google sign-in page](deliverables/screenshots/live-01-sign-in.png)](deliverables/screenshots/live-01-sign-in.png) | [![My Spending workspace with a bill selected for upload](deliverables/screenshots/live-02-upload-workspace.png)](deliverables/screenshots/live-02-upload-workspace.png) |
| **Spending totals and interactive charts** | **Bill records and pagination** |
| [![Weekly, monthly, and yearly spending cards with timeline and category charts](deliverables/screenshots/live-03-spending-charts.png)](deliverables/screenshots/live-03-spending-charts.png) | [![Bill records showing the merchant, date, spending category, outcome, and pagination](deliverables/screenshots/live-04-bill-records.png)](deliverables/screenshots/live-04-bill-records.png) |
| **Opened bill awaiting review** | **Saved review** |
| [![Original bill beside the flagged fields before review](deliverables/screenshots/live-05-opened-bill.png)](deliverables/screenshots/live-05-opened-bill.png) | [![Saved review showing the corrected bill date and reviewed status](deliverables/screenshots/live-06-saved-review.png)](deliverables/screenshots/live-06-saved-review.png) |

## Engineering & AI Log

| Item | Record |
| --- | --- |
| Tools used | Codex drafted and revised the implementation, UI, test invoices and pilot pack. FastAPI and SQLite run intake and review. PDFium and Pillow render model inputs. NVIDIA NIM runs extraction. Pytest, Playwright and direct SQL check the workflow. |
| AI contributions | Codex generated the initial vendor-label regex, the strict four-field prompt and JSON schema, the SQL outcome view, endpoint and UI boilerplate, mock invoice generator and regression tests. The hosted models supply extraction values at runtime. |
| Design decision | The application uses the vision model for extraction and Python for review policy. SQLite stores the original record and a separate review row, so the outcome view can show a single current state while retaining the initial reasons. A two-model pipeline would add a second remote call and more field-mapping logic per upload. Python also made the local reviewer setup possible without Java and Maven. |
| Hardest bug | In the first live Parse run, the label matcher read the heading `Supplier details` as the vendor `details`. On other samples that value conflicted with the explicit `Vendor:` field and produced null. The regression test uses captured layout markup with the heading, verifies the vendor in the invoice masthead, and checks both review rules on the same record. |

The discarded AI-generated line allowed a plain space after a vendor alias, so `Supplier details` qualified as a field-value pair.

```python
match = re.fullmatch(rf"(?:{aliases})(?:\s*[:=]\s*|\s+|$)(.*)", line, re.I)
```

The vendor matcher now expects a labelled boundary. If the vendor label is absent, Parse can use a top-of-page title immediately followed by an invoice heading. Other conflicting or absent values stay null. The updated live run is a development-sample check because the five mock invoices also informed that fix.

## Hosted app

Sign in with **Continue with Google**. Supabase Auth manages your account and session. Email-code sign-in awaits sender setup. Select up to 10 invoices per batch. The backend processes up to two invoices concurrently and keeps a separate status for each invoice. You can also combine up to six ordered images into one invoice PDF.

**My Spending** summarizes billed spending from verified bills by bill date. Select the current week, month, or year to update the timeline and category charts. Selecting a bar or category filters the Bills table. Open a bill to view the original or change its category. The table displays ten matching bills per page. Apply the category migration before deploying category editing to a hosted instance. [Category migration](supabase/migrations/202612080002_invoice_categories.sql)

When the current month is empty, the charts open on the most recent year with verified bills. Use **Chart year** to see earlier years. Saving a category moves the charts to the bill’s year when the bill falls outside the selected period.

Search your ledger by vendor or filename and filter by invoice date. Latest batch shows what passed, needs review, failed, or was rejected. If extraction fails, retry the saved invoice from the batch or its detail view. If the file matches one already in your account, open the existing invoice, skip it, or approve the duplicate upload.

### Storage and limits

Original files are stored in the private `invoice-desk-private` bucket in Supabase Storage. Extracted fields, queue status, and review history are stored in the PostgreSQL table `desk_invoices`. Invoice access is scoped to the signed-in account. The live model receives rendered invoice pages for extraction. [Hosted schema](supabase/migrations/202612070001_invoice_desk.sql)

The ledger shows storage usage. After you confirm deletion of a completed or rejected invoice, the app removes its file and ledger record and updates the storage meter. [Ledger controls schema](supabase/migrations/202612080001_ledger_controls.sql)

| Limit | Current value |
| --- | --- |
| Supabase Free file storage | 1 GB shared across the organization's projects and buckets |
| Invoice Desk storage per account | 50 MiB and up to 300 invoices |
| Invoice Desk upload limits | 12 MiB and up to 6 pages per invoice, 25 invoices per account per day |

Supabase Free can pause a project after one week of inactivity. [Supabase plan limits](https://supabase.com/pricing) · [Organization-level billing](https://supabase.com/docs/guides/platform/billing-on-supabase)

### Invoice outcomes

| Outcome | When it happens |
| --- | --- |
| Rejected | The upload is empty, unsupported, too large, exceeds the page or image limits, or cannot be opened, such as a damaged or password-protected PDF. Upload a corrected file. |
| Needs review | A readable invoice has a missing or ambiguous field, conflicting or unverified GST totals, a future issue date, or a vendor name that needs verification. For Indian GST invoices, the app can add the two printed tax components when an independent model reads the printed subtotal and gross total and the amounts reconcile. |
| Failed extraction | The app could not extract a readable invoice after automatic retries. Retry extraction or complete the review manually from the saved original. |

### Hosting and uptime

The app runs on **Render Free**. Render spins it down after 15 minutes without incoming traffic. The next request wakes it and can take about a minute. Supabase retains saved invoices and queued jobs during a Render restart or redeploy. Workers pick up pending jobs after the app wakes. [Render Free limits](https://render.com/docs/free)

This service uses the public repository URL. After pushing to `main`, start **Deploy latest commit** in the Render dashboard. [Render deployment guide](https://render.com/docs/deploys#manual-deploys)

Cloudflare Pages can serve the frontend for free. Invoice Desk's current FastAPI backend renders PDFs and runs a Python background worker, so moving the frontend alone leaves the backend's idle behavior in place. A Cloudflare Workers deployment would require adapting that processing flow. Cloudflare Containers requires a paid Workers plan. [Pages pricing](https://developers.cloudflare.com/pages/functions/pricing/) · [Workers limits](https://developers.cloudflare.com/workers/platform/limits/) · [Containers pricing](https://developers.cloudflare.com/containers/platform/pricing/)

A paid Render service is the simplest way to avoid the idle sleep timer with the current setup. Free VM options have their own limits. Google Compute Engine includes an eligible `e2-micro` VM in select U.S. regions, with separate network charges possible. Oracle Always Free may reclaim idle VMs. [Google Cloud Free Tier](https://docs.cloud.google.com/free/docs/free-cloud-features#compute) · [Google Cloud network pricing](https://cloud.google.com/vpc/network-pricing) · [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)

## Run locally

Use Python 3.11+ with [dependencies](requirements.txt). An existing Conda environment works with the same dependencies installed.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.venv\Scripts\python.exe -m uvicorn invoice_desk.main:app --host 127.0.0.1 --port 8000
```

Set `NVIDIA_API_KEY` in `.env` for live extraction. The app also reads the existing `api_key` name. Open `http://127.0.0.1:8000`, upload an invoice from `samples/`, then select **Extract fields**. The API reference is at `/docs`. The database starts empty and defaults to `data/invoices.sqlite3`. Set `INVOICE_DB` to use another database.

| `EXTRACTION_MODE` | Behavior |
| --- | --- |
| `vision` (default) | Send rendered page images together to Nemotron 3.5 Super VL and constrain the four-field JSON response. |
| `parse` | Send one page at a time to Nemotron 3.5 Parse, then map labelled text and layout to the same four fields. |
| `fixture` | Replay the labelled extraction values for the five exact sample files without a network call. The same review and SQL paths still run. Other valid documents go to review. |

On Windows, set `$env:EXTRACTION_MODE = 'fixture'` before starting Uvicorn to try the included samples without an API key. On macOS or Linux, use `.venv/bin/python` and set `EXTRACTION_MODE=fixture` in the environment or `.env`.

```powershell
curl.exe -F "file=@samples/01-harbor-stationery.pdf" http://127.0.0.1:8000/api/invoices
.venv\Scripts\python.exe -m scripts.sql_outcomes
.venv\Scripts\python.exe -m pytest -q
```

## Local validation and staff handoff

The date check uses the business timezone, Asia/Kolkata by default. Totals and tax are exact minor-unit integers in SQLite and two-decimal strings in JSON. Unknown values remain null. A missing total or a future invoice date always triggers `NEEDS_HUMAN_REVIEW`. Missing vendor, missing date, missing tax, or an unavailable extraction also require review. A printed tax of `0.00` is valid. An upload outside the supported formats or file limits is `REJECTED` and the invalid bytes are discarded. An HTTP request without a multipart `file` is rejected before an upload exists.

The clerk opens the original at the review step and saves the verified values with a name and a note. The review endpoint validates the values again. A single SQL insert records resolution and rejects a second simultaneous or repeated save. Re-uploading creates a new upload ID so each attempt remains visible. Compare `uploads`, `reviews`, and the `invoice_outcomes` view in [the schema](invoice_desk/schema.sql).

The local pilot supports positive INR vendor invoices in PDF, PNG or JPEG, up to 12 MiB and six PDF pages. Staff enter verified values in Tally or Excel. The local review form asks for the reviewer name. Live modes send document images to NVIDIA. Use the supplied mock documents for the assignment.

## Verified results on 7 December 2026

| Mock invoice | Expected / observed SQL outcome in both live modes |
| --- | --- |
| Harbor Stationery, clean PDF | `AUTO_PROCESSED` |
| Monsoon Office Mart, skewed scan | `AUTO_PROCESSED` |
| Northline Packaging, obscured total | `NEEDS_HUMAN_REVIEW` · `TOTAL_MISSING` |
| Juniper Facilities, future issue date | `NEEDS_HUMAN_REVIEW` · `DATE_IN_FUTURE` |
| Beacon Design Studio, two pages and zero tax | `AUTO_PROCESSED` |

Both live models matched 20 of 20 field expectations and 5 of 5 SQL outcomes including reason codes. An expected null counts as a field match. The observed intake split was 3 automatic, 2 flagged and 0 rejected. The five intentionally challenging cases do not estimate the 100-invoice pilot accuracy or review rate.

Super VL remains the default because it reads all pages in one request and emits the target JSON directly. Parse can expose document layout and is useful when starting with OCR or tables. In the final mock run the median extraction was **1.41 s for Vision** and **1.11 s for Parse**, excluding local rendering. Hosted latency varies by load and these timings are from one run. [Super VL API](https://build.nvidia.com/nvidia/nemotron-3.5-super-vl-120b-a12b/apireference) · [Parse API](https://build.nvidia.com/nvidia/nemotron-3.5-parse/apireference)

```powershell
.venv\Scripts\python.exe -m scripts.compare_models
.venv\Scripts\python.exe scripts/make_pilot_pack.py
```

`scripts.compare_models` uses separate temporary databases and makes live NVIDIA requests. The JSON evidence includes the expected case, actual fields, reasons, timings and SQL record IDs. The automated tests can run offline. They cover all five intake outcomes, both rules together, original file access, zero tax, rejected file audit, provider failure, and safe repeated review.
