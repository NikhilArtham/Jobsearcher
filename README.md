# Jobseacher — Every 3 Hours Cloud / DevOps / SRE Job Alert Automation

An automated job discovery pipeline running **every 3 hours** on **GitHub Actions**. It scans public LinkedIn job listings for **SRE, Cloud Infrastructure, Cloud Engineer, DevOps, and Platform Engineer** roles in Hyderabad and Bengaluru/Bangalore only, scores each posting against your ~3-year AWS/Terraform/CI-CD resume profile, detects **Easy Apply** vs. **Company Portal Redirect**, deduplicates already-sent jobs, and emails you a **card-style HTML digest** via Gmail SMTP.

---

## Architecture Overview

```mermaid
flowchart LR
    A["GitHub Actions Cron<br/>(17 */3 * * * = Every 3 Hours)"] --> B["LinkedIn Public Guest Search<br/>(No login / No cookies)"]
    B --> C["Fast Title Pre-Filter<br/>(Skip irrelevant & seen IDs)"]
    C --> D["JD Fetcher & Parser<br/>(Exp range + Apply URL unwrap)"]
    D --> E["Resume Matcher Engine<br/>(3-year eligibility + JD skill coverage)"]
    E --> F{"Apply Type"}
    F -- "External Portal" --> G["Card Email Section 1:<br/>Company Portal Redirect"]
    F -- "Easy Apply / LinkedIn" --> H["Card Email Section 2:<br/>One-Click LinkedIn Apply"]
    G --> I["Gmail SMTP (SSL:465)<br/>Card-Style HTML Digest"]
    H --> I
    I --> J["Update data/seen_jobs.json<br/>(Auto-commit & 30-day TTL)"]
```

### Why Safe Mode (No Unattended Auto-Apply Bot)?
- LinkedIn's Terms of Service prohibit automated Easy Apply bots and scraping with logged-in cookies.
- Running unattended bots from GitHub Actions datacenter IPs triggers immediate CAPTCHAs, 2FA locks, or permanent account restrictions.
- Custom Easy Apply screening questions (notice period, current/expected CTC, relocation, years per tool) are easy to answer wrongly with a blind bot.
- **Safe Mode** gives you automation where it matters (scheduled search, JD parsing, experience filtering, skill scoring, direct portal link extraction, deduplication, and rich email cards) without logged-in automation (rate limits and source restrictions still apply).

---

## Repository Layout

| Path | Purpose |
| --- | --- |
| `.github/workflows/hourly-job-search.yml` | 3-hour GitHub Actions schedule + manual `workflow_dispatch` test trigger |
| `config/profile.yaml` | Candidate matching profile (roles, two allowed cities, 3-year eligibility, weighted skills, gap-watch skills) — **no PII stored** |
| `config/settings.yaml` | Runtime settings (lookback window, polite delays, thresholds, email limits) |
| `data/seen_jobs.json` | Deduplication store (auto-committed after each run, pruned after 30 days) |
| `src/linkedin_client.py` | Polite unauthenticated client for LinkedIn's public guest endpoints with rate-limit circuit breaker |
| `src/jd_parser.py` | Extracts experience range, seniority, Easy Apply vs. External Portal, and unwraps real company URLs |
| `src/matcher.py` | Filters titles/experience and scores JDs (0–100%) using weighted resume skills |
| `src/email_renderer.py` | Responsive, email-client-safe HTML card digest + plain-text fallback |
| `src/mailer.py` | Gmail SMTP (App Password) sender + local preview generator (`output/latest_digest.html`) |
| `src/state.py` | JSON deduplication store with TTL cleanup |
| `src/main.py` | Pipeline CLI orchestrator (`--dry-run`, `--lookback-hours`, `--sample-preview`) |
| `tests/` | Unit tests for JD parsing, URL unwrapping, matching, deduplication, and HTML rendering |

---

## One-Time Setup Guide (5 Minutes)

### 1. Keep Personal Data Out of Public Repos
Because this repository can be public, **no email, phone number, or home address is stored in code or YAML**. All email addresses and passwords go exclusively into **GitHub Actions Secrets**.
> **Tip:** If you want your `data/seen_jobs.json` search history to stay private too, switch the repo to **Private** (`Settings → General → Change repository visibility`).
>
> **GitHub Actions Minutes Check:**
> - Public repo: **unlimited** free minutes
> - Private repo (Free tier): 2,000 min/month — hourly runs take ~1–2 min (~720–1,440 min/month), so it fits inside the free tier. If you hit heavy volume, switch the cron to every 2 hours (`0 */2 * * *`).

### 2. Create a Gmail App Password
1. Enable **2-Step Verification** on your Google account: https://myaccount.google.com/security
2. Open **App Passwords**: https://myaccount.google.com/apppasswords
3. Create a new App Password named `Jobseacher GitHub Actions`.
4. Copy the generated 16-character password (spaces don't matter).

### 3. Add GitHub Actions Secrets
Go to **GitHub Repo → Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret Name | Value |
| --- | --- |
| `GMAIL_USER` | Your Gmail address used to send the alert |
| `GMAIL_APP_PASSWORD` | The 16-character Gmail App Password from Step 2 |
| `RECIPIENT_EMAIL` | Email address where you want to receive job cards |

### 4. Verify with a Manual Run
1. Go to **Actions → Every 3 Hours LinkedIn Job Search → Run workflow**.
2. First try `dry_run = true` and `lookback_hours = 24`.
3. Download the `latest-digest-html` workflow artifact to preview the exact card layout.
4. Run again with `dry_run = false` to receive your first live Gmail digest!

---

## Local Development & Preview

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Run unit tests
pytest -q

# Generate a visual card preview without touching LinkedIn or Gmail
python -m src.main --sample-preview
# Opens output/latest_digest.html

# Run a live dry-run search against the last 6 hours (no email sent, no state saved)
python -m src.main --dry-run --lookback-hours 6
```

---

## Customizing Your Automation
- **Locations / roles / experience range:** Edit [config/profile.yaml](config/profile.yaml)
- **Match score cutoff / lookback / max cards:** Edit [config/settings.yaml](config/settings.yaml)
- **Schedule frequency:** Edit `cron` in [.github/workflows/hourly-job-search.yml](.github/workflows/hourly-job-search.yml) (e.g., `0 * * * *` for hourly, `0 */2 * * *` for every 2 hours)

---

## Known Limitations (Honest Notes)
- The JSearch fallback uses the current RapidAPI `/search-v2` endpoint and its nested `data.jobs` response. LinkedIn failures still result in a fallback rather than unverified postings.
- LinkedIn occasionally rate-limits shared cloud IPs (HTTP `429`/`403`/`999`). The client includes polite random delays and a circuit breaker that stops cleanly instead of hammering endpoints.
- If LinkedIn starts rate-limiting GitHub Actions runs often, the cleanest upgrade is adding a second adapter (e.g., **Adzuna**, **JSearch**, or **Arbeitnow** APIs) right alongside `src/linkedin_client.py` without changing the matcher, deduplicator, or email renderer.
- A few LinkedIn guest pages omit the `Easy Apply` vs. offsite marker; those cards are clearly labeled **LinkedIn Job Listing** rather than guessing.

The default search lookback is 4 hours, and a digest is sent even when no matches are found.


## Strict resume-based eligibility (December 2026)

The same final gates apply to both LinkedIn and the JSearch fallback (including Naukri results):
- Only actual posting locations in **Hyderabad** or **Bengaluru/Bangalore**. No India-wide remote or other-city listings.
- Only experience bands eligible for the configured candidate's **3 years**: 2–4, 2–5, 3+, and 3–5 are eligible; 4+, 4–6, 3.5+, and up to 2 years are rejected. Unknown experience is rejected. A clearly stated overall band takes precedence over higher tool-specific years: 2–5 years overall and 4+ years of AWS is allowed, with the tool-specific requirement shown for verification. When overall years are absent, individual-tool years are used conservatively; structured provider minimum experience still applies unless the JD explicitly separates overall and individual-tool experience, in which case conflicting source metadata is shown for verification.
- Only fresh postings with a source timestamp/relative posting age inside the **4-hour** default lookback (overrides apply to both providers), and a usable application link. Unverified posting times are skipped.
- Focus on AWS DevOps, Cloud Infrastructure, Platform Engineering, SRE, DevSecOps and release automation; exclude lead/principal/architect and clearly unrelated titles. Require AWS evidence, automation evidence and at least three resume core-skill groups in the JD itself.
- Minimum **75% recognized JD-skill coverage**; known unsupported skills reduce coverage, explicitly mandatory recognized gaps are excluded. Python, Bash, Helm, Prometheus and Grafana are resume skills; Azure is basic only. Explicit immediate-only or incompatible mandatory joining deadlines are excluded.
- All scores are heuristic coverage of recognized skills, not verified hiring eligibility or an ATS score. A JD can contain an unrecognized skill, alternative prerequisite, or screening question. Strict filtering can also omit eligible postings if source metadata is missing or ambiguous.
- Existing deduplication, email delivery, three-hour cron, manual workflow dispatch and empty/incomplete scan notifications are preserved.
