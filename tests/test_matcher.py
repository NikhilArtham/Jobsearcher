from src.config import load_config
from src.matcher import evaluate_job, experience_passes_filter, title_passes_filter
from src.models import JobCard, JobDetails


def _profile():
    profile, _ = load_config()
    return profile


def test_title_filter_keeps_target_roles_and_excludes_senior():
    profile = _profile()
    assert title_passes_filter("Cloud DevOps Engineer", profile)[0] is True
    assert title_passes_filter("Site Reliability Engineer (SRE) - AWS", profile)[0] is True
    assert title_passes_filter("Platform Infrastructure Engineer", profile)[0] is True

    assert title_passes_filter("Principal DevOps Engineer", profile)[0] is False
    assert title_passes_filter("Staff Site Reliability Engineer", profile)[0] is False
    assert title_passes_filter("Cloud Engineering Manager", profile)[0] is False
    assert title_passes_filter("DevOps Intern", profile)[0] is False
    assert title_passes_filter("Account Executive - SaaS", profile)[0] is False


def test_experience_window_filter():
    profile = _profile()
    assert experience_passes_filter(JobDetails(experience_min_years=2, experience_max_years=4), profile)[0] is True
    assert experience_passes_filter(JobDetails(experience_min_years=3, experience_max_years=6), profile)[0] is True
    assert experience_passes_filter(JobDetails(experience_min_years=6, experience_max_years=10), profile)[0] is False
    assert experience_passes_filter(JobDetails(experience_min_years=7, experience_max_years=None), profile)[0] is False
    assert experience_passes_filter(JobDetails(experience_min_years=None, experience_max_years=None), profile, include_unspecified=True)[0] is True
    assert experience_passes_filter(JobDetails(experience_min_years=None, experience_max_years=None), profile, include_unspecified=False)[0] is False


def test_evaluate_job_scores_strong_resume_match_high():
    profile = _profile()
    job = JobCard(
        job_id="123456",
        title="Cloud DevOps Engineer - AWS",
        company="CloudCo",
        location="Hyderabad, Telangana, India",
        linkedin_url="https://www.linkedin.com/jobs/view/123456",
        posted_text="30 minutes ago",
    )
    details = JobDetails(
        description_text=(
            "We need 2-4 years experience with AWS (EC2, VPC, IAM, EKS, Lambda, S3), "
            "Terraform, Docker, Kubernetes, Jenkins, GitHub Actions, Ansible, Linux, "
            "CloudWatch, Grafana, and Helm."
        ),
        seniority_level="Associate",
        apply_type="external",
        external_apply_url="https://careers.cloudco.com/devops",
        experience_min_years=2.0,
        experience_max_years=4.0,
    )
    result = evaluate_job(job, details, profile, min_match_score=30.0)
    assert result is not None
    assert result.score >= 80.0
    assert "AWS" in result.matched_skills
    assert "Terraform" in result.matched_skills
    assert "Helm" in result.matched_skills
    assert "Helm" not in result.gap_skills


def test_evaluate_job_rejects_high_experience_jd():
    profile = _profile()
    job = JobCard(
        job_id="654321",
        title="AWS DevOps Engineer",
        company="BigCorp",
        location="Bengaluru, Karnataka, India",
        linkedin_url="https://www.linkedin.com/jobs/view/654321",
    )
    details = JobDetails(
        description_text="Requires 8+ years experience in AWS, Terraform, Kubernetes.",
        seniority_level="Mid-Senior level",
        apply_type="easy_apply",
        experience_min_years=8.0,
    )
    assert evaluate_job(job, details, profile) is None
