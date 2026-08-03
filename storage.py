"""Хранилище каталога на SQLite.

Хранит содержимое скачанных файлов и заранее посчитанные счётчики цифр,
чтобы обход можно было продолжить после перезапуска, а статистику
отдавать мгновенно.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time


class Storage:
    def __init__(self, path: str):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS files(
                    name          TEXT PRIMARY KEY,
                    content       TEXT NOT NULL,
                    counts        TEXT NOT NULL,   -- JSON: {"0": n, ..., "9": n}
                    length        INTEGER NOT NULL,
                    downloaded_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS meta(
                    key   TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    # -- meta ---------------------------------------------------------------
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
            return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._conn.commit()

    # -- files --------------------------------------------------------------
    def has_file(self, name: str) -> bool:
        with self._lock:
            return (
                self._conn.execute(
                    "SELECT 1 FROM files WHERE name = ?", (name,)
                ).fetchone()
                is not None
            )

    def save_file(self, name: str, content: str, counts: dict[str, int]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO files(name, content, counts, length, downloaded_at) "
                "VALUES(?, ?, ?, ?, ?)",
                (name, content, json.dumps(counts), len(content), time.time()),
            )
            self._conn.commit()

    def count_files(self) -> int:
        with self._lock:
            return self._conn.execute("SELECT COUNT(*) AS c FROM files").fetchone()["c"]

    def list_files(self) -> list[dict]:
        """Все файлы с их счётчиками (без тяжёлого поля content)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT name, length, counts FROM files ORDER BY name"
            ).fetchall()
        return [
            {"name": r["name"], "length": r["length"], "counts": json.loads(r["counts"])}
            for r in rows
        ]

    def get_files(self, names: list[str] | None) -> list[dict]:
        """Счётчики для указанных имён (или для всех, если names is None)."""
        with self._lock:
            if names is None:
                rows = self._conn.execute(
                    "SELECT name, counts FROM files ORDER BY name"
                ).fetchall()
            else:
                if not names:
                    return []
                placeholders = ",".join("?" * len(names))
                rows = self._conn.execute(
                    f"SELECT name, counts FROM files WHERE name IN ({placeholders}) "
                    "ORDER BY name",
                    names,
                ).fetchall()
        return [{"name": r["name"], "counts": json.loads(r["counts"])} for r in rows]