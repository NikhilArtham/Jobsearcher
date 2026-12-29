from datetime import datetime, timedelta, timezone

from src.email_renderer import render_digest_email
from src.models import JobCard, JobDetails, MatchResult
from src.state import SeenJobsStore


def test_seen_jobs_store_dedupe_and_prune(tmp_path):
    store = SeenJobsStore(path=tmp_path / "seen.json", retention_days=7)
    now = datetime(2026, 12, 29, 5, 0, tzinfo=timezone.utc)
    old = now - timedelta(days=10)

    store.mark("old-job", status="alerted", now=old)
    store.mark("new-job", status="alerted", title="DevOps Engineer", now=now)
    store.save()

    reloaded = SeenJobsStore(path=tmp_path / "seen.json", retention_days=7)
    reloaded.load()
    assert reloaded.has("new-job") is True
    assert reloaded.has("old-job") is False


def test_render_digest_email_separates_sections_and_escapes_html():
    easy = [
        MatchResult(
            job=JobCard(
                job_id="1",
                title="SRE <AWS>",
                company="Alpha & Co",
                location="Hyderabad",
                linkedin_url="https://www.linkedin.com/jobs/view/1",
                posted_text="10m ago",
            ),
            details=JobDetails(apply_type="easy_apply", experience_min_years=2, experience_max_years=4),
            score=85.0,
            matched_skills=["AWS", "Terraform"],
        )
    ]
    external = [
        MatchResult(
            job=JobCard(
                job_id="2",
                title="Cloud Infra Engineer",
                company="Beta Systems",
                location="Bengaluru",
                linkedin_url="https://www.linkedin.com/jobs/view/2",
                posted_text="20m ago",
            ),
            details=JobDetails(
                apply_type="external",
                external_apply_url="https://careers.beta.example/jobs/2",
                experience_min_years=2,
                experience_max_years=5,
            ),
            score=76.0,
            matched_skills=["AWS", "Kubernetes", "Ansible"],
            gap_skills=["Prometheus"],
        )
    ]
    subject, html_body, plain_body = render_digest_email(easy, external)

    assert "2 new Cloud/DevOps/SRE jobs" in subject
    assert "Company Portal Redirect (1)" in html_body
    assert "LinkedIn Easy Apply (1)" in html_body
    assert "SRE &lt;AWS&gt;" in html_body
    assert "Alpha &amp; Co" in html_body
    assert "https://careers.beta.example/jobs/2" in html_body
    assert "2-5 yrs" in html_body
    assert "https://careers.beta.example/jobs/2" in plain_body
    assert "LinkedIn Job Listing" not in html_body
