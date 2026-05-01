"""Pydantic domain models: API, workflow, and agent I/O."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field


# --- API ---


class MarketRunCreate(BaseModel):
    title_search: str = Field(examples=["AI Engineer"])
    location_search: str = Field(examples=["Hong Kong"])
    max_jobs: int = Field(default=100, ge=10, le=5000)
    time_range: str = Field(default="7d", description="Apify timeRange: 1h, 24h, 7d, 6m")
    include_ai: bool = True


class MarketRunResponse(BaseModel):
    id: UUID
    status: str
    title_search: str
    location_search: str
    temporal_workflow_id: str | None
    created_at: datetime
    error_message: str | None = None


class MarketWorkflowInput(BaseModel):
    """Temporal workflow input (serializable)."""

    market_run_id: str | None = None
    title_search: str
    location_search: str
    max_jobs: int = 100
    time_range: str = "7d"
    include_ai: bool = True


class CreateMarketRunParams(BaseModel):
    title_search: str
    location_search: str
    max_jobs: int = 100
    time_range: str = "7d"
    include_ai: bool = True


class FetchJobsActivityInput(BaseModel):
    title_search: str
    location_search: str
    max_jobs: int
    time_range: str
    include_ai: bool


class JobExcerpt(BaseModel):
    job_id: str
    title: str
    organization: str | None = None
    excerpt: str
    ai_key_skills: list[str] = Field(default_factory=list)


class ExtractionBatch(BaseModel):
    market_run_id: str
    jobs: list[JobExcerpt]


# --- Agent structured outputs ---


class JobExtractedSkills(BaseModel):
    job_id: str
    skills: list[str] = Field(
        default_factory=list,
        description="Concrete tools, languages, frameworks, clouds, ML stacks",
    )


class BatchSkillExtraction(BaseModel):
    jobs: list[JobExtractedSkills]


class CanonicalSkill(BaseModel):
    canonical: str
    category: str | None = None
    merged_from: list[str] = Field(default_factory=list)


class SkillNormalizationResult(BaseModel):
    skills: list[CanonicalSkill]


class SkillSummary(BaseModel):
    skill: str
    job_count: int
    category: str | None = None
    example_titles: list[str] = Field(default_factory=list)


class MarketSkillsReport(BaseModel):
    executive_summary: str
    top_skills: list[SkillSummary]
    methodology_note: str | None = None


class MarketReportOut(BaseModel):
    id: UUID
    market_run_id: UUID
    report: MarketSkillsReport
    created_at: datetime


class ApplyLeadOut(BaseModel):
    rank: int
    score: float
    rationale: str | None
    job_posting_id: UUID
    title: str
    organization: str | None
    url: str | None


class ApplyLeadItem(BaseModel):
    job_posting_id: str
    score: float = Field(ge=0, le=10)
    rationale: str


class ApplyListResult(BaseModel):
    leads: list[ApplyLeadItem]


# --- Compact job row for apply ranking ---


class ApplyJobSnapshot(BaseModel):
    job_posting_id: str
    title: str
    organization: str | None = None
    url: str | None = None
    date_posted: str | None = None
    seniority: str | None = None
    remote_derived: bool | None = None
    ai_work_arrangement: str | None = None
    ai_experience_level: str | None = None
    ai_visa_sponsorship: bool | None = None
    extracted_skills: list[str] = Field(default_factory=list)
    ai_key_skills: list[str] = Field(default_factory=list)


class SkillAggregation(BaseModel):
    """Passed into reporting (deterministic pre-aggregation)."""

    counts: dict[str, int]
    examples: dict[str, list[str]]  # skill -> job titles
