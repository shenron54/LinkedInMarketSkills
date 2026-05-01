"""SQLModel persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column, Text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from linkedin_market_skills.config import get_settings


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class MarketRun(SQLModel, table=True):
    __tablename__ = "market_run"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    status: str = Field(default="pending")  # pending | running | completed | failed
    title_search: str
    location_search: str
    max_jobs: int = 100
    time_range: str = "7d"
    include_ai: bool = True
    temporal_workflow_id: str | None = None
    error_message: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class JobPosting(SQLModel, table=True):
    __tablename__ = "job_posting"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    market_run_id: UUID = Field(foreign_key="market_run.id", index=True)
    linkedin_id: str | None = Field(default=None, index=True)
    title: str
    organization: str | None = None
    url: str | None = None
    description_text: str | None = Field(default=None, sa_column=Column(Text))
    source_payload: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    ai_key_skills: list[str] | None = Field(default=None, sa_column=Column(JSON))
    extracted_skills: list[str] | None = Field(default=None, sa_column=Column(JSON))
    date_posted: datetime | None = None
    seniority: str | None = None
    remote_derived: bool | None = None
    ai_work_arrangement: str | None = None
    ai_experience_level: str | None = None
    ai_visa_sponsorship: bool | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class MarketReport(SQLModel, table=True):
    __tablename__ = "market_report"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    market_run_id: UUID = Field(foreign_key="market_run.id", index=True)
    report_json: dict[str, Any] = Field(sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class ApplyLead(SQLModel, table=True):
    __tablename__ = "apply_lead"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    market_run_id: UUID = Field(foreign_key="market_run.id", index=True)
    job_posting_id: UUID = Field(foreign_key="job_posting.id", index=True)
    rank: int
    score: float
    rationale: str | None = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(default_factory=_utcnow)


_engine = None


def get_engine():
    global _engine
    if _engine is None:
        settings = get_settings()
        connect_args = {}
        if settings.database_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False
        _engine = create_engine(settings.database_url, echo=False, connect_args=connect_args)
    return _engine


def init_db() -> None:
    SQLModel.metadata.create_all(get_engine())


def get_session() -> Session:
    return Session(get_engine())


def touch_market_run(session: Session, run_id: UUID, **kwargs: Any) -> None:
    mr = session.get(MarketRun, run_id)
    if not mr:
        return
    for k, v in kwargs.items():
        setattr(mr, k, v)
    mr.updated_at = _utcnow()
    session.add(mr)
    session.commit()


def get_latest_market_run(session: Session) -> MarketRun | None:
    stmt = select(MarketRun).order_by(MarketRun.created_at.desc())  # type: ignore[arg-type]
    return session.exec(stmt).first()
