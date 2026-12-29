from src.jd_parser import (
    extract_experience,
    parse_job_detail_html,
    unwrap_linkedin_external_url,
)


def test_extract_experience_range_and_plus():
    lo, hi, _ = extract_experience("We require 2-4 years of hands-on AWS and Terraform experience.")
    assert (lo, hi) == (2.0, 4.0)

    lo, hi, _ = extract_experience("Looking for minimum 3 years of DevOps experience with Kubernetes.")
    assert (lo, hi) == (3.0, None)

    lo, hi, _ = extract_experience("Candidate must have 5+ years of experience in Cloud infrastructure.")
    assert (lo, hi) == (5.0, None)


def test_extract_experience_ignores_company_history():
    text = "Founded with over 25 years of innovation. We need 2 to 5 years of AWS DevOps experience."
    lo, hi, _ = extract_experience(text)
    assert (lo, hi) == (2.0, 5.0)


def test_unwrap_external_apply_url():
    wrapped = (
        "https://www.linkedin.com/jobs/view/externalApply/1234567890"
        "?url=https%3A%2F%2Fcareers.acme.com%2Fjobs%2Fdevops-123&trk=public_jobs"
    )
    assert unwrap_linkedin_external_url(wrapped) == "https://careers.acme.com/jobs/devops-123"
    assert unwrap_linkedin_external_url("https://jobs.lever.co/acme/abc") == "https://jobs.lever.co/acme/abc"
    assert unwrap_linkedin_external_url("https://www.linkedin.com/jobs/view/123456") is None


def test_parse_job_detail_external_code_block():
    html = """
    <html><body>
      <code id="applyUrl"><!--"https://www.linkedin.com/jobs/view/externalApply/999?url=https%3A%2F%2Fcareers.example.org%2Frole"--></code>
      <div class="show-more-less-html__markup">
        Seeking a Cloud DevOps Engineer with 2-5 years experience in AWS, Terraform, Docker, and Jenkins.
      </div>
      <ul>
        <li class="description__job-criteria-item">
          <h3 class="description__job-criteria-subheader">Seniority level</h3>
          <span class="description__job-criteria-text">Associate</span>
        </li>
      </ul>
    </body></html>
    """
    details = parse_job_detail_html(html)
    assert details.apply_type == "external"
    assert details.external_apply_url == "https://careers.example.org/role"
    assert (details.experience_min_years, details.experience_max_years) == (2.0, 5.0)
    assert details.seniority_level == "Associate"


def test_parse_job_detail_easy_apply_button():
    html = """
    <html><body>
      <a class="apply-button" data-tracking-control-name="public_jobs_apply-link-onsite" href="#">
        Easy Apply
      </a>
      <div class="show-more-less-html__markup">
        3+ years hands-on experience in SRE, CloudWatch, Grafana, Linux, and Kubernetes.
      </div>
    </body></html>
    """
    details = parse_job_detail_html(html)
    assert details.apply_type == "easy_apply"
    assert details.external_apply_url is None
    assert details.experience_min_years == 3.0


def test_parse_search_results_html_extracts_clean_job_cards():
    from src.linkedin_client import parse_search_results_html

    html = """
    <ul>
      <li>
        <div class="base-card" data-entity-urn="urn:li:jobPosting:4123456789">
          <a class="base-card__full-link" href="https://in.linkedin.com/jobs/view/cloud-devops-engineer-4123456789?position=1&trackingId=abc">
            <span>Cloud DevOps Engineer</span>
          </a>
          <h3 class="base-search-card__title">Cloud DevOps Engineer</h3>
          <h4 class="base-search-card__subtitle">Acme Cloud</h4>
          <span class="job-search-card__location">Hyderabad, Telangana, India</span>
          <time datetime="2026-12-29">35 minutes ago</time>
        </div>
      </li>
    </ul>
    """
    cards = parse_search_results_html(html)
    assert len(cards) == 1
    assert cards[0].job_id == "4123456789"
    assert cards[0].title == "Cloud DevOps Engineer"
    assert cards[0].company == "Acme Cloud"
    assert cards[0].linkedin_url == "https://in.linkedin.com/jobs/view/cloud-devops-engineer-4123456789"
    assert cards[0].posted_text == "35 minutes ago"
