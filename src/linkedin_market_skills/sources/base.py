"""Pluggable job source interface."""

from __future__ import annotations

from typing import Any, Protocol

from linkedin_market_skills.models import FetchJobsActivityInput


class JobSource(Protocol):
    """Contract for fetching raw job postings (provider-specific dicts)."""

    def fetch(self, params: FetchJobsActivityInput) -> list[dict[str, Any]]:
        """Return a list of job records."""
        ...
