from __future__ import annotations

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from .config import REPO_ROOT

logger = logging.getLogger(__name__)


def write_preview_html(html_body: str, preview_dir: str | Path = "output", filename: str = "latest_digest.html") -> Path:
    out_dir = Path(preview_dir)
    if not out_dir.is_absolute():
        out_dir = REPO_ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / filename
    target.write_text(html_body, encoding="utf-8")
    logger.info("Saved HTML email preview to %s", target)
    return target


def send_gmail_smtp(
    *,
    subject: str,
    html_body: str,
    plain_body: str,
    gmail_user: str | None = None,
    gmail_app_password: str | None = None,
    recipient_email: str | None = None,
) -> None:
    """Send an HTML + plain-text email using Gmail SMTP (SSL port 465) and an App Password."""
    sender = (gmail_user or os.environ.get("GMAIL_USER", "")).strip()
    password = (gmail_app_password or os.environ.get("GMAIL_APP_PASSWORD", "")).replace(" ", "").strip()
    recipient = (recipient_email or os.environ.get("RECIPIENT_EMAIL", "")).strip() or sender

    if not sender or not password:
        raise ValueError(
            "Missing GMAIL_USER or GMAIL_APP_PASSWORD. Add them to GitHub Actions Secrets or .env."
        )

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context, timeout=30) as server:
        server.login(sender, password)
        server.send_message(msg)

    logger.info("Sent email digest '%s' to %s", subject, recipient)
