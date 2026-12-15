from __future__ import annotations

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    corpus_dir: Path = Path("./data/corpus")
    manifest_path: Path = Path("./data/manifest.json")
    db_path: Path = Path("./data/veltrix.db")
    index_dir: Path = Path("./data/index")

    app_today: str | None = None

    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    google_api_key: str | None = None

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    log_level: str = "INFO"
    max_corpus_tokens: int = 3000

    @property
    def today(self) -> date:
        if self.app_today:
            return datetime.strptime(self.app_today, "%Y-%m-%d").date()
        return date.today()


@lru_cache
def get_settings() -> Settings:
    return Settings()
