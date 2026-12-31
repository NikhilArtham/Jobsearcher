from __future__ import annotations

import html
import re
from typing import Optional
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

from .models import ApplyType, JobDetails

# Match explicit ranges, lower bounds, upper bounds and experience-labelled years.
_NUM = r"(\d{1,2}(?:\.\d+)?)"
_YEARS = r"(?:years?|yrs?|yoe)\b"
_RANGE_PATTERN = re.compile(
    rf"(?<![\d.]){_NUM}\s*(?:{_YEARS}\s*)?(?:-|–|—|to)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I
)
_MIN_PATTERN = re.compile(
    rf"\b(minimum(?:\s+of)?|min\.?|at\s+least|over|more\s+than)\s*{_NUM}\s*\+?\s*{_YEARS}", re.I
)
_PLUS_PATTERN = re.compile(rf"(?<![\d.]){_NUM}\s*\+\s*{_YEARS}|(?<![\d.]){_NUM}\s*{_YEARS}\s*\+", re.I)
_SINGLE_EXP_PATTERN = re.compile(
    rf"(?<![\d.]){_NUM}\s*{_YEARS}\s+(?:of\s+)?(?:[\w/\-]+\s+){{0,5}}(?:experience|exp\b)", re.I
)
_PREFIX_EXP_PATTERN = re.compile(
    rf"\b(?:experience|exp)(?:\s+required)?\s*[:=–-]\s*{_NUM}\s*{_YEARS}", re.I
)
_UP_TO_PATTERN = re.compile(rf"\b(?:up\s+to|maximum(?:\s+of)?|at most)\s*{_NUM}\s*{_YEARS}", re.I)
_YEARS_PATTERN = re.compile(rf"(?<![\d.]){_NUM}\s*{_YEARS}", re.I)
_TECH = (r"(?:amazon web services|aws|terraform|terragrunt|cloudformation|kubernetes|k8s|"
         r"docker|jenkins|github actions|ansible|python|bash|linux|azure|gcp|google cloud|"
         r"eks|ecs|helm|prometheus|grafana|gitlab|argocd|argo cd|ci/cd|powershell|"
         r"cloudwatch|openshift|pulumi|datadog|java|sql|networking)")
_SPECIFIC_AFTER = re.compile(
    rf"^\s*(?:of\s+)?(?:hands[- ]on\s+)?(?:experience\s+)?"
    rf"(?:(?:working|delivering|developing|managing|experience|using)\s+)?"
    rf"(?:(?:in|with|on|using)\s+)?{_TECH}\b", re.I
)
_SPECIFIC_BEFORE = re.compile(rf"\b{_TECH}\s+(?:experience|exp)\s*(?:required\s*)?[:=–-]?\s*$", re.I)
_OVERALL_CUES = re.compile(r"\b(?:overall|total|professional|industry|commercial|work experience)\b", re.I)
_ROLE_CUES = re.compile(r"\b(?:aws devops|cloud devops|devops engineering|devops experience|cloud infrastructure|site reliability|platform engineering)\b", re.I)

# Phrases that denote company-level history ("20+ years of innovation") rather than candidate experience.
_COMPANY_AGE_HINTS = (
    "in business",
    "founded",
    "company with",
    "heritage",
    "history",
    "of innovation",
    "of excellence",
)

# Phrases that strongly indicate Easy Apply on LinkedIn guest pages.
_EASY_APPLY_MARKERS = (
    "easy apply",
    "apply on linkedin",
    "onsite apply",
)


def extract_experience(text: str) -> tuple[Optional[float], Optional[float], str]:
    """Prefer stated overall experience, preserving individual-tool requirements as evidence.

    An eligible overall band is not overridden by a higher tool-specific requirement.
    If there is no overall requirement, tool-specific years remain the conservative
    fallback. Ignore clearly optional preferences and company age.
    """
    if not text:
        return None, None, ""

    candidates: list[tuple[Optional[float], Optional[float], str, bool]] = []
    occupied: list[tuple[int, int]] = []

    def clause_at(start: int, end: int) -> str:
        left = max(text.rfind(delim, 0, start) for delim in ("\n", ";", ".", "!", "?"))
        ends = [pos for delim in ("\n", ";", ".", "!", "?") if (pos := text.find(delim, end)) != -1]
        return text[left + 1:min(ends) if ends else len(text)].lower()

    def add(m: re.Match[str], lo: Optional[float], hi: Optional[float], *, context: bool = False) -> None:
        if any(m.start() < end and m.end() > start for start, end in occupied):
            return
        # Occupy the range even if optional, so subpatterns do not reinterpret it.
        occupied.append(m.span())
        clause = clause_at(m.start(), m.end())
        if any(hint in clause for hint in _COMPANY_AGE_HINTS):
            return
        if re.search(r"\b(?:preferred|nice[- ]to[- ]have|good[- ]to[- ]have|optional|desirable|a plus)\b", clause) and not re.search(r"\b(?:must|required|mandatory|minimum|at least)\b", clause):
            return
        if context and not re.search(r"\b(?:experience|exp|background|hands[- ]on|devops|cloud|sre|aws|terraform|kubernetes|jenkins|required|requirements)\b", clause):
            return
        # Inspect language adjacent to this exact duration (not the whole JD).
        # Explicit "overall/total" takes priority over individual technology cues.
        before = re.split(r"[;,\n.!?]", text[max(0, m.start() - 45):m.start()])[-1]
        after = text[m.start():min(len(text), m.end() + 80)]
        units = list(re.finditer(r"\b(?:years?|yrs?|yoe|months?)\b", after, re.I))
        # The matched span may include "2 years to 4 years"; use its last unit.
        inside = [unit for unit in units if unit.end() <= len(m.group(0))]
        suffix = after[inside[-1].end():] if inside else ""
        suffix = re.split(r"[;,\n.!?]", suffix, maxsplit=1)[0]
        local_context = before[-25:] + " " + suffix
        specific = not (_OVERALL_CUES.search(local_context) or _ROLE_CUES.search(suffix)) and bool(
            _SPECIFIC_AFTER.search(suffix) or _SPECIFIC_BEFORE.search(before)
        )
        evidence = m.group(0).strip()
        if specific:
            # Preserve context for the user instead of showing a bare higher number.
            if _SPECIFIC_BEFORE.search(before):
                evidence = _SPECIFIC_BEFORE.search(before).group(0).strip() + " " + evidence
            elif suffix and suffix.strip() not in evidence:
                evidence = (evidence + " " + suffix.strip())[:160]
        candidates.append((lo, hi, evidence, specific))

    # Longer structured forms come first so "2-4 years" is not re-parsed as "4 years".
    for m in _RANGE_PATTERN.finditer(text):
        lo, hi = float(m.group(1)), float(m.group(2))
        if 0 <= lo <= hi:
            add(m, lo, hi)
    for m in _UP_TO_PATTERN.finditer(text):
        add(m, None, float(m.group(1)))
    for m in _MIN_PATTERN.finditer(text):
        lo = float(m.group(2))
        if m.group(1).lower() in ("over", "more than"):
            lo += 0.0001  # strict lower bound
        add(m, lo, None)
    for m in _PLUS_PATTERN.finditer(text):
        add(m, float(m.group(1) or m.group(2)), None)
    for m in _PREFIX_EXP_PATTERN.finditer(text):
        add(m, float(m.group(1)), None)
    for m in _SINGLE_EXP_PATTERN.finditer(text):
        add(m, float(m.group(1)), None)
    for m in _YEARS_PATTERN.finditer(text):
        add(m, float(m.group(1)), None, context=True)

    for m in re.finditer(r"(?<![\d.])(\d{1,3})\s*\+?\s*months?\s+(?:of\s+)?(?:[\w/\-]+\s+){0,4}experience\b", text, re.I):
        add(m, float(m.group(1)) / 12.0, None)

    if not candidates:
        return None, None, ""
    overall = [item for item in candidates if not item[3]]
    specific = [item for item in candidates if item[3]]
    eligible_band = overall or specific
    lowers = [lo for lo, _, _, _ in eligible_band if lo is not None]
    uppers = [hi for _, hi, _, _ in eligible_band if hi is not None]
    evidence = "; ".join(dict.fromkeys(raw for _, _, raw, _ in overall))
    if specific:
        tool_evidence = "; ".join(dict.fromkeys(raw for _, _, raw, _ in specific))
        evidence = f"{evidence}; Tool-specific (verify): {tool_evidence}".strip("; ")
    return max(lowers) if lowers else None, min(uppers) if uppers else None, evidence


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
        is_closed=bool(re.search(r"\bno longer accepting applications\b", soup.get_text(" ", strip=True), re.I)),
    )
