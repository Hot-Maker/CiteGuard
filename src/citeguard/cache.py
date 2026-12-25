"""Lightweight local SQLite cache to avoid redundant academic API calls."""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

DEFAULT_TTL_SECONDS = 7 * 24 * 3600  # 7 days


def default_cache_path() -> Path:
    """Return default per-user cache file path."""
    base = os.environ.get("CITEGUARD_CACHE_DIR")
    if base:
        root = Path(base)
    else:
        root = Path.home() / ".cache" / "citeguard"
    return root / "api_cache.db"


class LocalCache:
    """Thread-safe SQLite key-value JSON cache with TTL expiration."""

    def __init__(self, db_path: Optional[Path] = None, ttl_seconds: int = DEFAULT_TTL_SECONDS, enabled: bool = True):
        self.enabled = enabled
        self.ttl_seconds = ttl_seconds
        self.db_path = db_path or default_cache_path()
        if self.enabled:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS api_cache (
                    cache_key TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_api_cache_created_at ON api_cache(created_at)"
            )
        self.prune_expired()

    @staticmethod
    def _hash_key(namespace: str, query: str) -> str:
        raw = f"{namespace}::{query.strip().lower()}".encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def get(self, namespace: str, query: str) -> Optional[Any]:
        if not self.enabled:
            return None
        key = self._hash_key(namespace, query)
        now = time.time()
        try:
            with closing(self._connect()) as conn, conn:
                row = conn.execute(
                    "SELECT payload, created_at FROM api_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
                if not row:
                    return None
                payload, created_at = row
                if now - created_at > self.ttl_seconds:
                    conn.execute("DELETE FROM api_cache WHERE cache_key = ?", (key,))
                    return None
                return json.loads(payload)
        except (sqlite3.Error, json.JSONDecodeError):
            return None

    def set(self, namespace: str, query: str, value: Any) -> None:
        if not self.enabled:
            return
        key = self._hash_key(namespace, query)
        now = time.time()
        try:
            payload = json.dumps(value, ensure_ascii=False)
            with closing(self._connect()) as conn, conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO api_cache (cache_key, namespace, payload, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (key, namespace, payload, now),
                )
        except (sqlite3.Error, TypeError):
            return

    def prune_expired(self) -> int:
        if not self.enabled or not self.db_path.exists():
            return 0
        cutoff = time.time() - self.ttl_seconds
        try:
            with closing(self._connect()) as conn, conn:
                cur = conn.execute("DELETE FROM api_cache WHERE created_at < ?", (cutoff,))
                return cur.rowcount or 0
        except sqlite3.Error:
            return 0

    def stats(self) -> dict[str, Any]:
        info: dict[str, Any] = {
            "enabled": self.enabled,
            "db_path": str(self.db_path),
            "entries": 0,
            "expired": 0,
            "size_bytes": 0,
        }
        if not self.enabled or not self.db_path.exists():
            return info
        cutoff = time.time() - self.ttl_seconds
        try:
            info["size_bytes"] = self.db_path.stat().st_size
            with closing(self._connect()) as conn:
                row = conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0),
                        COALESCE(SUM(CASE WHEN created_at < ? THEN 1 ELSE 0 END), 0)
                    FROM api_cache
                    """,
                    (cutoff, cutoff),
                ).fetchone()
                if row:
                    info["entries"], info["expired"] = int(row[0]), int(row[1])
        except (sqlite3.Error, OSError):
            pass
        return info

    def clear(self) -> int:
        if not self.enabled or not self.db_path.exists():
            return 0
        with closing(self._connect()) as conn, conn:
            cur = conn.execute("DELETE FROM api_cache")
            return cur.rowcount or 0
