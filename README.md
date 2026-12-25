# ReelBrainSave

**Reels you save, turned into notes you will actually reread.**

ReelBrainSave is a local-first "reel knowledge library". Share an Instagram reel or post link through its web UI (or optional Telegram bot), and your laptop downloads it, transcribes the speech locally, samples frames intelligently, and asks a local vision model to write a short, searchable note: title, summary, key points, action items, smart categories, and tags.

By default everything runs on your machine: media downloads with `yt-dlp`, speech is recognized with Parakeet V2 (`onnx-asr`, or faster-whisper as a fallback), and frames + transcript are analyzed by `qwen3.5:4b` through Ollama. Notes live in a single SQLite file and are browsable from a small vanilla HTML/CSS/JS UI.

## What you get

- **Save a link once** — paste it in the header, share it from the Android app, or forward it to the Telegram bot. Duplicate links are deduped; failed ones are retried by sending them again.
- **Real extraction, not just metadata** — downloads the actual media, transcribes audio, and samples up to 6 frames spread across the duration (first frame, evenly spaced points) so visual info such as code, slides, and on-screen text is included.
- **Structured notes** — every finished reel gets a title, 2–4 sentence summary, key points, optional action items, a broad category + subcategory (reusing categories already in your library when they fit), and lowercase tags.
- **Searchable library UI** — category/subcategory sidebar with counts, full-text search over notes/transcripts/tags/captions, status badges for work in progress, and a detail view with sampled frames, transcript, and the original link.
- **Runs on a single worker** — local models are heavy, so jobs are processed one at a time in the background. Interrupted jobs are recovered and re-queued when the server restarts.

## Requirements

- Python **3.11** (3.11+ should work).
- `ffmpeg` and `ffprobe` on your `PATH`.
- [Ollama](https://ollama.com/) running locally, with the `qwen3.5:4b` vision model installed:

  ```powershell
  ollama pull qwen3.5:4b
  ollama show qwen3.5:4b   # should list "vision" under Capabilities
  ```

  > If your Ollama models already live on another drive (for example `OLLAMA_MODELS=D:\models`), ReelBrainSave just talks to the Ollama server at `OLLAMA_URL` — don't move the blobs. `qwen3.5:4b` already in `D:\models` is used in place.
- Internet access to download reels and, on first use, the Parakeet V2 model (~636 MB int8 from Hugging Face).
- Optional: a Telegram bot token for phone sharing.

## Quick start (Windows PowerShell)

```powershell
git clone https://github.com/ShreeshantXD/ReelBrainSave.git
cd ReelBrainSave

py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

Copy-Item .env.example .env   # optional; defaults work out of the box
python run.py
```

Open **http://127.0.0.1:8765**, paste an Instagram reel/post link, and press **Save link**. Processing runs in the background; the card updates by itself and the full note appears when it's done.

If PowerShell blocks activation, either run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or call `.\.venv\Scripts\python.exe` directly.

### First-run notes

- With the default `ASR_BACKEND=parakeet`, the first transcription downloads `nemo-parakeet-tdt-0.6b-v2` via Hugging Face. To use a smaller, already-cached Whisper model instead, set `ASR_BACKEND=whisper` and optionally `WHISPER_MODEL=base.en`.
- Public reels usually download anonymously. If Instagram asks for a login or rate-limits you, export cookies from a logged-in browser as a Netscape `cookies.txt` file and point `YTDLP_COOKIES` at it.
- Photo posts (no video) use the image itself, or the page's `og:image`/`og:description` when `yt-dlp` can't fetch them. Video pages are never silently downgraded to a thumbnail.

## Supabase sync (use it from any network)

By default everything stays in SQLite on your laptop. With a free Supabase project, your phone can add links and read notes from anywhere, even while the laptop is off. The laptop still does all the processing, and picks up waiting links when it is on.

1. Create a project at [supabase.com](https://supabase.com/dashboard).
2. Open **SQL Editor**, paste all of `supabase_schema.sql`, and run it. This also creates the `media` storage bucket.
3. In **Project Settings → API Keys**, copy the keys into `.env`:

   ```
   SUPABASE_URL=https://<project>.supabase.co
   SUPABASE_ANON_KEY=<publishable or anon key>
   SUPABASE_SERVICE_KEY=<secret or service_role key>
   ```

   The service key gives full access. Keep it only in `.env` on the laptop.
4. Copy your existing notes up (optional; local files are not changed), then print the phone's connection code:

   ```powershell
   .\.venv\Scripts\python.exe -m app.cloud import
   .\.venv\Scripts\python.exe -m app.cloud pair
   ```
5. Start `python run.py`, and paste the connection code into the phone app.

What is stored where: notes, transcripts, thumbnails and frames go to Supabase; downloaded videos stay in `data/media-cloud/`. Notes need the private key inside the connection code. Images are served by plain URL from random, unlisted folders, so anyone given an image URL can open it. To cut off a lost phone, run `update phone_access set phone_key = replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '');` in the SQL Editor and pair again.

Run the worker on one laptop only. To go back to local mode, empty the `SUPABASE_*` values.

## Share from your phone (Android app)

`android/` is a tiny Android share-sheet app: open an Instagram reel or post → **Share** → **ReelBrainSave**. The link is saved on the phone first, then sent, so it is not lost when you are offline.

With Supabase, do steps 3 to 5 below and paste the connection code in step 4. Steps 1 and 2 are only for using the laptop directly over Wi-Fi.

1. Let the server listen on your network. In `.env` set `HOST=0.0.0.0` (keep `PORT=8765`), then start `python run.py`. On startup it prints the `http://<laptop-ip>:8765` address to type into the phone app.
2. Allow the port once in Windows Firewall (Private network only):

   ```powershell
   New-NetFirewallRule -DisplayName "ReelBrainSave" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow -Profile Private
   ```

   The laptop and phone must be on the same Wi-Fi, or reachable through a VPN such as Tailscale (use the laptop's Tailscale `100.x` address). If the laptop's LAN IP changes, edit the address in the app.
3. Build the APK (needs JDK 17+ and the Android SDK; Android Studio is enough):

   ```powershell
   cd android
   .\gradlew.bat assembleDebug
   ```

   The APK is `android\app\build\outputs\apk\debug\app-debug.apk`. Copy it to the phone (USB, Drive, chat to yourself) and install it (allow installing unknown apps for the file manager/browser you use). Or press Run in Android Studio with the phone plugged in.
4. Open **ReelBrainSave** once, paste the connection code (or enter `http://<laptop-ip>:8765`), and tap **Save**.
5. Share any reel/post link to **ReelBrainSave**. It sends immediately when the laptop is reachable. When the laptop is off, the link stays in **Waiting to send** on the phone and is retried automatically when the app is reopened, when you share another link, and by a background job about every 15 minutes while the phone has a network. Once the server receives it, it is queued and processed like any web submission (the server also re-queues pending work on its own restart).
6. Tap the **Notes** tab in the app to open the full library (search, categories, note summaries, frames, transcript) on your phone. With Supabase it works on any network with the laptop off; over Wi-Fi the laptop needs to be on. The **Share** tab keeps working offline.

Notes:
- Android's background scheduler is best-effort; aggressive battery savers may delay the periodic retry. Opening the app or tapping **Send now** always retries right away.
- `HOST=0.0.0.0` exposes the UI and API to your local network with no login. Use it only on a trusted network or over Tailscale.

## Optional Telegram bot

1. Create a bot with [@BotFather](https://t.me/BotFather) and put its token in `.env` as `TELEGRAM_BOT_TOKEN=...`.
2. Set `TELEGRAM_ALLOWED_CHAT_IDS=123456789` (comma-separated chat IDs). Leaving it empty lets anyone who messages the bot add links, so set it if the bot is discoverable.
3. Restart `python run.py`. Send the bot a message containing a reel link; it saves the link, queues it, and replies with what was saved or already present.

To find your chat ID, message your bot once and open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`, then read `result[].message.chat.id`.

## Configuration

All settings come from environment variables or a simple `.env` file in the repo root (see `.env.example`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | `./data` | SQLite DB, downloaded media, frames, thumbnails. |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama server. |
| `OLLAMA_MODEL` | `qwen3.5:4b` | Vision + text model used to write notes. |
| `OLLAMA_NUM_CTX` | `16384` | Context window; frames consume tokens, so keep this generous. |
| `ASR_BACKEND` | `parakeet` | `parakeet`, `whisper`, or `none` (skip speech recognition). |
| `PARAKEET_MODEL` | `nemo-parakeet-tdt-0.6b-v2` | `onnx-asr` model ID. |
| `PARAKEET_QUANTIZATION` | `int8` | Quantization for Parakeet; empty uses full precision. |
| `WHISPER_MODEL` | `base.en` | faster-whisper model when `ASR_BACKEND=whisper`. |
| `MAX_FRAMES` | `6` | Upper bound on sampled frames per reel. |
| `FRAME_INTERVAL_SEC` | `4` | Rough spacing; a 20s reel gets ~5 frames, a 100s reel gets 6. |
| `YTDLP_COOKIES` | empty | Path to a Netscape `cookies.txt` for `yt-dlp`. |
| `TELEGRAM_BOT_TOKEN` | empty | Enables Telegram long-polling when set. |
| `TELEGRAM_ALLOWED_CHAT_IDS` | empty | Comma-separated chat IDs allowed to use the bot. |
| `SUPABASE_URL` / `SUPABASE_ANON_KEY` / `SUPABASE_SERVICE_KEY` | empty | Optional cloud sync; empty keeps everything in SQLite. |
| `HOST` / `PORT` | `127.0.0.1` / `8765` | Web server binding. Set `HOST=0.0.0.0` for the Android share app, only on a trusted network. |

## How it works

1. **Intake** — `POST /api/reels` (from the web UI, the Android share app, or Telegram) normalizes the URL, dedupes it, inserts a `queued` row, and puts its ID on the worker queue.
2. **Download** — `yt-dlp` downloads the best video up to 720p plus its info JSON into `data/media/<id>/`. If that fails, direct image URLs and `og:image` pages are tried (video pages stop there instead of saving a thumbnail).
3. **Probe + speech** — `ffprobe` finds duration and streams; for video with audio, `ffmpeg` extracts 16 kHz mono WAV (deleted after use) and Parakeet/Whisper transcribes it.
4. **Frames** — `ffmpeg` grabs up to `MAX_FRAMES` JPEGs spread evenly across the duration (or saves the image itself for photo posts), plus a `thumb.jpg` for cards.
5. **Analysis** — transcript + caption metadata + base64 frames go to Ollama `/api/chat` with a JSON schema-style prompt and `think: false`. If the model can't handle the images but a transcript exists, the request is retried text-only.
6. **Store + browse** — the note is saved in SQLite and the UI polls while any reel is still in progress. Sampled frames and thumbnails are served from `/media/<id>/...`.

Data layout:

```
data/
  reelbrainsave.db          # SQLite (WAL mode)
  media/<reel_id>/
    source.*                # downloaded video or image
    thumb.jpg               # card thumbnail
    frames/frame_0.jpg ...  # sampled frames shown in the detail view
```

Delete a reel's folder and its DB row (or the whole `data/` directory) to reset. Note that SQLite rows are keyed by URL, so removing `data/` is the simplest full reset.

## API

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Web UI. |
| `GET` | `/api/reels` | List reels, newest first. Query: `category`, `subcategory`, `q`, `status`. |
| `POST` | `/api/reels` | `{"url": "..."}` — add (or re-queue a failed) link. |
| `GET` | `/api/reels/{id}` | Full reel record including frames, transcript, notes. |
| `POST` | `/api/reels/{id}/retry` | Re-analyze a finished reel or retry a failed one. |
| `GET` | `/api/categories` | Category + subcategory counts for finished reels, plus total. |

Statuses: `queued` → `downloading` → `transcribing` → `analyzing` → `done`, or `error` with a message.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The suite covers URL normalization, Open Graph parsing, frame timing, DB filters/categories/recovery, LLM JSON normalization and text-only fallback, the whole worker pipeline with stubbed media/models, API flows, Telegram intake/allowlist, and (when `ffmpeg` is installed) a real short video probe + audio/frame extraction.

## Project layout

```
run.py                  # starts uvicorn with settings from .env
android/                # Android app: share sheet, offline queue, notes
app/
  config.py             # env + tiny .env loader
  db.py                 # SQLite schema, dedupe, filters, categories
  supabase_db.py        # the same functions over Supabase REST + Storage
  store.py              # picks SQLite or Supabase from .env
  cloud.py              # `python -m app.cloud pair|import`
  media.py              # URL normalization, yt-dlp/image download, ffmpeg frames
  asr.py                # Parakeet V2 (onnx-asr) / Whisper (faster-whisper)
  llm.py                # Ollama vision prompt + JSON normalization/fallback
  pipeline.py           # single background worker
  telegram_bot.py       # optional long-polling bot
  main.py               # FastAPI app/API + lifespans
  static/               # vanilla HTML/CSS/JS UI (no build step)
tests/                  # pytest suite
```

## Known limits

- Instagram changes its anti-bot behavior often; `YTDLP_COOKIES` is the escape hatch. Private accounts need cookies from an account that follows them.
- Photo carousels fall back to the first `og:image`; `yt-dlp` support for carousels varies.
- Reels with music only and no speech rely on frames + caption. Very long or information-dense videos get at most `MAX_FRAMES` frames and a 16k-character transcript slice in the prompt.
- Notes are generated by a 4B local model: they can miss nuance or be wrong. The transcript and frames are kept so you can verify.
- This project is not affiliated with Instagram or Meta.
