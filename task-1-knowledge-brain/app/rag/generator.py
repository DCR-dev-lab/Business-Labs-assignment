"""Grounded RAG answer generator (Gemini + Claude-ready) with confidence gate, cost, and latency."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from app.config import settings
from app.llm import generate_json_answer
from app.prompts import get_rag_prompt
from app.rag.escalations import create_ticket
from app.rag.retriever import hybrid_search
from app.rag.vector_store import VectorStore
from app.schemas import AskResponse, AskSource, RagSynthesisOutput, SearchResult


def _extract_json(text: str) -> dict[str, object]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if brace:
            cleaned = brace.group(0)
    return json.loads(cleaned)


def _format_sources_for_prompt(results: list[SearchResult]) -> str:
    blocks: list[str] = []
    for idx, r in enumerate(results, start=1):
        notes = "\n".join(f"  - Screenshot note: {n}" for n in r.image_descriptions)
        block = (
            f"[Source {idx}]\n"
            f"Title: {r.title}\n"
            f"URL: {r.url}\n"
            f"Category: {r.category} > {r.folder}\n"
            f"Content:\n{r.content}\n"
        )
        if notes:
            block += f"Image Notes:\n{notes}\n"
        blocks.append(block)
    return "\n---\n".join(blocks)


def _to_ask_sources(results: list[SearchResult], cited_urls: list[str]) -> list[AskSource]:
    cited_set = set(cited_urls)
    selected = [r for r in results if r.url in cited_set] if cited_set else results[:3]
    return [
        AskSource(
            title=r.title,
            url=r.url,
            category=r.category,
            folder=r.folder,
            snippet=r.content[:280],
            image_notes=r.image_descriptions,
        )
        for r in selected
    ]


async def answer_question(
    *,
    question: str,
    context: str | None = None,
    top_k: int = 5,
    model_override: str | None = None,
    prompt_version: str | None = None,
    db_path: Path | None = None,
    vector_store: VectorStore | None = None,
) -> AskResponse:
    """Retrieve grounded context, synthesize answer with LLM, or escalate if ungrounded."""
    started = time.perf_counter()
    model = model_override or settings.active_rag_model()
    p_ver = prompt_version or settings.prompt_version

    search_query = f"{question} {context}".strip() if context else question
    results = await hybrid_search(
        query=search_query,
        top_k=top_k,
        db_path=db_path,
        vector_store=vector_store,
    )

    # Gate 1: No relevant knowledge found
    if not results or results[0].score < settings.confidence_score_threshold:
        ticket_id = await create_ticket(question=question, context=context, db_path=db_path)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return AskResponse(
            answer=(
                "I don't have a verified answer to that question in the Knowledge Brain yet. "
                f"I've created a human-expert escalation ticket ({ticket_id}) so a specialist can review it."
            ),
            confident=False,
            sources=[],
            escalation_ticket_id=ticket_id,
            model_used=model,
            cost_usd=0.0,
            latency_ms=latency_ms,
        )

    if not settings.has_active_api_key():
        ticket_id = await create_ticket(question=question, context=context, db_path=db_path)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return AskResponse(
            answer=(
                f"API key for provider '{settings.llm_provider}' is not configured, so I cannot verify an answer right now. "
                f"Escalation ticket {ticket_id} was created."
            ),
            confident=False,
            sources=_to_ask_sources(results, []),
            escalation_ticket_id=ticket_id,
            model_used=model,
            cost_usd=0.0,
            latency_ms=latency_ms,
        )

    sources_text = _format_sources_for_prompt(results)
    user_msg = (
        f"Question: {question}\n"
        + (f"Caller Context: {context}\n" if context else "")
        + f"\nKnowledge Base Sources:\n{sources_text}"
    )

    try:
        llm_res = await generate_json_answer(
            system_prompt=get_rag_prompt(p_ver),
            user_prompt=user_msg,
            model=model,
            max_tokens=900,
        )
    except Exception as exc:
        ticket_id = await create_ticket(question=question, context=context, db_path=db_path)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return AskResponse(
            answer=(
                f"The LLM service returned an error ({type(exc).__name__}), so I cannot verify an answer right now. "
                f"Escalation ticket {ticket_id} was created."
            ),
            confident=False,
            sources=_to_ask_sources(results, []),
            escalation_ticket_id=ticket_id,
            model_used=model,
            cost_usd=0.0,
            latency_ms=latency_ms,
        )

    latency_ms = int((time.perf_counter() - started) * 1000)
    try:
        parsed = RagSynthesisOutput.model_validate(_extract_json(llm_res.text))
    except Exception:
        parsed = RagSynthesisOutput(
            confident=False,
            answer=(
                "I couldn't verify a structured grounded answer from the retrieved sources. "
                "I've escalated this to a human expert."
            ),
            cited_urls=[],
        )

    if not parsed.confident:
        ticket_id = await create_ticket(question=question, context=context, db_path=db_path)
        return AskResponse(
            answer=parsed.answer,
            confident=False,
            sources=[],
            escalation_ticket_id=ticket_id,
            model_used=llm_res.model_used,
            cost_usd=llm_res.cost_usd,
            latency_ms=latency_ms,
        )

    return AskResponse(
        answer=parsed.answer,
        confident=True,
        sources=_to_ask_sources(results, parsed.cited_urls),
        escalation_ticket_id=None,
        model_used=llm_res.model_used,
        cost_usd=llm_res.cost_usd,
        latency_ms=latency_ms,
    )
