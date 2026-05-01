"""Apify response mapping tests."""

from __future__ import annotations

from linkedin_market_skills.sources.apify_linkedin import map_apify_item_to_job_fields


def test_map_apify_item_minimal():
    raw = {
        "linkedin_id": "123",
        "title": "AI Engineer",
        "organization": "Acme",
        "url": "https://linkedin.com/jobs/view/123",
        "description_text": "We need Python and PyTorch.",
        "ai_key_skills": ["Python", "PyTorch"],
        "date_posted": "2025-01-15T00:00:00Z",
        "seniority": "Mid-Senior level",
        "remote_derived": False,
        "ai_work_arrangement": "Hybrid",
        "ai_experience_level": "2-5",
        "ai_visa_sponsorship": False,
    }
    f = map_apify_item_to_job_fields(raw)
    assert f["title"] == "AI Engineer"
    assert f["linkedin_id"] == "123"
    assert f["ai_key_skills"] == ["Python", "PyTorch"]
    assert "Python" in f["description_text"]
