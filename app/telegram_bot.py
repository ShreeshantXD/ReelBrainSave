import logging
import re
import threading

import httpx

from . import store as db
from .config import get_settings
from .media import normalize_url

log = logging.getLogger("reelbrainsave.telegram")
URL_RE = re.compile(r"https?://[^\s<>\"']+")


class TelegramBot:
    """Optional long-polling intake so links can be forwarded from a phone."""

    def __init__(self, pipeline) -> None:
        self.pipeline = pipeline
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._offset = 0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="reelbrainsave-telegram", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _run(self) -> None:
        log.info("Telegram bot polling started")
        while not self._stop.is_set():
            try:
                self._poll_once()
            except Exception as exc:
                log.warning("Telegram poll failed: %s", _safe_error(exc))
                self._stop.wait(5)

    def _poll_once(self) -> None:
        settings = get_settings()
        if not settings.telegram_token:
            return
        response = httpx.get(
            f"https://api.telegram.org/bot{settings.telegram_token}/getUpdates",
            params={
                "offset": self._offset,
                "timeout": 25,
                "allowed_updates": '["message","channel_post"]',
            },
            timeout=40,
        )
        if response.status_code >= 400:
            description = ""
            try:
                description = response.json().get("description", "")
            except ValueError:
                pass
            raise RuntimeError(f"HTTP {response.status_code} {description}".strip())
        for update in response.json().get("result", []):
            self._offset = max(self._offset, int(update.get("update_id", 0)) + 1)
            self._handle_update(update, settings)

    def _handle_update(self, update: dict, settings) -> None:
        message = update.get("message") or update.get("channel_post") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        text = message.get("text") or message.get("caption") or ""
        if chat_id is None or not text:
            return
        if settings.telegram_allowed_chats and chat_id not in settings.telegram_allowed_chats:
            log.info("Ignored Telegram message from non-allowlisted chat %s", chat_id)
            return
        urls = [match.rstrip(").,;:!?]}>") for match in URL_RE.findall(text)]
        new_urls: list[str] = []
        existing_urls: list[str] = []
        invalid = 0
        for raw in urls:
            try:
                url = normalize_url(raw)
            except ValueError:
                invalid += 1
                continue
            reel, created = db.get_or_create_reel(url)
            if created:
                self.pipeline.enqueue(reel["id"])
                new_urls.append(url)
            elif reel["status"] == "error":
                db.requeue_reel(reel["id"])
                self.pipeline.enqueue(reel["id"])
                new_urls.append(url)
            else:
                existing_urls.append(url)

        parts: list[str] = []
        if new_urls:
            parts.append("Saved to ReelBrainSave:\n" + "\n".join(f"• {url}" for url in new_urls))
        if existing_urls:
            parts.append("Already saved:\n" + "\n".join(f"• {url}" for url in existing_urls))
        if parts:
            self._send(chat_id, "\n\n".join(parts))
        elif invalid:
            self._send(chat_id, "That link didn't look valid. Send a full instagram.com/reel/... link.")
        else:
            self._send(chat_id, "Send me a reel or post link and I'll save the useful bits to ReelBrainSave.")

    def _send(self, chat_id: int, text: str) -> None:
        token = get_settings().telegram_token
        if not token:
            return
        try:
            httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text[:4000], "disable_web_page_preview": True},
                timeout=15,
            )
        except httpx.HTTPError:
            log.warning("Could not send Telegram reply")


def _safe_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    if isinstance(exc, httpx.HTTPError):
        return type(exc).__name__
    text = str(exc)
    token = get_settings().telegram_token
    if token:
        text = text.replace(token, "***")
    return text[:200]
