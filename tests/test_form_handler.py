"""
tests/test_form_handler.py
───────────────────────────
Unit tests for TypeformHandler and GoogleFormsHandler.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.intake.form_handler import (
    CandidateSubmission,
    GoogleFormsHandler,
    TypeformHandler,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_payload(
    *,
    answers: list | None = None,
    fields: list | None = None,
    token: str = "tf-tok-001",
    submitted_at: str = "2026-04-01T10:00:00Z",
    hidden: dict | None = None,
) -> dict:
    """Build a minimal valid Typeform webhook payload."""
    return {
        "form_response": {
            "token": token,
            "submitted_at": submitted_at,
            "definition": {"fields": fields or []},
            "answers": answers or [],
            "hidden": hidden or {},
        }
    }


def _field(fid: str, title: str) -> dict:
    return {"id": fid, "title": title}


def _answer(fid: str, value: str, field_type: str = "text") -> dict:
    mapping = {
        "text": "text",
        "email": "email",
        "phone_number": "phone_number",
        "url": "url",
        "file_url": "file_url",
        "long_text": "text",
    }
    key = mapping.get(field_type, "text")
    return {"field": {"id": fid}, "type": field_type, key: value}


def _choice_answer(fid: str, label: str) -> dict:
    return {"field": {"id": fid}, "type": "choice", "choice": {"label": label}}


def _choices_answer(fid: str, labels: list[str]) -> dict:
    return {"field": {"id": fid}, "type": "choices", "choices": {"labels": labels}}


def _bool_answer(fid: str, value: bool) -> dict:
    return {"field": {"id": fid}, "type": "boolean", "boolean": value}


def _number_answer(fid: str, value: int) -> dict:
    return {"field": {"id": fid}, "type": "number", "number": value}


# ── TypeformHandler.verify_signature ─────────────────────────────────────────

class TestVerifySignature:
    def test_no_secret_always_true(self):
        handler = TypeformHandler("")
        assert handler.verify_signature(b"anything", "sha256=wrong") is True

    def test_correct_signature(self):
        import hashlib
        import hmac as _hmac

        secret = "signing-secret"
        payload = b'{"event":"form_response"}'
        sig = "sha256=" + _hmac.HMAC(secret.encode(), payload, hashlib.sha256).hexdigest()
        handler = TypeformHandler(secret)
        assert handler.verify_signature(payload, sig) is True

    def test_wrong_signature_fails(self):
        handler = TypeformHandler("real-secret")
        assert handler.verify_signature(b"payload", "sha256=abc123") is False


# ── TypeformHandler.parse – field mapping ─────────────────────────────────────

class TestTypeformParse:
    def test_name_mapped(self):
        payload = _make_payload(
            fields=[_field("f1", "Full Name")],
            answers=[_answer("f1", "Alice Smith")],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.name == "Alice Smith"

    def test_email_mapped(self):
        payload = _make_payload(
            fields=[_field("f1", "Email Address")],
            answers=[_answer("f1", "alice@example.com", field_type="email")],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.email == "alice@example.com"

    def test_phone_mapped(self):
        payload = _make_payload(
            fields=[_field("f1", "Phone Number")],
            answers=[_answer("f1", "+27 81 000 0000", field_type="phone_number")],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.phone == "+27 81 000 0000"

    def test_linkedin_mapped(self):
        payload = _make_payload(
            fields=[_field("f1", "LinkedIn URL")],
            answers=[_answer("f1", "https://linkedin.com/in/alice", field_type="url")],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.linkedin == "https://linkedin.com/in/alice"

    def test_unknown_field_goes_to_screening_answers(self):
        payload = _make_payload(
            fields=[_field("f1", "Describe your experience with Docker")],
            answers=[_answer("f1", "3 years")],
        )
        sub = TypeformHandler().parse(payload)
        assert "describe your experience with docker" in sub.screening_answers

    def test_token_used_as_candidate_id(self):
        payload = _make_payload(token="unique-token-xyz")
        sub = TypeformHandler().parse(payload)
        assert sub.candidate_id == "unique-token-xyz"

    def test_position_from_hidden_field(self):
        payload = _make_payload(hidden={"position": "Data Engineer"})
        sub = TypeformHandler().parse(payload)
        assert sub.position == "Data Engineer"

    def test_source_from_hidden_field(self):
        payload = _make_payload(hidden={"source": "LinkedIn"})
        sub = TypeformHandler().parse(payload)
        assert sub.source == "LinkedIn"

    def test_submitted_at_parsed(self):
        payload = _make_payload(submitted_at="2026-04-01T10:30:00Z")
        sub = TypeformHandler().parse(payload)
        assert sub.submitted_at.year == 2026
        assert sub.submitted_at.month == 4

    def test_submitted_at_invalid_falls_back(self):
        payload = _make_payload(submitted_at="not-a-date")
        sub = TypeformHandler().parse(payload)
        assert sub.submitted_at is not None

    def test_returns_candidate_submission_instance(self):
        sub = TypeformHandler().parse(_make_payload())
        assert isinstance(sub, CandidateSubmission)

    def test_raw_payload_stored(self):
        payload = _make_payload(token="t1")
        sub = TypeformHandler().parse(payload)
        assert sub.raw_payload == payload


# ── TypeformHandler._extract_answer_value ─────────────────────────────────────

class TestExtractAnswerValue:
    def _val(self, answer: dict, field_type: str) -> str:
        return TypeformHandler._extract_answer_value(answer, field_type)

    def test_text(self):
        assert self._val({"text": "hello"}, "text") == "hello"

    def test_email(self):
        assert self._val({"email": "a@b.com"}, "email") == "a@b.com"

    def test_phone_number(self):
        assert self._val({"phone_number": "+1234"}, "phone_number") == "+1234"

    def test_url(self):
        assert self._val({"url": "https://x.com"}, "url") == "https://x.com"

    def test_file_url(self):
        assert self._val({"file_url": "https://cdn.typeform.com/cv.pdf"}, "file_url") == "https://cdn.typeform.com/cv.pdf"

    def test_choice(self):
        assert self._val({"choice": {"label": "Option A"}}, "choice") == "Option A"

    def test_choices_joined(self):
        ans = {"choices": {"labels": ["Python", "JavaScript", "Docker"]}}
        result = self._val(ans, "choices")
        assert result == "Python, JavaScript, Docker"

    def test_choices_empty_labels(self):
        assert self._val({"choices": {"labels": []}}, "choices") == ""

    def test_boolean_true(self):
        assert self._val({"boolean": True}, "boolean") == "Yes"

    def test_boolean_false(self):
        assert self._val({"boolean": False}, "boolean") == "No"

    def test_number(self):
        assert self._val({"number": 5}, "number") == "5"

    def test_long_text(self):
        assert self._val({"text": "A long paragraph"}, "long_text") == "A long paragraph"


# ── TypeformHandler.parse – CV file detection ─────────────────────────────────

class TestCVDetection:
    def test_file_url_type_detected_as_cv(self):
        payload = _make_payload(
            fields=[_field("f1", "Upload your CV")],
            answers=[{
                "field": {"id": "f1"},
                "type": "file_url",
                "file_url": "https://cdn.typeform.com/uploads/cv.pdf",
            }],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.cv_url == "https://cdn.typeform.com/uploads/cv.pdf"

    def test_title_containing_cv_detected(self):
        payload = _make_payload(
            fields=[_field("f1", "CV / Resume")],
            answers=[_answer("f1", "https://example.com/resume.pdf", field_type="url")],
        )
        sub = TypeformHandler().parse(payload)
        assert sub.cv_url == "https://example.com/resume.pdf"


# ── GoogleFormsHandler ────────────────────────────────────────────────────────

class TestGoogleFormsHandler:
    def _valid_payload(self) -> dict:
        return {
            "candidate_id": "gf-001",
            "name": "Bob Builder",
            "email": "bob@example.com",
            "phone": "+27 72 000 0000",
            "linkedin": "https://linkedin.com/in/bob",
            "position": "Software Engineer",
            "source": "google_forms",
            "cv_url": "https://drive.google.com/file/cv.pdf",
            "cv_filename": "bob_cv.pdf",
            "screening_answers": {"years_experience": "4"},
            "submitted_at": "2026-04-01T09:00:00Z",
        }

    def test_returns_candidate_submission(self):
        sub = GoogleFormsHandler().parse(self._valid_payload())
        assert isinstance(sub, CandidateSubmission)

    def test_all_fields_mapped(self):
        sub = GoogleFormsHandler().parse(self._valid_payload())
        assert sub.candidate_id == "gf-001"
        assert sub.name == "Bob Builder"
        assert sub.email == "bob@example.com"
        assert sub.phone == "+27 72 000 0000"
        assert sub.position == "Software Engineer"
        assert sub.cv_url == "https://drive.google.com/file/cv.pdf"
        assert sub.cv_filename == "bob_cv.pdf"

    def test_screening_answers_preserved(self):
        sub = GoogleFormsHandler().parse(self._valid_payload())
        assert sub.screening_answers["years_experience"] == "4"

    def test_missing_candidate_id_generates_one(self):
        payload = {**self._valid_payload(), "candidate_id": ""}
        sub = GoogleFormsHandler().parse(payload)
        assert len(sub.candidate_id) > 0

    def test_submitted_at_parsed(self):
        sub = GoogleFormsHandler().parse(self._valid_payload())
        assert sub.submitted_at.year == 2026

    def test_default_source_when_missing(self):
        payload = {**self._valid_payload()}
        del payload["source"]
        sub = GoogleFormsHandler().parse(payload)
        assert sub.source == "google_forms"

    def test_default_cv_filename_when_missing(self):
        payload = {**self._valid_payload()}
        del payload["cv_filename"]
        sub = GoogleFormsHandler().parse(payload)
        assert sub.cv_filename == "cv.pdf"

    def test_raw_payload_stored(self):
        payload = self._valid_payload()
        sub = GoogleFormsHandler().parse(payload)
        assert sub.raw_payload == payload
