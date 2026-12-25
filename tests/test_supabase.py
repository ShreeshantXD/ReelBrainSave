import httpx
import pytest
from fastapi.testclient import TestClient

from app import cloud, db, main, store, supabase_db
from app.config import get_settings
from app.pipeline import MAX_BACKOFF_SECONDS, POLL_SECONDS, Pipeline

ROW = {"id": 7, "url": "https://a.com/1", "status": "queued", "media_key": "key-1"}


@pytest.fixture
def supabase(tmp_path, monkeypatch):
    """Answers each request from `replies` in order and records what was sent."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co/")
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "service")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon")
    monkeypatch.setattr(supabase_db.time, "sleep", lambda seconds: None)
    sent, replies = [], []

    def handler(request):
        sent.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    client = httpx.Client(base_url="https://x.supabase.co", transport=httpx.MockTransport(handler))
    monkeypatch.setattr(supabase_db, "_client", lambda url, key: client)
    return sent, replies


def ok(body, **kwargs):
    return httpx.Response(200, json=body, **kwargs)


def test_store_follows_config(supabase, monkeypatch):
    assert store.get_reel is supabase_db.get_reel
    assert get_settings().media_dir.name == "media-cloud"
    monkeypatch.setenv("SUPABASE_URL", "")
    with pytest.raises(ValueError):
        get_settings()
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "")
    assert store.get_reel is db.get_reel
    assert get_settings().media_dir.name == "media"


def test_request_retries_outages_but_not_bad_requests(supabase):
    sent, replies = supabase
    replies += [httpx.ConnectError("down"), httpx.Response(503), ok([ROW])]
    assert supabase_db.get_reel(7)["media_url"] == "https://x.supabase.co/storage/v1/object/public/media/key-1"
    assert len(sent) == 3
    replies += [httpx.Response(400, text="bad column")]
    with pytest.raises(supabase_db.CloudError, match="bad column"):
        supabase_db.get_reel(7)
    assert len(sent) == 4


def test_duplicate_link_returns_the_saved_reel(supabase):
    sent, replies = supabase
    replies += [ok([]), ok([ROW])]
    reel, created = supabase_db.get_or_create_reel(ROW["url"])
    assert (reel["id"], created) == (7, False)
    assert "resolution=ignore-duplicates" in sent[0].headers["prefer"]


def test_claim_only_wins_while_queued(supabase):
    sent, replies = supabase
    replies += [ok([ROW]), ok([])]
    assert supabase_db.claim_reel(7) is True
    assert supabase_db.claim_reel(7) is False
    assert sent[0].url.params["status"] == "eq.queued"


def test_worker_polling_backs_off_then_recovers(supabase):
    _, replies = supabase
    pipeline = Pipeline()
    replies += [httpx.Response(400)] * 6
    delay = 0
    for _ in range(6):
        delay = pipeline._poll_cloud(delay)
    assert delay == MAX_BACKOFF_SECONDS
    replies += [ok([]), ok([{"id": 7}])]
    assert pipeline._poll_cloud(delay) == POLL_SECONDS
    assert pipeline._queue.get_nowait() == 7


def test_api_reports_supabase_outage(supabase):
    _, replies = supabase
    replies += [httpx.ConnectError("down")] * 3
    with TestClient(main.create_app(start_worker=False)) as client:
        response = client.get("/api/reels")
    assert response.status_code == 503
    assert "Supabase" in response.json()["detail"]


def test_import_uploads_images_before_the_row(supabase, tmp_path):
    sent, replies = supabase
    db.init_db()
    reel, _ = db.get_or_create_reel(ROW["url"])
    db.update_reel(reel["id"], status="done", title="Note", tags=["a"], frames=["frames/frame_0.jpg"])
    workdir = tmp_path / "media" / str(reel["id"])
    (workdir / "frames").mkdir(parents=True)
    (workdir / "thumb.jpg").write_bytes(b"t")
    (workdir / "frames" / "frame_0.jpg").write_bytes(b"f")
    replies += [ok([]), ok({}), ok({}), ok([ROW])]
    assert cloud.import_library() == (1, 0)
    paths = [request.url.path for request in sent]
    assert paths[1].endswith("/thumb.jpg") and paths[2].endswith("/frames/frame_0.jpg")
    assert paths[3] == "/rest/v1/reels"
    assert paths[1].split("/")[-2] in sent[3].content.decode()


def test_pairing_code(supabase):
    _, replies = supabase
    replies += [ok({}), ok([{"phone_key": "secret"}])]
    assert cloud.pairing_code() == "reelbrainsave:https://x.supabase.co|anon|secret"
