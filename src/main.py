"""
main.py  –  Flask Webhook Server & Pipeline Orchestrator
──────────────────────────────────────────────────────────
Author: Lwando Tsomi

Exposes these HTTP endpoints:

  POST /webhook/typeform         – New application or assessment result
  POST /webhook/google-forms     – New application via Google Forms
  POST /webhook/calendly         – Calendly booking confirmation
  POST /webhook/interview-confirm– Candidate confirms a custom time slot
  POST /internal/run-reminders   – Called by a daily Cloud Scheduler job
  GET  /health                   – Health check

Environment
-----------
  Copy .env.example → .env and fill in values.
  Run:  python -m src.main
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os

from flask import Flask, Response, jsonify, request

from src.assessment.assessment_manager import AssessmentManager
from src.communications.email_manager import EmailManager
from src.config_loader import CONFIG
from src.intake.cv_parser import CVParser, CVParseError
from src.intake.form_handler import GoogleFormsHandler, TypeformHandler
from src.pipeline.sheets_manager import SheetsManager
from src.scheduling.calendar_manager import CalendarManager
from src.screening.scorer import CVScorer
from src.utils.helpers import download_file, sanitise_filename, setup_logging

setup_logging(os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

# ── Initialise shared services ────────────────────────────────────────────────

sheets_mgr = SheetsManager(CONFIG)
sheets_mgr.ensure_header_row()

email_mgr = EmailManager(CONFIG)

assessment_mgr = AssessmentManager(CONFIG, sheets_mgr, email_mgr)
calendar_mgr = CalendarManager(CONFIG, sheets_mgr, email_mgr)

typeform_handler = TypeformHandler(
    signing_secret=CONFIG.get("webhooks", {}).get("typeform_secret", "")
)
gforms_handler = GoogleFormsHandler()
cv_parser = CVParser()

# ── Flask app ─────────────────────────────────────────────────────────────────

app = Flask(__name__)
app.secret_key = CONFIG["app"]["secret_key"]


# ── Health check ──────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": CONFIG["app"]["name"]})


# ── Route: Typeform webhook ───────────────────────────────────────────────────

@app.post("/webhook/typeform")
def webhook_typeform():
    """Receives new Typeform form submissions (applications) and quiz results."""
    payload_bytes = request.get_data()

    # Signature verification
    sig_header = request.headers.get("Typeform-Signature", "")
    if not typeform_handler.verify_signature(payload_bytes, sig_header):
        logger.warning("Invalid Typeform signature from %s", request.remote_addr)
        return jsonify({"error": "Invalid signature"}), 401

    try:
        payload = json.loads(payload_bytes)
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON"}), 400

    form_id = payload.get("form_response", {}).get("form_id", "")
    event_type = payload.get("event_type", "form_response")

    # Assess whether this is a new application or an assessment quiz result
    if _is_assessment_result(payload):
        result = assessment_mgr.handle_result(payload)
        if result is None:
            return jsonify({"error": "Could not parse assessment result"}), 422
        decision = "pass" if result.percentage >= CONFIG["assessment"]["pass_threshold"] else "fail"
        if decision == "pass":
            candidate = sheets_mgr.get_candidate_by_id(result.candidate_id)
            if candidate:
                calendar_mgr.send_scheduling_invite(candidate)
        return jsonify({"status": "processed", "decision": decision}), 200

    # New application submission
    return _handle_new_application(typeform_handler.parse(payload))


# ── Route: Google Forms webhook ───────────────────────────────────────────────

@app.post("/webhook/google-forms")
def webhook_google_forms():
    """Receives payloads sent by a Google Apps Script onFormSubmit trigger."""
    # Basic shared-secret auth (set a header X-Apps-Script-Secret in your Apps Script)
    expected_secret = CONFIG.get("webhooks", {}).get("typeform_secret", "")
    provided_secret = request.headers.get("X-Apps-Script-Secret", "")
    if expected_secret and not hmac.compare_digest(expected_secret, provided_secret):
        return jsonify({"error": "Unauthorised"}), 401

    try:
        payload = request.get_json(force=True, silent=False)
    except Exception:
        return jsonify({"error": "Invalid JSON"}), 400

    if payload is None:
        return jsonify({"error": "Invalid JSON"}), 400

    submission = gforms_handler.parse(payload)
    return _handle_new_application(submission)


# ── Route: Calendly booking ───────────────────────────────────────────────────

@app.post("/webhook/calendly")
def webhook_calendly():
    """Receives Calendly booking webhooks."""
    payload_bytes = request.get_data()
    sig_header = request.headers.get("Calendly-Webhook-Signature", "")

    if not calendar_mgr.verify_calendly_signature(payload_bytes, sig_header):
        logger.warning("Invalid Calendly signature from %s", request.remote_addr)
        return jsonify({"error": "Invalid signature"}), 401

    try:
        payload = json.loads(payload_bytes)
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON"}), 400

    success = calendar_mgr.handle_calendly_booking(payload)
    status = "processed" if success else "not_found"
    return jsonify({"status": status}), 200 if success else 404


# ── Route: Custom interview slot confirmation ─────────────────────────────────

@app.post("/webhook/interview-confirm")
def webhook_interview_confirm():
    """
    Candidate confirms a time slot from the custom scheduling email.

    Expected JSON body:
    {
        "candidate_id": "...",
        "slot_start":   "2026-04-05T10:00:00+02:00",
        "interviewer_email": "hiring.manager@company.com"
    }
    """
    data = request.get_json(force=True)
    candidate_id = data.get("candidate_id", "")
    slot_start = data.get("slot_start", "")
    interviewer_email = data.get("interviewer_email", "")

    if not candidate_id or not slot_start:
        return jsonify({"error": "candidate_id and slot_start are required"}), 400

    candidate = sheets_mgr.get_candidate_by_id(candidate_id)
    if not candidate:
        return jsonify({"error": "Candidate not found"}), 404

    event = calendar_mgr.create_interview_event(candidate, slot_start, interviewer_email)
    if event is None:
        return jsonify({"error": "Failed to create calendar event"}), 500

    return jsonify({"status": "scheduled", "event": event}), 200


# ── Route: Run daily reminders (Cloud Scheduler target) ──────────────────────

@app.post("/internal/run-reminders")
def run_reminders():
    """Scan the pipeline for interviews in the next 24-26 hours and send reminders.

    Protect this endpoint: only Cloud Scheduler should call it.
    Add an Authorization header check or deploy behind a VPC in production.
    """
    auth = request.headers.get("Authorization", "")
    secret_key = CONFIG["app"]["secret_key"]
    if not secret_key:
        logger.error("/internal/run-reminders called but APP_SECRET_KEY is not set – rejecting.")
        return jsonify({"error": "Unauthorised"}), 401
    expected = f"Bearer {secret_key}"
    if not hmac.compare_digest(auth, expected):
        return jsonify({"error": "Unauthorised"}), 401

    candidates = sheets_mgr.get_candidates_by_stage("Interview")
    sent = 0
    for candidate in candidates:
        if calendar_mgr.send_reminder(candidate):
            sent += 1

    logger.info("Reminders sent: %d", sent)
    return jsonify({"reminders_sent": sent}), 200


# ── Shared application pipeline logic ────────────────────────────────────────

def _handle_new_application(submission) -> Response:
    """Download CV, score it, persist to sheet, and trigger next step."""
    logger.info(
        "New application from %s <%s> for %s",
        submission.name,
        submission.email,
        submission.position,
    )

    # 1. Download & parse CV
    try:
        if submission.cv_url:
            max_mb = CONFIG["screening"].get("max_cv_size_mb", 10)
            raw_bytes, filename = download_file(submission.cv_url, max_size_mb=max_mb)
            safe_name = sanitise_filename(filename or submission.cv_filename)
            cv_text = cv_parser.parse_bytes(raw_bytes, filename=safe_name)
        else:
            cv_text = " ".join(submission.screening_answers.values())
    except (IOError, CVParseError) as exc:
        logger.error("CV processing failed for %s: %s", submission.email, exc)
        cv_text = ""  # score with empty text – will likely trigger manual review

    # 2. Score the CV
    role_key = submission.position.lower().replace(" ", "_")
    if role_key not in CONFIG["roles"]:
        logger.warning(
            "Unknown position '%s' (key '%s') – falling back to first configured role for scoring.",
            submission.position,
            role_key,
        )
    role_cfg = CONFIG["roles"].get(role_key, list(CONFIG["roles"].values())[0])
    scorer = CVScorer(CONFIG["screening"], role_cfg)
    result = scorer.score(cv_text)

    logger.info(
        "Screening result for %s: score=%.1f decision=%s",
        submission.email,
        result.score,
        result.decision,
    )

    # 3. Persist to Google Sheets
    sheets_mgr.add_candidate(submission, result)

    # 4. Act on decision
    candidate_dict = {
        "Candidate ID": submission.candidate_id,
        "Name": submission.name,
        "Email": submission.email,
        "Phone": submission.phone,
        "LinkedIn": submission.linkedin,
        "Position": submission.position,
        "Source": submission.source,
    }

    if result.decision == "pass":
        sheets_mgr.update_stage(submission.candidate_id, "Screening Pass")
        assessment_mgr.send_assessment(
            sheets_mgr.get_candidate_by_id(submission.candidate_id) or candidate_dict
        )
        email_mgr.notify_slack(
            f":star: *{submission.name}* passed screening for *{submission.position}* "
            f"(score {result.score}). Assessment sent."
        )

    elif result.decision == "manual_review":
        sheets_mgr.update_stage(submission.candidate_id, "Manual Review")
        email_mgr.notify_slack(
            f":eyes: *{submission.name}* needs manual review for *{submission.position}* "
            f"(score {result.score})."
        )

    else:  # reject
        sheets_mgr.update_stage(submission.candidate_id, "Rejected")
        email_mgr.send_rejection(candidate_dict)
        email_mgr.notify_slack(
            f":no_entry_sign: *{submission.name}* rejected for *{submission.position}* "
            f"(score {result.score})."
        )

    return jsonify(
        {
            "status": "processed",
            "candidate_id": submission.candidate_id,
            "screening_score": result.score,
            "decision": result.decision,
        }
    ), 200


def _is_assessment_result(payload: dict) -> bool:
    """Determine whether a Typeform payload is a quiz result rather than an application."""
    calculated = (
        payload.get("form_response", {}).get("calculated", {})
    )
    return bool(calculated.get("score") is not None)


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    port = int(CONFIG["app"].get("port", 8080))
    debug = CONFIG["app"].get("debug", False)
    app.run(host="0.0.0.0", port=port, debug=debug)
