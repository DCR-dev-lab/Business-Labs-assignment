"""Sitemap XML parser and daily diff detector (add / update / remove)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from xml.etree import ElementTree as ET

import httpx

from app.config import settings


@dataclass(frozen=True)
class SitemapEntry:
    url: str
    lastmod: str | None = None


@dataclass
class SitemapDiff:
    added: list[SitemapEntry]
    updated: list[SitemapEntry]
    removed: list[str]


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Parse sitemap XML. Returns (child_sitemap_urls, page_entries)."""
    root = ET.fromstring(xml_text)
    root_name = _strip_ns(root.tag)

    child_sitemaps: list[str] = []
    entries: list[SitemapEntry] = []

    if root_name == "sitemapindex":
        for child in root:
            if _strip_ns(child.tag) != "sitemap":
                continue
            loc = None
            for elem in child:
                if _strip_ns(elem.tag) == "loc" and elem.text:
                    loc = elem.text.strip()
            if loc:
                child_sitemaps.append(loc)
    elif root_name == "urlset":
        for child in root:
            if _strip_ns(child.tag) != "url":
                continue
            loc = None
            lastmod = None
            for elem in child:
                name = _strip_ns(elem.tag)
                if name == "loc" and elem.text:
                    loc = elem.text.strip()
                elif name == "lastmod" and elem.text:
                    lastmod = elem.text.strip()
            if loc:
                entries.append(SitemapEntry(url=loc, lastmod=lastmod))

    return child_sitemaps, entries


async def fetch_sitemap_entries(
    client: httpx.AsyncClient,
    sitemap_url: str,
    article_only: bool = True,
) -> list[SitemapEntry]:
    """Fetch and recursively expand sitemap.xml into page entries."""
    to_visit = [sitemap_url]
    visited: set[str] = set()
    all_entries: list[SitemapEntry] = []

    while to_visit:
        current = to_visit.pop(0)
        if current in visited:
            continue
        visited.add(current)

        resp = await asyncio.wait_for(
            client.get(current, timeout=settings.http_timeout_seconds),
            timeout=settings.http_timeout_seconds + 5.0,
        )
        resp.raise_for_status()
        child_sitemaps, entries = parse_sitemap_xml(resp.text)
        to_visit.extend(child_sitemaps)
        all_entries.extend(entries)

    if article_only:
        article_entries = [e for e in all_entries if "/support/solutions/articles/" in e.url]
        if article_entries:
            return article_entries

    return all_entries


def compute_sitemap_diff(
    sitemap_entries: list[SitemapEntry],
    existing_articles: dict[str, dict[str, str | None]],
) -> SitemapDiff:
    """Compare current sitemap entries against active DB articles.

    `existing_articles` maps `url -> {"lastmod": ..., "status": ...}`.
    """
    sitemap_map = {e.url: e for e in sitemap_entries}
    added: list[SitemapEntry] = []
    updated: list[SitemapEntry] = []
    removed: list[str] = []

    for url, entry in sitemap_map.items():
        prev = existing_articles.get(url)
        if prev is None or prev.get("status") != "active":
            added.append(entry)
        elif entry.lastmod and prev.get("lastmod") and entry.lastmod != prev.get("lastmod"):
            updated.append(entry)

    for url, prev in existing_articles.items():
        if prev.get("status") == "active" and url not in sitemap_map:
            removed.append(url)

    return SitemapDiff(added=added, updated=updated, removed=removed)
