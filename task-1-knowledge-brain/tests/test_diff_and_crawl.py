"""Tests for sitemap parsing, daily diffing, HTML extraction, and immediate article removal."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.crawler.scraper import parse_article_html
from app.crawler.sitemap import SitemapEntry, compute_sitemap_diff, parse_sitemap_xml
from app.db import init_db, mark_article_removed, upsert_article_and_chunks
from app.rag.retriever import hybrid_search
from app.rag.vector_store import VectorStore


def test_parse_sitemap_index_and_urlset() -> None:
    index_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://support.brilliantdirectories.com/support/sitemap_1.xml</loc></sitemap>
    </sitemapindex>"""
    children, entries = parse_sitemap_xml(index_xml)
    assert children == ["https://support.brilliantdirectories.com/support/sitemap_1.xml"]
    assert entries == []

    urlset_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url>
        <loc>https://support.brilliantdirectories.com/support/solutions/articles/100</loc>
        <lastmod>2026-12-10</lastmod>
      </url>
    </urlset>"""
    children2, entries2 = parse_sitemap_xml(urlset_xml)
    assert children2 == []
    assert entries2 == [
        SitemapEntry(
            url="https://support.brilliantdirectories.com/support/solutions/articles/100",
            lastmod="2026-12-10",
        )
    ]


def test_compute_sitemap_diff() -> None:
    sitemap = [
        SitemapEntry(url="https://example.com/a", lastmod="2026-12-10"),  # unchanged
        SitemapEntry(url="https://example.com/b", lastmod="2026-12-11"),  # updated
        SitemapEntry(url="https://example.com/c", lastmod="2026-12-11"),  # added
    ]
    existing = {
        "https://example.com/a": {"lastmod": "2026-12-10", "status": "active"},
        "https://example.com/b": {"lastmod": "2026-12-01", "status": "active"},
        "https://example.com/d": {"lastmod": "2026-12-01", "status": "active"},  # removed
    }
    diff = compute_sitemap_diff(sitemap, existing)
    assert [e.url for e in diff.added] == ["https://example.com/c"]
    assert [e.url for e in diff.updated] == ["https://example.com/b"]
    assert diff.removed == ["https://example.com/d"]


def test_parse_article_html_hierarchy_and_images() -> None:
    html = """
    <html>
      <body>
        <div class="breadcrumb">
          <a href="/">Home</a>
          <a href="/cat">Search</a>
          <a href="/folder">Search Settings</a>
        </div>
        <article class="article-body">
          <h1>Location Search Radius Settings</h1>
          <p>Set Default Search Radius to 25 miles under General Settings.</p>
          <img src="/images/radius-dropdown.png" />
          <img src="/images/user-avatar.png" />
        </article>
      </body>
    </html>
    """
    parsed = parse_article_html(
        "https://support.brilliantdirectories.com/support/solutions/articles/55",
        html,
    )
    assert parsed.category == "Search"
    assert parsed.folder == "Search Settings"
    assert parsed.title == "Location Search Radius Settings"
    assert "Default Search Radius" in parsed.content_md
    assert parsed.image_urls == [
        "https://support.brilliantdirectories.com/images/radius-dropdown.png"
    ]


def test_removed_article_stops_appearing_immediately(tmp_path: Path) -> None:
    db_file = tmp_path / "diff.db"
    store = VectorStore(persist_dir=tmp_path / "chroma")
    url = "https://support.brilliantdirectories.com/support/solutions/articles/999"

    async def run() -> None:
        await init_db(db_file)
        await upsert_article_and_chunks(
            url=url,
            title="Legacy Deprecated Feature",
            category="General",
            folder="Legacy",
            content_md="Legacy deprecated feature instructions.",
            content_hash="h1",
            lastmod="2026-12-01",
            chunks=[{"chunk_id": "c_leg_1", "content": "Legacy deprecated feature instructions."}],
            db_path=db_file,
        )
        store.upsert_chunks(["c_leg_1"], ["Legacy deprecated feature instructions."], [{"url": url}])

        before = await hybrid_search("Legacy deprecated feature", db_path=db_file, vector_store=store)
        assert len(before) == 1

        old_ids = await mark_article_removed(url, db_path=db_file)
        store.delete_chunks(old_ids)

        after = await hybrid_search("Legacy deprecated feature", db_path=db_file, vector_store=store)
        assert after == []

    asyncio.run(run())
