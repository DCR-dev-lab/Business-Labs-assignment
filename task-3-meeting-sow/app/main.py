"""FastAPI application for Task 3: Meeting to Scope of Work (Port 8003)."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from app.agents import MeetingSOWPipeline
from app.config import TASK_DIR, Settings, get_settings
from app.db import ProjectStore, utc_now_iso
from app.prompts import PROMPT_VERSION
from app.schemas import (
    AnalyzeMeetingRequest,
    FollowUpChangeOrderRequest,
    ProjectRecord,
    ReviewDecisionRequest,
)

STATIC_DIR = TASK_DIR / "static"
TRANSCRIPTS_DIR = TASK_DIR / "data" / "transcripts"


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI app."""
    settings = settings_override or get_settings()
    store = ProjectStore(settings.db_path)
    pipeline = MeetingSOWPipeline(settings=settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        STATIC_DIR.mkdir(parents=True, exist_ok=True)
        TRANSCRIPTS_DIR.mkdir(parents=True, exist_ok=True)
        yield

    app = FastAPI(
        title="Task 3 — Meeting to Scope of Work",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.store = store
    app.state.pipeline = pipeline

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        index_path = STATIC_DIR / "index.html"
        if not index_path.exists():
            raise HTTPException(status_code=404, detail="UI not found")
        return FileResponse(index_path)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        task1_ok = False
        task1_info: dict[str, Any] = {}
        try:
            task1_info = await pipeline.task1.health()
            task1_ok = task1_info.get("status") == "ok"
        except Exception:  # noqa: BLE001
            task1_ok = False
        return {
            "status": "ok",
            "service": "task-3-meeting-sow",
            "port": settings.task3_port,
            "llm_provider": settings.llm_provider,
            "mock_llm": settings.mock_llm,
            "prompt_version": PROMPT_VERSION,
            "task1_api_url": settings.task1_api_url,
            "task1_reachable": task1_ok,
            "task1_articles_indexed": task1_info.get("articles_indexed", 0),
        }

    @app.get("/api/v1/sample-transcripts")
    async def list_sample_transcripts() -> dict[str, list[dict[str, str]]]:
        samples: list[dict[str, str]] = []
        if TRANSCRIPTS_DIR.exists():
            for path in sorted(TRANSCRIPTS_DIR.glob("*.txt")):
                samples.append(
                    {
                        "filename": path.name,
                        "title": path.stem.replace("_", " ").replace("-", " ").title(),
                        "content": path.read_text(encoding="utf-8"),
                    }
                )
        return {"transcripts": samples}

    @app.post("/api/v1/meetings/analyze", response_model=ProjectRecord)
    async def analyze_meeting(req: AnalyzeMeetingRequest) -> ProjectRecord:
        try:
            analysis, product_fit, sow, metrics = await pipeline.generate_sow(
                transcript=req.transcript,
                meeting_title=req.meeting_title,
                client_name=req.client_name,
                model_tier=req.model_tier,
                hourly_rate_usd=req.hourly_rate_usd,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Pipeline failed: {exc}") from exc

        now = utc_now_iso()
        record = ProjectRecord(
            id=f"proj_{uuid.uuid4().hex[:8]}",
            client_name=analysis.client_name,
            project_title=sow.project_title or analysis.meeting_title,
            status="pending_review",
            created_at=now,
            updated_at=now,
            transcript_text=req.transcript,
            analysis=analysis,
            product_fit=product_fit,
            sow=sow,
            change_orders=[],
            llm_metrics=metrics,
        )
        return store.save_project(record)

    @app.get("/api/v1/projects", response_model=list[ProjectRecord])
    async def list_projects() -> list[ProjectRecord]:
        return store.list_projects()

    @app.get("/api/v1/projects/{project_id}", response_model=ProjectRecord)
    async def get_project(project_id: str) -> ProjectRecord:
        record = store.get_project(project_id)
        if not record:
            raise HTTPException(status_code=404, detail="Project not found")
        return record

    @app.post("/api/v1/projects/{project_id}/review", response_model=ProjectRecord)
    async def review_project(project_id: str, req: ReviewDecisionRequest) -> ProjectRecord:
        updated = store.update_project_review(
            project_id=project_id,
            decision=req.decision,
            reviewer_name=req.reviewer_name,
            notes=req.notes,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Project not found")
        return updated

    @app.post("/api/v1/projects/{project_id}/followup", response_model=ProjectRecord)
    async def process_followup(
        project_id: str,
        req: FollowUpChangeOrderRequest,
    ) -> ProjectRecord:
        record = store.get_project(project_id)
        if not record:
            raise HTTPException(status_code=404, detail="Project not found")
        try:
            change_order, metrics = await pipeline.generate_change_order(
                base_sow=record.sow,
                followup_transcript=req.followup_transcript,
                followup_meeting_title=req.followup_meeting_title,
                model_tier=req.model_tier,
            )
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Change-order agent failed: {exc}") from exc

        record.llm_metrics.append(metrics)
        record.change_orders.append(change_order)
        return store.save_project(record)

    @app.post(
        "/api/v1/projects/{project_id}/change-orders/{change_order_id}/review",
        response_model=ProjectRecord,
    )
    async def review_change_order(
        project_id: str,
        change_order_id: str,
        req: ReviewDecisionRequest,
    ) -> ProjectRecord:
        updated = store.update_change_order_review(
            project_id=project_id,
            change_order_id=change_order_id,
            decision=req.decision,
            reviewer_name=req.reviewer_name,
            notes=req.notes,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Project or Change Order not found")
        return updated

    @app.get("/api/v1/projects/{project_id}/export", response_class=PlainTextResponse)
    async def export_approved_proposal(project_id: str) -> str:
        """Human Approval Gate: blocks export until SOW is explicitly approved."""
        record = store.get_project(project_id)
        if not record:
            raise HTTPException(status_code=404, detail="Project not found")
        if record.status != "approved":
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Human Approval Gate: SOW status is '{record.status}'. "
                    "A human reviewer must approve the SOW before it can be sent to the client."
                ),
            )
        return record.sow.client_proposal_markdown

    return app


app = create_app()
