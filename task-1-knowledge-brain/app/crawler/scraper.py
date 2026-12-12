"""Polite, rate-limited, resumable article & image scraper with daily diffing."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.crawler.sitemap import SitemapEntry, compute_sitemap_diff, fetch_sitemap_entries
from app.db import (
    get_db,
    init_db,
    mark_article_removed,
    set_last_sync,
    upsert_article_and_chunks,
    utc_now_iso,
)
from app.rag.vector_store import get_vector_store
from app.schemas import CrawlSyncResponse


@dataclass
class ParsedArticle:
    url: str
    title: str
    category: str
    folder: str
    content_md: str
    content_hash: str
    image_urls: list[str]


_SKIP_IMAGE_SUBSTRINGS = ("avatar", "logo", "favicon", "pixel", "spinner", "emoji", "icon")


def _clean_text(text: str) -> str:
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def parse_article_html(url: str, html: str) -> ParsedArticle:
    """Extract Category -> Folder -> Article title, clean text, and screenshot URLs."""
    soup = BeautifulSoup(html, "lxml")

    # Breadcrumbs: Home > Category > Folder
    category = ""
    folder = ""
    crumbs = soup.select(".breadcrumb a, nav.breadcrumb a, ol.breadcrumb a, .breadcrumbs a")
    crumb_texts = [c.get_text(" ", strip=True) for c in crumbs if c.get_text(strip=True)]
    # Drop leading "Home" / "Solutions" / "Knowledge Base"
    filtered = [
        c for c in crumb_texts if c.lower() not in {"home", "solutions", "support", "knowledge base"}
    ]
    if len(filtered) >= 1:
        category = filtered[0]
    if len(filtered) >= 2:
        folder = filtered[1]

    # Title
    h1 = soup.select_one("h1.heading, h1.article-title, article h1, main h1, h1")
    title = h1.get_text(" ", strip=True) if h1 else ""
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True)
    if not title:
        title = url.rsplit("/", 1)[-1]

    # Body container
    body = soup.select_one(
        "article.article-body, .article-body, #article-body, .article_body, article, main"
    )
    if body is None:
        body = soup.body or soup

    # Collect screenshot URLs before stripping tags
    image_urls: list[str] = []
    seen_imgs: set[str] = set()
    for img in body.find_all("img"):
        src = (img.get("src") or img.get("data-src") or "").strip()
        if not src or src.startswith("data:"):
            continue
        abs_url = urljoin(url, src)
        lower = abs_url.lower()
        if any(skip in lower for skip in _SKIP_IMAGE_SUBSTRINGS):
            continue
        if abs_url not in seen_imgs:
            seen_imgs.add(abs_url)
            image_urls.append(abs_url)

    for tag in body.select("script, style, nav, footer, .article-votes, .feedback"):
        tag.decompose()

    content_md = _clean_text(body.get_text("\n", strip=True))
    content_hash = hashlib.sha256(content_md.encode("utf-8")).hexdigest()

    return ParsedArticle(
        url=url,
        title=title,
        category=category,
        folder=folder,
        content_md=content_md,
        content_hash=content_hash,
        image_urls=image_urls,
    )


def chunk_text(text: str, max_chars: int = 900, overlap: int = 150) -> list[str]:
    """Split article text into overlapping chunks on paragraph boundaries."""
    if not text:
        return []
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= max_chars:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
            if len(para) <= max_chars:
                tail = current[-overlap:] if overlap and current else ""
                current = f"{tail}\n\n{para}".strip() if tail else para
            else:
                # Hard-split oversized paragraph
                start = 0
                while start < len(para):
                    end = start + max_chars
                    chunks.append(para[start:end])
                    start = max(end - overlap, start + 1)
                current = ""

    if current:
        chunks.append(current)
    return chunks


async def _fetch_with_retry(
    client: httpx.AsyncClient,
    url: str,
    semaphore: asyncio.Semaphore,
    max_attempts: int = 3,
) -> str:
    async with semaphore:
        for attempt in range(1, max_attempts + 1):
            await asyncio.sleep(settings.crawl_delay_seconds)
            try:
                resp = await asyncio.wait_for(
                    client.get(url, timeout=settings.http_timeout_seconds, follow_redirects=True),
                    timeout=settings.http_timeout_seconds + 5.0,
                )
                if resp.status_code in {429, 500, 502, 503, 504}:
                    retry_after = float(resp.headers.get("Retry-After", 2**attempt))
                    if attempt < max_attempts:
                        await asyncio.sleep(min(retry_after, 10.0))
                        continue
                resp.raise_for_status()
                return resp.text
            except (httpx.HTTPError, asyncio.TimeoutError):
                if attempt >= max_attempts:
                    raise
                await asyncio.sleep(1.5 * attempt)
    raise RuntimeError(f"Unreachable retry loop for {url}")


async def _load_existing_articles(db_path: Path | None = None) -> dict[str, dict[str, str | None]]:
    async with get_db(db_path) as db:
        cur = await db.execute("SELECT url, lastmod, status FROM articles")
        rows = await cur.fetchall()
    return {r["url"]: {"lastmod": r["lastmod"], "status": r["status"]} for r in rows}


async def _upsert_crawl_queue(entries: list[SitemapEntry], db_path: Path | None = None) -> None:
    now = utc_now_iso()
    async with get_db(db_path) as db:
        for entry in entries:
            await db.execute(
                """
                INSERT INTO crawl_state (url, lastmod, status, attempts, updated_at)
                VALUES (?, ?, 'pending', 0, ?)
                ON CONFLICT(url) DO UPDATE SET
                    lastmod = excluded.lastmod,
                    status = 'pending',
                    updated_at = excluded.updated_at
                """,
                (entry.url, entry.lastmod, now),
            )
        await db.commit()


async def _get_pending_queue(limit: int | None = None, db_path: Path | None = None) -> list[SitemapEntry]:
    sql = "SELECT url, lastmod FROM crawl_state WHERE status IN ('pending', 'failed') ORDER BY updated_at ASC"
    params: tuple[object, ...] = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    async with get_db(db_path) as db:
        cur = await db.execute(sql, params)
        rows = await cur.fetchall()
    return [SitemapEntry(url=r["url"], lastmod=r["lastmod"]) for r in rows]


async def _mark_crawl_status(
    url: str,
    status: str,
    error: str | None = None,
    db_path: Path | None = None,
) -> None:
    now = utc_now_iso()
    async with get_db(db_path) as db:
        await db.execute(
            """
            UPDATE crawl_state
            SET status = ?, attempts = attempts + 1, last_error = ?, updated_at = ?
            WHERE url = ?
            """,
            (status, error, now, url),
        )
        await db.commit()


async def run_sync_crawl(
    limit: int | None = None,
    analyze_images: bool = True,
    db_path: Path | None = None,
) -> CrawlSyncResponse:
    """Run sitemap diff, remove deleted articles, and resumable-crawl pending/updated ones."""
    await init_db(db_path)
    effective_limit = limit if limit is not None else settings.max_articles
    vector_store = get_vector_store()

    headers = {"User-Agent": "KnowledgeBrainBot/1.0 (+polite-rag-indexer)"}
    async with httpx.AsyncClient(headers=headers, timeout=settings.http_timeout_seconds) as client:
        sitemap_entries = await asyncio.wait_for(
            fetch_sitemap_entries(client, settings.sitemap_url, article_only=True),
            timeout=45.0,
        )
        existing = await _load_existing_articles(db_path)
        diff = compute_sitemap_diff(sitemap_entries, existing)

        # 1. Immediately purge removed articles
        for removed_url in diff.removed:
            old_chunk_ids = await mark_article_removed(removed_url, db_path=db_path)
            vector_store.delete_chunks(old_chunk_ids)

        # 2. Queue added + updated articles (preserving existing pending checkpoints)
        await _upsert_crawl_queue(diff.added + diff.updated, db_path=db_path)
        queue = await _get_pending_queue(limit=effective_limit, db_path=db_path)

        semaphore = asyncio.Semaphore(settings.crawl_concurrency)
        crawled = 0
        images_indexed = 0
        failed = 0

        async def process_entry(entry: SitemapEntry) -> None:
            nonlocal crawled, images_indexed, failed
            try:
                html = await _fetch_with_retry(client, entry.url, semaphore)
                parsed = parse_article_html(entry.url, html)

                image_notes: list[str] = []
                if analyze_images and parsed.image_urls:
                    from app.crawler.vision import index_article_images

                    image_notes = await index_article_images(
                        client=client,
                        article_url=parsed.url,
                        article_title=parsed.title,
                        article_excerpt=parsed.content_md[:600],
                        image_urls=parsed.image_urls,
                        db_path=db_path,
                    )
                    images_indexed += len(image_notes)

                raw_chunks = chunk_text(parsed.content_md) or [parsed.title]
                chunk_dicts: list[dict[str, object]] = []
                for idx, ch_text in enumerate(raw_chunks):
                    cid = hashlib.sha256(f"{parsed.url}:{idx}".encode("utf-8")).hexdigest()[:24]
                    chunk_dicts.append(
                        {
                            "chunk_id": cid,
                            "content": ch_text,
                            "image_notes": image_notes if idx == 0 else [],
                            "source_type": "article",
                        }
                    )

                old_ids = await upsert_article_and_chunks(
                    url=parsed.url,
                    title=parsed.title,
                    category=parsed.category,
                    folder=parsed.folder,
                    content_md=parsed.content_md,
                    content_hash=parsed.content_hash,
                    lastmod=entry.lastmod,
                    chunks=chunk_dicts,
                    db_path=db_path,
                )
                vector_store.delete_chunks(old_ids)
                vector_store.upsert_chunks(
                    chunk_ids=[str(c["chunk_id"]) for c in chunk_dicts],
                    texts=[
                        f"{parsed.title}\n{c['content']}\n{' '.join(c['image_notes'])}".strip()
                        for c in chunk_dicts
                    ],
                    metadatas=[
                        {
                            "article_url": parsed.url,
                            "title": parsed.title,
                            "category": parsed.category,
                            "folder": parsed.folder,
                            "source_type": "article",
                        }
                        for _ in chunk_dicts
                    ],
                )
                await _mark_crawl_status(entry.url, "done", db_path=db_path)
                crawled += 1
            except Exception as exc:
                await _mark_crawl_status(entry.url, "failed", error=str(exc)[:300], db_path=db_path)
                failed += 1

        await asyncio.gather(*(process_entry(entry) for entry in queue))

    await set_last_sync(db_path=db_path)
    return CrawlSyncResponse(
        added=len(diff.added),
        updated=len(diff.updated),
        removed=len(diff.removed),
        crawled=crawled,
        images_indexed=images_indexed,
        failed=failed,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Polite resumable Knowledge Brain crawler")
    parser.add_argument("--limit", type=int, default=None, help="Max articles to crawl this run")
    parser.add_argument("--no-images", action="store_true", help="Skip Claude Vision image indexing")
    args = parser.parse_args()
    result = asyncio.run(run_sync_crawl(limit=args.limit, analyze_images=not args.no_images))
    print(result.model_dump_json(indent=2))


if __name__ == "__main__":
    main()
