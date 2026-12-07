# Host Invoice Desk

The hosted application uses the existing extraction model and replaces the local SQLite ledger with Supabase Postgres, private object storage, and per-account access checks. Login is open to verified users as soon as the providers are configured. The worker runs at most two invoices concurrently inside the free web service. The database retains jobs across deploys and restarts.

## Local hosted preview

Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY` in the ignored `.env`. Apply the migrations under `supabase/migrations/` to a new Supabase project. Set `GOOGLE_SIGN_IN=1` or `EMAIL_SIGN_IN=1` only after configuring that provider. Launch the hosted build with the following command. The default business timezone is Asia/Kolkata.

```powershell
$env:INVOICE_HOSTED = '1'
$env:PUBLIC_ORIGIN = 'http://127.0.0.1:8000'
.venv\Scripts\python.exe -m uvicorn invoice_desk.main:app --host 127.0.0.1 --port 8000
```

Set `EXTRACTION_MODE=fixture` for a network-free extraction from the five included mock invoice files. The application will still use Supabase for authentication, storage, and jobs. Use `EXTRACTION_MODE=vision` for live NVIDIA extraction.

## Public HTTPS preview

1. Connect the deployment repository to Render. Create a free web service using `render.yaml`. Set the four prompted environment values from the local NVIDIA and Supabase setup. The Supabase personal access token is a provisioning credential and is not required by the web service.
2. In Supabase Authentication, set the Site URL to the Render HTTPS origin. Add `https://YOUR-SERVICE.onrender.com/api/auth/callback` to allowed redirect URLs. Keep only origins that are in use. For a custom domain set `PUBLIC_ORIGIN` on Render to that HTTPS origin.
3. In Google Cloud, create a web OAuth client with an external consent audience available to public users. Paste the client credentials under the Google provider settings in Supabase. In Google Cloud, use the Supabase callback URL displayed in those settings. Then set `GOOGLE_SIGN_IN=1` on Render and confirm an account that was not on the Google test-user list can sign in.
4. Configure custom SMTP in Supabase for public email access. The Magic Link email template must show the one-time `{{ .Token }}`. Then set `EMAIL_SIGN_IN=1` and test delivery and sign-in with a non-team email address.
5. Test a clean invoice and an exception on the live URL. Sign in with a second account and verify that its dashboard, inline previews, original downloads and CSV export contain only its own invoices.

Free Render instances sleep when idle. Queued jobs resume when the site wakes. This deployment is a low-traffic beta. Each account can submit 25 invoices per day, store up to 50 MiB of documents, and use batches of up to 10 invoices. A single invoice may have up to six ordered pages and 12 MiB. The user can combine multiple images into one invoice PDF from the upload form.
