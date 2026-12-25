"""Picks the storage backend: Supabase when it is configured, local SQLite otherwise."""

from typing import Any

from . import db, supabase_db
from .config import get_settings


def __getattr__(name: str) -> Any:
    return getattr(supabase_db if get_settings().cloud else db, name)
