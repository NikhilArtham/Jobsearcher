from __future__ import annotations

import html
import re
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

from .models import ApplyType, JobDetails

# Matches patterns like:
# - "2-4 years", "2 - 5 yrs", "3 to 6 years of experience"
# - "3+ years", "min 2 years", "minimum 3 years", "at least 2 years"
# - "up to 5 years"
_RANGE_PATTERN = re.compile(
    r"(?<!\d)(\d{1,2}(?:\.\d)?)\s*(?:-|–|—|to)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_MIN_PATTERN = re.compile(
    r"(?:minimum(?:\s+of)?|min\.?|at\s+least|over|more\s+than)\s*(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_PLUS_PATTERN = re.compile(
    r"(?<!\d)(\d{1,2}(?:\.\d)?)\s*\+\s*(?:years?|yrs?)(?:\s+of\s+(?:relevant\s+|hands[- ]?on\s+|professional\s+|industry\s+)?experience)?\b",
    re.IGNORECASE,
)
_SINGLE_EXP_PATTERN = re.compile(
    r"(?<!\d)(\d{1,2}(?:\.\d)?)\s*(?:years?|yrs?)\s+of\s+(?:[\w/\-]+\s+){0,4}experience\b",
    re.IGNORECASE,
)
_UP_TO_PATTERN = re.compile(
    r"up\s+to\s*(\d{1,2}(?:\.\d)?)\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)

# Phrases that denote company-level history ("20+ years of innovation") rather than candidate experience.
_COMPANY_AGE_HINTS = (
    "in business",
    "serving",
    "founded",
    "established",
    "company with",
    "heritage",
    "history",
    "global leader",
    "industry leader",
    "of innovation",
    "of excellence",
    "delivering",
)

# Phrases that strongly indicate Easy Apply on LinkedIn guest pages.
_EASY_APPLY_MARKERS = (
    "easy apply",
    "apply on linkedin",
    "onsite apply",
)


def extract_experience(text: str) -> tuple[Optional[float], Optional[float], str]:
    """Extract (min_years, max_years, raw_snippet) from a job description."""
    if not text:
        return None, None, ""

    candidates: list[tuple[int, float, Optional[float], Optional[float], str]] = []

    def _context_is_company_age(start: int, end: int) -> bool:
        # Keep check within the enclosing sentence so an "About Us" line does not bleed into requirements.
        left_boundary = max(
            text.rfind(".", 0, start),
            text.rfind("!", 0, start),
            text.rfind("?", 0, start),
            text.rfind("\n", 0, start),
        )
        right_candidates = [
            pos
            for pos in (
                text.find(".", end),
                text.find("!", end),
                text.find("?", end),
                text.find("\n", end),
            )
            if pos != -1
        ]
        right_boundary = min(right_candidates) if right_candidates else len(text)
        clause = text[left_boundary + 1 : right_boundary].lower()
        return any(hint in clause for hint in _COMPANY_AGE_HINTS)

    def _has_exp_context(start: int, end: int) -> bool:
        window = text[max(0, start - 60) : min(len(text), end + 80)].lower()
        return any(word in window for word in ("experience", "exp", "background", "hands-on", "hands on", "devops", "cloud", "sre"))

    for m in _RANGE_PATTERN.finditer(text):
        lo, hi = float(m.group(1)), float(m.group(2))
        if 0 <= lo <= hi <= 20 and not _context_is_company_age(m.start(), m.end()):
            priority = 3 if _has_exp_context(m.start(), m.end()) else 1
            candidates.append((priority, lo, lo, hi, m.group(0).strip()))

    for m in _MIN_PATTERN.finditer(text):
        lo = float(m.group(1))
        if 0 <= lo <= 20 and not _context_is_company_age(m.start(), m.end()):
            priority = 3 if _has_exp_context(m.start(), m.end()) else 2
            candidates.append((priority, lo, lo, None, m.group(0).strip()))

    for m in _PLUS_PATTERN.finditer(text):
        lo = float(m.group(1))
        if 0 < lo <= 20 and not _context_is_company_age(m.start(), m.end()):
            priority = 2 if _has_exp_context(m.start(), m.end()) else 0
            if priority > 0:
                candidates.append((priority, lo, lo, None, m.group(0).strip()))

    for m in _SINGLE_EXP_PATTERN.finditer(text):
        val = float(m.group(1))
        if 0 < val <= 20 and not _context_is_company_age(m.start(), m.end()):
            candidates.append((2, val, val, None, m.group(0).strip()))

    for m in _UP_TO_PATTERN.finditer(text):
        hi = float(m.group(1))
        if 0 < hi <= 20 and not _context_is_company_age(m.start(), m.end()):
            priority = 2 if _has_exp_context(m.start(), m.end()) else 0
            if priority > 0:
                candidates.append((priority, hi, 0.0, hi, m.group(0).strip()))

    if not candidates:
        return None, None, ""

    # Prefer highest priority match; break ties toward earlier occurrence (first explicit requirement).
    best = max(candidates, key=lambda item: (item[0], - (item[2] is None)))
    _, _, min_y, max_y, raw = best
    return min_y, max_y, raw


def unwrap_linkedin_external_url(raw_href: str) -> Optional[str]:
    """Extract the real company portal URL from LinkedIn's externalApply redirect wrapper."""
    if not raw_href:
        return None
    href = html.unescape(raw_href.strip())
    parsed = urlparse(href)
    if not parsed.scheme or parsed.scheme not in ("http", "https"):
        return None

    # LinkedIn wraps external URLs like https://www.linkedin.com/jobs/view/externalApply/...?url=<encoded>
    if "linkedin.com" in parsed.netloc.lower():
        qs = parse_qs(parsed.query)
        if "url" in qs and qs["url"]:
            target = unquote(qs["url"][0])
            if target.startswith(("http://", "https://")) and "linkedin.com" not in urlparse(target).netloc.lower():
                return target
        return None

    return href


def detect_apply_type(soup: BeautifulSoup, raw_html: str) -> tuple[ApplyType, Optional[str]]:
    """Detect whether a LinkedIn public job view is Easy Apply or redirects externally."""
    # 1. Explicit external apply anchor or code block used in LinkedIn guest HTML
    apply_url_code = soup.find("code", id="applyUrl")
    if apply_url_code:
        comment_or_text = apply_url_code.get_text(" ", strip=True)
        # LinkedIn stores the URL inside an HTML comment inside <code id="applyUrl"><!--"https://..."--></code>
        raw_code = str(apply_url_code)
        match = re.search(r"https?://[^\"'\s<>]+", raw_code)
        if match:
            unwrapped = unwrap_linkedin_external_url(match.group(0))
            if unwrapped:
                return "external", unwrapped
            if "externalapply" in match.group(0).lower():
                return "external", None
        elif comment_or_text.startswith("http"):
            unwrapped = unwrap_linkedin_external_url(comment_or_text)
            if unwrapped:
                return "external", unwrapped

    # 2. Check apply button / links
    for el in soup.select("a.apply-button, a.topcard__link, a[data-tracking-control-name*='apply'], button[data-tracking-control-name*='apply']"):
        label = el.get_text(" ", strip=True).lower()
        href = el.get("href") or ""
        tracking = (el.get("data-tracking-control-name") or "").lower()

        if "externalapply" in href.lower() or "offsite" in tracking or "offsite_apply" in tracking:
            return "external", unwrap_linkedin_external_url(href)

        if any(marker in label for marker in _EASY_APPLY_MARKERS) or "onsite" in tracking:
            return "easy_apply", None

        unwrapped = unwrap_linkedin_external_url(href)
        if unwrapped and "apply" in label:
            return "external", unwrapped

    # 3. Fallback check on raw HTML signals
    lower_html = raw_html.lower()
    if "applyurl" in lower_html and "externalapply" in lower_html:
        return "external", None
    if "apply-button--default" in lower_html and "offsite" in lower_html:
        return "external", None
    if "easy apply" in lower_html or "onsite-apply" in lower_html or "apply_onsite" in lower_html:
        return "easy_apply", None

    # Default when LinkedIn guest HTML shows a plain "Apply" link with no external URL
    return "unknown", None


def parse_job_detail_html(raw_html: str) -> JobDetails:
    """Parse a LinkedIn public job view HTML document into JobDetails."""
    soup = BeautifulSoup(raw_html, "html.parser")

    desc_el = (
        soup.select_one("div.show-more-less-html__markup")
        or soup.select_one("div.description__text")
        or soup.select_one("section.description")
    )
    description_text = desc_el.get_text("\n", strip=True) if desc_el else ""

    seniority_level = ""
    employment_type = ""
    for item in soup.select("li.description__job-criteria-item"):
        header = item.select_one("h3.description__job-criteria-subheader")
        value = item.select_one("span.description__job-criteria-text")
        if not header or not value:
            continue
        key = header.get_text(" ", strip=True).lower()
        val = value.get_text(" ", strip=True)
        if "seniority" in key:
            seniority_level = val
        elif "employment" in key:
            employment_type = val

    apply_type, external_url = detect_apply_type(soup, raw_html)
    min_y, max_y, raw_exp = extract_experience(description_text)

    return JobDetails(
        description_text=description_text,
        seniority_level=seniority_level,
        employment_type=employment_type,
        apply_type=apply_type,
        external_apply_url=external_url,
        experience_min_years=min_y,
        experience_max_years=max_y,
        experience_raw=raw_exp,
    )
