"""Contract tests verifying Task 1 endpoints against CONTRACTS.md."""

from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import settings
from app.db import init_db, upsert_article_and_chunks
from app.main import app
from app.rag.vector_store import VectorStore


def test_health_and_docs(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "test.db"
    chroma_dir = tmp_path / "chroma"
    monkeypatch.setattr(settings, "db_path", db_file)
    monkeypatch.setattr(settings, "chroma_dir", chroma_dir)

    with TestClient(app) as client:
        r_health = client.get("/health")
        assert r_health.status_code == 200
        data = r_health.json()
        assert data["status"] == "ok"
        assert "articles_indexed" in data
        assert "images_indexed" in data
        assert "last_sync" in data

        r_docs = client.get("/docs")
        assert r_docs.status_code == 200


def test_search_ask_escalation_and_resolve_contract(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "test.db"
    chroma_dir = tmp_path / "chroma"
    monkeypatch.setattr(settings, "db_path", db_file)
    monkeypatch.setattr(settings, "chroma_dir", chroma_dir)
    monkeypatch.setattr(settings, "mock_llm", True)

    store = VectorStore(persist_dir=chroma_dir)
    monkeypatch.setattr("app.rag.vector_store._default_store", store)

    async def seed() -> None:
        await init_db(db_file)
        await upsert_article_and_chunks(
            url="https://support.brilliantdirectories.com/support/solutions/articles/1",
            title="Setting Up Stripe Payment Gateway",
            category="Payments",
            folder="Payment Gateways",
            content_md="Navigate to Finance > Payment Settings and enable Stripe recurring payments.",
            content_hash="abc123",
            lastmod="2026-12-01",
            chunks=[
                {
                    "chunk_id": "chunk_stripe_1",
                    "content": "Navigate to Finance > Payment Settings and enable Stripe recurring payments.",
                    "image_notes": ["Screenshot shows the Enable Recurring toggle under Gateway Settings"],
                    "source_type": "article",
                }
            ],
            db_path=db_file,
        )
        store.upsert_chunks(
            chunk_ids=["chunk_stripe_1"],
            texts=["Setting Up Stripe Payment Gateway\nNavigate to Finance > Payment Settings"],
            metadatas=[{"article_url": "https://support.brilliantdirectories.com/support/solutions/articles/1"}],
        )

    asyncio.run(seed())

    with TestClient(app) as client:
        # 1. Search contract
        r_search = client.post("/api/v1/search", json={"query": "Stripe recurring payments", "top_k": 5})
        assert r_search.status_code == 200
        results = r_search.json()["results"]
        assert len(results) >= 1
        assert results[0]["title"] == "Setting Up Stripe Payment Gateway"
        assert results[0]["category"] == "Payments"
        assert results[0]["folder"] == "Payment Gateways"
        assert results[0]["image_descriptions"] == [
            "Screenshot shows the Enable Recurring toggle under Gateway Settings"
        ]

        # 2. Ungrounded / no-match Ask triggers escalation
        r_ask = client.post(
            "/api/v1/ask",
            json={"question": "Does Brilliant Directories have a quantum teleportation plugin?", "top_k": 5},
        )
        assert r_ask.status_code == 200
        ask_data = r_ask.json()
        assert ask_data["confident"] is False
        assert ask_data["escalation_ticket_id"] is not None
        ticket_id = ask_data["escalation_ticket_id"]

        # 3. Resolve escalation contract
        r_res = client.post(
            f"/api/v1/escalations/{ticket_id}/resolve",
            json={"answer": "No, quantum teleportation is not supported.", "expert_name": "Senior Consultant"},
        )
        assert r_res.status_code == 200
        res_data = r_res.json()
        assert res_data["ticket_id"] == ticket_id
        assert res_data["status"] == "resolved"
        assert res_data["indexed_into_memory"] is True
