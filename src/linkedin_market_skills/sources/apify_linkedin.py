"""Apify / Fantastic.jobs LinkedIn job search actor integration."""

from __future__ import annotations

from typing import Any

from apify_client import ApifyClient

from linkedin_market_skills.config import Settings
from linkedin_market_skills.models import FetchJobsActivityInput


def _run_input(params: FetchJobsActivityInput) -> dict[str, Any]:
    return {
        "titleSearch": [params.title_search],
        "locationSearch": [params.location_search],
        "maxItems": params.max_jobs,
        "timeRange": params.time_range,
        "includeAi": params.include_ai,
        "descriptionType": "text",
    }


def fetch_linkedin_jobs_via_apify(settings: Settings, params: FetchJobsActivityInput) -> list[dict[str, Any]]:
    if not settings.apify_api_token:
        raise ValueError("APIFY_API_TOKEN is not set")
    client = ApifyClient(settings.apify_api_token)
    run_input = _run_input(params)
    run = client.actor(settings.apify_actor_id).call(run_input=run_input)
    dataset_id = run.get("defaultDatasetId")
    if not dataset_id:
        return []
    items: list[dict[str, Any]] = []
    for item in client.dataset(dataset_id).iterate_items():
        items.append(item)
    return items


def map_apify_item_to_job_fields(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize Apify output into fields for `JobPosting`."""
    locs = item.get("locations_derived") or []
    remote = item.get("remote_derived")
    return {
        "linkedin_id": item.get("linkedin_id"),
        "title": item.get("title") or "Untitled",
        "organization": item.get("organization"),
        "url": item.get("url"),
        "description_text": item.get("description_text"),
        "source_payload": item,
        "ai_key_skills": item.get("ai_key_skills") or [],
        "date_posted": item.get("date_posted"),
        "seniority": item.get("seniority"),
        "remote_derived": remote,
        "ai_work_arrangement": item.get("ai_work_arrangement"),
        "ai_experience_level": item.get("ai_experience_level"),
        "ai_visa_sponsorship": item.get("ai_visa_sponsorship"),
        "locations_derived": locs,
    }
