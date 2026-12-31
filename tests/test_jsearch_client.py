from src.jsearch_client import parse_jsearch_item


def test_parse_jsearch_item_external_portal():
    item = {
        "job_id": "abc123",
        "job_title": "Cloud DevOps Engineer",
        "employer_name": "Acme Cloud",
        "job_city": "Hyderabad",
        "job_state": "Telangana",
        "job_country": "IN",
        "job_is_remote": False,
        "job_publisher": "Company Website",
        "job_apply_is_direct": False,
        "job_apply_link": "https://careers.acme.example/jobs/devops-1",
        "job_google_link": "https://www.google.com/search?q=acme+devops",
        "job_posted_at_datetime_utc": "2026-12-29T05:30:00.000Z",
        "job_employment_type": "FULLTIME",
        "job_description": "Looking for 2-4 years experience in AWS, Terraform, Docker, and Kubernetes.",
    }
    parsed = parse_jsearch_item(item)
    assert parsed is not None
    card, details = parsed
    assert card.job_id == "jsearch:abc123"
    assert card.company == "Acme Cloud"
    assert card.location == "Hyderabad, Telangana, IN"
    assert details.apply_type == "external"
    assert details.external_apply_url == "https://careers.acme.example/jobs/devops-1"
    assert (details.experience_min_years, details.experience_max_years) == (2.0, 4.0)


def test_parse_jsearch_item_linkedin_direct_easy_apply():
    item = {
        "job_id": "li999",
        "job_title": "Site Reliability Engineer",
        "employer_name": "CloudOps Inc",
        "job_city": "Bengaluru",
        "job_state": "Karnataka",
        "job_country": "IN",
        "job_is_remote": True,
        "job_publisher": "LinkedIn",
        "job_apply_is_direct": True,
        "job_apply_link": "https://www.linkedin.com/jobs/view/999",
        "job_description": "AWS, Linux, Grafana, CloudWatch.",
        "job_required_experience": {"required_experience_in_months": 36},
    }
    parsed = parse_jsearch_item(item)
    assert parsed is not None
    card, details = parsed
    assert card.job_id == "jsearch:li999"
    assert "(Remote)" in card.location
    assert details.apply_type == "easy_apply"
    assert details.external_apply_url is None
    assert details.experience_min_years == 3.0


def test_parse_jsearch_item_naukri_listing():
    item = {
        "job_id": "nk777",
        "job_title": "AWS DevOps Engineer",
        "employer_name": "Infosys Ltd",
        "job_city": "Hyderabad",
        "job_state": "Telangana",
        "job_country": "IN",
        "job_is_remote": False,
        "job_publisher": "Naukri",
        "job_apply_is_direct": False,
        "job_apply_link": "https://www.naukri.com/job-listings-aws-devops-engineer-777",
        "job_posted_at_datetime_utc": "2026-12-29T07:00:00.000Z",
        "job_description": "3-5 years experience in AWS, Terraform, Jenkins, Docker, Kubernetes.",
    }
    parsed = parse_jsearch_item(item)
    assert parsed is not None
    card, details = parsed
    assert card.job_id == "jsearch:nk777"
    assert "Naukri" in card.posted_text
    assert details.apply_type == "external"
    assert details.external_apply_url == "https://www.naukri.com/job-listings-aws-devops-engineer-777"
    assert (details.experience_min_years, details.experience_max_years) == (3.0, 5.0)


def test_search_v2_parses_nested_jobs_and_uses_current_endpoint():
    from src.jsearch_client import JSearchClient

    item = {
        "job_id": "new-id",
        "job_title": "AWS DevOps Engineer",
        "job_location": "Bengaluru, Karnataka, India",
        "job_apply_link": "https://example.com/jobs/new-id",
        "job_description": "3+ years of experience. AWS Terraform Jenkins.",
        "job_posted_at_datetime_utc": "2026-12-31T00:30:00.000Z",
    }

    class Response:
        status_code = 200

        def json(self):
            return {"status": "OK", "data": {"jobs": [item], "cursor": None}}

    class Session:
        def get(self, url, **kwargs):
            assert url == "https://jsearch.p.rapidapi.com/search-v2"
            assert "page" not in kwargs["params"]
            assert kwargs["headers"]["x-rapidapi-key"] == "test-key"
            return Response()

    client = JSearchClient(api_key="test-key", session=Session())
    results = client.search_jobs("AWS DevOps Engineer in Bengaluru")
    assert len(results) == 1
    card, details = results[0]
    assert card.job_id == "jsearch:new-id"
    assert card.location == item["job_location"]
    assert details.experience_min_years == 3
    assert client.had_request_errors is False
