"""Register a Temporal schedule for daily market runs (optional)."""

from __future__ import annotations

import argparse
import asyncio

from dotenv import load_dotenv

load_dotenv()

from linkedin_market_skills.config import get_settings, sync_llm_env_from_settings

sync_llm_env_from_settings()

from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
)
from temporalio.contrib.pydantic import pydantic_data_converter

from linkedin_market_skills.models import MarketWorkflowInput
from linkedin_market_skills.workflows.market_skills import MarketSkillsWorkflow


async def register_daily_schedule(schedule_id: str = "linkedin-market-daily") -> None:
    settings = get_settings()
    sync_llm_env_from_settings()

    client = await Client.connect(
        settings.temporal_host,
        namespace=settings.temporal_namespace,
        data_converter=pydantic_data_converter,
    )

    wf_input = MarketWorkflowInput(
        market_run_id=None,
        title_search=settings.daily_title_search,
        location_search=settings.daily_location_search,
        max_jobs=settings.daily_max_jobs,
        time_range=settings.daily_time_range,
        include_ai=settings.daily_include_ai,
    )

    await client.create_schedule(
        schedule_id,
        Schedule(
            action=ScheduleActionStartWorkflow(
                MarketSkillsWorkflow.run,
                wf_input,
                id=schedule_id,
                task_queue=settings.temporal_task_queue,
            ),
            spec=ScheduleSpec(cron_expressions=[settings.daily_market_cron]),
            policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
        ),
        trigger_immediately=False,
    )


def main() -> None:
    p = argparse.ArgumentParser(description="Register Temporal schedule for LinkedIn market skills")
    p.add_argument(
        "--schedule-id",
        default="linkedin-market-daily",
        help="Temporal schedule id (default: linkedin-market-daily)",
    )
    args = p.parse_args()
    asyncio.run(register_daily_schedule(args.schedule_id))
    get_settings.cache_clear()
    print(f"Schedule {args.schedule_id!r} created. Cron: {get_settings().daily_market_cron}")


if __name__ == "__main__":
    main()
