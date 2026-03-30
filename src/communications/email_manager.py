"""
email_manager.py
─────────────────
Author: Lwando Tsomi

All outbound email for the recruitment pipeline.

Providers supported:
  • SendGrid  (recommended – free tier 100 emails/day)
  • Gmail API (useful if you already have Google service-account credentials)

All email bodies are rendered from Jinja2 HTML templates in templates/emails/.

Usage
-----
    from src.communications.email_manager import EmailManager
    from src.config_loader import CONFIG

    mailer = EmailManager(CONFIG)
    mailer.send_rejection(candidate)
    mailer.send_assessment_invite(candidate, assessment_link, deadline_date)
    mailer.send_interview_invite(candidate, event_details)
    mailer.send_reminder(candidate, event_details)
    mailer.send_stage_update(candidate, new_stage)
    mailer.notify_slack(message)
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from jinja2 import Environment, FileSystemLoader, select_autoescape

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent.parent / "templates" / "emails"


class EmailManager:
    """Send stage-appropriate emails to candidates and notify the team."""

    def __init__(self, config: dict):
        self._cfg = config["email"]
        self._google_credentials_file: str = (
            config.get("google", {}).get("credentials_file", "")
        )
        self._provider: str = self._cfg.get("provider", "sendgrid")
        self._from_name: str = self._cfg["from_name"]
        self._from_addr: str = self._cfg["from_address"]
        self._reply_to: str = self._cfg.get("reply_to", self._from_addr)
        self._slack_url: str = (
            config.get("notifications", {}).get("slack_webhook_url", "")
        )

        templates_dir = self._cfg.get("templates_dir", str(_TEMPLATES_DIR))
        self._jinja = Environment(
            loader=FileSystemLoader(templates_dir),
            autoescape=select_autoescape(["html"]),
        )
        # Register urlencode filter (not included in plain Jinja2 env)
        import urllib.parse
        self._jinja.filters["urlencode"] = urllib.parse.quote_plus

    # ── Public candidate-facing emails ───────────────────────────────────

    def send_rejection(self, candidate: dict[str, str]) -> bool:
        """Send a polite rejection email."""
        html = self._render(
            "rejection.html",
            name=candidate.get("Name", "Candidate"),
            position=candidate.get("Position", "the role"),
        )
        subject = f"Your application for {candidate.get('Position', 'the role')}"
        return self._send(candidate["Email"], subject, html)

    def send_assessment_invite(
        self,
        candidate: dict[str, str],
        assessment_link: str,
        deadline: datetime,
    ) -> bool:
        """Send assessment link with instructions and deadline."""
        html = self._render(
            "assessment_invite.html",
            name=candidate.get("Name", "Candidate"),
            position=candidate.get("Position", "the role"),
            assessment_link=assessment_link,
            deadline=deadline.strftime("%A, %d %B %Y at %H:%M"),
        )
        subject = f"Next Step: Assessment for {candidate.get('Position', 'the role')}"
        return self._send(candidate["Email"], subject, html)

    def send_interview_invite(
        self,
        candidate: dict[str, str],
        event: dict[str, Any],
    ) -> bool:
        """Send interview confirmation with event details."""
        html = self._render(
            "interview_invite.html",
            name=candidate.get("Name", "Candidate"),
            position=candidate.get("Position", "the role"),
            interview_date=event.get("date", "TBD"),
            interview_time=event.get("time", "TBD"),
            interview_link=event.get("meet_link", ""),
            interviewer=event.get("interviewer", "the hiring team"),
            calendar_link=event.get("calendar_link", ""),
        )
        subject = f"Interview Confirmed – {candidate.get('Position', 'the role')}"
        return self._send(candidate["Email"], subject, html)

    def send_reminder(
        self,
        candidate: dict[str, str],
        event: dict[str, Any],
    ) -> bool:
        """Send a 24-hour reminder before the interview."""
        html = self._render(
            "reminder.html",
            name=candidate.get("Name", "Candidate"),
            position=candidate.get("Position", "the role"),
            interview_date=event.get("date", "TBD"),
            interview_time=event.get("time", "TBD"),
            interview_link=event.get("meet_link", ""),
        )
        subject = f"Reminder: Your Interview Tomorrow – {candidate.get('Position', 'the role')}"
        return self._send(candidate["Email"], subject, html)

    def send_stage_update(
        self,
        candidate: dict[str, str],
        new_stage: str,
        extra_context: dict | None = None,
    ) -> bool:
        """Notify a candidate that they have moved to a new stage."""
        ctx = {
            "name": candidate.get("Name", "Candidate"),
            "position": candidate.get("Position", "the role"),
            "stage": new_stage,
            **(extra_context or {}),
        }
        html = self._render("stage_update.html", **ctx)
        subject = f"Update on Your Application – {candidate.get('Position', 'the role')}"
        return self._send(candidate["Email"], subject, html)

    # ── Team notifications ────────────────────────────────────────────────

    def notify_slack(self, message: str) -> bool:
        """Post a plain-text notification to the configured Slack webhook."""
        if not self._slack_url:
            logger.debug("Slack webhook not configured – skipping notification.")
            return False
        try:
            resp = requests.post(
                self._slack_url,
                json={"text": message},
                timeout=10,
            )
            resp.raise_for_status()
            return True
        except requests.RequestException as exc:
            logger.error("Slack notification failed: %s", exc)
            return False

    # ── Core send logic ───────────────────────────────────────────────────

    def _send(self, to_address: str, subject: str, html: str) -> bool:
        if self._provider == "sendgrid":
            return self._send_sendgrid(to_address, subject, html)
        if self._provider == "gmail":
            return self._send_gmail(to_address, subject, html)
        logger.error("Unknown email provider: %s", self._provider)
        return False

    def _send_sendgrid(self, to_address: str, subject: str, html: str) -> bool:
        api_key = self._cfg.get("sendgrid_api_key", "")
        if not api_key:
            logger.error("SendGrid API key not configured.")
            return False
        try:
            import sendgrid
            from sendgrid.helpers.mail import Mail, Email, To, Content

            sg = sendgrid.SendGridAPIClient(api_key=api_key)
            message = Mail(
                from_email=Email(self._from_addr, self._from_name),
                to_emails=To(to_address),
                subject=subject,
                html_content=Content("text/html", html),
            )
            message.reply_to = Email(self._reply_to)
            response = sg.client.mail.send.post(request_body=message.get())
            if response.status_code in (200, 202):
                logger.info("Email sent to %s via SendGrid.", to_address)
                return True
            logger.error(
                "SendGrid returned status %d for %s.", response.status_code, to_address
            )
            return False
        except Exception as exc:
            logger.exception("SendGrid send error: %s", exc)
            return False

    def _send_gmail(self, to_address: str, subject: str, html: str) -> bool:
        """Send via Gmail API using the same service-account credentials."""
        import base64
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText

        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds_file = self._google_credentials_file
        if not creds_file:
            logger.error("Gmail credentials file not configured (google.credentials_file).")
            return False

        try:
            creds = service_account.Credentials.from_service_account_file(
                creds_file,
                scopes=["https://www.googleapis.com/auth/gmail.send"],
                subject=self._from_addr,
            )
            service = build("gmail", "v1", credentials=creds)

            msg = MIMEMultipart("alternative")
            msg["From"] = f"{self._from_name} <{self._from_addr}>"
            msg["To"] = to_address
            msg["Subject"] = subject
            msg["Reply-To"] = self._reply_to
            msg.attach(MIMEText(html, "html"))

            raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
            service.users().messages().send(
                userId="me", body={"raw": raw}
            ).execute()
            logger.info("Email sent to %s via Gmail API.", to_address)
            return True
        except Exception as exc:
            logger.exception("Gmail send error: %s", exc)
            return False

    # ── Template rendering ────────────────────────────────────────────────

    def _render(self, template_name: str, **context) -> str:
        try:
            tmpl = self._jinja.get_template(template_name)
            return tmpl.render(**context)
        except Exception as exc:
            logger.error("Template render error for '%s': %s", template_name, exc)
            # Minimal fallback so the email still sends
            return (
                f"<p>Hi {context.get('name', 'Candidate')},</p>"
                f"<p>Please see the latest update regarding your application "
                f"for {context.get('position', 'the role')}.</p>"
            )
