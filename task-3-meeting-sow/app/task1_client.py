"""HTTP client for calling Task 1 Knowledge Brain API (never copies Task 1 code)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.config import Settings, get_settings


class Task1Client:
    """Async HTTP client for Task 1 (/health, /api/v1/ask, /api/v1/search)."""

    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.base_url = self.settings.task1_api_url.rstrip("/")
        self._transport = transport

    async def _request_with_retry(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an HTTP request against Task 1 with bounded retries."""
        last_exc: Exception | None = None
        async with httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.settings.task1_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(self.settings.task1_max_retries + 1):
                try:
                    resp = await asyncio.wait_for(
                        client.request(method, path, json=json_body),
                        timeout=self.settings.task1_timeout_seconds,
                    )
                    resp.raise_for_status()
                    return resp.json()
                except (httpx.HTTPError, ValueError, asyncio.TimeoutError) as exc:
                    last_exc = exc
                    if attempt < self.settings.task1_max_retries:
                        await asyncio.sleep(0.4 * (2**attempt))
        raise RuntimeError(f"Task 1 API {method} {path} failed: {last_exc}") from last_exc

    async def health(self) -> dict[str, Any]:
        """Call Task 1 GET /health."""
        return await self._request_with_retry("GET", "/health")

    async def ask(
        self,
        question: str,
        context: str = "",
        top_k: int = 5,
    ) -> dict[str, Any]:
        """Call Task 1 POST /api/v1/ask."""
        return await self._request_with_retry(
            "POST",
            "/api/v1/ask",
            json_body={"question": question, "context": context, "top_k": top_k},
        )

    async def search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Call Task 1 POST /api/v1/search."""
        return await self._request_with_retry(
            "POST",
            "/api/v1/search",
            json_body={"query": query, "top_k": top_k},
        )
