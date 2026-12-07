ALTER TABLE public.desk_invoices
    ADD COLUMN batch_id uuid,
    ADD COLUMN delete_requested boolean NOT NULL DEFAULT false;

CREATE INDEX desk_invoice_duplicate ON public.desk_invoices(owner_id, sha256, id DESC)
    WHERE NOT delete_requested AND status <> 'REJECTED';

CREATE TABLE public.desk_upload_events (
    owner_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    request_id uuid NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, request_id)
);
ALTER TABLE public.desk_upload_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.desk_upload_events FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, DELETE ON public.desk_upload_events TO service_role;
GRANT DELETE ON public.desk_invoices TO service_role;

INSERT INTO public.desk_upload_events (owner_id, request_id, submitted_at)
SELECT owner_id, request_id, received_at FROM public.desk_invoices
WHERE received_at >= now() - interval '24 hours';

CREATE FUNCTION public.desk_reserve_upload(p_owner uuid, p_request uuid, p_name text, p_path text,
    p_mime text, p_size integer, p_hash text, p_batch uuid, p_allow_duplicate boolean)
RETURNS jsonb LANGUAGE plpgsql SET search_path = '' AS $$
DECLARE
    invoice public.desk_invoices%ROWTYPE;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(p_owner::text, 0));
    SELECT * INTO invoice FROM public.desk_invoices WHERE owner_id = p_owner AND request_id = p_request;
    IF FOUND THEN
        RETURN jsonb_build_object('outcome', 'reserved', 'invoice', to_jsonb(invoice));
    END IF;

    IF NOT p_allow_duplicate THEN
        SELECT * INTO invoice FROM public.desk_invoices WHERE owner_id = p_owner AND sha256 = p_hash
            AND NOT delete_requested AND status <> 'REJECTED' ORDER BY id DESC LIMIT 1;
        IF FOUND THEN
            RETURN jsonb_build_object('outcome', 'duplicate', 'invoice', to_jsonb(invoice));
        END IF;
    END IF;

    DELETE FROM public.desk_upload_events WHERE owner_id = p_owner AND submitted_at < now() - interval '24 hours';
    INSERT INTO public.desk_upload_events (owner_id, request_id, submitted_at)
        SELECT owner_id, request_id, received_at FROM public.desk_invoices
        WHERE owner_id = p_owner AND received_at >= now() - interval '24 hours' ON CONFLICT DO NOTHING;
    IF EXISTS (SELECT 1 FROM public.desk_upload_events WHERE owner_id = p_owner AND request_id = p_request) THEN
        RETURN jsonb_build_object('outcome', 'removed');
    END IF;
    IF (SELECT count(*) FROM public.desk_upload_events WHERE owner_id = p_owner) >= 25 THEN
        RETURN jsonb_build_object('outcome', 'daily_limit');
    END IF;
    IF (SELECT count(*) FROM public.desk_invoices WHERE owner_id = p_owner) >= 300
       OR (SELECT coalesce(sum(size_bytes), 0) FROM public.desk_invoices
           WHERE owner_id = p_owner) + p_size > 52428800 THEN
        RETURN jsonb_build_object('outcome', 'storage_limit');
    END IF;

    INSERT INTO public.desk_upload_events (owner_id, request_id) VALUES (p_owner, p_request);
    INSERT INTO public.desk_invoices
        (owner_id, request_id, filename, path, mime, size_bytes, sha256, status, batch_id)
    VALUES (p_owner, p_request, p_name, p_path, p_mime, p_size, p_hash, 'STAGING', p_batch)
    RETURNING * INTO invoice;
    RETURN jsonb_build_object('outcome', 'reserved', 'invoice', to_jsonb(invoice));
END $$;

CREATE FUNCTION public.desk_claim_work(p_lease uuid)
RETURNS SETOF public.desk_invoices LANGUAGE plpgsql SET search_path = '' AS $$
BEGIN
    UPDATE public.desk_invoices SET status = 'REJECTED', intake_status = 'REJECTED',
        rejection_reason = 'The upload did not finish. Select the file again to start a new upload.'
    WHERE status = 'STAGING' AND received_at < now() - interval '15 minutes';

    RETURN QUERY
    WITH candidate AS (
        SELECT id FROM public.desk_invoices
        WHERE (delete_requested AND (lease_until IS NULL OR lease_until < now()))
           OR (NOT delete_requested AND ((status = 'QUEUED' AND available_at <= now())
                                      OR (status = 'PROCESSING' AND lease_until < now())))
        ORDER BY delete_requested DESC, available_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
    )
    UPDATE public.desk_invoices AS invoice SET
        status = CASE WHEN invoice.delete_requested THEN invoice.status ELSE 'PROCESSING' END,
        attempts = CASE WHEN invoice.delete_requested THEN invoice.attempts ELSE invoice.attempts + 1 END,
        lease_id = p_lease,
        lease_until = now() + CASE WHEN invoice.delete_requested THEN interval '1 minute' ELSE interval '6 minutes' END
    FROM candidate WHERE invoice.id = candidate.id RETURNING invoice.*;
END $$;

REVOKE ALL ON FUNCTION public.desk_reserve_upload(uuid, uuid, text, text, text, integer, text, uuid, boolean) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.desk_claim_work(uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.desk_reserve_upload(uuid, uuid, text, text, text, integer, text, uuid, boolean) TO service_role;
GRANT EXECUTE ON FUNCTION public.desk_claim_work(uuid) TO service_role;
