"""Configuration for Task 3 Meeting-to-SOW service."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
TASK_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Application settings loaded from workspace .env and environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["gemini", "anthropic"] = "gemini"
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    mock_llm: bool = False

    # Model tiers: current Gemini 4 / 3.5 models (replacing legacy 2.5-* names)
    gemini_primary_model: str = "gemini-4-hydrogen"
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    anthropic_primary_model: str = "claude-sonnet-4-5"
    anthropic_fast_model: str = "claude-haiku-4-5"

    task3_port: int = 8003
    task1_api_url: str = "http://localhost:8001"

    hourly_rate_usd: float = 125.0
    max_concurrent_llm_calls: int = 3
    llm_max_retries: int = 3
    llm_call_timeout_seconds: float = 60.0
    task1_timeout_seconds: float = 15.0
    task1_max_retries: int = 2
    sqlite_timeout_seconds: float = 10.0

    db_path: str = str(TASK_DIR / "data" / "task3_sow.db")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
