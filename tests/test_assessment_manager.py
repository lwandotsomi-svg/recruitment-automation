"""
tests/test_assessment_manager.py
──────────────────────────────────
Unit tests for AssessmentManager and AssessmentResult.
"""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from src.assessment.assessment_manager import AssessmentManager, AssessmentResult


# ── AssessmentResult ──────────────────────────────────────────────────────────

class TestAssessmentResult:
    def _make(self, percentage: float, threshold: float = 65.0) -> AssessmentResult:
        return AssessmentResult(
            candidate_id="c-001",
            email="a@b.com",
            score=percentage,
            max_score=100.0,
            percentage=percentage,
            submitted_at=datetime(2026, 4, 1, 10, 0, tzinfo=timezone.utc),
            raw_payload={},
            pass_threshold=threshold,
        )

    def test_pass_above_threshold(self):
        assert self._make(70.0).passed is True

    def test_pass_exactly_at_threshold(self):
        assert self._make(65.0).passed is True

    def test_fail_below_threshold(self):
        assert self._make(64.9).passed is False

    def test_custom_threshold(self):
        assert self._make(50.0, threshold=50.0).passed is True
        assert self._make(49.9, threshold=50.0).passed is False


# ── AssessmentManager._build_typeform_link ────────────────────────────────────

class TestBuildTypeformLink:
    def _manager(self, config: dict) -> AssessmentManager:
        return AssessmentManager(config, MagicMock(), MagicMock())

    def test_uses_question_mark_not_hash(self, base_config):
        mgr = self._manager(base_config)
        link = mgr._build_typeform_link(
            form_id="form123",
            candidate_id="c-001",
            email="a@b.com",
            position="Software Engineer",
        )
        assert "?" in link
        assert "#" not in link

    def test_link_contains_candidate_id(self, base_config):
        mgr = self._manager(base_config)
        link = mgr._build_typeform_link("f1", "c-999", "x@y.com", "Engineer")
        assert "candidate_id=c-999" in link

    def test_link_contains_encoded_email(self, base_config):
        mgr = self._manager(base_config)
        link = mgr._build_typeform_link("f1", "c-1", "user+tag@example.com", "Dev")
        assert "email=" in link

    def test_link_contains_position(self, base_config):
        mgr = self._manager(base_config)
        link = mgr._build_typeform_link("f1", "c-1", "a@b.com", "Software Engineer")
        assert "position=" in link

    def test_form_id_in_path(self, base_config):
        mgr = self._manager(base_config)
        link = mgr._build_typeform_link("myFormXYZ", "c-1", "a@b.com", "Dev")
        assert "/myFormXYZ" in link


# ── AssessmentManager._parse_typeform_result ─────────────────────────────────

class TestParseTypeformResult:
    def _valid_payload(
        self,
        score: float = 80.0,
        max_score: float = 100.0,
        candidate_id: str = "c-001",
        email: str = "a@b.com",
    ) -> dict:
        return {
            "form_response": {
                "calculated": {"score": score, "max_score": max_score},
                "hidden": {"candidate_id": candidate_id, "email": email},
                "submitted_at": "2026-04-01T10:00:00Z",
            }
        }

    def test_returns_assessment_result(self):
        result = AssessmentManager._parse_typeform_result(self._valid_payload())
        assert isinstance(result, AssessmentResult)

    def test_score_fields(self):
        result = AssessmentManager._parse_typeform_result(
            self._valid_payload(score=70, max_score=100)
        )
        assert result.score == 70.0
        assert result.max_score == 100.0
        assert result.percentage == 70.0

    def test_percentage_calculation(self):
        result = AssessmentManager._parse_typeform_result(
            self._valid_payload(score=50, max_score=200)
        )
        assert result.percentage == 25.0

    def test_candidate_fields(self):
        result = AssessmentManager._parse_typeform_result(
            self._valid_payload(candidate_id="x-999", email="z@test.com")
        )
        assert result.candidate_id == "x-999"
        assert result.email == "z@test.com"

    def test_max_score_zero_returns_zero_percentage(self):
        payload = self._valid_payload(score=10, max_score=0)
        result = AssessmentManager._parse_typeform_result(payload)
        assert result.percentage == 0.0

    def test_passes_threshold_to_result(self):
        result = AssessmentManager._parse_typeform_result(
            self._valid_payload(score=60), pass_threshold=70.0
        )
        assert result._pass_threshold == 70.0

    def test_returns_none_on_malformed_payload(self):
        assert AssessmentManager._parse_typeform_result({}) is None
        assert AssessmentManager._parse_typeform_result({"junk": 1}) is None

    def test_falls_back_submitted_at_on_invalid_date(self):
        payload = self._valid_payload()
        payload["form_response"]["submitted_at"] = "not-a-date"
        result = AssessmentManager._parse_typeform_result(payload)
        assert result is not None
        assert result.submitted_at is not None


# ── AssessmentManager.verify_signature ───────────────────────────────────────

class TestVerifySignature:
    def test_no_secret_always_passes(self, base_config):
        cfg = {**base_config}
        cfg["webhooks"] = {"typeform_secret": ""}
        mgr = AssessmentManager(cfg, MagicMock(), MagicMock())
        assert mgr.verify_signature(b"payload", "sha256=anything") is True

    def test_correct_signature_passes(self, base_config):
        import hashlib
        import hmac as _hmac

        secret = "my-secret"
        payload = b'{"event":"quiz_result"}'
        cfg = {**base_config}
        cfg["webhooks"] = {"typeform_secret": secret}
        mgr = AssessmentManager(cfg, MagicMock(), MagicMock())

        sig = "sha256=" + _hmac.HMAC(secret.encode(), payload, hashlib.sha256).hexdigest()
        assert mgr.verify_signature(payload, sig) is True

    def test_wrong_signature_fails(self, base_config):
        import hashlib
        import hmac as _hmac

        cfg = {**base_config}
        cfg["webhooks"] = {"typeform_secret": "real-secret"}
        mgr = AssessmentManager(cfg, MagicMock(), MagicMock())
        assert mgr.verify_signature(b"payload", "sha256=wrong") is False


# ── AssessmentManager.send_assessment ────────────────────────────────────────

class TestSendAssessment:
    def test_returns_false_when_no_form_id(self, base_config, sample_candidate):
        cfg = {**base_config}
        cfg["roles"] = {}  # no role → no form_id
        mgr = AssessmentManager(cfg, MagicMock(), MagicMock())
        assert mgr.send_assessment(sample_candidate) is False

    def test_calls_send_assessment_invite(self, base_config, sample_candidate):
        mock_mailer = MagicMock()
        mock_mailer.send_assessment_invite.return_value = True
        mock_sheets = MagicMock()

        mgr = AssessmentManager(base_config, mock_sheets, mock_mailer)
        result = mgr.send_assessment(sample_candidate)

        assert result is True
        mock_mailer.send_assessment_invite.assert_called_once()

    def test_updates_sheets_on_success(self, base_config, sample_candidate):
        mock_mailer = MagicMock()
        mock_mailer.send_assessment_invite.return_value = True
        mock_sheets = MagicMock()

        mgr = AssessmentManager(base_config, mock_sheets, mock_mailer)
        mgr.send_assessment(sample_candidate)

        update_call_kwargs = mock_sheets.update_fields.call_args[0][1]
        assert update_call_kwargs["Assessment Status"] == "Sent"
        assert update_call_kwargs["Overall Stage"] == "Assessment"

    def test_no_sheets_update_on_email_failure(self, base_config, sample_candidate):
        mock_mailer = MagicMock()
        mock_mailer.send_assessment_invite.return_value = False
        mock_sheets = MagicMock()

        mgr = AssessmentManager(base_config, mock_sheets, mock_mailer)
        result = mgr.send_assessment(sample_candidate)

        assert result is False
        mock_sheets.update_fields.assert_not_called()


# ── AssessmentManager.handle_result ──────────────────────────────────────────

class TestHandleResult:
    def _valid_payload(self, score: float = 80.0) -> dict:
        return {
            "form_response": {
                "calculated": {"score": score, "max_score": 100.0},
                "hidden": {"candidate_id": "test-cid-001", "email": "jane.doe@example.com"},
                "submitted_at": "2026-04-01T10:00:00Z",
            }
        }

    def test_pass_advances_to_interview_scheduling(self, base_config, sample_candidate):
        mock_sheets = MagicMock()
        mock_sheets.get_candidate_by_id.return_value = sample_candidate
        mock_mailer = MagicMock()

        mgr = AssessmentManager(base_config, mock_sheets, mock_mailer)
        result = mgr.handle_result(self._valid_payload(score=80))

        assert result is not None
        update_kwargs = mock_sheets.update_fields.call_args[0][1]
        assert update_kwargs["Overall Stage"] == "Interview Scheduling"
        assert update_kwargs["Assessment Status"] == "Pass"

    def test_fail_sends_rejection(self, base_config, sample_candidate):
        mock_sheets = MagicMock()
        mock_sheets.get_candidate_by_id.return_value = sample_candidate
        mock_mailer = MagicMock()

        mgr = AssessmentManager(base_config, mock_sheets, mock_mailer)
        mgr.handle_result(self._valid_payload(score=20))

        mock_mailer.send_rejection.assert_called_once_with(sample_candidate)
        update_kwargs = mock_sheets.update_fields.call_args[0][1]
        assert update_kwargs["Overall Stage"] == "Rejected"

    def test_returns_none_on_invalid_payload(self, base_config):
        mgr = AssessmentManager(base_config, MagicMock(), MagicMock())
        assert mgr.handle_result({}) is None

    def test_unknown_candidate_still_returns_result(self, base_config):
        mock_sheets = MagicMock()
        mock_sheets.get_candidate_by_id.return_value = None
        mgr = AssessmentManager(base_config, mock_sheets, MagicMock())
        result = mgr.handle_result(self._valid_payload())
        assert isinstance(result, AssessmentResult)
