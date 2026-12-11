"""Async-compatible SQLite + FTS5 persistence layer (backed by stdlib sqlite3)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator, Iterable

from app.config import settings


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class AsyncCursor:
    """Thin async wrapper around sqlite3.Cursor."""

    def __init__(self, cursor: sqlite3.Cursor) -> None:
        self._cursor = cursor

    async def fetchone(self) -> sqlite3.Row | None:
        return self._cursor.fetchone()

    async def fetchall(self) -> list[sqlite3.Row]:
        return self._cursor.fetchall()


class AsyncConnection:
    """Thin async wrapper around sqlite3.Connection (avoids aiosqlite 3.14 thread hangs)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> AsyncCursor:
        cur = self._conn.execute(sql, tuple(params))
        return AsyncCursor(cur)

    async def executescript(self, script: str) -> None:
        self._conn.executescript(script)

    async def commit(self) -> None:
        self._conn.commit()

    async def close(self) -> None:
        self._conn.close()


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS articles (
    url TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT '',
    content_md TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    lastmod TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS article_chunks (
    chunk_id TEXT PRIMARY KEY,
    article_url TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    folder TEXT NOT NULL DEFAULT '',
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    image_notes_json TEXT NOT NULL DEFAULT '[]',
    source_type TEXT NOT NULL DEFAULT 'article'
);

CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    title,
    category,
    folder,
    content,
    image_notes
);

CREATE TABLE IF NOT EXISTS article_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    article_url TEXT NOT NULL,
    image_url TEXT NOT NULL,
    local_path TEXT,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    UNIQUE(article_url, image_url)
);

CREATE TABLE IF NOT EXISTS crawl_state (
    url TEXT PRIMARY KEY,
    lastmod TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS escalations (
    ticket_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    context TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    expert_answer TEXT,
    expert_name TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS sync_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


async def init_db(db_path: Path | None = None) -> None:
    target = db_path or settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, check_same_thread=False)
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


@asynccontextmanager
async def get_db(db_path: Path | None = None) -> AsyncIterator[AsyncConnection]:
    target = db_path or settings.db_path
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = sqlite3.connect(target, check_same_thread=False)
    raw.row_factory = sqlite3.Row
    conn = AsyncConnection(raw)
    try:
        yield conn
    finally:
        await conn.close()


async def get_health_stats(db_path: Path | None = None) -> dict[str, object]:
    async with get_db(db_path) as db:
        cur = await db.execute("SELECT COUNT(*) FROM articles WHERE status = 'active'")
        row_a = await cur.fetchone()
        articles_indexed = int(row_a[0]) if row_a else 0

        cur = await db.execute("SELECT COUNT(*) FROM article_images WHERE status = 'indexed'")
        row_i = await cur.fetchone()
        images_indexed = int(row_i[0]) if row_i else 0

        cur = await db.execute("SELECT value FROM sync_metadata WHERE key = 'last_sync'")
        row = await cur.fetchone()
        last_sync = row[0] if row else None

    return {
        "status": "ok",
        "articles_indexed": articles_indexed,
        "images_indexed": images_indexed,
        "last_sync": last_sync,
    }


async def set_last_sync(timestamp: str | None = None, db_path: Path | None = None) -> str:
    ts = timestamp or utc_now_iso()
    async with get_db(db_path) as db:
        await db.execute(
            "INSERT INTO sync_metadata (key, value) VALUES ('last_sync', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (ts,),
        )
        await db.commit()
    return ts


async def upsert_article_and_chunks(
    *,
    url: str,
    title: str,
    category: str,
    folder: str,
    content_md: str,
    content_hash: str,
    lastmod: str | None,
    chunks: list[dict[str, object]],
    db_path: Path | None = None,
) -> list[str]:
    """Upsert an active article and replace its FTS5 + chunk rows. Returns old chunk_ids."""
    now = utc_now_iso()
    async with get_db(db_path) as db:
        await db.execute(
            """
            INSERT INTO articles (url, title, category, folder, content_md, content_hash, lastmod, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)
            ON CONFLICT(url) DO UPDATE SET
                title = excluded.title,
                category = excluded.category,
                folder = excluded.folder,
                content_md = excluded.content_md,
                content_hash = excluded.content_hash,
                lastmod = excluded.lastmod,
                status = 'active',
                updated_at = excluded.updated_at
            """,
            (url, title, category, folder, content_md, content_hash, lastmod, now),
        )

        cur = await db.execute("SELECT chunk_id FROM article_chunks WHERE article_url = ?", (url,))
        old_ids = [str(r[0]) for r in await cur.fetchall()]
        for cid in old_ids:
            await db.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (cid,))
        await db.execute("DELETE FROM article_chunks WHERE article_url = ?", (url,))

        for idx, ch in enumerate(chunks):
            cid = str(ch["chunk_id"])
            content = str(ch["content"])
            image_notes = list(ch.get("image_notes", []))
            notes_json = json.dumps(image_notes)
            notes_text = " ".join(image_notes)
            source_type = str(ch.get("source_type", "article"))

            await db.execute(
                """
                INSERT INTO article_chunks
                    (chunk_id, article_url, title, category, folder, chunk_index, content, image_notes_json, source_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, url, title, category, folder, idx, content, notes_json, source_type),
            )
            await db.execute(
                """
                INSERT INTO chunks_fts (chunk_id, title, category, folder, content, image_notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, title, category, folder, content, notes_text),
            )

        await db.commit()
    return old_ids


async def mark_article_removed(url: str, db_path: Path | None = None) -> list[str]:
    """Mark an article as removed and immediately delete its searchable chunks."""
    now = utc_now_iso()
    async with get_db(db_path) as db:
        await db.execute(
            "UPDATE articles SET status = 'removed', updated_at = ? WHERE url = ?",
            (now, url),
        )
        cur = await db.execute("SELECT chunk_id FROM article_chunks WHERE article_url = ?", (url,))
        old_ids = [str(r[0]) for r in await cur.fetchall()]
        for cid in old_ids:
            await db.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (cid,))
        await db.execute("DELETE FROM article_chunks WHERE article_url = ?", (url,))
        await db.execute("DELETE FROM crawl_state WHERE url = ?", (url,))
        await db.commit()
    return old_ids
