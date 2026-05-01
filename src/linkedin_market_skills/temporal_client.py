"""Shared Temporal client factory."""

from __future__ import annotations

import os

from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter

from linkedin_market_skills.config import get_settings, sync_llm_env_from_settings

_client: Client | None = None


async def get_temporal_client() -> Client:
    global _client
    if _client is None:
        s = get_settings()
        sync_llm_env_from_settings()
        os.environ.setdefault("LLM_MODEL", s.llm_model)
        _client = await Client.connect(
            s.temporal_host,
            namespace=s.temporal_namespace,
            data_converter=pydantic_data_converter,
        )
    return _client


async def reset_temporal_client() -> None:
    """Test helper: clear cached client."""
    global _client
    _client = None
