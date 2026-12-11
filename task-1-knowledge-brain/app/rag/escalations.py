"""Human-expert escalation ticket lifecycle and memory re-indexing."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from app.db import get_db, utc_now_iso
from app.rag.vector_store import VectorStore, get_vector_store
from app.schemas import EscalationItem, ResolveEscalationResponse


async def create_ticket(
    question: str,
    context: str | None = None,
    db_path: Path | None = None,
) -> str:
    """Create an open human-expert escalation ticket and return its ID."""
    ticket_id = f"esc_{uuid.uuid4().hex[:8]}"
    now = utc_now_iso()
    async with get_db(db_path) as db:
        await db.execute(
            """
            INSERT INTO escalations (ticket_id, question, context, status, created_at)
            VALUES (?, ?, ?, 'open', ?)
            """,
            (ticket_id, question, context, now),
        )
        await db.commit()
    return ticket_id


async def get_escalations(
    status: str | None = None,
    db_path: Path | None = None,
) -> list[EscalationItem]:
    sql = "SELECT * FROM escalations"
    params: tuple[object, ...] = ()
    if status:
        sql += " WHERE status = ?"
        params = (status,)
    sql += " ORDER BY created_at DESC"

    async with get_db(db_path) as db:
        cur = await db.execute(sql, params)
        rows = await cur.fetchall()

    return [
        EscalationItem(
            ticket_id=str(r["ticket_id"]),
            question=str(r["question"]),
            context=r["context"],
            status=str(r["status"]),
            expert_answer=r["expert_answer"],
            expert_name=r["expert_name"],
            created_at=str(r["created_at"]),
            resolved_at=r["resolved_at"],
        )
        for r in rows
    ]


async def resolve_ticket(
    *,
    ticket_id: str,
    answer: str,
    expert_name: str,
    db_path: Path | None = None,
    vector_store: VectorStore | None = None,
) -> ResolveEscalationResponse | None:
    """Mark an escalation resolved and immediately index the expert answer into memory."""
    now = utc_now_iso()
    async with get_db(db_path) as db:
        cur = await db.execute(
            "SELECT ticket_id, question FROM escalations WHERE ticket_id = ?",
            (ticket_id,),
        )
        row = await cur.fetchone()
        if row is None:
            return None

        question = str(row["question"])
        await db.execute(
            """
            UPDATE escalations
            SET status = 'resolved', expert_answer = ?, expert_name = ?, resolved_at = ?
            WHERE ticket_id = ?
            """,
            (answer, expert_name, now, ticket_id),
        )

        chunk_id = f"expert_{ticket_id}"
        mem_url = f"expert://escalations/{ticket_id}"
        mem_title = f"Verified Expert Answer: {question[:90]}"
        mem_content = f"Question: {question}\nVerified Answer ({expert_name}): {answer}"

        await db.execute("DELETE FROM chunks_fts WHERE chunk_id = ?", (chunk_id,))
        await db.execute("DELETE FROM article_chunks WHERE chunk_id = ?", (chunk_id,))

        await db.execute(
            """
            INSERT INTO article_chunks
                (chunk_id, article_url, title, category, folder, chunk_index, content, image_notes_json, source_type)
            VALUES (?, ?, ?, 'Expert Memory', 'Verified Resolutions', 0, ?, ?, 'expert_memory')
            """,
            (chunk_id, mem_url, mem_title, mem_content, json.dumps([])),
        )
        await db.execute(
            """
            INSERT INTO chunks_fts (chunk_id, title, category, folder, content, image_notes)
            VALUES (?, ?, 'Expert Memory', 'Verified Resolutions', ?, '')
            """,
            (chunk_id, mem_title, mem_content),
        )
        await db.commit()

    store = vector_store or get_vector_store()
    store.upsert_chunks(
        chunk_ids=[chunk_id],
        texts=[f"{mem_title}\n{mem_content}"],
        metadatas=[
            {
                "article_url": mem_url,
                "title": mem_title,
                "category": "Expert Memory",
                "folder": "Verified Resolutions",
                "source_type": "expert_memory",
            }
        ],
    )

    return ResolveEscalationResponse(
        ticket_id=ticket_id,
        status="resolved",
        indexed_into_memory=True,
    )
