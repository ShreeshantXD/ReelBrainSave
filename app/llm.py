import base64
import json
import re
from pathlib import Path

import httpx

from .config import get_settings

SYSTEM_PROMPT = """You turn saved Instagram reels and posts into concise personal knowledge notes.
You receive the spoken transcript (which may be empty), source metadata, and sampled video/image frames in chronological order.
Use both the transcript and the visuals. Trust the transcript for spoken claims; use frames for things shown on screen (code, slides, text, diagrams, demonstrations).
Return ONLY a JSON object with exactly these keys:
{
  "title": "specific, useful title, at most 80 characters",
  "summary": "2-4 plain-English sentences describing what this actually teaches or says",
  "key_points": ["3-6 concrete takeaways, each one sentence"],
  "action_items": ["0-4 concrete things the viewer could try or do, each one sentence"],
  "category": "one broad field, 1-2 words (e.g. Coding, AI, Business, Finance, Health, Productivity, Design, Science, Career, Other)",
  "subcategory": "one narrower field, 1-3 words (e.g. LLM, Web Development, Machine Learning, DevOps, Investing, Fitness, Marketing, Startups)",
  "tags": ["3-8 short lowercase tags"]
}
Rules:
- Capture the real information, not just the topic. If the reel is low-value or has no informational content, say so briefly in the summary.
- Never invent facts, numbers, links, names, or steps that are not in the transcript, caption, or frames.
- If the transcript is empty or is just music, rely on the frames and caption.
- Prefer reusing the existing category and subcategory pairs listed below when they fit; only invent a new one when nothing fits.
"""


class LLMError(RuntimeError):
    pass


def analyze(transcript: str, metadata: dict, frame_paths: list[Path], existing: list[dict]) -> dict:
    settings = get_settings()
    images = [
        base64.b64encode(path.read_bytes()).decode("ascii")
        for path in frame_paths[: settings.max_frames]
        if path.is_file()
    ]
    existing_pairs: list[str] = []
    for row in existing:
        category = (row.get("category") or "").strip()
        subcategory = (row.get("subcategory") or "").strip()
        if not category:
            continue
        pair = f"{category} > {subcategory}" if subcategory else category
        if pair not in existing_pairs:
            existing_pairs.append(pair)
    system = SYSTEM_PROMPT
    if existing_pairs:
        system += "\nExisting category > subcategory pairs: " + "; ".join(existing_pairs[:60])

    transcript = (transcript or "").strip()
    lines = [
        f"Source metadata: title={metadata.get('title') or '(none)'}; creator={metadata.get('creator') or '(none)'}; duration={metadata.get('duration') or 'unknown'}s",
        f"Caption/description: {metadata.get('description') or '(none)'}",
        "",
        "Transcript:",
        transcript[:16000] if transcript else "(no speech detected; only music or silence)",
        "",
        f"Sampled frames: {len(images)} attached in chronological order." if images else "No frames attached.",
    ]
    user_text = "\n".join(lines)

    if images:
        try:
            raw = _chat(settings, system, user_text, images)
            return _with_fallbacks(_parse_result(raw), transcript, metadata)
        except LLMError:
            if not transcript:
                raise

    raw = _chat(settings, system, user_text, [])
    return _with_fallbacks(_parse_result(raw), transcript, metadata)


def _chat(settings, system: str, user_text: str, images: list[str]) -> str:
    message: dict = {"role": "user", "content": user_text}
    if images:
        message["images"] = images
    payload = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": system},
            message,
        ],
        "stream": False,
        "format": "json",
        "think": False,
        "options": {"temperature": 0.2, "num_ctx": settings.ollama_num_ctx},
    }
    response = _post(settings, payload)
    if response.status_code >= 400 and "think" in payload and "think" in (response.text or "").lower():
        payload.pop("think", None)
        response = _post(settings, payload)
    if response.status_code >= 400:
        detail = (response.text or "").strip()[:400] or f"HTTP {response.status_code}"
        raise LLMError(f"Ollama error {response.status_code}: {detail}")
    try:
        data = response.json()
    except ValueError as exc:
        raise LLMError("Ollama returned invalid JSON") from exc
    content = ((data.get("message") or {}).get("content") or "").strip()
    if not content:
        raise LLMError("Ollama returned an empty response")
    return content


def _post(settings, payload: dict) -> httpx.Response:
    try:
        return httpx.post(f"{settings.ollama_url}/api/chat", json=payload, timeout=900)
    except httpx.HTTPError as exc:
        raise LLMError(f"Could not reach Ollama at {settings.ollama_url}: {exc}") from exc


def _parse_result(raw: str) -> dict:
    try:
        return _normalize(_parse_analysis(raw))
    except ValueError as exc:
        raise LLMError(f"Model returned invalid JSON: {exc}") from exc


def _parse_analysis(content: str) -> dict:
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            raise ValueError("model did not return JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("model JSON was not an object")
    return data


def _text(value, limit: int = 4000) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = "; ".join(str(item) for item in value if item)
    return str(value).strip()[:limit]


def _text_list(value, limit: int, item_limit: int) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = [line.strip(" \t-*•") for line in value.splitlines() if line.strip()]
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raw = [value]
    items: list[str] = []
    for item in raw:
        text = _text(item, item_limit)
        if text:
            items.append(text)
        if len(items) >= limit:
            break
    return items


def _normalize(data: dict) -> dict:
    category = _text(data.get("category"), 60)
    subcategory = _text(data.get("subcategory"), 60)
    if category:
        category = category[0].upper() + category[1:]
    if subcategory:
        subcategory = subcategory[0].upper() + subcategory[1:]
    tags: list[str] = []
    for tag in _text_list(data.get("tags"), 12, 40):
        clean = tag.lower().lstrip("#").strip()
        if clean and clean not in tags:
            tags.append(clean)
    return {
        "title": _text(data.get("title"), 160),
        "summary": _text(data.get("summary"), 2000),
        "key_points": _text_list(data.get("key_points"), 8, 400),
        "action_items": _text_list(data.get("action_items"), 5, 400),
        "category": category or "Uncategorized",
        "subcategory": subcategory,
        "tags": tags,
    }


def _with_fallbacks(result: dict, transcript: str, metadata: dict) -> dict:
    if not result["title"]:
        result["title"] = (_text(metadata.get("title"), 160) or "Untitled reel")[:160]
    if not result["summary"]:
        fallback = _text(transcript, 800) or _text(metadata.get("description"), 800)
        result["summary"] = fallback or "No summary could be generated from this media."
    return result
