"""Pydantic AI agents + TemporalAgent wrappers (module import must stay stable for workers)."""

from __future__ import annotations

import os

# Import-time guard: TemporalAgent needs a resolvable Google Gemini model. Import `sync_llm_env_from_settings`
# (and load_dotenv) before workflows when possible; this placeholder allows API/tests to import without a key.
os.environ.setdefault("GEMINI_API_KEY", "dev-placeholder-set-real-key-for-worker")

from pydantic_ai import Agent
from pydantic_ai.durable_exec.temporal import TemporalAgent

from linkedin_market_skills.models import (
    ApplyListResult,
    BatchSkillExtraction,
    MarketSkillsReport,
    SkillNormalizationResult,
)

_MODEL = os.getenv("LLM_MODEL", "google-gla:gemini-2.5-flash")

skill_extraction_batch_agent = Agent(
    _MODEL,
    name="skill-extraction-batch",
    retries=0,
    output_type=BatchSkillExtraction,
    instructions=(
        "You extract hiring-market skills from job postings. "
        "For each job, return concise skill phrases (tools, languages, frameworks, clouds, "
        "ML stacks, data platforms). Merge obvious duplicates inside that job. "
        "Prefer standard names (e.g., 'PyTorch' not 'pytorch framework'). "
        "If the description is thin, still infer likely skills from title and organization context. "
        "Respect provided ai_key_skills hints but do not invent credentials or employers."
    ),
)

skill_normalization_agent = Agent(
    _MODEL,
    name="skill-normalization",
    retries=0,
    output_type=SkillNormalizationResult,
    instructions=(
        "You normalize a list of raw skill strings from many job ads into canonical skills. "
        "Merge synonyms and casing variants. "
        "Assign an optional high-level category when obvious (e.g., Language, Framework, Cloud, MLOps). "
        "Each canonical skill should list merged_from with the raw variants you combined."
    ),
)

market_report_agent = Agent(
    _MODEL,
    name="market-report",
    retries=0,
    output_type=MarketSkillsReport,
    instructions=(
        "You write a market skills report for a recruiter or job seeker. "
        "Use ONLY the provided counts and examples; do not invent employers or postings. "
        "Rank skills by job_count. "
        "executive_summary should be 3-6 sentences. "
        "methodology_note should briefly mention limitations (sampling, API delay, possible LLM errors)."
    ),
)

apply_ranker_agent = Agent(
    _MODEL,
    name="apply-ranker",
    retries=0,
    output_type=ApplyListResult,
    instructions=(
        "You rank jobs for a candidate applying to roles similar to the search title. "
        "Score 0-10 based on fit signals: skill overlap, seniority match, role clarity, "
        "visa sponsorship if relevant, remote/hybrid signals, and posting recency if present. "
        "Return leads ordered best-first with a short rationale each. "
        "Do not fabricate URLs or companies; use only provided fields."
    ),
)

temporal_skill_extraction_batch = TemporalAgent(skill_extraction_batch_agent)
temporal_skill_normalize = TemporalAgent(skill_normalization_agent)
temporal_market_report = TemporalAgent(market_report_agent)
temporal_apply_ranker = TemporalAgent(apply_ranker_agent)
