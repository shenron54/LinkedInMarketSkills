"""Temporal worker process."""

from __future__ import annotations

import asyncio
import concurrent.futures

from dotenv import load_dotenv

load_dotenv()

from linkedin_market_skills.config import get_settings, sync_llm_env_from_settings

sync_llm_env_from_settings()

from pydantic_ai.durable_exec.temporal import PydanticAIPlugin
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Worker

from linkedin_market_skills.activities.market import (
    build_apply_context,
    create_market_run_activity,
    fetch_jobs_activity,
    get_extraction_batch,
    mark_run_status,
    persist_extraction_batch,
    record_temporal_workflow_id,
    save_apply_leads,
    save_market_report,
    upsert_job_postings,
)
from linkedin_market_skills.db import init_db
from linkedin_market_skills.workflows.market_skills import MarketSkillsWorkflow

ACTIVITIES = [
    create_market_run_activity,
    fetch_jobs_activity,
    upsert_job_postings,
    get_extraction_batch,
    persist_extraction_batch,
    build_apply_context,
    save_market_report,
    save_apply_leads,
    mark_run_status,
    record_temporal_workflow_id,
]


async def run_worker() -> None:
    settings = get_settings()
    sync_llm_env_from_settings()
    init_db()

    try:
        client = await Client.connect(
            settings.temporal_host,
            namespace=settings.temporal_namespace,
            data_converter=pydantic_data_converter,
        )
    except RuntimeError as e:
        err = str(e)
        if "Failed client connect" in err or "Connection refused" in err or "tcp connect error" in err:
            raise RuntimeError(
                f"Cannot reach Temporal at {settings.temporal_host!r} (namespace={settings.temporal_namespace!r}). "
                "Start the dev server in another terminal, then retry:\n"
                "  temporal server start-dev\n"
                "Or point TEMPORAL_HOST / TEMPORAL_NAMESPACE in .env at your real cluster."
            ) from e
        raise
    with concurrent.futures.ThreadPoolExecutor(max_workers=32) as pool:
        worker = Worker(
            client,
            task_queue=settings.temporal_task_queue,
            workflows=[MarketSkillsWorkflow],
            activities=ACTIVITIES,
            activity_executor=pool,
            plugins=[PydanticAIPlugin()],
        )
        await worker.run()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
