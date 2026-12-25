"""Supabase helpers.

python -m app.cloud pair     print the connection code to paste into the phone app
python -m app.cloud import   copy the local SQLite library and its images to Supabase
"""

import sys
import uuid

from . import db, supabase_db
from .config import get_settings


def pairing_code() -> str:
    settings = get_settings()
    if not settings.supabase_anon_key:
        raise SystemExit("Set SUPABASE_ANON_KEY in .env first.")
    supabase_db.request("GET", f"/storage/v1/bucket/{supabase_db.BUCKET}")
    rows = supabase_db.request("GET", "/rest/v1/phone_access", params={"select": "phone_key"}).json()
    if not rows:
        raise SystemExit("No phone key found. Run supabase_schema.sql in the Supabase SQL Editor.")
    return f"reelbrainsave:{settings.supabase_url}|{settings.supabase_anon_key}|{rows[0]['phone_key']}"


def import_library() -> tuple[int, int]:
    """Images go up before the row, so a failed import can simply be run again."""
    db.init_db()
    with db.db() as conn:
        reels = [db._decode(row) for row in conn.execute("SELECT * FROM reels ORDER BY id")]
    copied = skipped = 0
    for reel in reels:
        if supabase_db.find_reel(reel["url"]):
            skipped += 1
            continue
        workdir = get_settings().data_dir / "media" / str(reel["id"])
        media_key = str(uuid.uuid4())
        images = [workdir / name for name in ["thumb.jpg", *reel["frames"]]]
        supabase_db.save_media(media_key, workdir, [path for path in images if path.is_file()])
        fields = {key: reel[key] for key in ("url", "created_at", *db.UPDATABLE_FIELDS)}
        if fields["status"] in db.ACTIVE_STATUSES:
            fields["status"] = "queued"
        supabase_db.insert_reel({**fields, "media_key": media_key})
        copied += 1
        print(f"  copied {reel['title'] or reel['url']}")
    return copied, skipped


def main() -> None:
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command not in ("pair", "import"):
        raise SystemExit(__doc__)
    if not get_settings().cloud:
        raise SystemExit("Set SUPABASE_URL and SUPABASE_SERVICE_KEY in .env first.")
    try:
        if command == "pair":
            print("Paste this into the phone app. It gives access to your library, so keep it private:\n")
            print(pairing_code())
        else:
            copied, skipped = import_library()
            print(f"Copied {copied}, already there {skipped}. Your local files were not changed.")
    except supabase_db.CloudError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
