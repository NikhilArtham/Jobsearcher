from __future__ import annotations

import argparse
import logging
import os
import sys
from typing import Any

from .config import load_config
from .email_renderer import render_digest_email
from .jsearch_client import JSearchClient
from .linkedin_client import LinkedInPublicClient, RateLimitError
from .mailer import send_gmail_smtp, write_preview_html
from .matcher import evaluate_job, location_passes_filter, posting_is_recent, title_passes_filter
from .models import JobCard, JobDetails, MatchResult
from .state import SeenJobsStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)
logger = logging.getLogger("jobseacher")


def _build_sample_matches() -> tuple[list[MatchResult], list[MatchResult]]:
    """Create realistic sample cards for --sample-preview testing."""
    easy = [
        MatchResult(
            job=JobCard(
                job_id="sample-101",
                title="Cloud DevOps Engineer (AWS / Terraform)",
                company="Sample Tech Labs",
                location="Hyderabad, Telangana, India",
                linkedin_url="https://www.linkedin.com/jobs/view/sample-101",
                posted_text="25 minutes ago",
            ),
            details=JobDetails(
                apply_type="easy_apply",
                experience_min_years=2.0,
                experience_max_years=4.0,
                seniority_level="Associate",
            ),
            score=89.0,
            matched_skills=["AWS", "Terraform", "Docker", "Kubernetes", "Jenkins", "GitHub Actions", "Ansible", "CloudWatch"],
            gap_skills=["ArgoCD"],
        )
    ]
    external = [
        MatchResult(
            job=JobCard(
                job_id="sample-202",
                title="Site Reliability Engineer (SRE)",
                company="Example Cloud Corp",
                location="Bengaluru, Karnataka, India (Hybrid)",
                linkedin_url="https://www.linkedin.com/jobs/view/sample-202",
                posted_text="42 minutes ago",
            ),
            details=JobDetails(
                apply_type="external",
                external_apply_url="https://careers.example.com/jobs/sre-aws",
                experience_min_years=2.0,
                experience_max_years=5.0,
                seniority_level="Mid-Senior level",
            ),
            score=82.0,
            matched_skills=["AWS", "Terraform", "Kubernetes", "Linux", "Grafana", "CloudWatch", "Incident Response / RCA"],
            gap_skills=["Datadog"],
        )
    ]
    return easy, external


def run_pipeline(
    *,
    profile: dict[str, Any],
    settings: dict[str, Any],
    dry_run: bool = False,
    lookback_seconds_override: int | None = None,
    source: str = "auto",
) -> dict[str, int]:
    li_cfg = settings.get("linkedin", {})
    jsearch_cfg = settings.get("jsearch", {})
    match_cfg = settings.get("matching", {})
    state_cfg = settings.get("state", {})
    email_cfg = settings.get("email", {})

    store = SeenJobsStore(
        path=state_cfg.get("seen_jobs_path", "data/seen_jobs.json"),
        retention_days=int(state_cfg.get("retention_days", 30)),
    )
    store.load()

    min_score = float(match_cfg.get("min_match_score", 75.0))
    min_core_hits = int(match_cfg.get("min_core_hits", 3))
    include_unspec = bool(match_cfg.get("include_unspecified_experience", False))
    locations = list(profile.get("search", {}).get("locations", []))
    lookback = lookback_seconds_override or int(li_cfg.get("time_posted_seconds", 14400))
    matches: list[MatchResult] = []
    discovered_count = 0
    details_fetched = 0
    rate_limited = False
    search_incomplete = False

    if source in ("auto", "linkedin"):
        client = LinkedInPublicClient(
            delay_min=float(li_cfg.get("request_delay_min_sec", 1.5)),
            delay_max=float(li_cfg.get("request_delay_max_sec", 3.5)),
            timeout=int(li_cfg.get("request_timeout_sec", 20)),
            max_consecutive_rate_limits=int(li_cfg.get("max_consecutive_rate_limits", 3)),
        )

        max_pages = int(li_cfg.get("max_pages_per_query", 1))
        max_details = int(li_cfg.get("max_job_details_per_run", 35))
        keywords_list = list(li_cfg.get("query_keywords", []))

        discovered: dict[str, JobCard] = {}
        search_tasks: list[tuple[str, str, bool]] = []
        for kw in keywords_list:
            for loc in locations:
                search_tasks.append((kw, loc, False))

        logger.info("Starting %d LinkedIn public search queries (lookback=%ds)", len(search_tasks), lookback)
        for kw, loc, remote_only in search_tasks:
            try:
                cards = client.search_jobs(
                    keywords=kw,
                    location=loc,
                    time_posted_seconds=lookback,
                    remote_only=remote_only,
                    max_pages=max_pages,
                )
                for card in cards:
                    discovered.setdefault(card.job_id, card)
            except RateLimitError as exc:
                logger.warning("Stopping search phase early: %s", exc)
                rate_limited = True
                break

        discovered_count = len(discovered)
        logger.info("Discovered %d unique postings from search cards", discovered_count)

        # Fast filter before fetching details to minimize HTTP calls.
        candidates: list[JobCard] = []
        skipped_seen = 0
        skipped_title = 0
        skipped_location = 0
        skipped_posted = 0
        for job_id, card in discovered.items():
            if store.has(job_id):
                skipped_seen += 1
                continue
            if not location_passes_filter(card.location, profile):
                skipped_location += 1
                continue
            if not posting_is_recent(card, lookback):
                skipped_posted += 1
                continue
            ok_title, _ = title_passes_filter(card.title, profile)
            if not ok_title:
                store.mark(job_id, status="filtered_title", title=card.title, company=card.company)
                skipped_title += 1
                continue
            candidates.append(card)

        logger.info(
            "Candidates needing JD fetch: %d (already_seen=%d, skipped_title=%d, skipped_location=%d, skipped_posted=%d)",
            len(candidates),
            skipped_seen,
            skipped_title,
            skipped_location,
            skipped_posted,
        )

        if not rate_limited:
            for card in candidates[:max_details]:
                try:
                    details = client.fetch_job_details(card.job_id)
                except RateLimitError as exc:
                    logger.warning("Stopping detail fetch phase early: %s", exc)
                    rate_limited = True
                    break

                details_fetched += 1
                if not details:
                    search_incomplete = True
                    continue

                result = evaluate_job(
                    card,
                    details,
                    profile,
                    min_match_score=min_score,
                    include_unspecified_experience=include_unspec,
                    min_core_hits=min_core_hits,
                )
                if result is None:
                    store.mark(
                        card.job_id,
                        status="filtered_jd",
                        title=card.title,
                        company=card.company,
                        apply_type=details.apply_type,
                    )
                    continue

                matches.append(result)

        search_incomplete = search_incomplete or rate_limited or client.had_request_errors or len(candidates) > max_details

    # Automatic JSearch fallback when LinkedIn rate-limits cloud IPs (HTTP 429) or finds nothing.
    should_run_jsearch = source == "jsearch" or (
        source == "auto"
        and bool(jsearch_cfg.get("enabled", True))
        and (rate_limited or not matches)
    )
    if should_run_jsearch:
        jsearch = JSearchClient()
        if jsearch.is_configured:
            queries = [
                template.format(location=location)
                for template in jsearch_cfg.get("query_templates", [])
                for location in locations
            ]
            date_posted = str(jsearch_cfg.get("date_posted", "today"))
            num_pages = int(jsearch_cfg.get("num_pages", 1))
            country = str(jsearch_cfg.get("country", "in"))
            logger.info("Running JSearch fallback (%d queries, date_posted=%s)", len(queries), date_posted)
            jsearch_seen_in_run: set[str] = set()
            for q in queries:
                for card, details in jsearch.search_jobs(
                    q,
                    date_posted=date_posted,
                    num_pages=num_pages,
                    country=country,
                ):
                    if card.job_id in jsearch_seen_in_run:
                        continue
                    jsearch_seen_in_run.add(card.job_id)
                    discovered_count += 1
                    if store.has(card.job_id):
                        continue
                    if not location_passes_filter(card.location, profile) or not posting_is_recent(card, lookback):
                        continue
                    ok_title, _ = title_passes_filter(card.title, profile)
                    if not ok_title:
                        store.mark(card.job_id, status="filtered_title", title=card.title, company=card.company)
                        continue
                    details_fetched += 1
                    result = evaluate_job(
                        card,
                        details,
                        profile,
                        min_match_score=min_score,
                        include_unspecified_experience=include_unspec,
                        min_core_hits=min_core_hits,
                    )
                    if result is None:
                        store.mark(
                            card.job_id,
                            status="filtered_jd",
                            title=card.title,
                            company=card.company,
                            apply_type=details.apply_type,
                        )
                        continue
                    matches.append(result)
            search_incomplete = search_incomplete or jsearch.had_request_errors
        else:
            search_incomplete = search_incomplete or source == "jsearch"
            logger.info(
                "JSearch fallback skipped because JSEARCH_API_KEY is not configured. "
                "Add it in GitHub Repo -> Settings -> Secrets and variables -> Actions."
            )

    easy_apply = sorted(
        [m for m in matches if m.details.apply_type == "easy_apply"],
        key=lambda m: m.score,
        reverse=True,
    )[: int(match_cfg.get("max_easy_apply_cards", 15))]

    # Treat "external" and "unknown" (guest view without onsite flag) carefully:
    # show confirmed external links under External Portal, and unknown under Easy Apply/LinkedIn with label.
    external = sorted(
        [m for m in matches if m.details.apply_type == "external"],
        key=lambda m: m.score,
        reverse=True,
    )[: int(match_cfg.get("max_external_cards", 20))]

    unknown_apply = sorted(
        [m for m in matches if m.details.apply_type == "unknown"],
        key=lambda m: m.score,
        reverse=True,
    )
    if unknown_apply:
        remaining = max(0, int(match_cfg.get("max_easy_apply_cards", 15)) - len(easy_apply))
        easy_apply.extend(unknown_apply[:remaining])

    total_alerts = len(easy_apply) + len(external)
    logger.info(
        "Matched %d jobs (easy_or_linkedin=%d, external_portal=%d, rate_limited=%s)",
        total_alerts,
        len(easy_apply),
        len(external),
        rate_limited,
    )

    if total_alerts > 0 or bool(email_cfg.get("send_when_empty", False)):
        subject, html_body, plain_body = render_digest_email(
            easy_apply,
            external,
            subject_prefix=str(email_cfg.get("subject_prefix", "[Jobseacher]")),
            candidate_name=str(profile.get("candidate", {}).get("display_name", "Nikhil")),
        )
        if total_alerts == 0:
            prefix = str(email_cfg.get("subject_prefix", "[Jobseacher]"))
            if search_incomplete:
                subject = f"{prefix} Job search incomplete — no verified new matches"
                message = "No new relevant jobs could be verified. Some search requests failed or coverage was incomplete. This does not mean no jobs are available."
            else:
                subject = f"{prefix} No new relevant job postings found"
                message = "No new job postings matching your AWS DevOps resume, 3 years of experience and Hyderabad/Bengaluru location were found in this scan. Your next scheduled check is in 3 hours."
            html_body = html_body.replace("No new matching jobs found in this hourly scan.", message)
            plain_body += "\n" + message

        preview_path = write_preview_html(html_body, preview_dir=email_cfg.get("preview_dir", "output"))

        if dry_run:
            logger.info("DRY_RUN enabled — skipped SMTP send. Preview saved at %s", preview_path)
        else:
            send_gmail_smtp(subject=subject, html_body=html_body, plain_body=plain_body)

        # Mark alerted jobs only after email succeeded (or dry-run completes without crash)
        if not dry_run:
            for m in easy_apply + external:
                store.mark(
                    m.job.job_id,
                    status="alerted",
                    title=m.job.title,
                    company=m.job.company,
                    apply_type=m.details.apply_type,
                    score=m.score,
                )

    if not dry_run:
        store.save()

    return {
        "discovered": discovered_count,
        "details_fetched": details_fetched,
        "easy_apply_alerts": len(easy_apply),
        "external_alerts": len(external),
        "rate_limited": int(rate_limited),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Jobseacher: Hourly LinkedIn SRE/Cloud/DevOps job alert runner")
    parser.add_argument("--dry-run", action="store_true", help="Fetch and match without sending email or updating seen_jobs.json")
    parser.add_argument("--lookback-hours", type=float, default=None, help="Override posted-time lookback window in hours for both providers")
    parser.add_argument("--source", choices=("auto", "linkedin", "jsearch"), default="auto", help="Job source (default: auto = LinkedIn then JSearch fallback)")
    parser.add_argument("--sample-preview", action="store_true", help="Generate output/latest_digest.html from sample cards")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    profile, settings = load_config()

    if args.sample_preview:
        easy, external = _build_sample_matches()
        _, html_body, _ = render_digest_email(
            easy,
            external,
            subject_prefix=str(settings.get("email", {}).get("subject_prefix", "[Jobseacher]")),
            candidate_name=str(profile.get("candidate", {}).get("display_name", "Nikhil")),
        )
        path = write_preview_html(html_body, preview_dir=settings.get("email", {}).get("preview_dir", "output"))
        print(f"Sample HTML preview generated: {path}")
        return 0

    env_dry_run = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")
    dry_run = args.dry_run or env_dry_run
    lookback_override = int(args.lookback_hours * 3600) if args.lookback_hours else None

    stats = run_pipeline(
        profile=profile,
        settings=settings,
        dry_run=dry_run,
        lookback_seconds_override=lookback_override,
        source=args.source,
    )
    logger.info("Run summary: %s", stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
