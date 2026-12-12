"""LLM provider adapter supporting Gemini (google-genai), Anthropic, and MOCK_LLM."""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Literal, Type, TypeVar

from pydantic import BaseModel

from app.config import Settings, get_settings
from app.prompts import PROMPT_VERSION
from app.schemas import LLMMetrics

T = TypeVar("T", bound=BaseModel)

# Approximate USD per 1M tokens (Gemini free tier = $0 actual; tracked for tier comparison)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-4-hydrogen": (0.30, 1.20),
    "gemini-3.5-flash-lite": (0.075, 0.30),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate token cost in USD for model comparison/evals."""
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.30, 1.20))
    return round((input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate, 6)


def _extract_json_text(raw: str) -> str:
    """Extract raw JSON object from a response that may include markdown fences."""
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
    if fence_match:
        return fence_match.group(1).strip()
    return cleaned


class LLMClient:
    """Unified async structured-output LLM client with bounded concurrency and retries."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._semaphore = asyncio.Semaphore(self.settings.max_concurrent_llm_calls)

    def resolve_model(self, model_tier: Literal["primary", "fast"] = "primary") -> str:
        """Resolve model name from provider and tier."""
        if self.settings.llm_provider == "anthropic":
            return (
                self.settings.anthropic_primary_model
                if model_tier == "primary"
                else self.settings.anthropic_fast_model
            )
        return (
            self.settings.gemini_primary_model
            if model_tier == "primary"
            else self.settings.gemini_fast_model
        )

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[T],
        model_tier: Literal["primary", "fast"] = "primary",
        mock_factory: Any = None,
    ) -> tuple[T, LLMMetrics]:
        """Call the configured LLM provider and validate output against `response_schema`."""
        model = self.resolve_model(model_tier)
        start = time.perf_counter()

        if self.settings.mock_llm:
            if mock_factory is None:
                raise ValueError("MOCK_LLM=true requires mock_factory for deterministic tests")
            result = mock_factory(model)
            latency_ms = max(1, int((time.perf_counter() - start) * 1000))
            in_tok = max(50, len(user_prompt) // 4)
            out_tok = max(50, len(result.model_dump_json()) // 4)
            metrics = LLMMetrics(
                provider="mock",
                model_used=model,
                prompt_version=PROMPT_VERSION,
                input_tokens=in_tok,
                output_tokens=out_tok,
                estimated_cost_usd=estimate_cost_usd(model, in_tok, out_tok),
                latency_ms=latency_ms,
            )
            return result, metrics

        async with self._semaphore:
            last_error: Exception | None = None
            for attempt in range(self.settings.llm_max_retries + 1):
                try:
                    coro = (
                        self._call_anthropic(
                            model=model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            response_schema=response_schema,
                        )
                        if self.settings.llm_provider == "anthropic"
                        else self._call_gemini(
                            model=model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            response_schema=response_schema,
                        )
                    )
                    parsed, in_tok, out_tok = await asyncio.wait_for(
                        coro,
                        timeout=self.settings.llm_call_timeout_seconds,
                    )
                    latency_ms = max(1, int((time.perf_counter() - start) * 1000))
                    metrics = LLMMetrics(
                        provider=self.settings.llm_provider,
                        model_used=model,
                        prompt_version=PROMPT_VERSION,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        estimated_cost_usd=estimate_cost_usd(model, in_tok, out_tok),
                        latency_ms=latency_ms,
                    )
                    return parsed, metrics
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    if attempt < self.settings.llm_max_retries:
                        await asyncio.sleep(min(8.0, 0.75 * (2**attempt)))
            raise RuntimeError(
                f"LLM call failed after {self.settings.llm_max_retries + 1} attempts: {last_error}"
            ) from last_error

    async def _call_gemini(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[T],
    ) -> tuple[T, int, int]:
        """Call Google Gemini API via google-genai Interactions API with JSON schema."""
        if not self.settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured. Set it in .env or enable MOCK_LLM=true.")
        from google import genai

        client = genai.Client(api_key=self.settings.gemini_api_key)
        interaction = await client.aio.interactions.create(
            model=model,
            system_instruction=system_prompt,
            input=user_prompt,
            store=False,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": response_schema.model_json_schema(),
            },
        )
        raw_text = interaction.output_text or ""
        parsed = response_schema.model_validate_json(_extract_json_text(raw_text))

        usage = getattr(interaction, "usage", None)
        in_tok = int(getattr(usage, "total_input_tokens", 0) or len(user_prompt) // 4)
        out_tok = int(getattr(usage, "total_output_tokens", 0) or len(raw_text) // 4)
        return parsed, in_tok, out_tok

    async def _call_anthropic(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        response_schema: Type[T],
    ) -> tuple[T, int, int]:
        """Claude-ready adapter using AsyncAnthropic."""
        if not self.settings.anthropic_api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not configured.")
        from anthropic import AsyncAnthropic

        client = AsyncAnthropic(api_key=self.settings.anthropic_api_key)
        schema_json = json.dumps(response_schema.model_json_schema(), indent=2)
        augmented_prompt = (
            f"{user_prompt}\n\n"
            f"Return ONLY valid JSON matching this JSON Schema:\n{schema_json}"
        )
        msg = await client.messages.create(
            model=model,
            max_tokens=4096,
            system=system_prompt,
            messages=[{"role": "user", "content": augmented_prompt}],
        )
        text_parts = [block.text for block in msg.content if getattr(block, "type", "") == "text"]
        raw_text = "\n".join(text_parts)
        parsed = response_schema.model_validate_json(_extract_json_text(raw_text))
        in_tok = int(getattr(msg.usage, "input_tokens", 0) or len(user_prompt) // 4)
        out_tok = int(getattr(msg.usage, "output_tokens", 0) or len(raw_text) // 4)
        return parsed, in_tok, out_tok
