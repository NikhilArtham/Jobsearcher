from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone
from typing import Iterable

from .models import MatchResult

IST = timezone(timedelta(hours=5, minutes=30))


def _score_color(score: float) -> tuple[str, str]:
    """Return (text_color, bg_color) for a match score badge."""
    if score >= 75:
        return "#065f46", "#d1fae5"
    if score >= 55:
        return "#1e40af", "#dbeafe"
    return "#92400e", "#fef3c7"


def _render_chips(items: Iterable[str], bg: str, fg: str, max_items: int = 8) -> str:
    chips = []
    for item in list(items)[:max_items]:
        chips.append(
            f'<span style="display:inline-block;margin:2px 4px 2px 0;padding:3px 8px;'
            f'font-size:12px;line-height:1.3;border-radius:12px;background:{bg};color:{fg};'
            f'font-weight:500;">{html.escape(item)}</span>'
        )
    return "".join(chips)


def _render_card(match: MatchResult) -> str:
    job = match.job
    details = match.details
    apply_type = details.apply_type

    if apply_type == "easy_apply":
        badge_bg, badge_fg, badge_text = "#ecfdf5", "#047857", "Easy Apply (LinkedIn)"
        cta_bg, cta_text = "#059669", "Open &amp; Easy Apply &rarr;"
    elif apply_type == "external":
        badge_bg, badge_fg, badge_text = "#eef2ff", "#3730a3", "Company Portal Redirect"
        cta_bg, cta_text = "#2563eb", "Apply on Company Portal &rarr;"
    else:
        badge_bg, badge_fg, badge_text = "#f1f5f9", "#334155", "LinkedIn Job Listing"
        cta_bg, cta_text = "#334155", "Open on LinkedIn &rarr;"
    score_fg, score_bg = _score_color(match.score)

    title_html = html.escape(job.title)
    company_html = html.escape(job.company)
    location_html = html.escape(job.location or "India")
    posted_html = html.escape(job.posted_text or "Recently posted")
    exp_html = html.escape(match.experience_label)
    exp_evidence = html.escape(details.experience_raw)
    evidence_block = f'<div style="font-size:11px;color:#64748b;margin-top:4px;">JD experience (verify tool-specific requirements): {exp_evidence}</div>' if exp_evidence else ""
    apply_url = html.escape(match.apply_url, quote=True)
    linkedin_url = html.escape(job.linkedin_url, quote=True)

    matched_html = _render_chips(match.matched_skills, "#e0f2fe", "#075985", max_items=10)
    if not matched_html:
        matched_html = '<span style="font-size:12px;color:#64748b;">General Cloud / DevOps match</span>'

    gap_block = ""
    if match.gap_skills:
        gap_chips = _render_chips(match.gap_skills, "#f1f5f9", "#475569", max_items=6)
        gap_block = f"""
        <tr>
          <td style="padding:6px 0 0 0;font-size:12px;color:#64748b;">
            <strong style="color:#475569;">Skills not confirmed on resume:</strong> {gap_chips}
          </td>
        </tr>"""

    secondary_link = ""
    if details.apply_type == "external" and details.external_apply_url:
        secondary_link = (
            f' &nbsp;&middot;&nbsp; <a href="{linkedin_url}" '
            f'style="color:#475569;text-decoration:underline;font-size:12px;">View on LinkedIn</a>'
        )

    return f"""
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0"
      style="margin:0 0 14px 0;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;border-collapse:separate;">
      <tr>
        <td style="padding:16px 18px;">
          <table role="presentation" width="100%" cellspacing="0" cellpadding="0">
            <tr>
              <td style="vertical-align:top;">
                <span style="display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700;background:{badge_bg};color:{badge_fg};letter-spacing:0.2px;">
                  {badge_text}
                </span>
                <div style="margin-top:8px;font-size:17px;font-weight:700;color:#0f172a;line-height:1.3;">
                  {title_html}
                </div>
                <div style="margin-top:3px;font-size:14px;font-weight:600;color:#334155;">
                  {company_html}
                </div>
              </td>
              <td align="right" style="vertical-align:top;white-space:nowrap;padding-left:10px;">
                <span style="display:inline-block;padding:4px 10px;border-radius:14px;font-size:12px;font-weight:700;background:{score_bg};color:{score_fg};">
                  {match.score:.0f}% skill coverage
                </span>
              </td>
            </tr>
            <tr>
              <td colspan="2" style="padding:10px 0 8px 0;font-size:13px;color:#475569;">
                &#128205; {location_html} &nbsp;&middot;&nbsp;
                &#128188; <strong>Exp:</strong> {exp_html} &nbsp;&middot;&nbsp;
                &#128337; {posted_html}
                {evidence_block}
              </td>
            </tr>
            <tr>
              <td colspan="2" style="padding:2px 0 0 0;font-size:12px;color:#475569;">
                <strong style="color:#0f172a;">Matched Skills:</strong><br/>
                <div style="margin-top:4px;">{matched_html}</div>
              </td>
            </tr>
            {gap_block}
            <tr>
              <td colspan="2" style="padding:14px 0 2px 0;">
                <a href="{apply_url}" target="_blank" rel="noopener noreferrer"
                  style="display:inline-block;padding:9px 16px;background:{cta_bg};color:#ffffff;text-decoration:none;font-size:13px;font-weight:700;border-radius:6px;">
                  {cta_text}
                </a>{secondary_link}
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>"""


def render_digest_email(
    easy_apply_matches: list[MatchResult],
    external_matches: list[MatchResult],
    *,
    subject_prefix: str = "[Jobseacher]",
    candidate_name: str = "Nikhil",
    generated_at: datetime | None = None,
) -> tuple[str, str, str]:
    """Return (subject, html_body, plain_text_body) for matched jobs."""
    now_ist = (generated_at or datetime.now(timezone.utc)).astimezone(IST)
    ts_label = now_ist.strftime("%d %b %Y, %I:%M %p IST")
    total = len(easy_apply_matches) + len(external_matches)

    subject = (
        f"{subject_prefix} {total} new Cloud/DevOps/SRE jobs "
        f"({len(easy_apply_matches)} Easy Apply, {len(external_matches)} Portal)"
    )

    sections: list[str] = []

    if external_matches:
        cards_html = "\n".join(_render_card(m) for m in external_matches)
        sections.append(f"""
        <h2 style="margin:22px 0 10px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #2563eb;padding-bottom:6px;">
          &#127760; Company Portal Redirect ({len(external_matches)})
        </h2>
        <p style="margin:0 0 12px 0;font-size:13px;color:#475569;">
          Direct links to apply on company career portals with required skills and experience extracted from each JD.
        </p>
        {cards_html}
        """)

    if easy_apply_matches:
        has_unknown = any(m.details.apply_type == "unknown" for m in easy_apply_matches)
        section_title = (
            f"&#9889; LinkedIn Apply &amp; Easy Apply ({len(easy_apply_matches)})"
            if has_unknown
            else f"&#9889; LinkedIn Easy Apply ({len(easy_apply_matches)})"
        )
        section_note = (
            "Open directly in your browser to apply safely on LinkedIn (zero bot/ban risk). "
            "Some public guest pages omit the Easy Apply tag, so each card shows its detected status."
            if has_unknown
            else "One-click links to submit safely on LinkedIn yourself (zero bot/ban risk)."
        )
        cards_html = "\n".join(_render_card(m) for m in easy_apply_matches)
        sections.append(f"""
        <h2 style="margin:22px 0 10px 0;font-size:16px;color:#0f172a;border-bottom:2px solid #059669;padding-bottom:6px;">
          {section_title}
        </h2>
        <p style="margin:0 0 12px 0;font-size:13px;color:#475569;">
          {section_note}
        </p>
        {cards_html}
        """)

    if not sections:
        sections.append(
            '<p style="font-size:14px;color:#475569;padding:16px;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;">'
            "No new matching jobs found in this hourly scan."
            "</p>"
        )

    html_body = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html.escape(subject)}</title>
</head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#0f172a;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f8fafc;padding:20px 10px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:660px;">
          <tr>
            <td style="background:#0f172a;color:#ffffff;padding:20px 22px;border-radius:12px 12px 0 0;">
              <div style="font-size:19px;font-weight:700;">Cloud / DevOps / SRE Job Digest</div>
              <div style="margin-top:4px;font-size:13px;color:#cbd5e1;">
                Curated for {html.escape(candidate_name)} &middot; ~3 yrs exp profile &middot; {html.escape(ts_label)}
              </div>
            </td>
          </tr>
          <tr>
            <td style="background:#f1f5f9;padding:14px 22px;border-left:1px solid #e2e8f0;border-right:1px solid #e2e8f0;font-size:13px;color:#334155;">
              <strong>{total}</strong> new matches &nbsp;|&nbsp;
              <strong>{len(external_matches)}</strong> Company Portal &nbsp;|&nbsp;
              <strong>{len(easy_apply_matches)}</strong> Easy Apply
            </td>
          </tr>
          <tr>
            <td style="background:#f8fafc;padding:6px 22px 22px 22px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 12px 12px;">
              {"".join(sections)}
              <div style="margin-top:20px;padding-top:12px;border-top:1px solid #e2e8f0;font-size:11px;color:#64748b;">
                Sent automatically by your <strong>Jobseacher</strong> GitHub Actions workflow.
                No LinkedIn credentials or cookies are stored; all links open directly in your browser.
              </div>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""

    plain_lines = [
        f"Cloud / DevOps / SRE Job Digest - {ts_label}",
        f"Total: {total} ({len(easy_apply_matches)} Easy Apply, {len(external_matches)} Company Portal)",
        "",
    ]
    if external_matches:
        plain_lines.append("=== COMPANY PORTAL REDIRECT ===")
        for m in external_matches:
            plain_lines.append(
                f"- [{m.score:.0f}%] {m.job.title} @ {m.job.company} | {m.job.location} | "
                f"Exp: {m.experience_label} | Skills: {', '.join(m.matched_skills[:6])}\n"
                f"  Apply: {m.apply_url}"
            )
        plain_lines.append("")
    if easy_apply_matches:
        plain_lines.append("=== LINKEDIN EASY APPLY ===")
        for m in easy_apply_matches:
            plain_lines.append(
                f"- [{m.score:.0f}%] {m.job.title} @ {m.job.company} | {m.job.location} | "
                f"Exp: {m.experience_label} | Skills: {', '.join(m.matched_skills[:6])}\n"
                f"  Easy Apply: {m.apply_url}"
            )

    return subject, html_body, "\n".join(plain_lines)
