"""
conftest.py  –  shared pytest fixtures for the recruitment-automation test suite.
Author: Lwando Tsomi
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest


# ── Ensure we always use plain keyword matching in tests (no spaCy needed) ────

@pytest.fixture(autouse=True)
def no_spacy_in_tests(monkeypatch):
    """Force use_spacy=False for all tests so spaCy installation is not required."""
    monkeypatch.setenv("SPACY_DISABLED_FOR_TESTS", "1")


# ── Shared candidate dict ──────────────────────────────────────────────────────

@pytest.fixture
def sample_candidate() -> dict[str, str]:
    return {
        "Candidate ID": "test-cid-001",
        "Name": "Jane Doe",
        "Email": "jane.doe@example.com",
        "Phone": "+27 81 000 0000",
        "LinkedIn": "https://linkedin.com/in/janedoe",
        "Position": "Software Engineer",
        "Source": "LinkedIn",
        "Applied Date": "2026-03-30 09:00",
        "CV URL": "https://example.com/cv.pdf",
        "Screening Score": "75.0",
        "Screening Status": "Pass",
        "Assessment Score": "",
        "Assessment Status": "",
        "Assessment Sent Date": "",
        "Interview Date": "2026-04-05 10:00",
        "Interviewer": "hiring.manager@company.com",
        "Interview Status": "Scheduled",
        "Feedback": "",
        "Overall Stage": "Interview",
        "Notes": "",
        "Last Updated": "2026-03-30 09:00 UTC",
    }


# ── Shared config dict ────────────────────────────────────────────────────────

@pytest.fixture
def base_config() -> dict:
    return {
        "app": {
            "name": "Recruitment Automation System",
            "secret_key": "test-secret",
            "base_url": "http://localhost:8080",
        },
        "google": {"credentials_file": "fake/path.json"},
        "sheets": {
            "spreadsheet_id": "fake-sheet-id",
            "pipeline_sheet": "Pipeline",
            "columns": [
                "Candidate ID", "Name", "Email", "Phone", "LinkedIn",
                "Position", "Source", "Applied Date", "CV URL",
                "Screening Score", "Screening Status",
                "Assessment Score", "Assessment Status", "Assessment Sent Date",
                "Interview Date", "Interviewer", "Interview Status",
                "Feedback", "Overall Stage", "Notes", "Last Updated",
            ],
        },
        "calendar": {
            "calendar_id": "primary",
            "interview_duration_minutes": 60,
            "buffer_minutes": 15,
            "timezone": "Africa/Johannesburg",
            "working_hours": {"start": "09:00", "end": "17:00"},
            "working_days": [0, 1, 2, 3, 4],
        },
        "email": {
            "provider": "sendgrid",
            "sendgrid_api_key": "SG.test",
            "from_name": "Talent Team",
            "from_address": "talent@example.com",
            "reply_to": "talent@example.com",
            "templates_dir": "templates/emails",
        },
        "screening": {
            "pass_threshold": 60,
            "rejection_threshold": 30,
            "use_spacy": False,
        },
        "assessment": {
            "pass_threshold": 65,
            "deadline_days": 3,
            "typeform_base_url": "https://form.typeform.com/to",
        },
        "scheduling": {
            "use_calendly": False,
        },
        "webhooks": {
            "typeform_secret": "test-secret",
            "calendly_secret": "test-cal-secret",
        },
        "roles": {
            "software_engineer": {
                "title": "Software Engineer",
                "must_have": ["Python", "software development", "version control"],
                "nice_to_have": ["Docker", "AWS", "REST API"],
                "min_experience_years": 3,
                "assessment_form_id": "abc123",
            }
        },
        "notifications": {"slack_webhook_url": ""},
    }
