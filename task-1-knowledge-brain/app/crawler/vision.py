"""Multimodal screenshot analyzer (Gemini Vision + Claude-ready) linked to parent articles."""

from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import httpx

from app.config import settings
from app.db import get_db
from app.llm import analyze_screenshot
from app.prompts import get_vision_prompt

_MEDIA_TYPES = {
    "image/png": "image/png",
    "image/jpeg": "image/jpeg",
    "image/jpg": "image/jpeg",
    "image/webp": "image/webp",
    "image/gif": "image/gif",
}


def _detect_media_type(content_type: str, url: str) -> str | None:
    ct = content_type.split(";", 1)[0].strip().lower()
    if ct in _MEDIA_TYPES:
        return _MEDIA_TYPES[ct]
    lower = url.lower().split("?", 1)[0]
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if lower.endswith(".webp"):
        return "image/webp"
    if lower.endswith(".gif"):
        return "image/gif"
    return None


async def _get_cached_description(
    article_url: str, image_url: str, db_path: Path | None = None
) -> str | None:
    async with get_db(db_path) as db:
        cur = await db.execute(
            "SELECT description, status FROM article_images WHERE article_url = ? AND image_url = ?",
            (article_url, image_url),
        )
        row = await cur.fetchone()
    if row and row["status"] == "indexed" and row["description"]:
        return str(row["description"])
    return None


async def _save_image_record(
    *,
    article_url: str,
    image_url: str,
    local_path: str | None,
    description: str,
    status: str,
    db_path: Path | None = None,
) -> None:
    async with get_db(db_path) as db:
        await db.execute(
            """
            INSERT INTO article_images (article_url, image_url, local_path, description, status)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(article_url, image_url) DO UPDATE SET
                local_path = excluded.local_path,
                description = excluded.description,
                status = excluded.status
            """,
            (article_url, image_url, local_path, description, status),
        )
        await db.commit()


async def index_article_images(
    *,
    client: httpx.AsyncClient,
    article_url: str,
    article_title: str,
    article_excerpt: str,
    image_urls: list[str],
    max_images_per_article: int = 5,
    db_path: Path | None = None,
) -> list[str]:
    """Download screenshots, analyze with Vision, and return indexed descriptions."""
    descriptions: list[str] = []
    if not image_urls:
        return descriptions

    has_key = settings.has_active_api_key()
    settings.images_dir.mkdir(parents=True, exist_ok=True)

    for img_url in image_urls[:max_images_per_article]:
        cached = await _get_cached_description(article_url, img_url, db_path=db_path)
        if cached:
            descriptions.append(cached)
            continue

        if not has_key:
            await _save_image_record(
                article_url=article_url,
                image_url=img_url,
                local_path=None,
                description="",
                status="failed",
                db_path=db_path,
            )
            continue

        try:
            resp = await asyncio.wait_for(
                client.get(img_url, timeout=settings.http_timeout_seconds, follow_redirects=True),
                timeout=settings.http_timeout_seconds + 5.0,
            )
            resp.raise_for_status()
            raw_bytes = resp.content
            if len(raw_bytes) < 1024:
                continue

            media_type = _detect_media_type(resp.headers.get("content-type", ""), img_url)
            if media_type is None:
                continue

            ext = media_type.split("/", 1)[1]
            fname = f"{hashlib.sha256(img_url.encode('utf-8')).hexdigest()[:16]}.{ext}"
            local_file = settings.images_dir / fname
            local_file.write_bytes(raw_bytes)

            user_prompt = (
                f"Article Title: {article_title}\n"
                f"Context: {article_excerpt}\n\n"
                "Describe the UI elements, settings, or steps visible in this screenshot."
            )
            desc = await asyncio.wait_for(
                analyze_screenshot(
                    image_bytes=raw_bytes,
                    media_type=media_type,
                    system_prompt=get_vision_prompt(settings.prompt_version),
                    user_prompt=user_prompt,
                ),
                timeout=settings.vision_timeout_seconds + 10.0,
            )
            if desc:
                await _save_image_record(
                    article_url=article_url,
                    image_url=img_url,
                    local_path=str(local_file),
                    description=desc,
                    status="indexed",
                    db_path=db_path,
                )
                descriptions.append(desc)
        except Exception:
            await _save_image_record(
                article_url=article_url,
                image_url=img_url,
                local_path=None,
                description="",
                status="failed",
                db_path=db_path,
            )

    return descriptions
