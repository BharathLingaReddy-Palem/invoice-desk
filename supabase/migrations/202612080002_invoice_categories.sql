ALTER TABLE public.desk_invoices
    ADD COLUMN category text CHECK (category IN ('groceries', 'utilities', 'shopping', 'travel', 'other'));
