"""Unified LLM & Vision provider adapter (Gemini free tier + Claude-ready + MOCK_LLM)."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass

from app.config import settings

_ANTHROPIC_PRICING_PER_M: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
}


@dataclass
class LLMResponse:
    text: str
    model_used: str
    input_tokens: int
    output_tokens: int
    cost_usd: float


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    if model.startswith("gemini-"):
        return 0.0  # Google AI Studio free tier ($0)
    in_price, out_price = _ANTHROPIC_PRICING_PER_M.get(model, (3.00, 15.00))
    return round((input_tokens * in_price + output_tokens * out_price) / 1_000_000.0, 6)


def _infer_provider(model: str) -> str:
    if model.startswith("claude-"):
        return "anthropic"
    if model.startswith("gemini-"):
        return "gemini"
    return settings.llm_provider.lower()


async def generate_json_answer(
    *,
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
    max_tokens: int = 900,
) -> LLMResponse:
    """Generate a structured JSON answer using Gemini, Anthropic, or MOCK_LLM."""
    chosen_model = model or settings.active_rag_model()

    if settings.mock_llm:
        q_line = user_prompt.split("\n", 1)[0].lower()
        sources_part = user_prompt.split("Knowledge Base Sources:", 1)[-1].lower()
        stop = {"brilliant", "directories", "would", "could", "should", "there", "about", "where", "which"}
        q_words = [w for w in q_line.replace("?", "").split() if len(w) > 4 and w not in stop]
        matched = any(w in sources_part for w in q_words)
        mock_payload = (
            {
                "confident": True,
                "answer": "Mocked verified answer based on retrieved Knowledge Brain sources.",
                "cited_urls": [],
                "reasoning": "MOCK_LLM=true (lexical overlap found)",
            }
            if matched
            else {
                "confident": False,
                "answer": "I don't have a verified answer to that question in the Knowledge Brain yet.",
                "cited_urls": [],
                "reasoning": "MOCK_LLM=true (no grounding overlap)",
            }
        )
        return LLMResponse(
            text=json.dumps(mock_payload),
            model_used=f"mock:{chosen_model}",
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        )

    provider = _infer_provider(chosen_model)
    if provider == "anthropic":
        import anthropic

        client = anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.llm_timeout_seconds,
        )
        msg = await asyncio.wait_for(
            client.messages.create(
                model=chosen_model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_prompt}],
            ),
            timeout=settings.llm_timeout_seconds + 5.0,
        )
        raw_text = "".join(
            block.text for block in msg.content if getattr(block, "type", "") == "text"
        ).strip()
        usage = getattr(msg, "usage", None)
        in_tok = int(getattr(usage, "input_tokens", 0) or 0)
        out_tok = int(getattr(usage, "output_tokens", 0) or 0)
        return LLMResponse(
            text=raw_text,
            model_used=chosen_model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_usd=estimate_cost_usd(chosen_model, in_tok, out_tok),
        )

    # Default: Google AI Studio (google-genai) with hard timeout & bounded backoff
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    last_exc: Exception | None = None
    for attempt in range(4):
        try:
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=chosen_model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.0,
                        max_output_tokens=max_tokens,
                        response_mime_type="application/json",
                    ),
                ),
                timeout=settings.llm_timeout_seconds,
            )
            usage = getattr(resp, "usage_metadata", None)
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            return LLMResponse(
                text=(resp.text or "").strip(),
                model_used=chosen_model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cost_usd=0.0,
            )
        except Exception as exc:
            last_exc = exc
            msg_lower = str(exc).lower()
            is_retryable = isinstance(exc, (asyncio.TimeoutError, OSError)) or any(
                tok in msg_lower for tok in ("429", "resource_exhausted", "503", "timeout", "temporarily")
            )
            if is_retryable and attempt < 3:
                await asyncio.sleep(2.0 * (2**attempt))
                continue
            raise
    assert last_exc is not None
    raise last_exc


async def analyze_screenshot(
    *,
    image_bytes: bytes,
    media_type: str,
    system_prompt: str,
    user_prompt: str,
    model: str | None = None,
) -> str:
    """Describe a screenshot using Gemini Vision, Claude Vision, or MOCK_LLM."""
    chosen_model = model or settings.active_vision_model()

    if settings.mock_llm:
        return "Mocked screenshot description of UI settings and navigation controls."

    provider = _infer_provider(chosen_model)
    if provider == "anthropic":
        import anthropic

        client = anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key,
            timeout=settings.vision_timeout_seconds,
        )
        b64 = base64.standard_b64encode(image_bytes).decode("ascii")
        msg = await asyncio.wait_for(
            client.messages.create(
                model=chosen_model,
                max_tokens=220,
                system=system_prompt,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "image",
                                "source": {"type": "base64", "media_type": media_type, "data": b64},
                            },
                            {"type": "text", "text": user_prompt},
                        ],
                    }
                ],
            ),
            timeout=settings.vision_timeout_seconds + 5.0,
        )
        return "".join(
            block.text for block in msg.content if getattr(block, "type", "") == "text"
        ).strip()

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    for attempt in range(4):
        try:
            resp = await asyncio.wait_for(
                client.aio.models.generate_content(
                    model=chosen_model,
                    contents=[
                        types.Part.from_bytes(data=image_bytes, mime_type=media_type),
                        user_prompt,
                    ],
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        temperature=0.1,
                        max_output_tokens=220,
                    ),
                ),
                timeout=settings.vision_timeout_seconds,
            )
            return (resp.text or "").strip()
        except Exception as exc:
            msg_lower = str(exc).lower()
            is_retryable = isinstance(exc, (asyncio.TimeoutError, OSError)) or any(
                tok in msg_lower for tok in ("429", "resource_exhausted", "503", "timeout", "temporarily")
            )
            if is_retryable and attempt < 3:
                await asyncio.sleep(2.0 * (2**attempt))
                continue
            raise
    return ""
