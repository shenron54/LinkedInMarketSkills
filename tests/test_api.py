"""API smoke tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def mock_temporal(monkeypatch):
    fake_client = SimpleNamespace(start_workflow=AsyncMock(return_value=None))

    async def _get():
        return fake_client

    monkeypatch.setattr("linkedin_market_skills.api.get_temporal_client", _get)
    return fake_client


def test_health():
    from linkedin_market_skills.api import app

    with TestClient(app) as c:
        r = c.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"


def test_create_market_run(mock_temporal):
    from linkedin_market_skills.api import app

    with TestClient(app) as c:
        r = c.post(
            "/market-runs",
            json={
                "title_search": "AI Engineer",
                "location_search": "Hong Kong",
                "max_jobs": 50,
                "time_range": "7d",
                "include_ai": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["title_search"] == "AI Engineer"
        assert "id" in body


def test_get_market_run_404():
    from linkedin_market_skills.api import app
    from uuid import uuid4

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{uuid4()}")
        assert r.status_code == 404


def test_list_market_runs(mock_temporal):
    from linkedin_market_skills.api import app

    with TestClient(app) as c:
        r = c.post(
            "/market-runs",
            json={
                "title_search": "Data Engineer",
                "location_search": "Singapore",
                "max_jobs": 20,
                "time_range": "24h",
                "include_ai": False,
            },
        )
        assert r.status_code == 200
        run_id = r.json()["id"]
        r2 = c.get("/market-runs", params={"limit": 50})
        assert r2.status_code == 200
        ids = [row["id"] for row in r2.json()]
        assert run_id in ids


def test_get_market_run_report_404_no_run():
    from uuid import uuid4

    from linkedin_market_skills.api import app

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{uuid4()}/report")
        assert r.status_code == 404


def test_get_market_run_report_404_no_report():
    from linkedin_market_skills.api import app
    from linkedin_market_skills.db import MarketRun, get_session

    session = get_session()
    mr = MarketRun(
        title_search="X",
        location_search="Y",
        max_jobs=10,
        time_range="7d",
        include_ai=True,
        status="running",
    )
    session.add(mr)
    session.commit()
    session.refresh(mr)
    run_id = str(mr.id)

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{run_id}/report")
        assert r.status_code == 404


def test_get_market_run_report_200():
    from linkedin_market_skills.api import app
    from linkedin_market_skills.db import MarketReport, MarketRun, get_session

    session = get_session()
    mr = MarketRun(
        title_search="X",
        location_search="Y",
        max_jobs=10,
        time_range="7d",
        include_ai=True,
        status="completed",
    )
    session.add(mr)
    session.commit()
    session.refresh(mr)
    rep = MarketReport(
        market_run_id=mr.id,
        report_json={
            "executive_summary": "Summary text",
            "top_skills": [
                {
                    "skill": "Python",
                    "job_count": 5,
                    "category": "language",
                    "example_titles": ["Backend Engineer"],
                }
            ],
            "methodology_note": "Note",
        },
    )
    session.add(rep)
    session.commit()

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{mr.id}/report")
        assert r.status_code == 200
        body = r.json()
        assert body["report"]["executive_summary"] == "Summary text"
        assert len(body["report"]["top_skills"]) == 1
        assert body["report"]["top_skills"][0]["skill"] == "Python"


def test_get_market_run_apply_list_404():
    from uuid import uuid4

    from linkedin_market_skills.api import app

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{uuid4()}/apply-list")
        assert r.status_code == 404


def test_get_market_run_apply_list_empty():
    from linkedin_market_skills.api import app
    from linkedin_market_skills.db import MarketRun, get_session

    session = get_session()
    mr = MarketRun(
        title_search="X",
        location_search="Y",
        max_jobs=10,
        time_range="7d",
        include_ai=True,
        status="completed",
    )
    session.add(mr)
    session.commit()
    session.refresh(mr)

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{mr.id}/apply-list")
        assert r.status_code == 200
        assert r.json() == []


def test_get_market_run_apply_list_with_leads():
    from linkedin_market_skills.api import app
    from linkedin_market_skills.db import ApplyLead, JobPosting, MarketRun, get_session

    session = get_session()
    mr = MarketRun(
        title_search="X",
        location_search="Y",
        max_jobs=10,
        time_range="7d",
        include_ai=True,
        status="completed",
    )
    session.add(mr)
    session.commit()
    session.refresh(mr)
    jp = JobPosting(
        market_run_id=mr.id,
        linkedin_id="li-1",
        title="Software Engineer",
        organization="Acme",
        url="https://example.com/job",
    )
    session.add(jp)
    session.commit()
    session.refresh(jp)
    lead = ApplyLead(
        market_run_id=mr.id,
        job_posting_id=jp.id,
        rank=1,
        score=8.5,
        rationale="Strong match",
    )
    session.add(lead)
    session.commit()

    with TestClient(app) as c:
        r = c.get(f"/market-runs/{mr.id}/apply-list")
        assert r.status_code == 200
        rows = r.json()
        assert len(rows) == 1
        assert rows[0]["rank"] == 1
        assert rows[0]["title"] == "Software Engineer"
        assert rows[0]["organization"] == "Acme"
        assert rows[0]["url"] == "https://example.com/job"
