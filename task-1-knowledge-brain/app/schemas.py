"""Strict Pydantic schemas matching CONTRACTS.md and internal structured outputs."""

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Public HTTP API Schemas (CONTRACTS.md)
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: str = "ok"
    articles_indexed: int = 0
    images_indexed: int = 0
    last_sync: str | None = None


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1)
    context: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)


class AskSource(BaseModel):
    title: str
    url: str
    category: str
    folder: str
    snippet: str
    image_notes: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    answer: str
    confident: bool
    sources: list[AskSource] = Field(default_factory=list)
    escalation_ticket_id: str | None = None
    model_used: str
    cost_usd: float
    latency_ms: int


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchResult(BaseModel):
    title: str
    url: str
    category: str
    folder: str
    content: str
    image_descriptions: list[str] = Field(default_factory=list)
    score: float


class SearchResponse(BaseModel):
    results: list[SearchResult] = Field(default_factory=list)


class ResolveEscalationRequest(BaseModel):
    answer: str = Field(..., min_length=1)
    expert_name: str = Field(..., min_length=1)


class ResolveEscalationResponse(BaseModel):
    ticket_id: str
    status: str
    indexed_into_memory: bool


# ---------------------------------------------------------------------------
# UI / Admin Support Schemas
# ---------------------------------------------------------------------------


class EscalationItem(BaseModel):
    ticket_id: str
    question: str
    context: str | None = None
    status: str
    expert_answer: str | None = None
    expert_name: str | None = None
    created_at: str
    resolved_at: str | None = None


class CrawlSyncRequest(BaseModel):
    limit: int | None = Field(default=None, ge=1)
    analyze_images: bool = True


class CrawlSyncResponse(BaseModel):
    added: int
    updated: int
    removed: int
    crawled: int
    images_indexed: int
    failed: int


# ---------------------------------------------------------------------------
# Internal LLM Structured Outputs
# ---------------------------------------------------------------------------


class RagSynthesisOutput(BaseModel):
    """Structured output required from Claude when answering a question."""

    confident: bool
    answer: str
    cited_urls: list[str] = Field(default_factory=list)
    reasoning: str = ""
