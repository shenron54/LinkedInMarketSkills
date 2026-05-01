"""Pytest configuration."""

from __future__ import annotations

import os


def pytest_configure() -> None:
    os.environ.setdefault("GEMINI_API_KEY", "fake-gemini-key-for-tests")
    os.environ.setdefault("LLM_MODEL", "google-gla:gemini-2.5-flash")
    os.environ.setdefault("DATABASE_URL", "sqlite:////tmp/pytest_linkedin_market_skills.db")
    from linkedin_market_skills.config import get_settings

    get_settings.cache_clear()
