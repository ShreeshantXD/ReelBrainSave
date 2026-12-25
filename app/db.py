import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import get_settings

ACTIVE_STATUSES = ("queued", "downloading", "transcribing", "analyzing")
JSON_FIELDS = ("tags", "key_points", "action_items", "frames")
UPDATABLE_FIELDS = {
    "status",
    "error",
    "source_title",
    "source_description",
    "creator",
    "duration",
    "title",
    "summary",
    "key_points",
    "action_items",
    "category",
    "subcategory",
    "tags",
    "transcript",
    "source_type",
    "frames",
    "processed_at",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS reels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'queued',
    error TEXT,
    source_title TEXT,
    source_description TEXT,
    creator TEXT,
    duration REAL,
    source_type TEXT,
    title TEXT,
    summary TEXT,
    key_points TEXT NOT NULL DEFAULT '[]',
    action_items TEXT NOT NULL DEFAULT '[]',
    category TEXT,
    subcategory TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    transcript TEXT,
    frames TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    processed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_reels_status ON reels(status);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    path = get_settings().data_dir / "reelbrainsave.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)


def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = dict(row)
    for field in JSON_FIELDS:
        try:
            data[field] = json.loads(data.get(field) or "[]")
        except json.JSONDecodeError:
            data[field] = []
    return data


def get_reel(reel_id: int) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM reels WHERE id = ?", (reel_id,)).fetchone()
    return _decode(row)


def find_reel(url: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM reels WHERE url = ?", (url,)).fetchone()
    return _decode(row)


def get_or_create_reel(url: str) -> tuple[dict[str, Any], bool]:
    with db() as conn:
        row = conn.execute("SELECT * FROM reels WHERE url = ?", (url,)).fetchone()
        if row:
            return _decode(row), False
        try:
            cur = conn.execute(
                "INSERT INTO reels (url, status, created_at) VALUES (?, 'queued', ?)",
                (url, now()),
            )
        except sqlite3.IntegrityError:
            row = conn.execute("SELECT * FROM reels WHERE url = ?", (url,)).fetchone()
            return _decode(row), False
        row = conn.execute("SELECT * FROM reels WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _decode(row), True


def update_reel(reel_id: int, **fields: Any) -> None:
    invalid = set(fields) - UPDATABLE_FIELDS
    if invalid:
        raise ValueError(f"Cannot update fields: {', '.join(sorted(invalid))}")
    if not fields:
        return
    values = []
    for key, value in fields.items():
        if key in JSON_FIELDS and not isinstance(value, str):
            value = json.dumps(value, ensure_ascii=False)
        values.append(value)
    assignments = ", ".join(f"{key} = ?" for key in fields)
    values.append(reel_id)
    with db() as conn:
        conn.execute(f"UPDATE reels SET {assignments} WHERE id = ?", values)


def claim_reel(reel_id: int) -> bool:
    with db() as conn:
        cur = conn.execute(
            "UPDATE reels SET status = 'downloading', error = NULL WHERE id = ? AND status = 'queued'",
            (reel_id,),
        )
    return cur.rowcount == 1


def save_media(media_key: str | None, workdir: Path, paths: list[Path]) -> None:
    """Local images are served straight from the work folder."""


def requeue_reel(reel_id: int) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM reels WHERE id = ?", (reel_id,)).fetchone()
        if row is None:
            return None
        if row["status"] not in ACTIVE_STATUSES:
            conn.execute(
                "UPDATE reels SET status = 'queued', error = NULL, processed_at = NULL WHERE id = ?",
                (reel_id,),
            )
            row = conn.execute("SELECT * FROM reels WHERE id = ?", (reel_id,)).fetchone()
    return _decode(row)


def recover_pending() -> list[int]:
    """Reset interrupted jobs on server start and return queued IDs."""
    with db() as conn:
        conn.execute(
            "UPDATE reels SET status = 'queued' WHERE status IN ('downloading', 'transcribing', 'analyzing')"
        )
        rows = conn.execute(
            "SELECT id FROM reels WHERE status = 'queued' ORDER BY id"
        ).fetchall()
    return [row["id"] for row in rows]


def list_reels(
    category: str | None = None,
    subcategory: str | None = None,
    q: str | None = None,
    status: str | None = None,
    limit: int = 300,
) -> list[dict[str, Any]]:
    filters: list[str] = []
    args: list[Any] = []
    if category:
        filters.append("category = ?")
        args.append(category)
    if subcategory:
        filters.append("subcategory = ?")
        args.append(subcategory)
    if status:
        filters.append("status = ?")
        args.append(status)
    if q and q.strip():
        like = f"%{q.strip()}%"
        fields = (
            "title",
            "summary",
            "transcript",
            "creator",
            "category",
            "subcategory",
            "tags",
            "source_title",
            "source_description",
        )
        filters.append("(" + " OR ".join(f"COALESCE({field}, '') LIKE ?" for field in fields) + ")")
        args.extend([like] * len(fields))
    where = f" WHERE {' AND '.join(filters)}" if filters else ""
    sql = f"SELECT * FROM reels{where} ORDER BY created_at DESC, id DESC LIMIT ?"
    args.append(max(1, min(limit, 1000)))
    with db() as conn:
        rows = conn.execute(sql, args).fetchall()
    return [_decode(row) for row in rows if row is not None]


def count_reels() -> int:
    with db() as conn:
        row = conn.execute("SELECT COUNT(*) AS count FROM reels").fetchone()
    return int(row["count"]) if row else 0


def list_categories() -> list[dict[str, Any]]:
    with db() as conn:
        rows = conn.execute(
            """
            SELECT category, COALESCE(subcategory, '') AS subcategory, COUNT(*) AS count
            FROM reels
            WHERE status = 'done' AND category IS NOT NULL AND category != ''
            GROUP BY category, COALESCE(subcategory, '')
            ORDER BY category COLLATE NOCASE, subcategory COLLATE NOCASE
            """
        ).fetchall()
    return [dict(row) for row in rows]
