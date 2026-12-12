"""Unit and integration tests for Task 3 Meeting-to-SOW pipeline (MOCK_LLM=true)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agents import MeetingSOWPipeline, chunk_transcript
from app.config import Settings
from app.main import create_app
from app.task1_client import Task1Client


def _mock_task1_transport(fail: bool = False) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if fail:
            return httpx.Response(503, json={"detail": "Service unavailable"})
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={
                    "status": "ok",
                    "articles_indexed": 450,
                    "images_indexed": 320,
                    "last_sync": "2026-12-11T07:00:00Z",
                },
            )
        if request.url.path == "/api/v1/ask":
            return httpx.Response(
                200,
                json={
                    "answer": "Configure this in Admin > Finance > Payment Settings.",
                    "confident": True,
                    "sources": [
                        {
                            "title": "Setting Up Stripe Payment Gateway",
                            "url": "https://support.brilliantdirectories.com/article/stripe",
                            "category": "Payments",
                            "folder": "Payment Gateways",
                            "snippet": "Enable recurring billing in Payment Settings.",
                            "image_notes": ["Screenshot of Enable Recurring toggle"],
                        }
                    ],
                    "escalation_ticket_id": None,
                    "model_used": "gemini-4-hydrogen",
                    "cost_usd": 0.0,
                    "latency_ms": 120,
                },
            )
        if request.url.path == "/api/v1/search":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Location Search Radius Settings",
                            "url": "https://support.brilliantdirectories.com/article/radius",
                            "category": "Search",
                            "folder": "Search Settings",
                            "content": "Set default search radius to 25 miles.",
                            "image_descriptions": ["Default Search Radius dropdown"],
                            "score": 0.91,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def test_chunk_transcript_preserves_lines() -> None:
    lines = [f"Speaker {i}: Requirement detail line {i}." for i in range(120)]
    text = "\n".join(lines)
    chunks = chunk_transcript(text, max_chars=800, overlap_chars=100)
    assert len(chunks) > 2
    assert "Speaker 0:" in chunks[0]
    assert "Speaker 119:" in chunks[-1]


@pytest.mark.asyncio
async def test_pipeline_with_task1_connected(tmp_path: Path) -> None:
    settings = Settings(
        mock_llm=True,
        db_path=str(tmp_path / "test.db"),
        task1_max_retries=0,
    )
    task1 = Task1Client(settings=settings, transport=_mock_task1_transport(fail=False))
    pipeline = MeetingSOWPipeline(settings=settings, task1_client=task1)

    transcript = (
        "Client: We need Stripe recurring payments for monthly memberships, "
        "a 25-mile ZIP radius search, and an external HubSpot CRM two-way sync."
    )
    analysis, fit, sow, metrics = await pipeline.generate_sow(
        transcript=transcript,
        meeting_title="MedConnect Discovery",
        client_name="MedConnect",
    )

    assert analysis.client_name == "MedConnect"
    assert len(analysis.requirements) >= 3
    assert len(analysis.clarifying_questions) >= 2
    assert fit.task1_reachable is True
    assert fit.built_in_count >= 2
    assert fit.total_hours_saved > 0
    assert sow.total_hours == round(sum(t.estimated_hours for t in sow.developer_tasks), 1)
    assert sow.estimated_cost_usd == round(sow.total_hours * settings.hourly_rate_usd, 2)
    assert len(metrics) >= 3


@pytest.mark.asyncio
async def test_pipeline_graceful_fallback_when_task1_down(tmp_path: Path) -> None:
    settings = Settings(
        mock_llm=True,
        db_path=str(tmp_path / "test_down.db"),
        task1_max_retries=0,
    )
    task1 = Task1Client(settings=settings, transport=_mock_task1_transport(fail=True))
    pipeline = MeetingSOWPipeline(settings=settings, task1_client=task1)

    analysis, fit, sow, _ = await pipeline.generate_sow(
        transcript="Client: We need Stripe recurring memberships and CSV member import.",
        client_name="FallbackClient",
    )
    assert fit.task1_reachable is False
    assert len(fit.warnings) >= 1
    assert sow.total_hours > 0
    assert analysis.client_name == "FallbackClient"


def test_api_human_approval_gate_and_followup_change_order(tmp_path: Path) -> None:
    settings = Settings(
        mock_llm=True,
        db_path=str(tmp_path / "api_test.db"),
        task1_max_retries=0,
    )
    app = create_app(settings_override=settings)
    app.state.pipeline.task1 = Task1Client(
        settings=settings,
        transport=_mock_task1_transport(fail=False),
    )

    with TestClient(app) as client:
        # 1. Sample transcripts exist (>= 3)
        samples_resp = client.get("/api/v1/sample-transcripts")
        assert samples_resp.status_code == 200
        samples = samples_resp.json()["transcripts"]
        assert len(samples) >= 3

        # 2. Analyze meeting
        analyze_resp = client.post(
            "/api/v1/meetings/analyze",
            json={
                "transcript": samples[0]["content"],
                "meeting_title": "MedConnect Discovery",
                "client_name": "MedConnect",
                "model_tier": "primary",
            },
        )
        assert analyze_resp.status_code == 200
        proj = analyze_resp.json()
        pid = proj["id"]
        assert proj["status"] == "pending_review"

        # 3. Export MUST be blocked before human approval
        blocked_export = client.get(f"/api/v1/projects/{pid}/export")
        assert blocked_export.status_code == 403
        assert "Human Approval Gate" in blocked_export.json()["detail"]

        # 4. Human approves SOW
        review_resp = client.post(
            f"/api/v1/projects/{pid}/review",
            json={
                "decision": "approved",
                "reviewer_name": "Founder",
                "notes": "Looks solid, approved to send.",
            },
        )
        assert review_resp.status_code == 200
        assert review_resp.json()["status"] == "approved"

        # 5. Export succeeds after approval
        ok_export = client.get(f"/api/v1/projects/{pid}/export")
        assert ok_export.status_code == 200
        assert "MedConnect" in ok_export.text

        # 6. Follow-up meeting triggers Change-Order Diff Agent
        followup_resp = client.post(
            f"/api/v1/projects/{pid}/followup",
            json={
                "followup_transcript": samples[1]["content"],
                "followup_meeting_title": "MedConnect Follow-Up",
                "model_tier": "primary",
            },
        )
        assert followup_resp.status_code == 200
        updated = followup_resp.json()
        assert len(updated["change_orders"]) == 1
        co = updated["change_orders"][0]
        assert co["status"] == "pending_review"
        assert co["extra_quote_usd"] > 0
        assert any(i["change_type"] == "out_of_scope_extra" for i in co["items"])

        # 7. Approve Change Order
        co_review = client.post(
            f"/api/v1/projects/{pid}/change-orders/{co['id']}/review",
            json={"decision": "approved", "reviewer_name": "Founder", "notes": "Send CO"},
        )
        assert co_review.status_code == 200
        assert co_review.json()["change_orders"][0]["status"] == "approved"
