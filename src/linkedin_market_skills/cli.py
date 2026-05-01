"""Console entrypoints."""

from __future__ import annotations

import os

import uvicorn
from dotenv import load_dotenv

from linkedin_market_skills.config import get_settings


def run_api() -> None:
    load_dotenv()
    get_settings.cache_clear()
    s = get_settings()
    from linkedin_market_skills.config import sync_llm_env_from_settings

    sync_llm_env_from_settings()
    os.environ.setdefault("LLM_MODEL", s.llm_model)
    uvicorn.run(
        "linkedin_market_skills.api:app",
        host=os.getenv("API_HOST", "0.0.0.0"),
        port=int(os.getenv("API_PORT", "8000")),
        reload=False,
    )


def run_worker() -> None:
    from linkedin_market_skills.worker import main as worker_main

    worker_main()


def run_schedules() -> None:
    from linkedin_market_skills.schedules import main as schedules_main

    schedules_main()


def run_ui() -> None:
    load_dotenv()
    from linkedin_market_skills.ui_app import launch_ui

    launch_ui()
