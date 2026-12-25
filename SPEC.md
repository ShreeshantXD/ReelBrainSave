# ReelBrainSave — Supabase Sync + Native Android Dashboard Spec

Status: implemented in code. SQLite stays the default; setting the Supabase values in `.env` switches to the cloud.
Still open: a run against a real Supabase project and a smoke test on a physical phone.

## 1. Goal

- Phone and laptop no longer need to be on the same Wi-Fi.
- Android app shows a native library/dashboard (cards, detail view, frames, transcript) instead of a WebView pointing at the laptop.
- Laptop keeps doing the heavy work: download, ASR, frame extraction, local LLM analysis.
- Data + media live in Supabase so both devices can read/write from anywhere.

Non-goals for phase 1: user accounts/login, multi-user sharing, moving local models off the laptop.

## 2. Original architecture (still used without Supabase)

```
Android app (Share tab)
  └─ queue URLs in SharedPreferences → POST /api/reels to laptop (LAN only)

Laptop FastAPI (app/main.py)
  ├─ endpoints: GET/POST /api/reels, GET /api/reels/{id}, POST /api/reels/{id}/retry, GET /api/categories
  ├─ worker (app/pipeline.py): single thread, statuses queued → downloading → transcribing → analyzing → done | error
  ├─ storage: data/reelbrainsave.db (SQLite) + data/media/{id}/ (source, thumb.jpg, frames/frame_N.jpg)
  └─ serves web UI from app/static
```

The Android Notes tab used to load `http://<laptop-ip>:8765/` in a WebView, which broke when the laptop IP changed, the laptop was off, or the network differed.

## 3. Target architecture

```
Android app
  ├─ Share sheet → call add_reel() in Supabase (status='queued', url unique)
  ├─ Dashboard / detail → query Supabase REST directly + storage public URLs
  └─ Offline outbox still kept for no-network case

Laptop worker (app/pipeline.py + new app/supabase_db.py)
  ├─ Poll Supabase for status='queued' (and recover stale 'downloading/transcribing/analyzing' rows)
  ├─ Claim row by setting status='downloading' (lease; no double processing)
  ├─ Download, transcribe, extract frames, analyze with local Ollama (unchanged)
  ├─ Upload {media_key}/thumb.jpg + frames/*.jpg to Supabase Storage bucket "media"
  └─ Update row: status='done', metadata, summary, key_points, action_items, tags, transcript, frames paths

Web UI (app/static) — kept as laptop-side dashboard, backed by Supabase instead of SQLite.
Laptop FastAPI — kept for LAN/offline fallback and as the worker host; API shapes unchanged.
```

## 4. Database schema and access

`supabase_schema.sql` is the source of truth. Table `reels` mirrors `app/db.py`, plus:

- `media_key` UUID: the reel's unguessable folder in Storage
- `search_text`: generated column used for search
- view `reel_categories`: category counts

Access. The repo is public and the anon key ships to the phone, so the anon key alone grants nothing:

- The laptop uses the service key, which bypasses RLS.
- The phone sends the anon key plus an `x-phone-key` header. The key is generated in `phone_access`, which only the service role can read.
- With the right key, the phone can read `reels` and call `add_reel(p_url, p_force)`, which adds a link or requeues a failed one (`p_force` also requeues a finished one). It cannot write to the table directly.

Storage: public bucket `media`, object keys `{media_key}/thumb.jpg` and `{media_key}/frames/frame_N.jpg`. Images load by plain URL, but folders are random and cannot be listed. The downloaded video stays on the laptop.

## 5. Config + dependencies

Add to `.env` / `.env.example`:

```
SUPABASE_URL=
SUPABASE_ANON_KEY=
SUPABASE_SERVICE_KEY=
```

No new dependency: `app/supabase_db.py` calls PostgREST and Storage with `httpx`. All three values are optional; without them the app uses SQLite.

## 6. Worker / sync details

- Poll interval: 4 s when the worker is idle, backing off to 60 s on Supabase errors.
- Claim atomically: `UPDATE reels SET status='downloading' WHERE id=? AND status='queued'` and check row count.
- Recovery: each idle poll resets rows stuck in `downloading|transcribing|analyzing` to `queued`. This assumes one laptop runs the worker; add a lease before running two.
- Keep `pipeline.process()` logic intact; only DB + media upload adapters change.
- Media upload: after thumb/frames are extracted, upload to Storage; `frames` stores paths relative to the reel folder, the same as in SQLite.
- Failure: set `status='error'`, `error=str(exc)[:1000]`.
- Retry: `POST /api/reels/{id}/retry` and Android "Try again" set status back to `queued`, clear `error` (and preserve old media until new run succeeds).

## 7. Android app

- Replace WebView Notes tab with native screens:
  - Library: list/grid of reel cards (thumb, title, summary, category, tags, status pill, relative time), category filter chips, search box, a Refresh button (pull-to-refresh needs AndroidX) + polling while any reel is active.
  - Detail: slide-up sheet or full screen with summary, key points, action items, tags, frames gallery (tap to zoom), collapsible transcript, "Open original", "Try again"/"Re-analyze", status progress for active rows.
  - Share tab stays for queueing links; offline outbox still buffers inserts when offline, flushed to Supabase (or laptop API if configured).
- Client uses Supabase REST with anon key + storage public URLs. No service key on the phone.
- Keep `LinkParser` + URL normalization identical on both sides.
- Mobile UI must feel native on touch: 44dp+ tap targets, no horizontal overflow, bottom nav / bottom sheets rather than desktop side rail, safe-area handling, loading/error/empty states.

## 8. Web UI mobile fix (do regardless of Supabase)

Current Notes WebView is fragile because it depends on laptop being reachable. Until native dashboard ships, the web UI should still be usable on a phone:
- bottom navigation on small screens, swipeable/touch-friendly cards, bottom-sheet detail view
- don't cache stale laptop IP in app; allow editing server URL and surface load errors clearly
- avoid re-rendering the whole grid on every poll while the user is reading/scrolling (preserve scroll + focus)

## 9. Setup

See "Supabase sync" in `README.md`.

## 10. Acceptance checks

- Phone on cellular data (laptop on any network) can share a reel link and it appears in laptop worker queue, gets processed, and shows up in Android dashboard with summary/frames/transcript.
- Laptop off: share succeeds (row queued); when laptop worker starts, it processes and results appear on phone without user action.
- Laptop IP change / phone off Wi-Fi: app still loads library from Supabase.
- Retry works from Android and web; duplicate share of same URL dedupes as it does today.
- pytest and Android unit tests pass; manual smoke on a physical phone.

## 11. Decisions

- Raw `httpx` instead of the `supabase` SDK.
- Storage paths, not absolute URLs, in the database.
- The laptop FastAPI and web UI stay, as the desktop view and worker host.
- A private phone key instead of public RLS policies.
