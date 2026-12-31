from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import re
from typing import Any, Optional
from urllib.parse import urlparse

from .jd_parser import extract_experience
from .models import JobCard, JobDetails, MatchResult


def _compile_alias_pattern(alias: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(alias.strip()) + r"(?![a-z0-9])", re.IGNORECASE)


def _skill_present(text: str, aliases: list[str]) -> bool:
    return any(_compile_alias_pattern(alias).search(text) for alias in aliases)


def title_passes_filter(title: str, profile: dict[str, Any]) -> tuple[bool, str]:
    search_cfg = profile.get("search", {})
    exp_cfg = profile.get("experience_filter", {})
    for bad in exp_cfg.get("exclude_title_keywords", []):
        if _skill_present(title, [bad]):
            return False, f"Excluded title keyword: {bad}"
    if not _skill_present(title, search_cfg.get("include_title_keywords", [])):
        return False, "Title does not match target AWS Cloud/DevOps roles"
    return True, "ok"


def location_passes_filter(location: str, profile: dict[str, Any]) -> bool:
    """Trust the posting's actual location, never the search query location."""
    if not location:
        return False
    aliases = profile.get("search", {}).get("location_aliases", [])
    if not _skill_present(location, aliases):
        return False
    # Avoid similarly named foreign locations, e.g. Hyderabad, Sindh.
    if _skill_present(location, ["pakistan", "sindh"]):
        return False
    return True


def posting_is_recent(job: JobCard, lookback_seconds: int, now: datetime | None = None) -> bool:
    """Require a real posting timestamp or a recent relative time from the source."""
    now = now or datetime.now(timezone.utc)
    # LinkedIn often supplies a day-only ISO date; its relative timestamp is more precise.
    iso = job.posted_iso.strip()
    if "T" in iso or re.search(r"\d{2}:\d{2}", iso):
        try:
            posted = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            if posted.tzinfo is None:
                posted = posted.replace(tzinfo=timezone.utc)
            return -300 <= (now - posted).total_seconds() <= lookback_seconds
        except ValueError:
            pass
    relative = re.search(r"\b(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|[smhd])\s+ago\b", job.posted_text, re.I)
    if relative:
        units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
        return int(relative.group(1)) * units[relative.group(2)[0].lower()] <= lookback_seconds
    return bool(re.search(r"\b(?:just now|moments ago)\b", job.posted_text, re.I))


def experience_passes_filter(
    details: JobDetails, profile: dict[str, Any], include_unspecified: bool = False,
) -> tuple[bool, str]:
    """Require the candidate's actual experience to fit the stated experience band."""
    years = float(profile.get("candidate", {}).get("years_experience", 3.0))
    lo, hi = details.experience_min_years, details.experience_max_years
    # Recheck description as a safeguard against title/structured-data conflicts.
    jd_lo, jd_hi, _ = extract_experience(details.description_text)
    if jd_lo is not None:
        lo = max(lo, jd_lo) if lo is not None else jd_lo
    if jd_hi is not None:
        hi = min(hi, jd_hi) if hi is not None else jd_hi
    if lo is None and hi is None:
        return (include_unspecified, "Experience unspecified")
    if lo is not None and lo > years:
        return False, f"Requires {lo:g}+ yrs; candidate has {years:g}"
    if hi is not None and hi < years:
        return False, f"Targets up to {hi:g} yrs; candidate has {years:g}"
    return True, f"Eligible at {years:g} years"


def _explicit_skill_requirement(text: str, aliases: list[str]) -> bool:
    """Conservative line/clause check for explicitly mandatory unsupported skills."""
    in_required_section = False
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"^(?:preferred|desirable|nice to have|good to have|bonus|benefits|responsibilities)\b", line, re.I):
            in_required_section = False
        elif re.match(r"^(?:required skills|mandatory skills|minimum qualifications|requirements|must have|essential skills|required qualifications)\b", line, re.I):
            in_required_section = True
        for clause in re.split(r"[;\n]|(?<=[.!?])\s+", line):
            if re.search(r"\b(?:preferred|desirable|nice[- ]to[- ]have|good[- ]to[- ]have|optional|bonus|a plus)\b", clause, re.I):
                continue
            if _skill_present(clause, aliases) and (in_required_section or re.search(
                r"\b(?:must[- ]have|must know|mandatory|required|essential|minimum)\b", clause, re.I
            )):
                return True
    return False


def _notice_period_conflict(text: str, profile: dict[str, Any]) -> bool:
    notice = int(profile.get("candidate", {}).get("notice_period_days", 90))
    if re.search(r"\b(?:immediate joiners? only|only immediate joiners?|must join immediately)\b", text, re.I):
        return notice > 0
    # Explicit deadlines, not merely "immediate joiners preferred".
    for m in re.finditer(r"\b(?:must (?:be able to )?join|joining required)\s+(?:within\s+)?(\d+)\s*days?\b", text, re.I):
        if int(m.group(1)) < notice:
            return True
    return False


def evaluate_job(
    job: JobCard,
    details: JobDetails,
    profile: dict[str, Any],
    min_match_score: float = 75.0,
    include_unspecified_experience: bool = False,
    min_core_hits: int = 3,
) -> Optional[MatchResult]:
    """Gate by eligibility, then score recognized JD skills against the resume."""
    if not title_passes_filter(job.title, profile)[0] or not location_passes_filter(job.location, profile):
        return None
    seniority = (details.seniority_level or "").lower()
    if any(level in seniority for level in ("director", "executive", "internship")):
        return None
    text = details.description_text.strip()
    if not text or details.is_closed or _notice_period_conflict(text, profile):
        return None
    # Exclude vacancies whose posting says applications are closed.
    if re.search(r"\b(?:no longer accepting applications|applications (?:are|have) closed|position has been filled)\b", text, re.I):
        return None
    # A digest entry must have a usable URL.
    apply_url = details.external_apply_url or job.linkedin_url
    parsed = urlparse(apply_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None

    # Reconcile experience from the title, JD, and provider metadata; display the
    # same bounds that were used for the eligibility decision.
    title_lo, title_hi, title_raw = extract_experience(job.title)
    jd_lo, jd_hi, jd_raw = extract_experience(text)
    lows = [x for x in (details.experience_min_years, title_lo, jd_lo) if x is not None]
    highs = [x for x in (details.experience_max_years, title_hi, jd_hi) if x is not None]
    details = replace(details,
                      experience_min_years=max(lows) if lows else None,
                      experience_max_years=min(highs) if highs else None,
                      experience_raw="; ".join(dict.fromkeys(x for x in (details.experience_raw, jd_raw, title_raw) if x)))
    ok_exp, exp_reason = experience_passes_filter(details, profile, include_unspecified_experience)
    if not ok_exp:
        return None

    skills_cfg = profile.get("skills", {})
    matched: list[str] = []
    hits: set[str] = set()
    earned = 0.0
    core_hits = 0
    # Score against the JD only; a keyword-rich title cannot manufacture a skill match.
    for group_name in ("core", "strong", "supporting"):
        group = skills_cfg.get(group_name, {})
        weight = float(group.get("weight", 1.0))
        for item in group.get("items", []):
            if _skill_present(text, item.get("aliases", [item["name"]])):
                matched.append(item["name"])
                hits.add(item["name"])
                earned += weight
                core_hits += int(group_name == "core")

    aws_evidence = _skill_present(text, ["aws", "amazon web services", "ec2", "s3", "eks", "ecs", "cloudwatch", "cloudformation", "cloudtrail", "redshift", "dynamodb", "mwaa", "route 53", "codepipeline", "codebuild", "aws lambda", "aws batch"])
    automation_evidence = bool(hits & {"Terraform", "Infrastructure as Code", "CI/CD", "Jenkins", "GitHub Actions", "Ansible", "Kubernetes", "Docker", "DevSecOps"})
    if not aws_evidence or not automation_evidence or core_hits < min_core_hits:
        return None

    gaps: list[str] = []
    for item in profile.get("gap_watch_skills", []):
        aliases = item.get("aliases", [item["name"]])
        if _skill_present(text, aliases):
            if _explicit_skill_requirement(text, aliases):
                return None
            gaps.append(item["name"])

    # Unknown skills in the configured gap vocabulary count against coverage.
    # No title/experience bonuses or artificially capped denominator.
    score = round(100 * earned / (earned + 4.0 * len(gaps)), 1)
    if score < min_match_score:
        return None

    return MatchResult(job=job, details=details, score=score, matched_skills=matched,
                       gap_skills=gaps, core_hits=core_hits, reason=exp_reason)
