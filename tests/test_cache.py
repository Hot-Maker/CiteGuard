"""Unit tests for LocalCache SQLite WAL mode, TTL expiration, pruning, and stats."""

import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from citeguard.cache import LocalCache


class TestLocalCache(unittest.TestCase):
    def test_wal_mode_set_get_stats_and_clear(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cache.db"
            cache = LocalCache(db_path=db, ttl_seconds=60)
            with closing(sqlite3.connect(str(db))) as conn:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")

            cache.set("ns", "Query A", {"ok": True})
            self.assertEqual(cache.get("ns", "  query a "), {"ok": True})

            st = cache.stats()
            self.assertTrue(st["enabled"])
            self.assertEqual(st["entries"], 1)
            self.assertEqual(st["expired"], 0)
            self.assertGreater(st["size_bytes"], 0)

            removed = cache.clear()
            self.assertEqual(removed, 1)
            self.assertIsNone(cache.get("ns", "Query A"))

    def test_ttl_expiration_and_prune(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cache.db"
            cache = LocalCache(db_path=db, ttl_seconds=10)
            cache.set("ns", "old", {"v": 1})
            cache.set("ns", "fresh", {"v": 2})

            old_key = LocalCache._hash_key("ns", "old")
            with closing(sqlite3.connect(str(db))) as conn, conn:
                conn.execute(
                    "UPDATE api_cache SET created_at = ? WHERE cache_key = ?",
                    (time.time() - 3600, old_key),
                )

            st = cache.stats()
            self.assertEqual(st["entries"], 1)
            self.assertEqual(st["expired"], 1)

            pruned = cache.prune_expired()
            self.assertEqual(pruned, 1)
            self.assertIsNone(cache.get("ns", "old"))
            self.assertEqual(cache.get("ns", "fresh"), {"v": 2})

    def test_corrupted_json_and_disabled_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cache.db"
            cache = LocalCache(db_path=db)
            cache.set("ns", "bad", {"a": 1})
            bad_key = LocalCache._hash_key("ns", "bad")
            with closing(sqlite3.connect(str(db))) as conn, conn:
                conn.execute(
                    "UPDATE api_cache SET payload = '{not-json' WHERE cache_key = ?",
                    (bad_key,),
                )
            self.assertIsNone(cache.get("ns", "bad"))

            disabled = LocalCache(db_path=Path(tmp) / "unused.db", enabled=False)
            disabled.set("ns", "k", {"x": 1})
            self.assertIsNone(disabled.get("ns", "k"))
            self.assertEqual(disabled.clear(), 0)
            self.assertEqual(disabled.prune_expired(), 0)
            self.assertFalse(disabled.stats()["enabled"])


if __name__ == "__main__":
    unittest.main()
