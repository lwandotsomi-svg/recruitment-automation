"""
sheets_manager.py
──────────────────
Author: Lwando Tsomi

Google Sheets pipeline tracker – the CRM backbone of the system.

Responsibilities
----------------
  • Add a new candidate row when a form submission arrives.
  • Update specific fields as candidates progress through stages.
  • Query candidate rows by email, ID, or stage.
  • Generate a simple stage-count summary for reporting.

Column layout is driven by config → sheets → columns (see config.yaml).

Usage
-----
    from src.pipeline.sheets_manager import SheetsManager
    from src.config_loader import CONFIG

    mgr = SheetsManager(CONFIG)
    mgr.add_candidate(submission, score_result)
    mgr.update_stage("cid123", "Assessment")
    mgr.update_fields("cid123", {"Assessment Score": 78, "Assessment Status": "Pass"})
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from src.intake.form_handler import CandidateSubmission
from src.screening.scorer import ScoreResult

logger = logging.getLogger(__name__)


class SheetsManager:
    """Read and write the Google Sheets recruitment pipeline tracker."""

    SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

    def __init__(self, config: dict):
        self._cfg = config["sheets"]
        self._spreadsheet_id: str = self._cfg["spreadsheet_id"]
        self._sheet_name: str = self._cfg.get("pipeline_sheet", "Pipeline")
        self._columns: list[str] = self._cfg["columns"]
        self._col_index: dict[str, int] = {
            col: idx for idx, col in enumerate(self._columns)
        }
        self._service = self._build_service(config["google"]["credentials_file"])

    # ── Public API ────────────────────────────────────────────────────────

    def ensure_header_row(self) -> None:
        """Write the header row only when the sheet is completely empty."""
        existing = self._read_range(f"{self._sheet_name}!A1:A1")
        if existing and existing[0] and existing[0][0] == self._columns[0]:
            return
        all_data = self._read_range(f"{self._sheet_name}!A1:Z")
        if all_data:
            logger.warning(
                "Sheet '%s' has existing data in A1 ('%s') that does not match "
                "the expected header '%s'. Skipping header write to avoid data loss.",
                self._sheet_name,
                existing[0][0] if existing and existing[0] else "<empty>",
                self._columns[0],
            )
            return
        self._write_range("A1", [self._columns])
        logger.info("Header row written to sheet '%s'.", self._sheet_name)

    def add_candidate(
        self,
        submission: CandidateSubmission,
        score_result: ScoreResult,
    ) -> int:
        """Append a new candidate row. Returns the 1-based row index."""
        row = self._build_row(submission, score_result)
        body = {"values": [row]}
        result = (
            self._service.spreadsheets()
            .values()
            .append(
                spreadsheetId=self._spreadsheet_id,
                range=f"{self._sheet_name}!A1",
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body=body,
            )
            .execute()
        )
        updated_range = result.get("updates", {}).get("updatedRange", "")
        row_num = self._parse_row_num(updated_range)
        logger.info(
            "Candidate '%s' added at row %d.", submission.candidate_id, row_num
        )
        return row_num

    def update_fields(self, candidate_id: str, updates: dict[str, Any]) -> bool:
        """Update specific fields in a candidate's row by candidate ID.

        Parameters
        ----------
        candidate_id : str
        updates : dict
            Keys must match column names defined in config (e.g. "Overall Stage").

        Returns
        -------
        bool
            True if the row was found and updated, False otherwise.
        """
        row_num, row_data = self._find_row(candidate_id)
        if row_num is None:
            logger.warning("Candidate ID '%s' not found in sheet.", candidate_id)
            return False

        updates["Last Updated"] = self._now_str()

        for col_name, value in updates.items():
            col_idx = self._col_index.get(col_name)
            if col_idx is None:
                logger.warning("Unknown column '%s' – skipping.", col_name)
                continue
            col_letter = self._col_letter(col_idx)
            cell_range = f"{self._sheet_name}!{col_letter}{row_num}"
            self._write_range(cell_range, [[str(value)]], full_range=True)

        return True

    def update_stage(self, candidate_id: str, stage: str) -> bool:
        """Convenience method to update just the Overall Stage column."""
        return self.update_fields(candidate_id, {"Overall Stage": stage})

    def get_candidates_by_stage(self, stage: str) -> list[dict[str, str]]:
        """Return all candidate rows where Overall Stage equals `stage`."""
        all_rows = self._read_range(f"{self._sheet_name}!A2:Z")
        stage_col = self._col_index.get("Overall Stage", 0)
        result = []
        for row in all_rows:
            if len(row) > stage_col and row[stage_col] == stage:
                result.append(self._row_to_dict(row))
        return result

    def get_candidate_by_id(self, candidate_id: str) -> dict[str, str] | None:
        """Return a candidate row dict or None if not found."""
        _, row_data = self._find_row(candidate_id)
        return self._row_to_dict(row_data) if row_data else None

    def stage_summary(self) -> dict[str, int]:
        """Return a count of candidates per stage."""
        all_rows = self._read_range(f"{self._sheet_name}!A2:Z")
        stage_col = self._col_index.get("Overall Stage", 0)
        counts: dict[str, int] = {}
        for row in all_rows:
            if len(row) > stage_col:
                stage = row[stage_col] or "Unknown"
                counts[stage] = counts.get(stage, 0) + 1
        return counts

    # ── Private helpers ───────────────────────────────────────────────────

    def _build_row(
        self, submission: CandidateSubmission, score: ScoreResult
    ) -> list[str]:
        """Map submission + score onto the configured column order."""
        mapping: dict[str, str] = {
            "Candidate ID": submission.candidate_id,
            "Name": submission.name,
            "Email": submission.email,
            "Phone": submission.phone,
            "LinkedIn": submission.linkedin,
            "Position": submission.position,
            "Source": submission.source,
            "Applied Date": submission.submitted_at.strftime("%Y-%m-%d %H:%M"),
            "CV URL": submission.cv_url,
            "Screening Score": str(score.score),
            "Screening Status": score.decision.replace("_", " ").title(),
            "Assessment Score": "",
            "Assessment Status": "",
            "Assessment Sent Date": "",
            "Interview Date": "",
            "Interviewer": "",
            "Interview Status": "",
            "Feedback": "",
            "Overall Stage": "Applied",
            "Notes": f"Must-have found: {', '.join(score.must_have_found)}; "
                     f"Missing: {', '.join(score.must_have_missing)}",
            "Last Updated": self._now_str(),
        }
        return [mapping.get(col, "") for col in self._columns]

    def _find_row(
        self, candidate_id: str
    ) -> tuple[int | None, list[str] | None]:
        """Return (1-based row number, row values) for a candidate ID."""
        all_rows = self._read_range(f"{self._sheet_name}!A2:Z")
        id_col = self._col_index.get("Candidate ID", 0)
        for idx, row in enumerate(all_rows, start=2):
            if len(row) > id_col and row[id_col] == candidate_id:
                return idx, row
        return None, None

    def _row_to_dict(self, row: list[str]) -> dict[str, str]:
        result = {}
        for idx, col in enumerate(self._columns):
            result[col] = row[idx] if idx < len(row) else ""
        return result

    def _read_range(self, range_str: str) -> list[list[str]]:
        try:
            resp = (
                self._service.spreadsheets()
                .values()
                .get(spreadsheetId=self._spreadsheet_id, range=range_str)
                .execute()
            )
            return resp.get("values", [])
        except HttpError as exc:
            logger.error("Sheets read error: %s", exc)
            return []

    def _write_range(
        self,
        range_str: str,
        values: list[list],
        full_range: bool = False,
    ) -> None:
        if not full_range:
            range_str = f"{self._sheet_name}!{range_str}"
        body = {"values": values}
        try:
            (
                self._service.spreadsheets()
                .values()
                .update(
                    spreadsheetId=self._spreadsheet_id,
                    range=range_str,
                    valueInputOption="USER_ENTERED",
                    body=body,
                )
                .execute()
            )
        except HttpError as exc:
            logger.error("Sheets write error for range %s: %s", range_str, exc)
            raise

    @staticmethod
    def _col_letter(idx: int) -> str:
        """Convert a 0-based column index to a spreadsheet column letter (A-Z, AA…)."""
        letters = ""
        idx += 1  # 1-based
        while idx > 0:
            idx, remainder = divmod(idx - 1, 26)
            letters = chr(65 + remainder) + letters
        return letters

    @staticmethod
    def _parse_row_num(updated_range: str) -> int:
        """Extract row number from a range like 'Pipeline!A42:U42'."""
        import re
        match = re.search(r":?[A-Z]+(\d+)", updated_range)
        return int(match.group(1)) if match else -1

    @staticmethod
    def _now_str() -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    @staticmethod
    def _build_service(credentials_file: str):
        creds = service_account.Credentials.from_service_account_file(
            credentials_file, scopes=SheetsManager.SCOPES
        )
        return build("sheets", "v4", credentials=creds)
