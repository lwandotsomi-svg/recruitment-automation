"""
tests/test_email_manager.py
────────────────────────────
Unit tests for EmailManager.
All external HTTP calls (SendGrid, Slack) and filesystem/template loading
are mocked so no real credentials are needed.
"""
from __future__ import annotations

from unittest.mock import MagicMock, patch, PropertyMock

import pytest
import requests

from src.communications.email_manager import EmailManager


# ── Shared helpers ────────────────────────────────────────────────────────────

def _make_manager(config: dict, templates_dir: str | None = None) -> EmailManager:
    """Build an EmailManager, optionally overriding the templates directory."""
    if templates_dir is not None:
        config = {**config, "email": {**config["email"], "templates_dir": templates_dir}}
    return EmailManager(config)


def _mock_render(manager: EmailManager, html: str = "<p>test</p>"):
    """Patch the Jinja render so no template files need to exist."""
    manager._render = MagicMock(return_value=html)
    return manager


# ── __init__ ────────────────────────────────────────────────────────────────--

class TestInit:
    def test_stores_provider(self, base_config):
        mgr = EmailManager(base_config)
        assert mgr._provider == "sendgrid"

    def test_stores_google_credentials_file(self, base_config):
        mgr = EmailManager(base_config)
        assert mgr._google_credentials_file == "fake/path.json"

    def test_missing_google_section_does_not_raise(self, base_config):
        cfg = {**base_config}
        del cfg["google"]
        mgr = EmailManager(cfg)
        assert mgr._google_credentials_file == ""

    def test_slack_url_read_from_notifications(self, base_config):
        cfg = {**base_config, "notifications": {"slack_webhook_url": "https://hooks.slack.com/test"}}
        mgr = EmailManager(cfg)
        assert mgr._slack_url == "https://hooks.slack.com/test"


# ── notify_slack ─────────────────────────────────────────────────────────────

class TestNotifySlack:
    def test_no_url_returns_false(self, base_config):
        mgr = EmailManager(base_config)  # slack_webhook_url=""
        assert mgr.notify_slack("hello") is False

    def test_posts_to_slack_url(self, base_config):
        cfg = {**base_config, "notifications": {"slack_webhook_url": "https://hooks.slack.com/x"}}
        mgr = EmailManager(cfg)

        with patch("requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.raise_for_status.return_value = None
            mock_post.return_value = mock_resp

            result = mgr.notify_slack("Pipeline update!")

        assert result is True
        mock_post.assert_called_once()
        _, kwargs = mock_post.call_args
        assert kwargs["json"]["text"] == "Pipeline update!"

    def test_returns_false_on_request_error(self, base_config):
        cfg = {**base_config, "notifications": {"slack_webhook_url": "https://hooks.slack.com/x"}}
        mgr = EmailManager(cfg)

        with patch("requests.post", side_effect=requests.RequestException("timeout")):
            result = mgr.notify_slack("msg")

        assert result is False


# ── _send router ──────────────────────────────────────────────────────────────

class TestSendRouter:
    def test_delegates_to_sendgrid(self, base_config):
        mgr = EmailManager(base_config)
        with patch.object(mgr, "_send_sendgrid", return_value=True) as mock_sg:
            mgr._send("a@b.com", "subj", "<p>hi</p>")
        mock_sg.assert_called_once_with("a@b.com", "subj", "<p>hi</p>")

    def test_delegates_to_gmail(self, base_config):
        cfg = {**base_config, "email": {**base_config["email"], "provider": "gmail"}}
        mgr = EmailManager(cfg)
        with patch.object(mgr, "_send_gmail", return_value=True) as mock_gm:
            mgr._send("a@b.com", "subj", "<p>hi</p>")
        mock_gm.assert_called_once()

    def test_unknown_provider_returns_false(self, base_config):
        cfg = {**base_config, "email": {**base_config["email"], "provider": "pigeon_mail"}}
        mgr = EmailManager(cfg)
        assert mgr._send("a@b.com", "subj", "<p>x</p>") is False


# ── _send_sendgrid ────────────────────────────────────────────────────────────

class TestSendSendGrid:
    def test_missing_api_key_returns_false(self, base_config):
        cfg = {**base_config, "email": {**base_config["email"], "sendgrid_api_key": ""}}
        mgr = EmailManager(cfg)
        assert mgr._send_sendgrid("a@b.com", "s", "<p/>") is False

    def test_success_on_202(self, base_config):
        mgr = EmailManager(base_config)

        mock_sg_client = MagicMock()
        mock_sg_client.client.mail.send.post.return_value = MagicMock(status_code=202)

        with patch("sendgrid.SendGridAPIClient", return_value=mock_sg_client):
            result = mgr._send_sendgrid("a@b.com", "Hello", "<p>hi</p>")

        assert result is True

    def test_non_2xx_returns_false(self, base_config):
        mgr = EmailManager(base_config)

        mock_sg_client = MagicMock()
        mock_sg_client.client.mail.send.post.return_value = MagicMock(status_code=400)

        with patch("sendgrid.SendGridAPIClient", return_value=mock_sg_client):
            result = mgr._send_sendgrid("a@b.com", "Hello", "<p>hi</p>")

        assert result is False

    def test_exception_returns_false(self, base_config):
        mgr = EmailManager(base_config)
        with patch("sendgrid.SendGridAPIClient", side_effect=Exception("boom")):
            result = mgr._send_sendgrid("a@b.com", "s", "<p/>")
        assert result is False


# ── _send_gmail ───────────────────────────────────────────────────────────────

class TestSendGmail:
    def test_missing_credentials_file_returns_false(self, base_config):
        cfg = {**base_config, "google": {"credentials_file": ""}}
        mgr = EmailManager(cfg)
        assert mgr._send_gmail("a@b.com", "sub", "<p/>") is False

    def test_uses_google_credentials_file_not_email_config(self, base_config):
        """Regression test: Gmail must read creds from google.credentials_file, not email config."""
        mgr = EmailManager(base_config)
        assert mgr._google_credentials_file == "fake/path.json"


# ── Public email senders ──────────────────────────────────────────────────────

class TestPublicSenders:
    """Verify each public sender builds a subject, calls _render, and calls _send."""

    def _mgr(self, base_config: dict) -> EmailManager:
        mgr = EmailManager(base_config)
        _mock_render(mgr)
        mgr._send = MagicMock(return_value=True)
        return mgr

    def test_send_rejection(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        result = mgr.send_rejection(sample_candidate)
        assert result is True
        mgr._render.assert_called_once()
        called_template = mgr._render.call_args[0][0]
        assert called_template == "rejection.html"

    def test_send_rejection_subject_contains_position(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        mgr.send_rejection(sample_candidate)
        subject = mgr._send.call_args[0][1]
        assert sample_candidate["Position"] in subject

    def test_send_assessment_invite(self, base_config, sample_candidate):
        from datetime import datetime, timezone

        mgr = self._mgr(base_config)
        deadline = datetime(2026, 4, 10, tzinfo=timezone.utc)
        result = mgr.send_assessment_invite(sample_candidate, "https://typeform.link", deadline)
        assert result is True
        assert mgr._render.call_args[0][0] == "assessment_invite.html"

    def test_send_interview_invite(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        event = {
            "date": "Monday, 05 April 2026",
            "time": "10:00",
            "meet_link": "https://meet.google.com/abc",
            "interviewer": "hiring.manager@company.com",
            "calendar_link": "",
        }
        result = mgr.send_interview_invite(sample_candidate, event)
        assert result is True
        assert mgr._render.call_args[0][0] == "interview_invite.html"

    def test_send_reminder(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        event = {"date": "Monday", "time": "10:00", "meet_link": "https://meet.google.com/x"}
        result = mgr.send_reminder(sample_candidate, event)
        assert result is True
        assert mgr._render.call_args[0][0] == "reminder.html"

    def test_send_stage_update(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        result = mgr.send_stage_update(sample_candidate, "Interview")
        assert result is True
        assert mgr._render.call_args[0][0] == "stage_update.html"

    def test_send_stage_update_passes_extra_context(self, base_config, sample_candidate):
        mgr = self._mgr(base_config)
        mgr.send_stage_update(sample_candidate, "Offer", extra_context={"offer_amount": "R50 000"})
        render_kwargs = mgr._render.call_args[1]
        assert render_kwargs.get("offer_amount") == "R50 000"


# ── Template _render fallback ─────────────────────────────────────────────────

class TestRenderFallback:
    def test_bad_template_returns_fallback_html(self, base_config):
        mgr = EmailManager(base_config)
        html = mgr._render("nonexistent_template.html", name="Alice", position="Dev")
        assert "Alice" in html
        assert "Dev" in html
