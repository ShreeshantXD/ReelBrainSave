-- ReelBrainSave — Supabase schema. Paste into the Supabase SQL Editor and run. Safe to run again.
--
-- Access model: the laptop uses the secret/service key and bypasses RLS. The phone uses the
-- anon/publishable key plus a private x-phone-key header; without that header it sees nothing.

CREATE TABLE IF NOT EXISTS public.reels (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',
    error TEXT,
    source_title TEXT,
    source_description TEXT,
    creator TEXT,
    duration DOUBLE PRECISION,
    source_type TEXT,
    title TEXT,
    summary TEXT,
    key_points JSONB NOT NULL DEFAULT '[]'::jsonb,
    action_items JSONB NOT NULL DEFAULT '[]'::jsonb,
    category TEXT,
    subcategory TEXT,
    tags JSONB NOT NULL DEFAULT '[]'::jsonb,
    transcript TEXT,
    frames JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ
);

-- Unguessable storage folder for this reel's thumbnail and frames.
ALTER TABLE public.reels ADD COLUMN IF NOT EXISTS media_key UUID NOT NULL DEFAULT gen_random_uuid();

-- One searchable column, because PostgREST cannot run ILIKE on the JSONB tags.
ALTER TABLE public.reels ADD COLUMN IF NOT EXISTS search_text TEXT GENERATED ALWAYS AS (
    COALESCE(title, '') || ' ' || COALESCE(summary, '') || ' ' || COALESCE(transcript, '') || ' ' ||
    COALESCE(creator, '') || ' ' || COALESCE(category, '') || ' ' || COALESCE(subcategory, '') || ' ' ||
    tags::text || ' ' || COALESCE(source_title, '') || ' ' || COALESCE(source_description, '')
) STORED;

CREATE INDEX IF NOT EXISTS idx_reels_status ON public.reels(status);
CREATE INDEX IF NOT EXISTS idx_reels_category ON public.reels(category);

-- The phone's private key. RLS with no policy: only the service role can read it.
CREATE TABLE IF NOT EXISTS public.phone_access (
    id BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (id),
    phone_key TEXT NOT NULL DEFAULT replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '')
);
INSERT INTO public.phone_access DEFAULT VALUES ON CONFLICT DO NOTHING;

ALTER TABLE public.reels ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.phone_access ENABLE ROW LEVEL SECURITY;

CREATE OR REPLACE FUNCTION public.phone_ok() RETURNS BOOLEAN
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.phone_access
        WHERE phone_key = NULLIF(current_setting('request.headers', true), '')::json ->> 'x-phone-key'
    )
$$;

-- Earlier drafts of this file opened the table to everyone.
DROP POLICY IF EXISTS "Allow public read" ON public.reels;
DROP POLICY IF EXISTS "Allow public insert" ON public.reels;
DROP POLICY IF EXISTS "Allow public update" ON public.reels;
DROP POLICY IF EXISTS "Phone can read" ON public.reels;
CREATE POLICY "Phone can read" ON public.reels FOR SELECT TO anon USING ((SELECT public.phone_ok()));

-- Save a link, or put a failed one back in the queue. p_force also re-analyzes a finished one.
CREATE OR REPLACE FUNCTION public.add_reel(p_url TEXT, p_force BOOLEAN DEFAULT FALSE) RETURNS JSONB
LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    v_new BIGINT;
    v_reel public.reels;
BEGIN
    IF NOT public.phone_ok() THEN
        RAISE EXCEPTION 'Phone key is missing or wrong' USING ERRCODE = '42501';
    END IF;
    IF p_url IS NULL OR length(p_url) > 2048 OR p_url !~ '^https?://[^[:space:]]+$' THEN
        RAISE EXCEPTION 'Enter a full http(s) link' USING ERRCODE = '22023';
    END IF;
    INSERT INTO public.reels (url) VALUES (p_url) ON CONFLICT (url) DO NOTHING RETURNING id INTO v_new;
    IF v_new IS NULL THEN
        UPDATE public.reels SET status = 'queued', error = NULL, processed_at = NULL
        WHERE url = p_url AND (status = 'error' OR (p_force AND status = 'done'));
    END IF;
    SELECT * INTO v_reel FROM public.reels WHERE url = p_url;
    RETURN jsonb_build_object('id', v_reel.id, 'status', v_reel.status, 'created', v_new IS NOT NULL);
END
$$;

CREATE OR REPLACE VIEW public.reel_categories WITH (security_invoker = true) AS
    SELECT category, COALESCE(subcategory, '') AS subcategory, COUNT(*) AS count
    FROM public.reels
    WHERE status = 'done' AND category IS NOT NULL AND category <> ''
    GROUP BY category, COALESCE(subcategory, '');

REVOKE ALL ON public.reels, public.phone_access, public.reel_categories FROM anon, authenticated;
GRANT SELECT ON public.reels, public.reel_categories TO anon;
GRANT ALL ON public.reels, public.phone_access, public.reel_categories TO service_role;
GRANT EXECUTE ON FUNCTION public.phone_ok(), public.add_reel(TEXT, BOOLEAN) TO anon;

-- Public so images load by plain URL. The folders are random UUIDs and, with no policy on
-- storage.objects, nobody but the service role can list them.
INSERT INTO storage.buckets (id, name, public) VALUES ('media', 'media', true) ON CONFLICT (id) DO NOTHING;
