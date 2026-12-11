"""Hybrid search combining SQLite FTS5 (BM25) and ChromaDB/FastEmbed vector similarity."""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.db import get_db
from app.rag.vector_store import VectorStore, get_vector_store
from app.schemas import SearchResult


def _build_fts_query(query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", query)
    if not tokens:
        return ""
    # Use OR across tokens so natural language questions match relevant chunks
    return " OR ".join(f'"{t}"' for t in tokens[:12])


async def _fts_search(query: str, limit: int = 15, db_path: Path | None = None) -> list[tuple[str, float]]:
    fts_query = _build_fts_query(query)
    if not fts_query:
        return []
    async with get_db(db_path) as db:
        cur = await db.execute(
            """
            SELECT chunk_id, bm25(chunks_fts, 2.0, 1.5, 1.2, 1.0, 1.2) AS rank
            FROM chunks_fts
            WHERE chunks_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
            """,
            (fts_query, limit),
        )
        rows = await cur.fetchall()
    # SQLite bm25() is negative (more negative = better match)
    return [(str(r["chunk_id"]), float(-r["rank"])) for r in rows]


async def hybrid_search(
    query: str,
    top_k: int = 5,
    db_path: Path | None = None,
    vector_store: VectorStore | None = None,
) -> list[SearchResult]:
    """Run FTS5 + Vector search and fuse rankings via Reciprocal Rank Fusion (RRF)."""
    candidate_k = max(top_k * 3, 12)
    fts_hits = await _fts_search(query, limit=candidate_k, db_path=db_path)

    store = vector_store or get_vector_store()
    vec_hits = store.query(query, top_k=candidate_k)

    # Reciprocal Rank Fusion (k=60) + vector score boost
    rrf_k = 60.0
    scores: dict[str, float] = {}
    vec_scores: dict[str, float] = {cid: s for cid, s in vec_hits}

    for rank, (cid, _) in enumerate(fts_hits, start=1):
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)

    for rank, (cid, vscore) in enumerate(vec_hits, start=1):
        scores[cid] = scores.get(cid, 0.0) + (1.0 / (rrf_k + rank)) + (0.015 * vscore)

    if not scores:
        return []

    ranked_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)
    fts_set = {cid for cid, _ in fts_hits}

    placeholders = ",".join("?" for _ in ranked_ids[: candidate_k])
    async with get_db(db_path) as db:
        cur = await db.execute(
            f"""
            SELECT chunk_id, article_url, title, category, folder, content, image_notes_json
            FROM article_chunks
            WHERE chunk_id IN ({placeholders})
            """,
            ranked_ids[:candidate_k],
        )
        rows = await cur.fetchall()

    row_map = {str(r["chunk_id"]): r for r in rows}

    results: list[SearchResult] = []
    seen_urls: set[str] = set()
    for cid in ranked_ids:
        row = row_map.get(cid)
        if row is None:
            continue
        url = str(row["article_url"])
        if url in seen_urls:
            continue
        seen_urls.add(url)

        # Score in [0, 1] using vector similarity + FTS lexical match signal
        v_sim = vec_scores.get(cid, 0.0)
        fts_bonus = 0.25 if cid in fts_set else 0.0
        final_score = round(min(1.0, 0.85 * v_sim + fts_bonus), 4)

        image_notes = json.loads(str(row["image_notes_json"] or "[]"))
        results.append(
            SearchResult(
                title=str(row["title"]),
                url=url,
                category=str(row["category"]),
                folder=str(row["folder"]),
                content=str(row["content"]),
                image_descriptions=[str(n) for n in image_notes],
                score=final_score,
            )
        )
        if len(results) >= top_k:
            break

    return results
