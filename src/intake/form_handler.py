"""
form_handler.py
───────────────
Author: Lwando Tsomi

Parses inbound webhook payloads from Typeform and Google Forms
into a normalised CandidateSubmission dataclass.

Typeform webhooks:  POST /webhook/typeform
Google Forms:       POST /webhook/google-forms  (via Apps Script)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class CandidateSubmission:
    """Normalised candidate data extracted from a form submission."""

    candidate_id: str
    name: str
    email: str
    phone: str
    linkedin: str
    position: str
    source: str
    cv_url: str                     # direct-download URL from Google Drive / Typeform
    cv_filename: str
    screening_answers: dict[str, str] = field(default_factory=dict)
    submitted_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    raw_payload: dict = field(default_factory=dict, repr=False)


class TypeformHandler:
    """Parse Typeform webhook payloads and verify HMAC signatures."""

    # Maps common question titles to CandidateSubmission fields.
    # Customise these to match your actual Typeform field labels.
    FIELD_MAP = {
        "full name": "name",
        "name": "name",
        "email address": "email",
        "email": "email",
        "phone number": "phone",
        "phone": "phone",
        "linkedin": "linkedin",
        "linkedin url": "linkedin",
        "position": "position",
        "role": "position",
        "job title": "position",
        "how did you hear": "source",
        "source": "source",
    }

    def __init__(self, signing_secret: str = ""):
        self._secret = signing_secret

    # ── Signature verification ─────────────────────────────────────────

    def verify_signature(self, payload_bytes: bytes, sha256_header: str) -> bool:
        """Return True if the Typeform HMAC-SHA256 signature is valid."""
        if not self._secret:
            logger.warning("No Typeform signing secret set – skipping verification.")
            return True
        expected = hmac.HMAC(
            self._secret.encode(), payload_bytes, hashlib.sha256
        ).hexdigest()
        provided = sha256_header.replace("sha256=", "")
        return hmac.compare_digest(expected, provided)

    # ── Parsing ────────────────────────────────────────────────────────

    def parse(self, payload: dict[str, Any]) -> CandidateSubmission:
        """Extract fields from a Typeform webhook payload dict."""
        form_response = payload.get("form_response", {})
        answers: list[dict] = form_response.get("answers", [])
        definition: list[dict] = form_response.get("definition", {}).get("fields", [])

        # Build a lookup: field_id → field_title
        field_titles = {f["id"]: f["title"].lower() for f in definition}

        extracted: dict[str, str] = {}
        screening_answers: dict[str, str] = {}
        cv_url = ""
        cv_filename = ""

        for answer in answers:
            field_id = answer.get("field", {}).get("id", "")
            field_type = answer.get("type", "")
            title = field_titles.get(field_id, "unknown")

            value = self._extract_answer_value(answer, field_type)

            # Check for CV file upload
            if field_type == "file_url" or "cv" in title or "resume" in title:
                cv_url = value
                cv_filename = answer.get("file_url", "").split("/")[-1] or "cv.pdf"
                continue

            # Map known fields
            mapped = self.FIELD_MAP.get(title)
            if mapped:
                extracted[mapped] = value
            else:
                screening_answers[title] = value

        # Candidate ID: use Typeform response token if available
        candidate_id = form_response.get("token", self._generate_id(extracted))

        # Hidden fields can carry position/source set up in the survey
        hidden = form_response.get("hidden", {})
        position = extracted.get("position") or hidden.get("position", "unknown")
        source = extracted.get("source") or hidden.get("source", "direct")

        return CandidateSubmission(
            candidate_id=candidate_id,
            name=extracted.get("name", "Unknown"),
            email=extracted.get("email", ""),
            phone=extracted.get("phone", ""),
            linkedin=extracted.get("linkedin", ""),
            position=position,
            source=source,
            cv_url=cv_url,
            cv_filename=cv_filename or "cv.pdf",
            screening_answers=screening_answers,
            submitted_at=self._parse_date(form_response.get("submitted_at")),
            raw_payload=payload,
        )

    # ── Helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _extract_answer_value(answer: dict, field_type: str) -> str:
        """Return the string value for any Typeform answer type."""
        if field_type == "text":
            return answer.get("text", "")
        if field_type == "email":
            return answer.get("email", "")
        if field_type == "phone_number":
            return answer.get("phone_number", "")
        if field_type == "url":
            return answer.get("url", "")
        if field_type == "file_url":
            return answer.get("file_url", "")
        if field_type == "choice":
            return answer.get("choice", {}).get("label", "")
        if field_type == "choices":
            return ", ".join(answer.get("choices", {}).get("labels", []))
        if field_type == "number":
            return str(answer.get("number", ""))
        if field_type == "boolean":
            return "Yes" if answer.get("boolean") else "No"
        if field_type == "long_text":
            return answer.get("text", "")
        return str(answer)

    @staticmethod
    def _generate_id(data: dict) -> str:
        """Generate a deterministic ID from name + email when no token exists."""
        import uuid
        seed = f"{data.get('name', '')}{data.get('email', '')}"
        return str(uuid.uuid5(uuid.NAMESPACE_URL, seed))

    @staticmethod
    def _parse_date(date_str: str | None) -> datetime:
        if not date_str:
            return datetime.now(timezone.utc)
        try:
            return datetime.fromisoformat(date_str.replace("Z", "+00:00"))
        except ValueError:
            return datetime.now(timezone.utc)


class GoogleFormsHandler:
    """Parse payloads sent by a Google Apps Script form trigger."""

    def parse(self, payload: dict[str, Any]) -> CandidateSubmission:
        """
        Expected payload shape (set in your Apps Script onFormSubmit trigger):
        {
          "candidate_id": "...",
          "name": "...",
          "email": "...",
          "phone": "...",
          "linkedin": "...",
          "position": "...",
          "source": "...",
          "cv_url": "...",           // Google Drive file URL
          "cv_filename": "cv.pdf",
          "screening_answers": {...},
          "submitted_at": "2026-03-30T10:00:00Z"
        }
        """
        import uuid
        return CandidateSubmission(
            candidate_id=payload.get("candidate_id") or str(uuid.uuid4()),
            name=payload.get("name", "Unknown"),
            email=payload.get("email", ""),
            phone=payload.get("phone", ""),
            linkedin=payload.get("linkedin", ""),
            position=payload.get("position", "unknown"),
            source=payload.get("source", "google_forms"),
            cv_url=payload.get("cv_url", ""),
            cv_filename=payload.get("cv_filename", "cv.pdf"),
            screening_answers=payload.get("screening_answers", {}),
            submitted_at=TypeformHandler._parse_date(payload.get("submitted_at")),
            raw_payload=payload,
        )
