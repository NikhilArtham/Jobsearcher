from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional

ApplyType = Literal["easy_apply", "external", "unknown"]


@dataclass
class JobCard:
    """Lightweight job record extracted from LinkedIn public search results."""

    job_id: str
    title: str
    company: str
    location: str
    linkedin_url: str
    posted_text: str = ""
    posted_iso: str = ""


@dataclass
class JobDetails:
    """Full parsed job details extracted from a LinkedIn public job view page."""

    description_text: str = ""
    seniority_level: str = ""
    employment_type: str = ""
    apply_type: ApplyType = "unknown"
    external_apply_url: Optional[str] = None
    experience_min_years: Optional[float] = None
    experience_max_years: Optional[float] = None
    experience_raw: str = ""
    is_closed: bool = False


@dataclass
class MatchResult:
    """Final enriched and scored job ready for deduplication & email rendering."""

    job: JobCard
    details: JobDetails
    score: float
    matched_skills: list[str] = field(default_factory=list)
    gap_skills: list[str] = field(default_factory=list)
    core_hits: int = 0
    reason: str = ""

    @property
    def apply_url(self) -> str:
        """Best direct link for the candidate to click."""
        if self.details.apply_type == "external" and self.details.external_apply_url:
            return self.details.external_apply_url
        return self.job.linkedin_url

    @property
    def experience_label(self) -> str:
        if self.details.experience_min_years is not None and self.details.experience_max_years is not None:
            lo = _fmt_num(self.details.experience_min_years)
            hi = _fmt_num(self.details.experience_max_years)
            return f"{lo}-{hi} yrs" if lo != hi else f"{lo} yrs"
        if self.details.experience_min_years is not None:
            return f"{_fmt_num(self.details.experience_min_years)}+ yrs"
        if self.details.experience_max_years is not None:
            return f"Up to {_fmt_num(self.details.experience_max_years)} yrs"
        return "Not specified"


def _fmt_num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.1f}"
