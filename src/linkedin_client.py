from __future__ import annotations

import logging
import random
import re
import time
from typing import Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .jd_parser import parse_job_detail_html
from .models import JobCard, JobDetails

logger = logging.getLogger(__name__)

SEARCH_API_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
JOB_DETAIL_API_URL = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_JOB_ID_RE = re.compile(r"(?:jobPosting:|/view/(?:[^/]+-)?|currentJobId=)(\d{6,})")


class RateLimitError(RuntimeError):
    """Raised when LinkedIn repeatedly returns 429/403 so the run stops politely."""


class LinkedInPublicClient:
    """Polite, unauthenticated client for LinkedIn's public guest job endpoints.

    Never uses account cookies, passwords, or anti-bot/CAPTCHA bypass techniques.
    Stops gracefully if LinkedIn rate-limits or blocks the runner IP.
    """

    def __init__(
        self,
        delay_min: float = 1.5,
        delay_max: float = 3.5,
        timeout: int = 20,
        max_consecutive_rate_limits: int = 3,
        session: Optional[requests.Session] = None,
    ) -> None:
        self.delay_min = delay_min
        self.delay_max = delay_max
        self.timeout = timeout
        self.max_consecutive_rate_limits = max_consecutive_rate_limits
        self.consecutive_rate_limits = 0
        self.had_request_errors = False
        self.session = session or requests.Session()
        self.session.headers.update(_DEFAULT_HEADERS)
        self._last_request_ts = 0.0

    def _polite_sleep(self) -> None:
        if self._last_request_ts > 0:
            target_gap = random.uniform(self.delay_min, self.delay_max)
            elapsed = time.monotonic() - self._last_request_ts
            if elapsed < target_gap:
                time.sleep(target_gap - elapsed)
        self._last_request_ts = time.monotonic()

    def _get(self, url: str, params: Optional[dict[str, str | int]] = None) -> Optional[str]:
        self._polite_sleep()
        try:
            resp = self.session.get(url, params=params, timeout=self.timeout)
        except requests.RequestException as exc:
            self.had_request_errors = True
            logger.warning("Network error fetching %s: %s", url, exc)
            return None

        if resp.status_code in (429, 403, 999):
            self.had_request_errors = True
            self.consecutive_rate_limits += 1
            logger.warning(
                "LinkedIn returned HTTP %s for %s (consecutive=%d/%d)",
                resp.status_code,
                url,
                self.consecutive_rate_limits,
                self.max_consecutive_rate_limits,
            )
            if self.consecutive_rate_limits >= self.max_consecutive_rate_limits:
                raise RateLimitError(
                    f"Aborted after {self.consecutive_rate_limits} consecutive HTTP {resp.status_code} responses from LinkedIn."
                )
            return None

        if resp.status_code == 404:
            self.consecutive_rate_limits = 0
            return None

        if resp.status_code >= 400:
            self.had_request_errors = True
            logger.warning("Unexpected HTTP %s for %s", resp.status_code, url)
            return None

        self.consecutive_rate_limits = 0
        return resp.text

    def search_jobs(
        self,
        keywords: str,
        location: str,
        time_posted_seconds: int = 7200,
        remote_only: bool = False,
        max_pages: int = 1,
    ) -> list[JobCard]:
        """Search LinkedIn public job postings without login."""
        cards: list[JobCard] = []
        for page in range(max_pages):
            params: dict[str, str | int] = {
                "keywords": keywords,
                "location": location,
                "f_TPR": f"r{int(time_posted_seconds)}",
                "sortBy": "DD",  # Most recent first
                "start": page * 25,
            }
            if remote_only:
                params["f_WT"] = "2"

            html_text = self._get(SEARCH_API_URL, params=params)
            if not html_text:
                break

            page_cards = parse_search_results_html(html_text)
            if not page_cards:
                break
            cards.extend(page_cards)
            if len(page_cards) < 20:
                break

        return cards

    def fetch_job_details(self, job_id: str) -> Optional[JobDetails]:
        """Fetch and parse a single LinkedIn public job posting page."""
        url = JOB_DETAIL_API_URL.format(job_id=job_id)
        html_text = self._get(url)
        if not html_text:
            return None
        return parse_job_detail_html(html_text)


def parse_search_results_html(raw_html: str) -> list[JobCard]:
    """Parse HTML returned by LinkedIn's seeMoreJobPostings guest endpoint."""
    soup = BeautifulSoup(raw_html, "html.parser")
    results: list[JobCard] = []

    for node in soup.select("li"):
        card = node.select_one("div.base-card") or node.select_one("div.job-search-card")
        if not card:
            continue

        link_el = card.select_one("a.base-card__full-link") or card.select_one("a[href*='/jobs/view/']")
        title_el = card.select_one("h3.base-search-card__title")
        company_el = card.select_one("h4.base-search-card__subtitle")
        location_el = card.select_one("span.job-search-card__location")
        time_el = card.select_one("time")

        if not link_el or not title_el:
            continue

        href = (link_el.get("href") or "").strip()
        if href.startswith("/"):
            href = urljoin("https://www.linkedin.com", href)

        # Strip tracking query parameters so URLs stay clean & canonical.
        parsed = urlparse(href)
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}" if parsed.scheme and parsed.netloc else href

        urn = card.get("data-entity-urn") or ""
        id_match = _JOB_ID_RE.search(urn) or _JOB_ID_RE.search(href)
        if not id_match:
            continue
        job_id = id_match.group(1)

        title = title_el.get_text(" ", strip=True)
        company = company_el.get_text(" ", strip=True) if company_el else "Unknown Company"
        location = location_el.get_text(" ", strip=True) if location_el else ""
        posted_text = time_el.get_text(" ", strip=True) if time_el else ""
        posted_iso = (time_el.get("datetime") or "").strip() if time_el else ""

        results.append(
            JobCard(
                job_id=job_id,
                title=title,
                company=company,
                location=location,
                linkedin_url=clean_url,
                posted_text=posted_text,
                posted_iso=posted_iso,
            )
        )

    return results
