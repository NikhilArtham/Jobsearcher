from datetime import datetime, timedelta, timezone

import pytest

from src.config import load_config
from src.jd_parser import extract_experience
from src.jsearch_client import parse_jsearch_item
from src.matcher import evaluate_job, location_passes_filter, posting_is_recent
from src.models import JobCard, JobDetails
from src import main

PROFILE, SETTINGS = load_config()
SKILLS = "AWS, Terraform, Jenkins, Kubernetes, Docker, Linux, Python, Bash, Helm, Prometheus, Grafana."
NOW = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)


def card(title="AWS DevOps Engineer", location="Hyderabad, Telangana, India", job_id="1", **kwargs):
    kwargs.setdefault("posted_text", "30 minutes ago")
    return JobCard(job_id, title, "Example", location, f"https://example.com/jobs/{job_id}", **kwargs)


def details(experience, skills=SKILLS, **kwargs):
    return JobDetails(description_text=f"{experience}\n{skills}", **kwargs)


@pytest.mark.parametrize("location", [
    "Hyderabad, Telangana, India", "Greater Hyderabad Area",
    "Bengaluru, Karnataka, India", "Bangalore, India (Hybrid)",
])
def test_allowed_location(location):
    assert location_passes_filter(location, PROFILE)
    assert evaluate_job(card(location=location), details("3+ years of experience"), PROFILE)


@pytest.mark.parametrize("location", ["Pune", "Mumbai", "Chennai", "India (Remote)", "Remote", "", "Hyderabad, Sindh, Pakistan", "Karnataka, India"])
def test_reject_wrong_or_unspecified_city(location):
    assert not location_passes_filter(location, PROFILE)
    assert evaluate_job(card(location=location), details("3+ years of experience"), PROFILE) is None


@pytest.mark.parametrize("experience", [
    "2-4 years experience", "3 to 5 years of experience",
    "3+ years hands-on experience", "Experience: 3 years",
    "2 years to 4 years of experience", "36 months of experience",
])
def test_three_years_is_eligible(experience):
    assert evaluate_job(card(), details(experience), PROFILE)


@pytest.mark.parametrize("experience", [
    "4+ years experience", "4–6 years experience", "Minimum 5 years experience",
    "3.5 years of experience", "More than 3 years of experience", "Up to 2 years of experience",
    "Experience: 4 years", "4 years delivering AWS infrastructure.",
    "37 months of experience", "Experience with AWS services",
    "4 years of AWS experience", "4+ years overall; 2 years in Terraform",
    "4+ YOE",
])
def test_reject_experience_incompatible_or_unknown(experience):
    assert evaluate_job(card(), details(experience), PROFILE) is None


@pytest.mark.parametrize("experience", [
    "2-5 years overall experience. Must have 4+ years working with AWS.",
    "3 years overall experience; at least 4 years of Kubernetes experience.",
    "2-5 years experience; 4+ years experience in Terraform",
    "2–5 years of experience in AWS DevOps; 4+ years in Kubernetes",
    "Experience: 3 years. AWS experience: 4+ years.",
])
def test_overall_eligibility_keeps_higher_tool_years_as_verification(experience):
    result = evaluate_job(card(), details(experience), PROFILE)
    assert result is not None
    assert result.details.experience_min_years <= 3
    assert "Tool-specific (verify)" in result.details.experience_raw
    assert "4" in result.details.experience_raw


def test_title_experience_and_metadata_cannot_be_overridden_by_lower_jd():
    assert evaluate_job(card(title="DevOps Engineer 4+ years"), details("2-4 years experience"), PROFILE) is None
    assert evaluate_job(card(), details("2-5 years experience", experience_min_years=4), PROFILE) is None


def test_resume_skills_are_not_gaps_and_score_not_a_probability():
    result = evaluate_job(card(), details("3+ years experience"), PROFILE)
    assert result is not None
    assert {"Python / Boto3", "Bash / Shell", "Helm", "Prometheus", "Grafana"} <= set(result.matched_skills)
    assert not result.gap_skills
    assert result.score == 100


def test_mandatory_unknown_skill_and_wrong_stack_and_thin_jd_are_rejected():
    for skills in ("Azure, AKS, Terraform, Jenkins, Kubernetes, Docker.",
                   "AWS, Terraform.",
                   SKILLS + "\nMandatory: GCP and OpenShift.",
                   "AWS, Terraform, Linux.\nOptional: Datadog, ArgoCD, OpenShift."):
        assert evaluate_job(card(), details("3+ years experience", skills), PROFILE) is None
    assert evaluate_job(card(title="Azure DevOps Engineer"), details("3+ years experience"), PROFILE) is None
    assert evaluate_job(card(title="Lead AWS DevOps Engineer"), details("3+ years experience"), PROFILE) is None
    assert evaluate_job(card(), details("3+ years experience", SKILLS + "\nImmediate joiners only."), PROFILE) is None
    assert evaluate_job(card(), details("3+ years experience", SKILLS + "\nMust join within 30 days."), PROFILE) is None
    assert evaluate_job(card(), details("3+ years experience", is_closed=True), PROFILE) is None


def test_optional_gap_scores_lower_without_inventing_skill():
    result = evaluate_job(card(), details("3+ years experience", SKILLS + "\nNice to have: Datadog."), PROFILE)
    assert result is not None
    assert result.gap_skills == ["Datadog"]
    assert 75 <= result.score < 100


def test_freshness_is_strict_for_both_sources():
    assert posting_is_recent(card(posted_text="2 hours ago"), 14400, NOW)
    assert not posting_is_recent(card(posted_text="5 hours ago"), 14400, NOW)
    assert not posting_is_recent(card(posted_text="Recently posted"), 14400, NOW)
    assert posting_is_recent(card(posted_iso=(NOW - timedelta(hours=3)).isoformat()), 14400, NOW)
    assert not posting_is_recent(card(posted_iso=(NOW - timedelta(hours=5)).isoformat()), 14400, NOW)


def test_jsearch_structured_experience_cannot_be_ignored():
    item = {
        "job_id": "x", "job_title": "AWS DevOps Engineer",
        "job_city": "Bangalore", "job_country": "IN",
        "job_apply_link": "https://example.com/jobs/x",
        "job_description": "2–5 years experience. " + SKILLS,
        "job_required_experience": {"required_experience_in_months": 48},
        "job_posted_at_timestamp": NOW.timestamp(),
    }
    job, jd = parse_jsearch_item(item)
    assert jd.experience_min_years == 4
    assert evaluate_job(job, jd, PROFILE) is None
    assert posting_is_recent(job, 14400, NOW)

    # Explicit overall band and individual tool requirements should remain eligible.
    item["job_description"] = "2–5 years overall experience; 4+ years experience in AWS. " + SKILLS
    job, jd = parse_jsearch_item(item)
    result = evaluate_job(job, jd, PROFILE)
    assert result is not None
    assert "48 months (source metadata; verify)" in result.details.experience_raw


def test_both_pipeline_sources_enforce_location_age_experience_and_dry_run(monkeypatch, tmp_path):
    profile, settings = load_config()
    settings["state"]["seen_jobs_path"] = str(tmp_path / "seen.json")
    settings["email"]["preview_dir"] = str(tmp_path)
    fetched, li_queries, api_queries = [], [], []

    class LinkedIn:
        had_request_errors = False

        def __init__(self, **kwargs): pass

        def search_jobs(self, **kwargs):
            li_queries.append(kwargs)
            return [
                card(job_id="li-pune", location="Pune"),
                card(job_id="li-old", posted_text="2 days ago"),
                card(job_id="li-four"),
            ]

        def fetch_job_details(self, job_id):
            fetched.append(job_id)
            return details("4+ years of experience")

    class JSearch:
        is_configured = True
        had_request_errors = False

        def search_jobs(self, query, **kwargs):
            api_queries.append(query)
            return [
                (card(job_id="js-valid", location="Bangalore"), details("3-5 years experience", apply_type="external")),
                (card(job_id="js-chennai", location="Chennai"), details("3+ years experience")),
                (card(job_id="js-stale", posted_text="1 day ago"), details("3+ years experience")),
                (card(job_id="js-four"), details("4+ years overall experience; 2 years in Terraform")),
                (card(job_id="js-no-experience"), details("Experience needed")),
            ]

    monkeypatch.setattr(main, "LinkedInPublicClient", LinkedIn)
    monkeypatch.setattr(main, "JSearchClient", JSearch)
    monkeypatch.setattr(main, "send_gmail_smtp", lambda **kwargs: pytest.fail("dry run sent email"))
    stats = main.run_pipeline(profile=profile, settings=settings, dry_run=True)
    assert stats["external_alerts"] == 1
    assert stats["easy_apply_alerts"] == 0
    assert fetched == ["li-four"]
    assert li_queries and all(q["location"] in profile["search"]["locations"] and not q["remote_only"] for q in li_queries)
    assert api_queries and all("Hyderabad" in q or "Bengaluru" in q for q in api_queries)
    assert not (tmp_path / "seen.json").exists()
    digest = (tmp_path / "latest_digest.html").read_text()
    assert "js-valid" in digest
    assert "js-four" not in digest and "js-chennai" not in digest
