from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from typing import Any, Optional

import requests

from .jd_parser import extract_experience
from .models import JobCard, JobDetails

logger = logging.getLogger(__name__)

JSEARCH_API_URL = "https://jsearch.p.rapidapi.com/search-v2"
JSEARCH_API_HOST = "jsearch.p.rapidapi.com"


class JSearchClient:
    """Client for the JSearch API on RapidAPI (aggregates LinkedIn, Indeed, Glassdoor, etc.).

    Used as a reliable cloud-IP fallback when LinkedIn's public guest endpoint returns HTTP 429.
    Requires the ``JSEARCH_API_KEY`` environment variable (stored in GitHub Actions Secrets).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        timeout: int = 20,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.api_key = (api_key or os.environ.get("JSEARCH_API_KEY", "")).strip()
        self.timeout = timeout
        self.session = session or requests.Session()
        self.had_request_errors = False

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key)

    def search_jobs(
        self,
        query: str,
        *,
        date_posted: str = "today",
        num_pages: int = 1,
        country: str = "in",
    ) -> list[tuple[JobCard, JobDetails]]:
        """Query JSearch and return parsed (JobCard, JobDetails) pairs."""
        if not self.is_configured:
            logger.info("JSEARCH_API_KEY not set — skipping JSearch fallback.")
            return []

        headers = {
            "x-rapidapi-key": self.api_key,
            "x-rapidapi-host": JSEARCH_API_HOST,
        }
        params: dict[str, str | int] = {
            "query": query,
            "num_pages": max(1, num_pages),
            "date_posted": date_posted,
            "country": country,
        }

        try:
            resp = self.session.get(
                JSEARCH_API_URL,
                headers=headers,
                params=params,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            self.had_request_errors = True
            logger.warning("Network error calling JSearch for %r: %s", query, exc)
            return []

        if resp.status_code >= 400:
            self.had_request_errors = True
            logger.warning("JSearch returned HTTP %s for query %r", resp.status_code, query)
            return []

        try:
            payload = resp.json()
        except ValueError:
            self.had_request_errors = True
            logger.warning("Invalid JSON from JSearch for query %r", query)
            return []

        if not isinstance(payload, dict) or "data" not in payload or (payload.get("status") and payload["status"] != "OK"):
            self.had_request_errors = True
            return []
        # Search v2 returns {data: {jobs: [...], cursor: ...}}. Tolerate the
        # older list-shaped response for recorded fixtures and compatibility.
        data = payload.get("data")
        items = data.get("jobs") if isinstance(data, dict) else data
        if not isinstance(items, list):
            self.had_request_errors = True
            logger.warning("Unexpected JSearch response shape for query %r", query)
            return []
        results: list[tuple[JobCard, JobDetails]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            parsed = parse_jsearch_item(item)
            if parsed:
                results.append(parsed)
        return results


def parse_jsearch_item(item: dict[str, Any]) -> Optional[tuple[JobCard, JobDetails]]:
    """Convert a single JSearch JSON record into (JobCard, JobDetails)."""
    raw_id = str(item.get("job_id") or "").strip()
    title = str(item.get("job_title") or "").strip()
    if not raw_id or not title or item.get("job_is_expired") is True:
        return None

    company = str(item.get("employer_name") or "Unknown Company").strip()
    city = str(item.get("job_city") or "").strip()
    state = str(item.get("job_state") or "").strip()
    country = str(item.get("job_country") or "").strip()
    location_parts = [p for p in (city, state, country) if p]
    location = ", ".join(location_parts) if city else str(item.get("job_location") or "").strip() or ", ".join(location_parts) or ("Remote" if item.get("job_is_remote") else "India")
    if item.get("job_is_remote") and "remote" not in location.lower():
        location = f"{location} (Remote)"

    apply_link = str(item.get("job_apply_link") or "").strip()
    if not apply_link:
        return None
    google_link = str(item.get("job_google_link") or apply_link).strip()
    publisher = str(item.get("job_publisher") or "").lower()
    is_linkedin = "linkedin" in publisher or "linkedin.com" in apply_link.lower()
    is_naukri = "naukri" in publisher or "naukri.com" in apply_link.lower()
    is_direct = bool(item.get("job_apply_is_direct", False))

    if is_linkedin and is_direct:
        apply_type = "easy_apply"
        external_url = None
        linkedin_url = apply_link
    elif apply_link and "linkedin.com" not in apply_link.lower():
        apply_type = "external"
        external_url = apply_link
        linkedin_url = google_link
    else:
        apply_type = "unknown"
        external_url = None
        linkedin_url = apply_link or google_link

    description = str(item.get("job_description") or "").strip()
    posted_iso = str(item.get("job_posted_at_datetime_utc") or "").strip()
    if not posted_iso:
        timestamp = item.get("job_posted_at_timestamp")
        if isinstance(timestamp, (int, float)) and timestamp > 0:
            try:
                posted_iso = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
            except (ValueError, OverflowError, OSError):
                pass
    posted_text = posted_iso[:16].replace("T", " ") + " UTC" if posted_iso else "Posting date unverified"
    if is_naukri:
        posted_text = f"{posted_text} · Naukri"

    min_y, max_y, raw_exp = extract_experience(description)
    req_exp = item.get("job_required_experience")
    if isinstance(req_exp, dict):
        months = req_exp.get("required_experience_in_months")
        if isinstance(months, (int, float)) and months > 0:
            structured_min = months / 12.0
            if min_y is None or structured_min > min_y:
                # The aggregator can conflate tool-specific and overall experience.
                # A stated overall band plus a tool-specific requirement is kept;
                # surface conflicting metadata as a verification note.
                has_overall_and_tool = "Tool-specific (verify):" in raw_exp and not raw_exp.startswith("Tool-specific (verify):")
                if not has_overall_and_tool:
                    min_y = structured_min
                raw_exp = f"{raw_exp}; {months:g} months (source metadata; verify)".strip("; ")

    card = JobCard(
        job_id=f"jsearch:{raw_id}",
        title=title,
        company=company,
        location=location,
        linkedin_url=linkedin_url,
        posted_text=posted_text,
        posted_iso=posted_iso,
    )
    details = JobDetails(
        description_text=description,
        employment_type=str(item.get("job_employment_type") or "").strip(),
        apply_type=apply_type,  # type: ignore[arg-type]
        external_apply_url=external_url,
        experience_min_years=min_y,
        experience_max_years=max_y,
        experience_raw=raw_exp,
    )
    return card, details
