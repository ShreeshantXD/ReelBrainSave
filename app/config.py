import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

_dotenv_loaded = False


def _load_dotenv() -> None:
    """Load simple KEY=VALUE lines from .env without adding a dependency."""
    global _dotenv_loaded
    if _dotenv_loaded:
        return
    _dotenv_loaded = True
    env_path = BASE_DIR / ".env"
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    ollama_url: str
    ollama_model: str
    ollama_num_ctx: int
    asr_backend: str
    parakeet_model: str
    parakeet_quantization: str
    whisper_model: str
    max_frames: int
    frame_interval: float
    ytdlp_cookies: str
    telegram_token: str
    telegram_allowed_chats: frozenset[int]
    host: str
    port: int
    supabase_url: str
    supabase_anon_key: str
    supabase_service_key: str

    @property
    def cloud(self) -> bool:
        return bool(self.supabase_url)

    @property
    def media_dir(self) -> Path:
        # Cloud IDs restart at 1, so they must never share folders with the SQLite library.
        return self.data_dir / ("media-cloud" if self.cloud else "media")


def _int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    return int(value) if value else default


def _float(name: str, default: float) -> float:
    value = os.getenv(name, "").strip()
    return float(value) if value else default


def get_settings() -> Settings:
    _load_dotenv()
    raw_data_dir = Path(os.getenv("DATA_DIR") or "data").expanduser()
    data_dir = raw_data_dir if raw_data_dir.is_absolute() else BASE_DIR / raw_data_dir
    allowed = os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").replace(" ", "")
    try:
        allowed_chats = frozenset(int(part) for part in allowed.split(",") if part)
    except ValueError as exc:
        raise ValueError("TELEGRAM_ALLOWED_CHAT_IDS must be comma-separated integer chat IDs") from exc
    supabase_url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    supabase_service_key = (os.getenv("SUPABASE_SERVICE_KEY") or "").strip()
    if bool(supabase_url) != bool(supabase_service_key):
        raise ValueError("Set both SUPABASE_URL and SUPABASE_SERVICE_KEY, or leave both empty")
    return Settings(
        data_dir=data_dir.resolve(),
        ollama_url=(os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL") or "qwen3.5:4b",
        ollama_num_ctx=_int("OLLAMA_NUM_CTX", 16384),
        asr_backend=(os.getenv("ASR_BACKEND") or "parakeet").lower(),
        parakeet_model=os.getenv("PARAKEET_MODEL") or "nemo-parakeet-tdt-0.6b-v2",
        parakeet_quantization=os.getenv("PARAKEET_QUANTIZATION") or "int8",
        whisper_model=os.getenv("WHISPER_MODEL") or "base.en",
        max_frames=max(1, _int("MAX_FRAMES", 6)),
        frame_interval=max(0.5, _float("FRAME_INTERVAL_SEC", 4.0)),
        ytdlp_cookies=os.getenv("YTDLP_COOKIES") or "",
        telegram_token=os.getenv("TELEGRAM_BOT_TOKEN") or "",
        telegram_allowed_chats=allowed_chats,
        host=os.getenv("HOST") or "127.0.0.1",
        port=_int("PORT", 8765),
        supabase_url=supabase_url,
        supabase_anon_key=(os.getenv("SUPABASE_ANON_KEY") or "").strip(),
        supabase_service_key=supabase_service_key,
    )
