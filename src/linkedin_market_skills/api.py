"""FastAPI HTTP API."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from uuid import UUID

from dotenv import load_dotenv

load_dotenv()

from linkedin_market_skills.config import get_settings, sync_llm_env_from_settings

sync_llm_env_from_settings()

from fastapi import FastAPI, HTTPException, Query
from sqlmodel import select

from linkedin_market_skills.db import ApplyLead, JobPosting, MarketReport, MarketRun, get_session, init_db
from linkedin_market_skills.models import (
    ApplyLeadOut,
    MarketReportOut,
    MarketRunCreate,
    MarketRunResponse,
    MarketSkillsReport,
    MarketWorkflowInput,
)
from linkedin_market_skills.temporal_client import get_temporal_client
from linkedin_market_skills.workflows.market_skills import MarketSkillsWorkflow


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    sync_llm_env_from_settings()
    os.environ.setdefault("LLM_MODEL", s.llm_model)
    init_db()
    yield


app = FastAPI(title="LinkedIn Market Skills", version="0.1.0", lifespan=lifespan)


def _market_run_to_response(mr: MarketRun) -> MarketRunResponse:
    return MarketRunResponse(
        id=mr.id,
        status=mr.status,
        title_search=mr.title_search,
        location_search=mr.location_search,
        temporal_workflow_id=mr.temporal_workflow_id,
        created_at=mr.created_at,
        error_message=mr.error_message,
    )


def _apply_leads_for_run(session, run_id: UUID) -> list[ApplyLeadOut]:
    leads = session.exec(
        select(ApplyLead)
        .where(ApplyLead.market_run_id == run_id)
        .order_by(ApplyLead.rank)  # type: ignore[arg-type]
    ).all()
    if not leads:
        return []
    out: list[ApplyLeadOut] = []
    for lead in leads:
        jp = session.get(JobPosting, lead.job_posting_id)
        out.append(
            ApplyLeadOut(
                rank=lead.rank,
                score=lead.score,
                rationale=lead.rationale,
                job_posting_id=lead.job_posting_id,
                title=jp.title if jp else "",
                organization=jp.organization if jp else None,
                url=jp.url if jp else None,
            )
        )
    return out


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/market-runs", response_model=MarketRunResponse)
async def create_market_run(body: MarketRunCreate):
    settings = get_settings()
    session = get_session()
    mr = MarketRun(
        title_search=body.title_search,
        location_search=body.location_search,
        max_jobs=body.max_jobs,
        time_range=body.time_range,
        include_ai=body.include_ai,
        status="pending",
    )
    session.add(mr)
    session.commit()
    session.refresh(mr)

    wf_input = MarketWorkflowInput(
        market_run_id=str(mr.id),
        title_search=body.title_search,
        location_search=body.location_search,
        max_jobs=body.max_jobs,
        time_range=body.time_range,
        include_ai=body.include_ai,
    )
    wf_id = f"market-skills-{mr.id}"
    client = await get_temporal_client()
    await client.start_workflow(
        MarketSkillsWorkflow.run,
        wf_input,
        id=wf_id,
        task_queue=settings.temporal_task_queue,
    )
    mr.temporal_workflow_id = wf_id
    session.add(mr)
    session.commit()
    session.refresh(mr)
    return _market_run_to_response(mr)


@app.get("/market-runs", response_model=list[MarketRunResponse])
def list_market_runs(limit: int = Query(default=20, ge=1, le=100)):
    session = get_session()
    rows = session.exec(
        select(MarketRun).order_by(MarketRun.created_at.desc()).limit(limit)  # type: ignore[arg-type]
    ).all()
    return [_market_run_to_response(r) for r in rows]


@app.get("/market-runs/{run_id}", response_model=MarketRunResponse)
def get_market_run(run_id: UUID):
    session = get_session()
    mr = session.get(MarketRun, run_id)
    if not mr:
        raise HTTPException(status_code=404, detail="Market run not found")
    return _market_run_to_response(mr)


@app.get("/market-runs/{run_id}/report", response_model=MarketReportOut)
def get_market_run_report(run_id: UUID):
    session = get_session()
    if not session.get(MarketRun, run_id):
        raise HTTPException(status_code=404, detail="Market run not found")
    row = session.exec(
        select(MarketReport)
        .where(MarketReport.market_run_id == run_id)
        .order_by(MarketReport.created_at.desc())  # type: ignore[arg-type]
    ).first()
    if not row:
        raise HTTPException(status_code=404, detail="No report for this run yet")
    report = MarketSkillsReport.model_validate(row.report_json)
    return MarketReportOut(id=row.id, market_run_id=row.market_run_id, report=report, created_at=row.created_at)


@app.get("/market-runs/{run_id}/apply-list", response_model=list[ApplyLeadOut])
def get_market_run_apply_list(run_id: UUID):
    session = get_session()
    if not session.get(MarketRun, run_id):
        raise HTTPException(status_code=404, detail="Market run not found")
    return _apply_leads_for_run(session, run_id)


@app.get("/reports/latest", response_model=MarketReportOut)
def get_latest_report():
    session = get_session()
    row = session.exec(select(MarketReport).order_by(MarketReport.created_at.desc())).first()  # type: ignore[arg-type]
    if not row:
        raise HTTPException(status_code=404, detail="No reports yet")
    report = MarketSkillsReport.model_validate(row.report_json)
    return MarketReportOut(id=row.id, market_run_id=row.market_run_id, report=report, created_at=row.created_at)


@app.get("/reports/{report_id}", response_model=MarketReportOut)
def get_report(report_id: UUID):
    session = get_session()
    row = session.get(MarketReport, report_id)
    if not row:
        raise HTTPException(status_code=404, detail="Report not found")
    report = MarketSkillsReport.model_validate(row.report_json)
    return MarketReportOut(id=row.id, market_run_id=row.market_run_id, report=report, created_at=row.created_at)


@app.get("/apply-list/latest", response_model=list[ApplyLeadOut])
def get_latest_apply_list():
    session = get_session()
    latest_run = session.exec(select(MarketRun).order_by(MarketRun.created_at.desc())).first()  # type: ignore[arg-type]
    if not latest_run:
        raise HTTPException(status_code=404, detail="No market runs yet")
    return _apply_leads_for_run(session, latest_run.id)
