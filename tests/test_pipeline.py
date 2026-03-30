"""
test_pipeline.py
─────────────────
Integration-style tests for the full new-application pipeline
using a mocked Google Sheets service.
"""

import pytest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch, PropertyMock

from src.intake.form_handler import CandidateSubmission
from src.screening.scorer import ScoreResult


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_submission(**overrides) -> CandidateSubmission:
    defaults = dict(
        candidate_id="test-cid-001",
        name="Jane Doe",
        email="jane.doe@example.com",
        phone="+27 81 000 0000",
        linkedin="https://linkedin.com/in/janedoe",
        position="Software Engineer",
        source="LinkedIn",
        cv_url="https://example.com/cv.pdf",
        cv_filename="cv.pdf",
        screening_answers={},
        submitted_at=datetime(2026, 3, 30, 9, 0, tzinfo=timezone.utc),
    )
    defaults.update(overrides)
    return CandidateSubmission(**defaults)


def make_score(score=75.0, decision="pass") -> ScoreResult:
    return ScoreResult(
        score=score,
        decision=decision,
        must_have_found=["Python", "software development"],
        must_have_missing=["version control"] if score < 60 else [],
        nice_to_have_found=["Docker", "AWS"],
        experience_years=5.0,
        breakdown={"must_have": 33, "nice_to_have": 28, "experience": 14},
    )


# ── SheetsManager unit tests (mocked Google API) ───────────────────────────

class TestSheetsManagerBuildRow:
    """Test that _build_row maps fields to the correct column positions."""

    def _make_mgr(self):
        from src.pipeline.sheets_manager import SheetsManager
        cfg = {
            "sheets": {
                "spreadsheet_id": "fake-id",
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
            "google": {"credentials_file": "fake/path.json"},
        }
        with patch("src.pipeline.sheets_manager.SheetsManager._build_service"):
            mgr = SheetsManager(cfg)
        return mgr

    def test_candidate_id_at_index_0(self):
        mgr = self._make_mgr()
        sub = make_submission()
        score = make_score()
        row = mgr._build_row(sub, score)
        assert row[0] == "test-cid-001"

    def test_email_in_correct_position(self):
        mgr = self._make_mgr()
        sub = make_submission()
        score = make_score()
        row = mgr._build_row(sub, score)
        email_idx = mgr._col_index["Email"]
        assert row[email_idx] == "jane.doe@example.com"

    def test_screening_score_in_correct_position(self):
        mgr = self._make_mgr()
        sub = make_submission()
        score = make_score(score=82.5)
        row = mgr._build_row(sub, score)
        score_idx = mgr._col_index["Screening Score"]
        assert row[score_idx] == "82.5"

    def test_overall_stage_defaults_to_applied(self):
        mgr = self._make_mgr()
        sub = make_submission()
        score = make_score()
        row = mgr._build_row(sub, score)
        stage_idx = mgr._col_index["Overall Stage"]
        assert row[stage_idx] == "Applied"

    def test_row_length_matches_column_count(self):
        mgr = self._make_mgr()
        sub = make_submission()
        score = make_score()
        row = mgr._build_row(sub, score)
        assert len(row) == len(mgr._columns)


class TestColLetter:
    """Test spreadsheet column letter conversion."""

    @pytest.mark.parametrize("idx,expected", [
        (0, "A"), (1, "B"), (25, "Z"), (26, "AA"), (27, "AB"), (51, "AZ"), (52, "BA"),
    ])
    def test_col_letter(self, idx, expected):
        from src.pipeline.sheets_manager import SheetsManager
        assert SheetsManager._col_letter(idx) == expected


# ── TypeformHandler parsing tests ────────────────────────────────────────────

class TestTypeformHandler:
    def _build_payload(self, answers=None, hidden=None, token="tok-123"):
        from src.intake.form_handler import TypeformHandler
        payload = {
            "form_response": {
                "token": token,
                "submitted_at": "2026-03-30T09:00:00Z",
                "hidden": hidden or {"position": "Software Engineer", "source": "LinkedIn"},
                "definition": {
                    "fields": [
                        {"id": "f1", "title": "Full Name"},
                        {"id": "f2", "title": "Email Address"},
                        {"id": "f3", "title": "Phone Number"},
                    ]
                },
                "answers": answers or [
                    {"field": {"id": "f1"}, "type": "text", "text": "Jane Doe"},
                    {"field": {"id": "f2"}, "type": "email", "email": "jane@example.com"},
                    {"field": {"id": "f3"}, "type": "phone_number", "phone_number": "+27810000000"},
                ],
            }
        }
        return payload

    def test_parses_name(self):
        from src.intake.form_handler import TypeformHandler
        handler = TypeformHandler()
        payload = self._build_payload()
        sub = handler.parse(payload)
        assert sub.name == "Jane Doe"

    def test_parses_email(self):
        from src.intake.form_handler import TypeformHandler
        handler = TypeformHandler()
        payload = self._build_payload()
        sub = handler.parse(payload)
        assert sub.email == "jane@example.com"

    def test_uses_token_as_candidate_id(self):
        from src.intake.form_handler import TypeformHandler
        handler = TypeformHandler()
        payload = self._build_payload(token="unique-tok")
        sub = handler.parse(payload)
        assert sub.candidate_id == "unique-tok"

    def test_reads_position_from_hidden_fields(self):
        from src.intake.form_handler import TypeformHandler
        handler = TypeformHandler()
        payload = self._build_payload(hidden={"position": "Data Analyst"})
        sub = handler.parse(payload)
        assert sub.position == "Data Analyst"
