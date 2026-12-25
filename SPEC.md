# ReelBrainSave — Supabase Sync + Native Android Dashboard Spec

Status: proposal, not implemented. Current app still uses local SQLite + laptop-hosted web UI.

## 1. Goal

- Phone and laptop no longer need to be on the same Wi-Fi.
- Android app shows a native library/dashboard (cards, detail view, frames, transcript) instead of a WebView pointing at the laptop.
- Laptop keeps doing the heavy work: download, ASR, frame extraction, local LLM analysis.
- Data + media live in Supabase so both devices can read/write from anywhere.

Non-goals for phase 1: user accounts/login, multi-user sharing, moving local models off the laptop.

## 2. Current architecture (baseline)

```
Android app (Share tab)
  └─ queue URLs in SharedPreferences → POST /api/reels to laptop (LAN only)

Laptop FastAPI (app/main.py)
  ├─ endpoints: GET/POST /api/reels, GET /api/reels/{id}, POST /api/reels/{id}/retry, GET /api/categories
  ├─ worker (app/pipeline.py): single thread, statuses queued → downloading → transcribing → analyzing → done | error
  ├─ storage: data/reelbrainsave.db (SQLite) + data/media/{id}/ (source, thumb.jpg, frames/frame_N.jpg)
  └─ serves web UI from app/static
```

Android Notes tab currently loads `http://<laptop-ip>:8765/` in a WebView — breaks when laptop IP changes, laptop is off, or network differs.

## 3. Target architecture

```
Android app
  ├─ Share sheet → insert row in Supabase reels (status='queued', url unique)
  ├─ Dashboard / detail → query Supabase REST directly + storage public URLs
  └─ Offline outbox still kept for no-network case

Laptop worker (app/pipeline.py + new app/supabase_db.py)
  ├─ Poll Supabase for status='queued' (and recover stale 'downloading/transcribing/analyzing' rows)
  ├─ Claim row by setting status='downloading' (lease; no double processing)
  ├─ Download, transcribe, extract frames, analyze with local Ollama (unchanged)
  ├─ Upload media/{reel_id}/thumb.jpg + frames/*.jpg to Supabase Storage bucket "media"
  └─ Update row: status='done', metadata, summary, key_points, action_items, tags, transcript, frames paths

Web UI (app/static) — kept as laptop-side dashboard, backed by Supabase instead of SQLite.
Laptop FastAPI — kept for LAN/offline fallback and as the worker host; API shapes unchanged.
```

## 4. Database schema

Postgres schema already drafted in `supabase_schema.sql`. Table `reels` mirrors `app/db.py`:

- `id` bigint identity PK, `url` text unique, `status` text
- `error`, `source_title`, `source_description`, `creator`, `duration` double, `source_type`
- `title`, `summary`, `category`, `subcategory`, `transcript`, `created_at` timestamptz, `processed_at` timestamptz
- JSONB arrays: `key_points`, `action_items`, `tags`, `frames`
- Indexes on `status`, `category`

RLS: public SELECT, public INSERT (anon key). Worker uses service-role key (bypasses RLS) for UPDATE + Storage uploads.
If retry from phone is allowed with anon key, add a constrained UPDATE policy (or route retry through laptop API).

Storage: public bucket `media`, object keys `{reel_id}/thumb.jpg`, `{reel_id}/frames/frame_N.jpg`, optional `source.mp4`.

## 5. Config + dependencies

Add to `.env` / `.env.example`:

```
SUPABASE_URL=
SUPABASE_ANON_KEY=
SUPABASE_SERVICE_KEY=
```

Add to `requirements.txt`: `supabase>=2.0` (or plain `httpx` REST calls against PostgREST to avoid a new SDK; choose one in implementation).

Config fields already started in `app/config.py` (`supabase_url`, `supabase_anon_key`, `supabase_service_key`) — finish loading from env and keep them optional so local SQLite mode still works when unset.

## 6. Worker / sync details

- Poll interval: 3–5 s when worker idle; exponential backoff on Supabase errors.
- Claim atomically: `UPDATE reels SET status='downloading' WHERE id=? AND status='queued'` and check row count.
- Startup recovery: rows stuck in `downloading|transcribing|analyzing` → reset to `queued` (same as `recover_pending()` today), or only those older than a lease timeout (e.g. 10 min) if multiple workers are ever possible.
- Keep `pipeline.process()` logic intact; only DB + media upload adapters change.
- Media upload: after thumb/frames are extracted, upload to Storage; store `frames` as storage object paths (or full public URLs — pick one and use it in both web UI and Android).
- Failure: set `status='error'`, `error=str(exc)[:1000]`.
- Retry: `POST /api/reels/{id}/retry` and Android "Try again" set status back to `queued`, clear `error` (and preserve old media until new run succeeds).

## 7. Android app changes (phase 2, after Supabase backend works)

- Replace WebView Notes tab with native screens:
  - Library: list/grid of reel cards (thumb, title, summary, category, tags, status pill, relative time), category filter chips, search box, pull-to-refresh + polling while any reel is active.
  - Detail: slide-up sheet or full screen with summary, key points, action items, tags, frames gallery (tap to zoom), collapsible transcript, "Open original", "Try again"/"Re-analyze", status progress for active rows.
  - Share tab stays for queueing links; "Send now" becomes "Sync"; offline outbox still buffers inserts when offline, flushed to Supabase (or laptop API if configured).
- Client uses Supabase REST with anon key + storage public URLs. No service key on the phone.
- Keep `LinkParser` + URL normalization identical on both sides.
- Mobile UI must feel native on touch: 44dp+ tap targets, no horizontal overflow, bottom nav / bottom sheets rather than desktop side rail, safe-area handling, loading/error/empty states.

## 8. Web UI mobile fix (do regardless of Supabase)

Current Notes WebView is fragile because it depends on laptop being reachable. Until native dashboard ships, the web UI should still be usable on a phone:
- bottom navigation on small screens, swipeable/touch-friendly cards, bottom-sheet detail view
- don't cache stale laptop IP in app; allow editing server URL and surface load errors clearly
- avoid re-rendering the whole grid on every poll while the user is reading/scrolling (preserve scroll + focus)

## 9. Migration order

1. Create Supabase project; run `supabase_schema.sql`; create public `media` bucket.
2. Finish `app/config.py` Supabase fields + `.env` entries.
3. Add `app/supabase_db.py` implementing same function surface as `app/db.py` (`init_db` no-op, `get_reel`, `find_reel`, `get_or_create_reel`, `update_reel`, `requeue_reel`, `recover_pending`, `list_reels`, `count_reels`, `list_categories`, `now`).
4. Switch `pipeline.py` + `main.py` to a repo selector (`db` vs `supabase_db`) based on env; keep SQLite fallback.
5. Move media uploads to Supabase Storage; update web UI URLs.
6. Import existing SQLite rows + media (one-off script) so library isn't empty.
7. Build native Android library + detail screens; remove WebView Notes tab.
8. Re-run existing pytest suite + Android unit tests; add Supabase adapter tests with mocked REST calls.

## 10. Acceptance checks

- Phone on cellular data (laptop on any network) can share a reel link and it appears in laptop worker queue, gets processed, and shows up in Android dashboard with summary/frames/transcript.
- Laptop off: share succeeds (row queued); when laptop worker starts, it processes and results appear on phone without user action.
- Laptop IP change / phone off Wi-Fi: app still loads library from Supabase.
- Retry works from Android and web; duplicate share of same URL dedupes as it does today.
- Existing 28 pytest tests pass (or are updated to run against the selected backend); manual smoke on physical phone.

## 11. Open decisions

- Use `supabase` SDK vs raw `httpx` to PostgREST/Storage (lean toward raw httpx — no new heavy dep, matches existing code style).
- Frames stored as storage paths vs absolute public URLs in DB.
- Whether to keep laptop FastAPI serving the web UI (likely yes, as admin/desktop view) or drop web submission in favor of Android only.
- Auth: anon key public RLS is fine for personal use; add a simple shared secret header if exposed publicly.
