import html
import json
import math
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx
from PIL import Image, ImageOps

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
TRACKING_PARAMS = {"igsh", "si", "fbclid", "gclid"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"}
MAX_IMAGE_BYTES = 100 * 1024 * 1024


class MediaError(RuntimeError):
    pass


def normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise ValueError("URL is empty")
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Enter a full http(s) link")
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in TRACKING_PARAMS
    ]
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), netloc, path, "", urlencode(query), ""))


def download(url: str, workdir: Path, cookies: str = "") -> dict:
    """Download media with yt-dlp; fall back to an image URL or page og:image."""
    workdir.mkdir(parents=True, exist_ok=True)
    ytdlp_error = ""
    try:
        return _download_ytdlp(url, workdir, cookies)
    except MediaError as exc:
        ytdlp_error = str(exc)
    try:
        return _download_image(url, workdir)
    except MediaError as exc:
        raise MediaError(f"{ytdlp_error}; image fallback: {exc}") from exc


def _download_ytdlp(url: str, workdir: Path, cookies: str) -> dict:
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-progress",
        "--no-warnings",
        "--write-info-json",
        "-f",
        "best[height<=720]/best",
        "--merge-output-format",
        "mp4",
        "-o",
        str(workdir / "source.%(ext)s"),
    ]
    if cookies:
        cmd += ["--cookies", cookies]
    cmd += ["--", url]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError("yt-dlp timed out after 10 minutes") from exc
    except OSError as exc:
        raise MediaError(f"could not start yt-dlp: {exc}") from exc
    if proc.returncode != 0:
        lines = [line.strip() for line in (proc.stderr or proc.stdout or "").splitlines() if line.strip()]
        raise MediaError("yt-dlp: " + (lines[-1] if lines else f"exit code {proc.returncode}"))

    media = None
    info: dict = {}
    for path in workdir.iterdir():
        if not path.is_file() or not path.name.startswith("source."):
            continue
        if path.name.endswith(".info.json"):
            try:
                info = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            except json.JSONDecodeError:
                info = {}
        elif not path.name.endswith((".part", ".ytdl")):
            media = path
    if media is None:
        raise MediaError("yt-dlp produced no media file")

    title = (info.get("title") or "").strip()
    description = (info.get("description") or "").strip()
    kind = "image" if media.suffix.lower() in IMAGE_SUFFIXES else "video"
    return {
        "path": media,
        "kind": kind,
        "title": title[:300],
        "description": description[:4000],
        "creator": str(info.get("uploader") or info.get("channel") or info.get("creator") or "")[:200],
        "duration": info.get("duration"),
    }


def _download_image(url: str, workdir: Path) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,image/avif,image/webp,image/*,*/*"}
    try:
        with httpx.Client(follow_redirects=True, timeout=60, headers=headers) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                final_url = str(response.url)
                if content_type.startswith("image/") or Path(urlparse(final_url).path).suffix.lower() in IMAGE_SUFFIXES:
                    return _save_image(response, workdir, title="", description="", creator="")
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    chunks.append(chunk)
                    size += len(chunk)
                    if size >= 2_000_000:
                        break
                page = b"".join(chunks)[:2_000_000].decode(response.encoding or "utf-8", errors="replace")

            if _looks_like_video_page(page):
                raise MediaError("page contains a video; yt-dlp could not download it")
            image_url, title, description = _extract_open_graph(page, final_url)
            if not image_url:
                raise MediaError("no image found on the page")
            with client.stream("GET", image_url) as image_response:
                image_response.raise_for_status()
                return _save_image(image_response, workdir, title=title, description=description, creator="")
    except httpx.HTTPError as exc:
        raise MediaError(f"download failed: {exc}") from exc


def _save_image(response: httpx.Response, workdir: Path, title: str, description: str, creator: str) -> dict:
    content_type = response.headers.get("content-type", "").lower()
    ext = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "image/avif": ".avif",
        "image/bmp": ".bmp",
    }.get(content_type.split(";")[0].strip(), Path(urlparse(str(response.url)).path).suffix.lower() or ".jpg")
    dest = workdir / f"source{ext}"
    total = 0
    with open(dest, "wb") as handle:
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                handle.close()
                dest.unlink(missing_ok=True)
                raise MediaError("image is larger than 100 MB")
            handle.write(chunk)
    if total == 0:
        dest.unlink(missing_ok=True)
        raise MediaError("downloaded image is empty")
    return {
        "path": dest,
        "kind": "image",
        "title": title[:300],
        "description": description[:4000],
        "creator": creator[:200],
        "duration": None,
    }


def _looks_like_video_page(page: str) -> bool:
    """Don't turn a failed reel download into a thumbnail-only 'image' post."""
    return bool(
        re.search(r'<meta[^>]+(?:property|name)=["\'](?:og:video(?::[a-z_]+)?|twitter:player:stream)["\']', page, re.I)
        or re.search(r"<video[\s>]", page, re.I)
    )


def _extract_open_graph(page: str, base_url: str) -> tuple[str | None, str, str]:
    def meta(name: str) -> str:
        patterns = [
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]+content=["\']([^"\']*)["\']',
            rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']{re.escape(name)}["\']',
        ]
        for pattern in patterns:
            match = re.search(pattern, page, re.I | re.S)
            if match:
                return html.unescape(match.group(1)).strip()
        return ""

    image = meta("og:image") or meta("twitter:image")
    if image:
        image = httpx.URL(base_url).join(image).__str__()
    title = meta("og:title") or meta("twitter:title")
    description = meta("og:description") or meta("twitter:description") or meta("description")
    return image or None, title, description


def probe_media(path: Path) -> dict:
    if path.suffix.lower() in IMAGE_SUFFIXES:
        with Image.open(path) as image:
            width, height = image.size
        return {"kind": "image", "duration": None, "has_audio": False, "has_video": True, "width": width, "height": height}
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except OSError as exc:
        raise MediaError("ffprobe is not installed or not on PATH") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        raise MediaError("ffprobe failed: " + (detail[-1] if detail else f"exit {proc.returncode}"))
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("could not read media info") from exc
    streams = data.get("streams") or []
    video_streams = [
        stream
        for stream in streams
        if stream.get("codec_type") == "video" and not (stream.get("disposition") or {}).get("attached_pic")
    ]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    duration = None
    try:
        duration = float((data.get("format") or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    first_video = video_streams[0] if video_streams else {}
    return {
        "kind": "video" if video_streams else "audio",
        "duration": duration,
        "has_audio": bool(audio_streams),
        "has_video": bool(video_streams),
        "width": first_video.get("width"),
        "height": first_video.get("height"),
    }


def extract_audio(media_path: Path, wav_path: Path) -> None:
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(media_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                str(wav_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except OSError as exc:
        raise MediaError("ffmpeg is not installed or not on PATH") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip().splitlines()
        raise MediaError("ffmpeg audio extraction failed: " + (detail[-1] if detail else f"exit {proc.returncode}"))


def frame_timestamps(duration: float | None, max_frames: int, interval: float) -> list[float]:
    if not duration or duration <= 0:
        return [0.0]
    count = max(1, min(max_frames, math.ceil(duration / max(interval, 0.5))))
    if count == 1:
        return [min(0.5, duration * 0.25)]
    return [duration * (index + 0.5) / count for index in range(count)]


def extract_frames(
    media_path: Path,
    workdir: Path,
    duration: float | None,
    max_frames: int,
    interval: float,
    kind: str,
) -> list[Path]:
    frames_dir = workdir / "frames"
    if frames_dir.exists():
        for old in frames_dir.iterdir():
            old.unlink(missing_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    if kind == "image":
        dest = frames_dir / "frame_0.jpg"
        _save_image_frame(media_path, dest)
        return [dest]

    frames: list[Path] = []
    for index, timestamp in enumerate(frame_timestamps(duration, max_frames, interval)):
        dest = frames_dir / f"frame_{index}.jpg"
        if _extract_video_frame(media_path, dest, timestamp):
            frames.append(dest)
    if not frames and _extract_video_frame(media_path, frames_dir / "frame_0.jpg", 0.0):
        frames.append(frames_dir / "frame_0.jpg")
    if not frames:
        raise MediaError("could not extract any video frame")
    return frames


def _extract_video_frame(media_path: Path, dest: Path, timestamp: float) -> bool:
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{max(timestamp, 0.0):.2f}",
                "-i",
                str(media_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=640:-2:force_original_aspect_ratio=decrease",
                "-q:v",
                "4",
                str(dest),
            ],
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        dest.unlink(missing_ok=True)
        return False
    return True


def _save_image_frame(source: Path, dest: Path, max_side: int = 1024) -> None:
    try:
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((max_side, max_side))
            image.save(dest, "JPEG", quality=84)
    except Exception as exc:
        raise MediaError(f"could not read image: {exc}") from exc
