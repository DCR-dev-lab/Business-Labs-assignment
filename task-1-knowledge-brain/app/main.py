"""FastAPI application entrypoint for Task 1: The Knowledge Brain."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router as api_router
from app.config import settings
from app.db import get_health_stats, init_db
from app.schemas import HealthResponse

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.images_dir.mkdir(parents=True, exist_ok=True)
    await init_db()
    yield


app = FastAPI(
    title="Task 1 — The Knowledge Brain",
    description="Grounded RAG, multimodal screenshot indexing, and human-expert escalation API.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(api_router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health", response_model=HealthResponse, tags=["health"])
async def health_check() -> HealthResponse:
    stats = await get_health_stats()
    return HealthResponse(**stats)


@app.get("/", include_in_schema=False)
async def serve_ui() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    return FileResponse(index_file)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.task1_port, reload=True)
