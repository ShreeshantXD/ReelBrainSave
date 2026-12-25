import logging
import queue
import shutil
import threading

from . import asr, llm, media
from . import store as db
from .config import get_settings

log = logging.getLogger("reelbrainsave.pipeline")
POLL_SECONDS = 4
MAX_BACKOFF_SECONDS = 60


class Pipeline:
    """Single background worker so local models never process two reels at once."""

    def __init__(self) -> None:
        self._queue: "queue.Queue[int | None]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    def enqueue(self, reel_id: int) -> None:
        self._queue.put(reel_id)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stopping.clear()
        self._thread = threading.Thread(target=self._run, name="reelbrainsave-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        self._queue.put(None)
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self) -> None:
        cloud = get_settings().cloud
        delay = 0
        while not self._stopping.is_set():
            try:
                reel_id = self._queue.get(timeout=delay if cloud else None)
            except queue.Empty:
                delay = self._poll_cloud(delay)
                continue
            if reel_id is None:
                break
            try:
                self.process(reel_id)
            except Exception:
                log.exception("Unexpected failure processing reel %s", reel_id)
                try:
                    db.update_reel(reel_id, status="error", error="Unexpected server error")
                except Exception:
                    log.exception("Could not record failure for reel %s", reel_id)

    def _poll_cloud(self, delay: int) -> int:
        """Queue links added by the phone; returns the seconds to wait before the next poll."""
        try:
            for reel_id in db.recover_pending():
                self.enqueue(reel_id)
        except Exception as exc:
            log.warning("Could not check Supabase for new links: %s", exc)
            return min(max(delay, POLL_SECONDS) * 2, MAX_BACKOFF_SECONDS)
        return POLL_SECONDS

    def process(self, reel_id: int) -> None:
        reel = db.get_reel(reel_id)
        if not reel or not db.claim_reel(reel_id):
            return
        settings = get_settings()
        workdir = settings.media_dir / str(reel_id)
        try:
            if workdir.exists():
                shutil.rmtree(workdir, ignore_errors=True)
            workdir.mkdir(parents=True, exist_ok=True)
            downloaded = media.download(reel["url"], workdir, settings.ytdlp_cookies)
            probed = media.probe_media(downloaded["path"])
            kind = probed["kind"]
            duration = probed.get("duration") or downloaded.get("duration")
            db.update_reel(
                reel_id,
                status="transcribing",
                source_type=kind,
                duration=duration,
                source_title=downloaded.get("title") or None,
                source_description=downloaded.get("description") or None,
                creator=downloaded.get("creator") or None,
            )

            transcript = ""
            if kind != "image" and probed.get("has_audio"):
                wav_path = workdir / "audio.wav"
                media.extract_audio(downloaded["path"], wav_path)
                try:
                    transcript = asr.transcribe(wav_path)
                finally:
                    wav_path.unlink(missing_ok=True)

            frames = media.extract_frames(
                downloaded["path"],
                workdir,
                duration,
                settings.max_frames,
                settings.frame_interval,
                kind,
            )
            thumb_path = workdir / "thumb.jpg"
            shutil.copyfile(frames[0], thumb_path)
            db.save_media(reel.get("media_key"), workdir, [thumb_path, *frames])
            frame_rel = [path.relative_to(workdir).as_posix() for path in frames]

            db.update_reel(reel_id, status="analyzing", transcript=transcript, frames=frame_rel)
            metadata = {
                "title": downloaded.get("title"),
                "description": downloaded.get("description"),
                "creator": downloaded.get("creator"),
                "duration": duration,
            }
            analysis = llm.analyze(transcript, metadata, frames, db.list_categories())
            db.update_reel(
                reel_id,
                status="done",
                error=None,
                title=analysis["title"],
                summary=analysis["summary"],
                key_points=analysis["key_points"],
                action_items=analysis["action_items"],
                category=analysis["category"],
                subcategory=analysis["subcategory"],
                tags=analysis["tags"],
                processed_at=db.now(),
            )
            log.info("Reel %s done: %s", reel_id, analysis["title"])
        except Exception as exc:
            log.exception("Reel %s failed", reel_id)
            db.update_reel(reel_id, status="error", error=str(exc)[:1000])
