CREATE TABLE public.desk_invoices (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    request_id uuid NOT NULL,
    filename text NOT NULL,
    path text NOT NULL UNIQUE,
    mime text NOT NULL,
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 12582912),
    sha256 text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'QUEUED' CHECK (status IN (
        'STAGING', 'QUEUED', 'PROCESSING', 'AUTO_PROCESSED', 'NEEDS_HUMAN_REVIEW', 'REVIEW_RESOLVED', 'REJECTED')),
    intake_status text,
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_id uuid,
    lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    model text,
    latency_ms integer,
    original_fields jsonb NOT NULL DEFAULT '{}'::jsonb,
    reason_codes jsonb NOT NULL DEFAULT '[]'::jsonb,
    rejection_reason text,
    vendor_name text,
    invoice_date date,
    total_amount text,
    tax_amount text,
    reviewer text,
    review_note text,
    resolved_at timestamptz,
    UNIQUE (owner_id, request_id)
);

CREATE INDEX desk_invoice_owner ON public.desk_invoices(owner_id, id DESC);
CREATE INDEX desk_invoice_queue ON public.desk_invoices(available_at, id)
    WHERE status IN ('QUEUED', 'PROCESSING', 'STAGING');
ALTER TABLE public.desk_invoices ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.desk_invoices FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE ON public.desk_invoices TO service_role;

INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('invoice-desk-private', 'invoice-desk-private', false, 12582912,
        ARRAY['application/pdf','image/png','image/jpeg']);

CREATE FUNCTION public.desk_reserve(p_owner uuid, p_request uuid, p_name text, p_path text,
    p_mime text, p_size integer, p_hash text)
RETURNS SETOF public.desk_invoices LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_owner::text, 0));
    RETURN QUERY SELECT * FROM public.desk_invoices WHERE owner_id = p_owner AND request_id = p_request;
    IF FOUND THEN RETURN; END IF;
    IF (SELECT count(*) FROM public.desk_invoices WHERE owner_id = p_owner) >= 300
       OR (SELECT count(*) FROM public.desk_invoices WHERE owner_id = p_owner
           AND received_at >= now() - interval '24 hours') >= 25
       OR (SELECT coalesce(sum(size_bytes), 0) FROM public.desk_invoices
           WHERE owner_id = p_owner) + p_size > 52428800 THEN
        RETURN;
    END IF;
    RETURN QUERY INSERT INTO public.desk_invoices
       (owner_id, request_id, filename, path, mime, size_bytes, sha256, status)
       VALUES (p_owner, p_request, p_name, p_path, p_mime, p_size, p_hash, 'STAGING')
       RETURNING *;
END $$;

CREATE FUNCTION public.desk_claim(p_lease uuid)
RETURNS SETOF public.desk_invoices LANGUAGE sql SET search_path = '' AS $$
    WITH candidate AS (
        SELECT id FROM public.desk_invoices
        WHERE (status = 'QUEUED' AND available_at <= now())
           OR (status = 'PROCESSING' AND lease_until < now())
        ORDER BY available_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE public.desk_invoices AS invoice SET status = 'PROCESSING',
        attempts = attempts + 1, lease_id = p_lease, lease_until = now() + interval '6 minutes'
    FROM candidate WHERE invoice.id = candidate.id RETURNING invoice.*;
$$;

REVOKE ALL ON FUNCTION public.desk_reserve(uuid, uuid, text, text, text, integer, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.desk_claim(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.desk_reserve(uuid, uuid, text, text, text, integer, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.desk_claim(uuid) TO service_role;
