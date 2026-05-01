"""Application settings (env-driven)."""

from __future__ import annotations

import os
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "sqlite:///./linkedin_market_skills.db"

    apify_api_token: str = ""
    apify_actor_id: str = "fantastic-jobs/advanced-linkedin-job-search-api"

    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "linkedin-market-skills"

    # Google AI Studio / Gemini (pydantic-ai `google-gla` provider reads GEMINI_API_KEY from the environment)
    gemini_api_key: str = ""
    llm_model: str = "google-gla:gemini-2.5-flash"

    # Defaults for scheduled daily digest (optional)
    daily_title_search: str = "AI Engineer"
    daily_location_search: str = "Hong Kong"
    daily_max_jobs: int = 100
    daily_time_range: str = "24h"  # Apify timeRange for scheduled runs
    daily_include_ai: bool = True
    daily_market_cron: str = "0 8 * * *"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def sync_llm_env_from_settings() -> None:
    """Copy LLM-related settings into os.environ so pydantic-ai picks them up before agent modules import."""
    s = get_settings()
    os.environ.setdefault("LLM_MODEL", s.llm_model)
    if s.gemini_api_key:
        # Only set GEMINI_API_KEY. Setting GOOGLE_API_KEY too triggers google-genai warnings when both exist.
        os.environ.setdefault("GEMINI_API_KEY", s.gemini_api_key)
