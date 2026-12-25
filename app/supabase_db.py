"""Supabase twin of db.py, over plain PostgREST and Storage calls."""

import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

from .config import get_settings
from .db import ACTIVE_STATUSES, UPDATABLE_FIELDS, now

__all__ = ["ACTIVE_STATUSES", "now"]

BUCKET = "media"
COLUMNS = ",".join(["id", "url", "created_at", "media_key", *sorted(UPDATABLE_FIELDS)])
INTERRUPTED = "in.(downloading,transcribing,analyzing)"
ATTEMPTS = 3


class CloudError(RuntimeError):
    pass


@lru_cache(maxsize=1)
def _client(url: str, key: str) -> httpx.Client:
    return httpx.Client(
        base_url=url,
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        timeout=30,
    )


def request(method: str, path: str, **kwargs: Any) -> httpx.Response:
    """Every call made here is safe to repeat, so brief outages are retried."""
    settings = get_settings()
    client = _client(settings.supabase_url, settings.supabase_service_key)
    problem = ""
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(attempt)
        try:
            response = client.request(method, path, **kwargs)
        except httpx.TransportError as exc:
            problem = type(exc).__name__
            continue
        if response.status_code < 400:
            return response
        problem = f"HTTP {response.status_code} {response.text[:300]}"
        if response.status_code < 500 and response.status_code != 429:
            break
    raise CloudError(f"Supabase request failed: {problem}")


def _rows(method: str, params: dict[str, str], **kwargs: Any) -> list[dict[str, Any]]:
    prefer = kwargs.pop("prefer", "return=representation")
    response = request(
        method, "/rest/v1/reels", params={"select": COLUMNS, **params}, headers={"Prefer": prefer}, **kwargs
    )
    base = f"{get_settings().supabase_url}/storage/v1/object/public/{BUCKET}"
    return [{**row, "media_url": f"{base}/{row['media_key']}"} for row in response.json()]


def init_db() -> None:
    """The schema is created once by supabase_schema.sql."""


def get_reel(reel_id: int) -> dict[str, Any] | None:
    return next(iter(_rows("GET", {"id": f"eq.{reel_id}"})), None)


def find_reel(url: str) -> dict[str, Any] | None:
    return next(iter(_rows("GET", {"url": f"eq.{url}"})), None)


def insert_reel(fields: dict[str, Any]) -> dict[str, Any] | None:
    """Returns None when the URL is already saved."""
    rows = _rows(
        "POST",
        {"on_conflict": "url"},
        json=fields,
        prefer="return=representation,resolution=ignore-duplicates",
    )
    return next(iter(rows), None)


def get_or_create_reel(url: str) -> tuple[dict[str, Any], bool]:
    created = insert_reel({"url": url})
    if created:
        return created, True
    existing = find_reel(url)
    if existing is None:
        raise CloudError("Supabase did not return the saved link")
    return existing, False


def update_reel(reel_id: int, **fields: Any) -> None:
    invalid = set(fields) - UPDATABLE_FIELDS
    if invalid:
        raise ValueError(f"Cannot update fields: {', '.join(sorted(invalid))}")
    if fields:
        _rows("PATCH", {"id": f"eq.{reel_id}"}, json=fields)


def claim_reel(reel_id: int) -> bool:
    fields = {"status": "downloading", "error": None}
    return bool(_rows("PATCH", {"id": f"eq.{reel_id}", "status": "eq.queued"}, json=fields))


def requeue_reel(reel_id: int) -> dict[str, Any] | None:
    fields = {"status": "queued", "error": None, "processed_at": None}
    _rows("PATCH", {"id": f"eq.{reel_id}", "status": "in.(done,error)"}, json=fields)
    return get_reel(reel_id)


def recover_pending() -> list[int]:
    """Requeue interrupted jobs and return every queued ID, including links the phone added.

    shortcut: assumes one laptop runs the worker, add a lease column before running two.
    """
    _rows("PATCH", {"status": INTERRUPTED}, json={"status": "queued"})
    rows = request("GET", "/rest/v1/reels", params={"select": "id", "status": "eq.queued", "order": "id"})
    return [row["id"] for row in rows.json()]


def list_reels(
    category: str | None = None,
    subcategory: str | None = None,
    q: str | None = None,
    status: str | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    params = {"order": "created_at.desc,id.desc", "limit": str(max(1, min(limit, 1000)))}
    for name, value in (("category", category), ("subcategory", subcategory), ("status", status)):
        if value:
            params[name] = f"eq.{value}"
    if q and q.strip():
        params["search_text"] = f"ilike.*{q.strip()}*"
    return _rows("GET", params)


def count_reels() -> int:
    response = request(
        "GET", "/rest/v1/reels", params={"select": "id", "limit": "1"}, headers={"Prefer": "count=exact"}
    )
    return int(response.headers["content-range"].rsplit("/", 1)[1])


def list_categories() -> list[dict[str, Any]]:
    rows = request("GET", "/rest/v1/reel_categories", params={"select": "category,subcategory,count"}).json()
    return sorted(rows, key=lambda row: (row["category"].lower(), row["subcategory"].lower()))


def save_media(media_key: str, workdir: Path, paths: list[Path]) -> None:
    for path in paths:
        name = path.relative_to(workdir).as_posix()
        request(
            "POST",
            f"/storage/v1/object/{BUCKET}/{media_key}/{name}",
            content=path.read_bytes(),
            headers={"Content-Type": "image/jpeg", "Cache-Control": "max-age=86400", "x-upsert": "true"},
        )
