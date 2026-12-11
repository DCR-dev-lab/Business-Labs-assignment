"""Tests for escalation creation and expert-answer memory re-indexing."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.db import init_db
from app.rag.escalations import create_ticket, get_escalations, resolve_ticket
from app.rag.retriever import hybrid_search
from app.rag.vector_store import VectorStore


def test_escalation_resolve_feeds_back_into_memory(tmp_path: Path) -> None:
    db_file = tmp_path / "esc.db"
    store = VectorStore(persist_dir=tmp_path / "chroma")

    async def run() -> None:
        await init_db(db_file)
        tid = await create_ticket(
            question="How do I enable custom webhook retries for member signups?",
            context="Enterprise onboarding",
            db_path=db_file,
        )

        open_tickets = await get_escalations(status="open", db_path=db_file)
        assert len(open_tickets) == 1
        assert open_tickets[0].ticket_id == tid

        res = await resolve_ticket(
            ticket_id=tid,
            answer="Enable Webhook Retry Queue under Developer > Webhooks > Retry Settings.",
            expert_name="Senior Consultant",
            db_path=db_file,
            vector_store=store,
        )
        assert res is not None
        assert res.indexed_into_memory is True

        hits = await hybrid_search(
            "custom webhook retries member signups",
            top_k=3,
            db_path=db_file,
            vector_store=store,
        )
        assert len(hits) >= 1
        assert "Retry Settings" in hits[0].content

    asyncio.run(run())
