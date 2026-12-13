"""Application configuration loaded from environment variables."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_ENV = BASE_DIR.parent / ".env"


class Settings(BaseSettings):
    """Runtime settings for Task 1 Knowledge Brain."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_ENV) if ROOT_ENV.exists() else ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM Provider Strategy ($0 Google AI Studio + Claude-Ready Adapter)
    llm_provider: str = "gemini"  # "gemini" | "anthropic"
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    mock_llm: bool = False

    task1_port: int = 8001

    # Models & prompts (eval-justified: gemini-flash-lite-latest = 96% acc, 2.15s, $0)
    gemini_rag_model: str = "gemini-flash-lite-latest"
    gemini_vision_model: str = "gemini-flash-latest"
    anthropic_rag_model: str = "claude-sonnet-4-5"
    anthropic_vision_model: str = "claude-haiku-4-5"
    prompt_version: str = "v1"

    # Storage paths
    data_dir: Path = BASE_DIR / "data"
    db_path: Path = BASE_DIR / "data" / "knowledge_brain.db"
    chroma_dir: Path = BASE_DIR / "data" / "chroma"
    images_dir: Path = BASE_DIR / "data" / "images"

    # Crawler & timeout settings
    sitemap_url: str = "https://support.brilliantdirectories.com/support/sitemap.xml"
    crawl_concurrency: int = 3
    crawl_delay_seconds: float = 0.6
    max_articles: int | None = None
    http_timeout_seconds: float = 20.0
    llm_timeout_seconds: float = 30.0
    vision_timeout_seconds: float = 30.0

    # Retrieval & confidence thresholds
    confidence_score_threshold: float = 0.25

    def active_rag_model(self) -> str:
        if self.llm_provider.lower() == "anthropic":
            return self.anthropic_rag_model
        return self.gemini_rag_model

    def active_vision_model(self) -> str:
        if self.llm_provider.lower() == "anthropic":
            return self.anthropic_vision_model
        return self.gemini_vision_model

    def has_active_api_key(self) -> bool:
        if self.mock_llm:
            return True
        if self.llm_provider.lower() == "anthropic":
            return bool(self.anthropic_api_key)
        return bool(self.gemini_api_key)


settings = Settings()
