from __future__ import annotations

import re
from typing import Any, Optional

from .models import JobCard, JobDetails, MatchResult


def _compile_alias_pattern(alias: str) -> re.Pattern[str]:
    escaped = re.escape(alias.strip().lower())
    # Allow symbols like CI/CD, C#, or AWS without breaking word boundaries.
    prefix = r"(?<![a-z0-9])"
    suffix = r"(?![a-z0-9])"
    return re.compile(f"{prefix}{escaped}{suffix}", re.IGNORECASE)


def title_passes_filter(title: str, profile: dict[str, Any]) -> tuple[bool, str]:
    """Fast pre-filter using job title before spending an HTTP request on details."""
    t_lower = title.lower()
    search_cfg = profile.get("search", {})
    exp_cfg = profile.get("experience_filter", {})

    include_kw = [k.lower() for k in search_cfg.get("include_title_keywords", [])]
    exclude_kw = [k.lower() for k in exp_cfg.get("exclude_title_keywords", [])]

    for bad in exclude_kw:
        if bad in t_lower:
            return False, f"Excluded title keyword: {bad.strip()}"

    if include_kw and not any(good in t_lower for good in include_kw):
        return False, "Title does not match target SRE/Cloud/DevOps roles"

    return True, "ok"


def experience_passes_filter(
    details: JobDetails,
    profile: dict[str, Any],
    include_unspecified: bool = True,
) -> tuple[bool, str]:
    """Check whether required years overlap with the candidate's target window (1-5 yrs)."""
    exp_cfg = profile.get("experience_filter", {})
    min_accepted = float(exp_cfg.get("min_years_accepted", 1.0))
    max_accepted = float(exp_cfg.get("max_years_accepted", 5.0))

    lo = details.experience_min_years
    hi = details.experience_max_years

    if lo is None and hi is None:
        if include_unspecified:
            return True, "Experience unspecified (allowed)"
        return False, "Experience unspecified (skipped)"

    # Single lower-bound ("6+ years"): reject if strictly above max_accepted.
    if lo is not None and hi is None:
        if lo > max_accepted:
            return False, f"Requires {lo:g}+ yrs (above max {max_accepted:g} yrs)"
        return True, "ok"

    # Single upper-bound ("up to 2 years"): accept if hi >= min_accepted.
    if lo is None and hi is not None:
        if hi < min_accepted:
            return False, f"Targets up to {hi:g} yrs (below min {min_accepted:g} yrs)"
        return True, "ok"

    # Explicit range [lo, hi]: require overlap with [min_accepted, max_accepted]
    # and skip roles whose minimum is already above max_accepted (e.g. 6-10 yrs).
    assert lo is not None and hi is not None
    if lo > max_accepted:
        return False, f"Requires {lo:g}-{hi:g} yrs (above max {max_accepted:g} yrs)"
    if hi < min_accepted:
        return False, f"Requires {lo:g}-{hi:g} yrs (below min {min_accepted:g} yrs)"
    return True, "ok"


def _skill_present(text: str, aliases: list[str]) -> bool:
    for alias in aliases:
        if _compile_alias_pattern(alias).search(text):
            return True
    return False


def evaluate_job(
    job: JobCard,
    details: JobDetails,
    profile: dict[str, Any],
    min_match_score: float = 30.0,
    include_unspecified_experience: bool = True,
) -> Optional[MatchResult]:
    """Score a job against the resume profile; return None if filtered out."""
    ok_title, _ = title_passes_filter(job.title, profile)
    if not ok_title:
        return None

    # Seniority metadata check (LinkedIn labels: Internship, Entry level, Associate, Mid-Senior level, Director, Executive)
    seniority = (details.seniority_level or "").lower()
    if any(level in seniority for level in ("director", "executive", "internship")):
        return None

    ok_exp, exp_reason = experience_passes_filter(
        details,
        profile,
        include_unspecified=include_unspecified_experience,
    )
    if not ok_exp:
        return None

    combined_text = f"{job.title}\n{details.description_text}".lower()
    skills_cfg = profile.get("skills", {})

    matched_skills: list[str] = []
    earned_weight = 0.0
    max_possible_weight = 0.0
    core_hits = 0

    # We normalize against a realistic target subset rather than every single niche skill
    # so a strong Cloud/DevOps JD scores 65-95% instead of artificially low ~25%.
    for group_name in ("core", "strong", "supporting"):
        group = skills_cfg.get(group_name, {})
        weight = float(group.get("weight", 1.0))
        items = group.get("items", [])
        group_hits = 0
        for item in items:
            aliases = item.get("aliases", [item["name"]])
            if _skill_present(combined_text, aliases):
                matched_skills.append(item["name"])
                earned_weight += weight
                group_hits += 1
                if group_name == "core":
                    core_hits += 1
        if group_name == "core":
            # Expect ~5 core skills in a great match
            max_possible_weight += weight * min(5, len(items))
        elif group_name == "strong":
            max_possible_weight += weight * min(4, len(items))
        else:
            max_possible_weight += weight * min(2, len(items))

    raw_score = (earned_weight / max_possible_weight * 100.0) if max_possible_weight > 0 else 0.0

    # Small bonus if candidate's exact target experience (2.9 yrs) sits comfortably inside JD range
    candidate_yrs = float(profile.get("candidate", {}).get("years_experience", 3.0))
    if details.experience_min_years is not None and details.experience_max_years is not None:
        if details.experience_min_years <= candidate_yrs <= details.experience_max_years:
            raw_score += 8.0
    elif details.experience_min_years is not None and details.experience_min_years <= candidate_yrs + 0.5:
        raw_score += 5.0

    # Small bonus for core title relevance
    t_lower = job.title.lower()
    if any(k in t_lower for k in ("devops", "sre", "site reliability", "cloud infra", "cloud engineer", "platform")):
        raw_score += 5.0

    score = round(min(100.0, raw_score), 1)
    if score < min_match_score:
        return None

    gap_skills: list[str] = []
    for item in profile.get("gap_watch_skills", []):
        aliases = item.get("aliases", [item["name"]])
        if _skill_present(combined_text, aliases):
            gap_skills.append(item["name"])

    return MatchResult(
        job=job,
        details=details,
        score=score,
        matched_skills=matched_skills,
        gap_skills=gap_skills,
        core_hits=core_hits,
        reason=exp_reason,
    )
