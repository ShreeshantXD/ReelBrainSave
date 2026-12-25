-- ReelBrainSave — Supabase schema
-- Run this in the Supabase SQL Editor (https://supabase.com/dashboard → your project → SQL Editor)

-- 1. Reels table
CREATE TABLE IF NOT EXISTS reels (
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

CREATE INDEX IF NOT EXISTS idx_reels_status ON reels(status);
CREATE INDEX IF NOT EXISTS idx_reels_category ON reels(category);

-- 2. Row Level Security
ALTER TABLE reels ENABLE ROW LEVEL SECURITY;

-- Allow anonymous reads (public library)
CREATE POLICY "Allow public read" ON reels
    FOR SELECT
    USING (true);

-- Allow anonymous inserts (phone adds links)
CREATE POLICY "Allow public insert" ON reels
    FOR INSERT
    WITH CHECK (true);

-- Allow updates only from the service role (worker updates status/results)
-- The worker will use the service_role key which bypasses RLS,
-- so we only need a policy for the anon key to update (optional).
-- If you want the phone to re-analyze (retry), uncomment:
-- CREATE POLICY "Allow public update" ON reels
--     FOR UPDATE
--     USING (true)
--     WITH CHECK (true);

-- 3. Storage bucket for frames and thumbnails
-- Run this via the Supabase dashboard or API:
-- INSERT INTO storage.buckets (id, name, public) VALUES ('media', 'media', true);
--
-- Or create via the dashboard: Storage → New bucket → name: "media" → Public bucket
--
-- Storage policy for public read:
-- CREATE POLICY "Public read media" ON storage.objects
--     FOR SELECT
--     USING (bucket_id = 'media');