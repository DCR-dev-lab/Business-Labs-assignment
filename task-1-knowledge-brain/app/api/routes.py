"""FastAPI route definitions for Task 1 Knowledge Brain."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.schemas import (
    AskRequest,
    AskResponse,
    CrawlSyncRequest,
    CrawlSyncResponse,
    EscalationItem,
    ResolveEscalationRequest,
    ResolveEscalationResponse,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(prefix="/api/v1", tags=["knowledge-brain"])


@router.post("/ask", response_model=AskResponse)
async def ask_question(payload: AskRequest) -> AskResponse:
    from app.rag.generator import answer_question

    return await answer_question(
        question=payload.question,
        context=payload.context,
        top_k=payload.top_k,
    )


@router.post("/search", response_model=SearchResponse)
async def search_knowledge(payload: SearchRequest) -> SearchResponse:
    from app.rag.retriever import hybrid_search

    results = await hybrid_search(query=payload.query, top_k=payload.top_k)
    return SearchResponse(results=results)


@router.post("/escalations/{ticket_id}/resolve", response_model=ResolveEscalationResponse)
async def resolve_escalation(ticket_id: str, payload: ResolveEscalationRequest) -> ResolveEscalationResponse:
    from app.rag.escalations import resolve_ticket

    result = await resolve_ticket(
        ticket_id=ticket_id,
        answer=payload.answer,
        expert_name=payload.expert_name,
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"Escalation ticket '{ticket_id}' not found")
    return result


@router.get("/escalations", response_model=list[EscalationItem])
async def list_escalations(status: str | None = None) -> list[EscalationItem]:
    from app.rag.escalations import get_escalations

    return await get_escalations(status=status)


@router.post("/crawl/sync", response_model=CrawlSyncResponse)
async def trigger_crawl_sync(payload: CrawlSyncRequest | None = None) -> CrawlSyncResponse:
    from app.crawler.scraper import run_sync_crawl

    req = payload or CrawlSyncRequest()
    return await run_sync_crawl(limit=req.limit, analyze_images=req.analyze_images)
