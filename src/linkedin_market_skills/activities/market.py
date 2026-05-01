"""Side-effecting Temporal activities (DB, Apify)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlmodel import Session, delete, select
from temporalio import activity
from temporalio.exceptions import ApplicationError

from linkedin_market_skills.config import get_settings
from linkedin_market_skills.db import ApplyLead, JobPosting, MarketReport, MarketRun, get_engine
from linkedin_market_skills.models import (
    ApplyJobSnapshot,
    BatchSkillExtraction,
    CreateMarketRunParams,
    FetchJobsActivityInput,
    JobExcerpt,
    ExtractionBatch,
)
from linkedin_market_skills.sources.apify_linkedin import fetch_linkedin_jobs_via_apify, map_apify_item_to_job_fields


@activity.defn
def create_market_run_activity(params: CreateMarketRunParams) -> str:
    with Session(get_engine()) as session:
        mr = MarketRun(
            title_search=params.title_search,
            location_search=params.location_search,
            max_jobs=params.max_jobs,
            time_range=params.time_range,
            include_ai=params.include_ai,
            status="pending",
        )
        session.add(mr)
        session.commit()
        session.refresh(mr)
        return str(mr.id)


def _parse_dt(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


@activity.defn
def fetch_jobs_activity(params: FetchJobsActivityInput) -> list[dict[str, Any]]:
    settings = get_settings()
    try:
        return fetch_linkedin_jobs_via_apify(settings, params)
    except ValueError as e:
        raise ApplicationError(str(e), type="ConfigError", non_retryable=True) from e
    except Exception as e:
        err = str(e)
        non_retryable = "Input is not valid" in err
        raise ApplicationError(err, type="FetchError", non_retryable=non_retryable) from e


@activity.defn
def upsert_job_postings(market_run_id: str, raw_items: list[dict[str, Any]]) -> int:
    run_uuid = UUID(market_run_id)
    count = 0
    with Session(get_engine()) as session:
        existing_rows = session.exec(select(JobPosting).where(JobPosting.market_run_id == run_uuid)).all()
        seen: set[tuple[str | None, str | None, str]] = set()
        for j in existing_rows:
            seen.add((j.linkedin_id, j.url, j.title))

        for item in raw_items:
            fields = map_apify_item_to_job_fields(item)
            lid = fields.get("linkedin_id")
            url = fields.get("url")
            title = fields["title"]
            key = (lid, url, title)
            if key in seen:
                continue
            seen.add(key)

            jp = JobPosting(
                market_run_id=run_uuid,
                linkedin_id=lid,
                title=fields["title"],
                organization=fields.get("organization"),
                url=url,
                description_text=fields.get("description_text"),
                source_payload=fields.get("source_payload"),
                ai_key_skills=fields.get("ai_key_skills") or [],
                date_posted=_parse_dt(fields.get("date_posted")),
                seniority=fields.get("seniority"),
                remote_derived=fields.get("remote_derived"),
                ai_work_arrangement=fields.get("ai_work_arrangement"),
                ai_experience_level=fields.get("ai_experience_level"),
                ai_visa_sponsorship=fields.get("ai_visa_sponsorship"),
            )
            session.add(jp)
            count += 1
        session.commit()
    return count


@activity.defn
def get_extraction_batch(market_run_id: str, offset: int, batch_size: int) -> ExtractionBatch:
    run_uuid = UUID(market_run_id)
    with Session(get_engine()) as session:
        rows = session.exec(
            select(JobPosting)
            .where(JobPosting.market_run_id == run_uuid)
            .order_by(JobPosting.created_at)  # type: ignore[arg-type]
            .offset(offset)
            .limit(batch_size)
        ).all()

    jobs: list[JobExcerpt] = []
    for jp in rows:
        text = jp.description_text or ""
        excerpt = text[:4000]
        hint = jp.ai_key_skills or []
        jobs.append(
            JobExcerpt(
                job_id=str(jp.id),
                title=jp.title,
                organization=jp.organization,
                excerpt=excerpt,
                ai_key_skills=list(hint) if hint else [],
            )
        )
    return ExtractionBatch(market_run_id=market_run_id, jobs=jobs)


@activity.defn
def persist_extraction_batch(market_run_id: str, payload: dict[str, Any]) -> None:
    _ = UUID(market_run_id)
    data = BatchSkillExtraction.model_validate(payload)
    with Session(get_engine()) as session:
        for row in data.jobs:
            jp = session.get(JobPosting, UUID(row.job_id))
            if not jp:
                continue
            jp.extracted_skills = row.skills
            session.add(jp)
        session.commit()


@activity.defn
def build_apply_context(market_run_id: str) -> str:
    run_uuid = UUID(market_run_id)
    with Session(get_engine()) as session:
        rows = session.exec(
            select(JobPosting).where(JobPosting.market_run_id == run_uuid).order_by(JobPosting.created_at)
        ).all()
    snaps: list[dict[str, Any]] = []
    for jp in rows:
        snaps.append(
            ApplyJobSnapshot(
                job_posting_id=str(jp.id),
                title=jp.title,
                organization=jp.organization,
                url=jp.url,
                date_posted=jp.date_posted.isoformat() if jp.date_posted else None,
                seniority=jp.seniority,
                remote_derived=jp.remote_derived,
                ai_work_arrangement=jp.ai_work_arrangement,
                ai_experience_level=jp.ai_experience_level,
                ai_visa_sponsorship=jp.ai_visa_sponsorship,
                extracted_skills=jp.extracted_skills or [],
                ai_key_skills=jp.ai_key_skills or [],
            ).model_dump()
        )
    return json.dumps(snaps, ensure_ascii=False)


@activity.defn
def save_market_report(market_run_id: str, report: dict[str, Any]) -> str:
    run_uuid = UUID(market_run_id)
    with Session(get_engine()) as session:
        mr = MarketReport(market_run_id=run_uuid, report_json=report)
        session.add(mr)
        session.commit()
        session.refresh(mr)
        return str(mr.id)


@activity.defn
def save_apply_leads(market_run_id: str, payload: dict[str, Any]) -> int:
    from linkedin_market_skills.models import ApplyListResult

    run_uuid = UUID(market_run_id)
    data = ApplyListResult.model_validate(payload)
    with Session(get_engine()) as session:
        session.exec(delete(ApplyLead).where(ApplyLead.market_run_id == run_uuid))
        for idx, lead in enumerate(data.leads):
            al = ApplyLead(
                market_run_id=run_uuid,
                job_posting_id=UUID(lead.job_posting_id),
                rank=idx + 1,
                score=lead.score,
                rationale=lead.rationale,
            )
            session.add(al)
        session.commit()
    return len(data.leads)


@activity.defn
def record_temporal_workflow_id(market_run_id: str, temporal_workflow_id: str) -> None:
    run_uuid = UUID(market_run_id)
    with Session(get_engine()) as session:
        mr = session.get(MarketRun, run_uuid)
        if not mr:
            return
        mr.temporal_workflow_id = temporal_workflow_id
        session.add(mr)
        session.commit()


@activity.defn
def mark_run_status(market_run_id: str, status: str, error_message: str | None = None) -> None:
    run_uuid = UUID(market_run_id)
    with Session(get_engine()) as session:
        mr = session.get(MarketRun, run_uuid)
        if not mr:
            return
        mr.status = status
        mr.error_message = error_message
        session.add(mr)
        session.commit()
