import json
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import asr, db, llm, main, media
from app.config import get_settings
from app.pipeline import Pipeline
from app.telegram_bot import TelegramBot


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    db.init_db()
    return tmp_path


# ---------- URL + media helpers ----------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("https://www.instagram.com/reel/ABC123/?igsh=xyz&utm_source=ig#frag", "https://www.instagram.com/reel/ABC123"),
        ("HTTPS://WWW.Instagram.com/p/XYZ/", "https://www.instagram.com/p/XYZ"),
        ("https://example.com/watch?v=1&utm_medium=x&gclid=z", "https://example.com/watch?v=1"),
        ("https://example.com/", "https://example.com/"),
    ],
)
def test_normalize_url(raw, expected):
    assert media.normalize_url(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "not a url", "ftp://example.com/a", "instagram.com/reel/x"])
def test_normalize_url_rejects_bad_input(raw):
    with pytest.raises(ValueError):
        media.normalize_url(raw)


def test_extract_open_graph_handles_attribute_order_and_relative_urls():
    page = """
    <html><head>
      <meta content="/img/cover.jpg?x=1&amp;y=2" property="og:image">
      <meta name="og:title" content="Tom &amp; Jerry">
      <meta property="og:description" content="A &quot;useful&quot; reel">
    </head></html>
    """
    image, title, description = media._extract_open_graph(page, "https://example.com/post/42")
    assert image == "https://example.com/img/cover.jpg?x=1&y=2"
    assert title == "Tom & Jerry"
    assert description == 'A "useful" reel'


def test_frame_timestamps_spread_across_duration():
    assert media.frame_timestamps(None, 6, 4) == [0.0]
    assert media.frame_timestamps(0, 6, 4) == [0.0]
    assert media.frame_timestamps(2, 6, 4) == [0.5]
    assert media.frame_timestamps(20, 6, 4) == [2.0, 6.0, 10.0, 14.0, 18.0]
    stamps = media.frame_timestamps(100, 6, 4)
    assert len(stamps) == 6
    assert stamps == sorted(stamps)
    assert stamps[0] > 0 and stamps[-1] < 100
    assert len(media.frame_timestamps(100, 3, 4)) == 3


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg not installed")
def test_real_ffmpeg_probe_audio_and_frames(tmp_path):
    video = tmp_path / "sample.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-shortest", "-c:v", "mpeg4", "-c:a", "aac", str(video),
        ],
        check=True,
        timeout=60,
    )
    probed = media.probe_media(video)
    assert probed["kind"] == "video"
    assert probed["has_audio"] is True
    assert probed["width"] == 160 and probed["height"] == 120
    assert 1.5 < probed["duration"] < 2.5

    wav = tmp_path / "audio.wav"
    media.extract_audio(video, wav)
    assert wav.stat().st_size > 1000

    frames = media.extract_frames(video, tmp_path, probed["duration"], 6, 4, "video")
    assert len(frames) == 1
    with Image.open(frames[0]) as image:
        assert image.width <= 640


# ---------- Database ----------


def test_db_dedupe_recovery_and_requeue():
    first, created = db.get_or_create_reel("https://www.instagram.com/reel/A")
    again, created_again = db.get_or_create_reel("https://www.instagram.com/reel/A")
    assert created is True and created_again is False
    assert first["id"] == again["id"]
    assert first["status"] == "queued"

    db.update_reel(first["id"], status="downloading")
    assert db.requeue_reel(first["id"])["status"] == "downloading"  # never double-queue active work

    db.update_reel(first["id"], status="done", processed_at=db.now(), category="Coding")
    requeued = db.requeue_reel(first["id"])
    assert requeued["status"] == "queued"
    assert requeued["processed_at"] is None

    second, _ = db.get_or_create_reel("https://www.instagram.com/reel/B")
    db.update_reel(second["id"], status="analyzing")
    assert db.recover_pending() == [first["id"], second["id"]]
    assert db.get_reel(second["id"])["status"] == "queued"


def test_db_filters_search_and_categories():
    a, _ = db.get_or_create_reel("https://www.instagram.com/reel/A")
    b, _ = db.get_or_create_reel("https://www.instagram.com/reel/B")
    db.update_reel(a["id"], status="done", title="Attention Is All You Need", summary="Transformers explained",
                   transcript="self attention and softmax", category="AI", subcategory="LLM", tags=["transformers"])
    db.update_reel(b["id"], status="done", title="Pasta night", summary="A quick recipe",
                   category="Cooking", subcategory="", tags=["food"])
    pending, _ = db.get_or_create_reel("https://www.instagram.com/reel/C")

    assert [row["id"] for row in db.list_reels(category="AI")] == [a["id"]]
    assert [row["id"] for row in db.list_reels(category="AI", subcategory="LLM")] == [a["id"]]
    assert [row["id"] for row in db.list_reels(q="softmax")] == [a["id"]]
    assert [row["id"] for row in db.list_reels(q="recipe")] == [b["id"]]
    assert [row["id"] for row in db.list_reels(status="queued")] == [pending["id"]]

    listed = {row["id"]: row for row in db.list_reels()}
    assert listed[a["id"]]["tags"] == ["transformers"]
    assert listed[a["id"]]["key_points"] == []

    categories = db.list_categories()
    assert {"category": "AI", "subcategory": "LLM", "count": 1} in categories
    assert {"category": "Cooking", "subcategory": "", "count": 1} in categories
    assert db.count_reels() == 3


# ---------- LLM response handling ----------


def test_parse_and_normalize_llm_output():
    parsed = llm._parse_analysis('```json\n{"category": "coding", "subcategory": "web development", "tags": ["#FastAPI", "fastapi", " Python "]}\n```')
    result = llm._normalize(parsed)
    assert result["category"] == "Coding"
    assert result["subcategory"] == "Web development"
    assert result["tags"] == ["fastapi", "python"]
    assert result["key_points"] == [] and result["action_items"] == []

    stringy = llm._normalize(
        {
            "title": "T",
            "summary": "S",
            "key_points": [" one ", "", "two"],
            "action_items": "- do this\n- do that",
            "category": "",
            "subcategory": None,
            "tags": "not-a-list",
        }
    )
    assert stringy["key_points"] == ["one", "two"]
    assert stringy["action_items"] == ["do this", "do that"]
    assert stringy["category"] == "Uncategorized"
    assert stringy["tags"] == ["not-a-list"]
    fallback = llm._with_fallbacks({"title": "", "summary": "", "key_points": [], "action_items": [], "category": "", "subcategory": "", "tags": []}, "", {"title": "", "description": "caption"})
    assert fallback["title"] == "Untitled reel"
    assert fallback["summary"] == "caption"


def test_analyze_falls_back_to_text_only_when_vision_fails(tmp_path, monkeypatch):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"fake-jpeg-bytes")
    calls = []

    def fake_chat(settings, system, user_text, images):
        calls.append({"system": system, "user_text": user_text, "images": images})
        if images:
            raise llm.LLMError("vision unsupported")
        return json.dumps({"title": "Text only", "summary": "From transcript", "category": "Coding", "subcategory": "LLM"})

    monkeypatch.setattr(llm, "_chat", fake_chat)
    result = llm.analyze(
        "the transcript",
        {"title": "src", "description": "", "creator": "", "duration": 10},
        [frame],
        [{"category": "Coding", "subcategory": "LLM", "count": 2}],
    )
    assert result["title"] == "Text only"
    assert result["category"] == "Coding"
    assert len(calls) == 2
    assert calls[0]["images"] and calls[1]["images"] == []
    assert "the transcript" in calls[1]["user_text"]
    assert "Coding > LLM" in calls[0]["system"] and "Coding > LLM" in calls[1]["system"]

    calls.clear()

    def failing_chat(settings, system, user_text, images):
        raise llm.LLMError("no frame text")

    monkeypatch.setattr(llm, "_chat", failing_chat)
    with pytest.raises(llm.LLMError):
        llm.analyze("", {}, [frame], [])


def test_image_download_falls_back_to_open_graph(tmp_path, monkeypatch):
    import io

    import httpx

    buffer = io.BytesIO()
    Image.new("RGB", (32, 24), (10, 120, 200)).save(buffer, "PNG")
    png = buffer.getvalue()
    pages = {
        "/photo": (
            '<html><head><meta property="og:title" content="Slide post">'
            '<meta property="og:description" content="Caption here">'
            '<meta property="og:image" content="/cover.png"></head></html>'
        ),
        "/video": '<html><head><meta property="og:video" content="/x.mp4"></head></html>',
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cover.png":
            return httpx.Response(200, headers={"content-type": "image/png"}, content=png)
        if request.url.path in pages:
            return httpx.Response(200, headers={"content-type": "text/html"}, text=pages[request.url.path])
        return httpx.Response(404)

    real_client = httpx.Client

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(media.httpx, "Client", fake_client)
    workdir = tmp_path / "photo"
    result = media._download_image("https://example.com/photo", workdir)
    assert result["kind"] == "image"
    assert result["title"] == "Slide post"
    assert result["description"] == "Caption here"
    assert result["path"].name == "source.png"
    with Image.open(result["path"]) as saved:
        assert saved.size == (32, 24)

    with pytest.raises(media.MediaError, match="contains a video"):
        media._download_image("https://example.com/video", tmp_path / "video")


def test_video_page_blocks_thumbnail_only_fallback():
    assert media._looks_like_video_page('<meta property="og:video" content="https://cdn/x.mp4">')
    assert media._looks_like_video_page('<meta content="https://cdn/x.mp4" property="og:video:secure_url">')
    assert media._looks_like_video_page('<video src="x.mp4"></video>')
    assert not media._looks_like_video_page('<meta property="og:image" content="cover.jpg">')


def test_analyze_without_frames_calls_chat_once(monkeypatch):
    calls = []

    def fake_chat(settings, system, user_text, images):
        calls.append(images)
        return '{"title":"Only transcript","summary":"ok","key_points":["a"],"action_items":[],"category":"AI","subcategory":"LLM","tags":["x"]}'

    monkeypatch.setattr(llm, "_chat", fake_chat)
    result = llm.analyze("speech here", {}, [], [])
    assert calls == [[]]
    assert result["title"] == "Only transcript"
    assert result["key_points"] == ["a"]


def test_analyze_falls_back_when_vision_returns_invalid_json(tmp_path, monkeypatch):
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"fake-jpeg-bytes")
    responses = iter(["this is not json", '{"title":"Recovered","summary":"ok","category":"AI"}'])
    image_calls = []

    def fake_chat(settings, system, user_text, images):
        image_calls.append(images)
        return next(responses)

    monkeypatch.setattr(llm, "_chat", fake_chat)
    result = llm.analyze("spoken words", {}, [frame], [])
    assert result["title"] == "Recovered"
    assert len(image_calls[0]) == 1 and image_calls[1] == []

    monkeypatch.setattr(llm, "_chat", lambda *args: "still not json")
    with pytest.raises(llm.LLMError, match="invalid JSON"):
        llm.analyze("spoken words", {}, [frame], [])


# ---------- Pipeline (stubbed download + models) ----------


def _image_result(title="Note title"):
    return {
        "title": title,
        "summary": "A useful summary.",
        "key_points": ["Point one"],
        "action_items": ["Try it"],
        "category": "Coding",
        "subcategory": "LLM",
        "tags": ["llm", "tips"],
    }


def test_pipeline_image_post_end_to_end(tmp_path, monkeypatch):
    reel, _ = db.get_or_create_reel("https://www.instagram.com/p/IMG/")
    workdir = tmp_path / "media" / str(reel["id"])

    def fake_download(url, target, cookies):
        target.mkdir(parents=True, exist_ok=True)
        source = target / "source.jpg"
        Image.new("RGB", (120, 90), (190, 80, 40)).save(source)
        return {
            "path": source,
            "kind": "image",
            "title": "Original post title",
            "description": "Original caption",
            "creator": "creator_handle",
            "duration": None,
        }

    analyzed = {}

    def fake_analyze(transcript, metadata, frame_paths, existing):
        analyzed["transcript"] = transcript
        analyzed["metadata"] = metadata
        analyzed["frames"] = [path.name for path in frame_paths]
        return _image_result("Image post note")

    monkeypatch.setattr(media, "download", fake_download)
    monkeypatch.setattr(llm, "analyze", fake_analyze)

    Pipeline().process(reel["id"])

    done = db.get_reel(reel["id"])
    assert done["status"] == "done"
    assert done["error"] is None
    assert done["title"] == "Image post note"
    assert done["summary"] == "A useful summary."
    assert done["key_points"] == ["Point one"]
    assert done["action_items"] == ["Try it"]
    assert done["category"] == "Coding" and done["subcategory"] == "LLM"
    assert done["tags"] == ["llm", "tips"]
    assert done["source_type"] == "image"
    assert done["source_title"] == "Original post title"
    assert done["source_description"] == "Original caption"
    assert done["creator"] == "creator_handle"
    assert done["transcript"] == ""
    assert done["frames"] == ["frames/frame_0.jpg"]
    assert done["processed_at"]
    assert analyzed["transcript"] == ""
    assert analyzed["frames"] == ["frame_0.jpg"]
    assert (workdir / "thumb.jpg").is_file()
    assert (workdir / "frames" / "frame_0.jpg").is_file()


def test_pipeline_video_uses_asr_and_frames(tmp_path, monkeypatch):
    reel, _ = db.get_or_create_reel("https://www.instagram.com/reel/VID/")
    workdir = tmp_path / "media" / str(reel["id"])
    seen = {}

    def fake_download(url, target, cookies):
        target.mkdir(parents=True, exist_ok=True)
        source = target / "source.mp4"
        source.write_bytes(b"fake video")
        return {"path": source, "kind": "video", "title": "Video source", "description": "", "creator": "video_guy", "duration": 12}

    def fake_probe(path):
        return {"kind": "video", "duration": 12.0, "has_audio": True, "has_video": True, "width": 720, "height": 1280}

    def fake_extract_audio(media_path, wav_path):
        seen["audio_from"] = media_path.name
        wav_path.write_bytes(b"RIFF fake wav")

    def fake_transcribe(wav_path):
        seen["wav_existed"] = wav_path.is_file()
        return "the transcript"

    def fake_extract_frames(media_path, target, duration, max_frames, interval, kind):
        frames_dir = target / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for index in range(2):
            path = frames_dir / f"frame_{index}.jpg"
            Image.new("RGB", (64, 48), (index * 100, 90, 60)).save(path)
            paths.append(path)
        seen["extract_args"] = (duration, max_frames, interval, kind)
        return paths

    def fake_analyze(transcript, metadata, frame_paths, existing):
        seen["transcript"] = transcript
        seen["metadata"] = metadata
        seen["frame_count"] = len(frame_paths)
        return _image_result("Video note")

    monkeypatch.setattr(media, "download", fake_download)
    monkeypatch.setattr(media, "probe_media", fake_probe)
    monkeypatch.setattr(media, "extract_audio", fake_extract_audio)
    monkeypatch.setattr(asr, "transcribe", fake_transcribe)
    monkeypatch.setattr(media, "extract_frames", fake_extract_frames)
    monkeypatch.setattr(llm, "analyze", fake_analyze)

    Pipeline().process(reel["id"])

    done = db.get_reel(reel["id"])
    assert done["status"] == "done"
    assert done["transcript"] == "the transcript"
    assert done["frames"] == ["frames/frame_0.jpg", "frames/frame_1.jpg"]
    assert done["source_type"] == "video"
    assert done["duration"] == 12.0
    assert seen["wav_existed"] is True
    assert seen["extract_args"] == (12.0, 6, 4.0, "video")
    assert seen["transcript"] == "the transcript"
    assert seen["frame_count"] == 2
    assert not (workdir / "audio.wav").exists()
    assert (workdir / "thumb.jpg").is_file()


def test_pipeline_records_download_error(monkeypatch):
    reel, _ = db.get_or_create_reel("https://www.instagram.com/reel/BAD/")

    def failing_download(url, target, cookies):
        raise media.MediaError("yt-dlp: login required")

    monkeypatch.setattr(media, "download", failing_download)
    Pipeline().process(reel["id"])

    failed = db.get_reel(reel["id"])
    assert failed["status"] == "error"
    assert "login required" in failed["error"]
    assert failed["processed_at"] is None


def test_pipeline_skips_reel_not_queued(monkeypatch):
    reel, _ = db.get_or_create_reel("https://www.instagram.com/reel/SKIP/")
    db.update_reel(reel["id"], status="done")
    monkeypatch.setattr(media, "download", lambda *args, **kwargs: pytest.fail("should not download"))
    Pipeline().process(reel["id"])
    assert db.get_reel(reel["id"])["status"] == "done"


def test_asr_unknown_backend_raises_and_none_returns_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("ASR_BACKEND", "none")
    assert asr.transcribe(tmp_path / "missing.wav") == ""
    monkeypatch.setenv("ASR_BACKEND", "nonsense")
    with pytest.raises(RuntimeError, match="Unknown ASR_BACKEND"):
        asr.transcribe(tmp_path / "missing.wav")


# ---------- HTTP API ----------


def test_api_flow(monkeypatch):
    test_app = main.create_app(start_worker=False)
    with TestClient(test_app) as client:
        home = client.get("/")
        assert home.status_code == 200 and "ReelBrainSave" in home.text
        assert client.get("/static/app.js").status_code == 200
        assert client.get("/static/style.css").status_code == 200

        assert client.post("/api/reels", json={"url": "not-a-url"}).status_code == 400
        assert client.post("/api/reels", json={}).status_code == 422

        first = client.post("/api/reels", json={"url": "https://www.instagram.com/reel/ABC/?igsh=one"})
        assert first.status_code == 200
        first_data = first.json()
        assert first_data["created"] is True and first_data["requeued"] is False
        assert first_data["reel"]["status"] == "queued"
        reel_id = first_data["reel"]["id"]

        duplicate = client.post("/api/reels", json={"url": "https://www.instagram.com/reel/ABC?igsh=two"})
        assert duplicate.status_code == 200
        assert duplicate.json()["created"] is False
        assert duplicate.json()["reel"]["id"] == reel_id

        listed = client.get("/api/reels").json()["reels"]
        assert [row["id"] for row in listed] == [reel_id]

        db.update_reel(
            reel_id,
            status="done",
            title="Three LLM tricks",
            summary="A summary about prompt caching",
            transcript="KV cache reuse saves money",
            key_points=["Cache prompts"],
            action_items=["Enable caching"],
            category="Coding",
            subcategory="LLM",
            tags=["caching"],
            processed_at=db.now(),
        )
        detail = client.get(f"/api/reels/{reel_id}")
        assert detail.status_code == 200
        assert detail.json()["reel"]["key_points"] == ["Cache prompts"]
        assert client.get("/api/reels/99999").status_code == 404

        search = client.get("/api/reels", params={"q": "prompt caching"}).json()["reels"]
        assert [row["id"] for row in search] == [reel_id]
        assert client.get("/api/reels", params={"q": "unrelated"}).json()["reels"] == []
        cats = client.get("/api/categories").json()
        assert cats["total"] == 1
        assert cats["categories"] == [{"category": "Coding", "subcategory": "LLM", "count": 1}]

        retried = client.post(f"/api/reels/{reel_id}/retry")
        assert retried.status_code == 200
        assert retried.json()["reel"]["status"] == "queued"
        assert retried.json()["reel"]["processed_at"] is None
        assert client.post("/api/reels/99999/retry").status_code == 404

        # A failed link is automatically re-queued when submitted again.
        db.update_reel(reel_id, status="error", error="boom")
        again = client.post("/api/reels", json={"url": "https://www.instagram.com/reel/ABC"})
        assert again.json()["requeued"] is True
        assert again.json()["created"] is False
        assert again.json()["reel"]["status"] == "queued"


def test_startup_recovers_interrupted_reels(monkeypatch):
    reel, _ = db.get_or_create_reel("https://www.instagram.com/reel/INTERRUPTED/")
    db.update_reel(reel["id"], status="analyzing")
    test_app = main.create_app(start_worker=False)
    with TestClient(test_app):
        assert db.get_reel(reel["id"])["status"] == "queued"


# ---------- Telegram intake ----------


class FakePipeline:
    def __init__(self):
        self.enqueued = []

    def enqueue(self, reel_id):
        self.enqueued.append(reel_id)


def test_telegram_intake_and_allowlist(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_IDS", "42")
    fake = FakePipeline()
    bot = TelegramBot(fake)
    sent = []
    monkeypatch.setattr(bot, "_send", lambda chat_id, text: sent.append((chat_id, text)))

    settings = get_settings()
    bot._handle_update(
        {"update_id": 1, "message": {"chat": {"id": 42}, "text": "check this https://www.instagram.com/reel/XYZ/?igsh=abc!"}},
        settings,
    )
    reel = db.find_reel("https://www.instagram.com/reel/XYZ")
    assert reel is not None and reel["status"] == "queued"
    assert fake.enqueued == [reel["id"]]
    assert sent and "Saved to ReelBrainSave" in sent[0][1] and sent[0][0] == 42

    bot._handle_update(
        {"update_id": 2, "message": {"chat": {"id": 42}, "text": "https://www.instagram.com/reel/XYZ"}},
        settings,
    )
    assert len(fake.enqueued) == 1
    assert "Already saved" in sent[-1][1]

    bot._handle_update(
        {"update_id": 3, "message": {"chat": {"id": 77}, "text": "https://www.instagram.com/reel/NOPE"}},
        settings,
    )
    assert len(fake.enqueued) == 1
    assert db.find_reel("https://www.instagram.com/reel/NOPE") is None
    assert len(sent) == 2

    bot._handle_update({"update_id": 4, "message": {"chat": {"id": 42}, "text": "hello"}}, settings)
    assert "Send me a reel" in sent[-1][1]
