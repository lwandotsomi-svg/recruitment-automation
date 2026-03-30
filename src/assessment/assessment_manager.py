"""
assessment_manager.py
──────────────────────
Author: Lwando Tsomi

Manages the assessment phase of the recruitment pipeline.

Responsibilities
----------------
  • Build a personalised assessment link (Typeform hidden fields or Calendly).
  • Send the link to the candidate via EmailManager.
  • Parse incoming assessment-result webhooks from Typeform.
  • Decide pass/fail and advance the candidate in the pipeline.

Usage
-----
    from src.assessment.assessment_manager import AssessmentManager
    from src.config_loader import CONFIG

    mgr = AssessmentManager(CONFIG, sheets_mgr, email_mgr)
    mgr.send_assessment(candidate_dict)        # Phase 2 – send assessment
    result = mgr.handle_result(payload)        # Phase 2 – process webhook
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)


class AssessmentResult:
    """Parsed assessment submission from a Typeform results webhook."""

    def __init__(
        self,
        candidate_id: str,
        email: str,
        score: float,
        max_score: float,
        percentage: float,
        submitted_at: datetime,
        raw_payload: dict,
        pass_threshold: float = 65.0,
    ):
        self.candidate_id = candidate_id
        self.email = email
        self.score = score
        self.max_score = max_score
        self.percentage = percentage
        self.submitted_at = submitted_at
        self.raw_payload = raw_payload
        self._pass_threshold = pass_threshold

    @property
    def passed(self) -> bool:
        return self.percentage >= self._pass_threshold


class AssessmentManager:
    """Orchestrate dispatch and scoring of candidate assessments."""

    def __init__(self, config: dict, sheets_manager, email_manager):
        self._cfg = config["assessment"]
        self._sheets = sheets_manager
        self._mailer = email_manager
        self._pass_threshold: float = float(self._cfg.get("pass_threshold", 65))
        self._deadline_days: int = int(self._cfg.get("deadline_days", 3))
        self._typeform_base: str = self._cfg.get("typeform_base_url", "")
        self._webhook_secret: str = config.get("webhooks", {}).get(
            "typeform_secret", ""
        )
        self._roles_cfg: dict = config.get("roles", {})

    # ── Phase 2a: Send assessment ─────────────────────────────────────────

    def send_assessment(self, candidate: dict[str, str]) -> bool:
        """Build an assessment link and email it to the candidate.

        Parameters
        ----------
        candidate:
            A Google Sheets row dict (from SheetsManager.get_candidate_by_id).

        Returns
        -------
        bool
            True if the email was sent successfully.
        """
        position_key = self._normalise_position_key(candidate.get("Position", ""))
        role_cfg = self._roles_cfg.get(position_key, {})
        form_id = role_cfg.get("assessment_form_id", "")

        if not form_id:
            logger.error(
                "No assessment form ID configured for position '%s'.",
                candidate.get("Position"),
            )
            return False

        link = self._build_typeform_link(
            form_id=form_id,
            candidate_id=candidate.get("Candidate ID", ""),
            email=candidate.get("Email", ""),
            position=candidate.get("Position", ""),
        )
        deadline = datetime.now(timezone.utc) + timedelta(days=self._deadline_days)

        sent = self._mailer.send_assessment_invite(candidate, link, deadline)
        if sent:
            self._sheets.update_fields(
                candidate["Candidate ID"],
                {
                    "Overall Stage": "Assessment",
                    "Assessment Status": "Sent",
                    "Assessment Sent Date": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%d %H:%M UTC"
                    ),
                },
            )
            self._mailer.notify_slack(
                f":clipboard: Assessment sent to *{candidate.get('Name')}* "
                f"({candidate.get('Position')}). Deadline: {deadline.strftime('%d %b %Y')}."
            )
        return sent

    # ── Phase 2b: Handle assessment result webhook ────────────────────────

    def verify_signature(self, payload_bytes: bytes, sha256_header: str) -> bool:
        if not self._webhook_secret:
            return True  # no secret configured – skip check
        expected = hmac.HMAC(
            self._webhook_secret.encode(), payload_bytes, hashlib.sha256
        ).hexdigest()
        provided = sha256_header.replace("sha256=", "")
        return hmac.compare_digest(expected, provided)

    def handle_result(self, payload: dict[str, Any]) -> AssessmentResult | None:
        """Parse a Typeform quiz result webhook and update the pipeline.

        Returns the AssessmentResult, or None if the payload was invalid.
        """
        result = self._parse_typeform_result(payload, self._pass_threshold)
        if result is None:
            return None

        candidate = self._sheets.get_candidate_by_id(result.candidate_id)
        if not candidate:
            logger.warning(
                "Assessment result received for unknown candidate ID: %s",
                result.candidate_id,
            )
            return result

        status = "Pass" if result.percentage >= self._pass_threshold else "Fail"
        self._sheets.update_fields(
            result.candidate_id,
            {
                "Assessment Score": str(round(result.percentage, 1)),
                "Assessment Status": status,
                "Overall Stage": "Interview Scheduling" if status == "Pass" else "Rejected",
            },
        )

        if status == "Pass":
            self._mailer.notify_slack(
                f":white_check_mark: *{candidate.get('Name')}* passed the assessment "
                f"({round(result.percentage, 1)}%) – moving to interview scheduling."
            )
        else:
            self._mailer.send_rejection(candidate)
            self._mailer.notify_slack(
                f":x: *{candidate.get('Name')}* failed the assessment "
                f"({round(result.percentage, 1)}%)."
            )

        return result

    # ── Private helpers ───────────────────────────────────────────────────

    def _build_typeform_link(
        self,
        form_id: str,
        candidate_id: str,
        email: str,
        position: str,
    ) -> str:
        """Build a Typeform URL with hidden fields for candidate identification."""
        base = f"{self._typeform_base}/{form_id}"
        params = urllib.parse.urlencode(
            {
                "candidate_id": candidate_id,
                "email": email,
                "position": position,
            }
        )
        return f"{base}?{params}"

    @staticmethod
    def _normalise_position_key(position: str) -> str:
        """Convert a display position name to a config key (e.g. 'Software Engineer' → 'software_engineer')."""
        return position.lower().replace(" ", "_").replace("-", "_")

    @staticmethod
    def _parse_typeform_result(payload: dict, pass_threshold: float = 65.0) -> AssessmentResult | None:
        """Extract score and candidate info from a Typeform quiz submission."""
        try:
            if "form_response" not in payload:
                return None
            form_response = payload["form_response"]
            if not isinstance(form_response, dict) or "calculated" not in form_response:
                return None
            calculated = form_response["calculated"]
            if not isinstance(calculated, dict) or "score" not in calculated:
                return None
            score = float(calculated["score"])
            max_score = float(calculated.get("max_score", 100))
            percentage = (score / max_score * 100) if max_score > 0 else 0

            # Hidden fields carry candidate_id + email
            hidden = form_response.get("hidden", {})
            candidate_id = hidden.get("candidate_id", "")
            email = hidden.get("email", "")

            submitted_at_str = form_response.get("submitted_at", "")
            try:
                submitted_at = datetime.fromisoformat(
                    submitted_at_str.replace("Z", "+00:00")
                )
            except ValueError:
                submitted_at = datetime.now(timezone.utc)

            return AssessmentResult(
                candidate_id=candidate_id,
                email=email,
                score=score,
                max_score=max_score,
                percentage=percentage,
                submitted_at=submitted_at,
                raw_payload=payload,
                pass_threshold=pass_threshold,
            )
        except (KeyError, TypeError, ValueError) as exc:
            logger.error("Failed to parse assessment result payload: %s", exc)
            return None
