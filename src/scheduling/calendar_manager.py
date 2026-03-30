"""
calendar_manager.py
────────────────────
Author: Lwando Tsomi

Google Calendar integration for interview scheduling.

Two scheduling modes (controlled by config → scheduling → use_calendly):

  Mode A – Calendly
    Send the candidate a personalised Calendly link and handle the booking
    webhook to sync the event back into Google Sheets.

  Mode B – Custom (default)
    Query Google Calendar for free slots within working hours, send the
    candidate a list of options, then create the event when they confirm.

Usage
-----
    from src.scheduling.calendar_manager import CalendarManager
    from src.config_loader import CONFIG

    mgr = CalendarManager(CONFIG, sheets_mgr, email_mgr)

    # Send scheduling invite (Calendly or custom)
    mgr.send_scheduling_invite(candidate_dict)

    # Custom-mode: create the confirmed interview event
    event = mgr.create_interview_event(candidate_dict, slot_start_iso)

    # Handle Calendly booking webhook
    mgr.handle_calendly_booking(payload)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import pytz
from dateutil import parser as dateutil_parser
from google.oauth2 import service_account
from googleapiclient.discovery import build

logger = logging.getLogger(__name__)


class CalendarManager:
    """Manage interview scheduling via Google Calendar (with optional Calendly)."""

    SCOPES = ["https://www.googleapis.com/auth/calendar"]

    def __init__(self, config: dict, sheets_manager, email_manager):
        self._cal_cfg = config["calendar"]
        self._sched_cfg = config.get("scheduling", {})
        self._sheets = sheets_manager
        self._mailer = email_manager
        self._calendar_id: str = self._cal_cfg["calendar_id"]
        self._duration: int = int(self._cal_cfg.get("interview_duration_minutes", 60))
        self._buffer: int = int(self._cal_cfg.get("buffer_minutes", 15))
        self._timezone: str = self._cal_cfg.get("timezone", "UTC")
        self._tz = pytz.timezone(self._timezone)
        self._working_hours_start: str = self._cal_cfg.get("working_hours", {}).get(
            "start", "09:00"
        )
        self._working_hours_end: str = self._cal_cfg.get("working_hours", {}).get(
            "end", "17:00"
        )
        self._working_days: list[int] = self._cal_cfg.get(
            "working_days", [0, 1, 2, 3, 4]
        )
        self._use_calendly: bool = self._sched_cfg.get("use_calendly", False)
        self._calendly_event_url: str = self._sched_cfg.get("calendly_event_url", "")
        self._calendly_secret: str = config.get("webhooks", {}).get(
            "calendly_secret", ""
        )
        # base_url used to build slot-confirmation links in emails
        self._confirm_base_url: str = (
            config.get("app", {}).get("base_url", "").rstrip("/")
            + "/webhook/interview-confirm"
        )
        self._service = self._build_service(config["google"]["credentials_file"])

    # ── Public API ────────────────────────────────────────────────────────

    def send_scheduling_invite(self, candidate: dict[str, str]) -> bool:
        """Trigger the scheduling flow for a candidate.

        Sends either a Calendly link (Mode A) or a list of available slots (Mode B).
        """
        if self._use_calendly:
            return self._send_calendly_invite(candidate)
        return self._send_custom_slots_email(candidate)

    def get_available_slots(
        self,
        days_ahead: int = 7,
        max_slots: int = 6,
    ) -> list[dict[str, str]]:
        """Return up to `max_slots` available interview time slots.

        Returns a list of dicts:
            [{"start": "2026-04-01T09:00:00+02:00", "label": "Wednesday 1 Apr, 09:00"}]
        """
        busy = self._fetch_busy_times(days_ahead)
        candidates = self._generate_candidate_slots(days_ahead)
        available: list[dict[str, str]] = []

        for slot_start in candidates:
            slot_end = slot_start + timedelta(minutes=self._duration)
            if not self._overlaps_busy(slot_start, slot_end, busy):
                available.append(
                    {
                        "start": slot_start.isoformat(),
                        "end": slot_end.isoformat(),
                        "label": f"{slot_start.strftime('%A')} {slot_start.day} {slot_start.strftime('%b, %H:%M')}",
                    }
                )
            if len(available) >= max_slots:
                break

        return available

    def create_interview_event(
        self,
        candidate: dict[str, str],
        slot_start_iso: str,
        interviewer_email: str = "",
    ) -> dict[str, Any] | None:
        """Create a Google Calendar event for the confirmed interview.

        Returns the created event dict, or None on failure.
        """
        start_dt = dateutil_parser.parse(slot_start_iso)
        if start_dt.tzinfo is None:
            start_dt = self._tz.localize(start_dt)
        end_dt = start_dt + timedelta(minutes=self._duration)

        attendees = [{"email": candidate["Email"]}]
        if interviewer_email:
            attendees.append({"email": interviewer_email})

        event_body = {
            "summary": f"Interview – {candidate.get('Name')} for {candidate.get('Position')}",
            "description": (
                f"Recruitment interview with {candidate.get('Name')}.\n"
                f"Position: {candidate.get('Position')}\n"
                f"LinkedIn: {candidate.get('LinkedIn', 'N/A')}"
            ),
            "start": {
                "dateTime": start_dt.isoformat(),
                "timeZone": self._timezone,
            },
            "end": {
                "dateTime": end_dt.isoformat(),
                "timeZone": self._timezone,
            },
            "attendees": attendees,
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "email", "minutes": 24 * 60},
                    {"method": "popup", "minutes": 30},
                ],
            },
            "conferenceData": {
                "createRequest": {
                    "requestId": candidate.get("Candidate ID", "interview"),
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            },
        }

        try:
            created = (
                self._service.events()
                .insert(
                    calendarId=self._calendar_id,
                    body=event_body,
                    conferenceDataVersion=1,
                    sendUpdates="all",
                )
                .execute()
            )
        except Exception as exc:
            logger.exception("Failed to create calendar event: %s", exc)
            return None

        meet_link = (
            created.get("conferenceData", {})
            .get("entryPoints", [{}])[0]
            .get("uri", "")
        )

        event_details = {
            "event_id": created.get("id", ""),
            "date": start_dt.strftime("%A, %d %B %Y"),
            "time": start_dt.strftime("%H:%M %Z"),
            "meet_link": meet_link,
            "calendar_link": created.get("htmlLink", ""),
            "interviewer": interviewer_email,
        }

        # Update pipeline sheet
        self._sheets.update_fields(
            candidate["Candidate ID"],
            {
                "Interview Date": start_dt.strftime("%Y-%m-%d %H:%M"),
                "Interviewer": interviewer_email,
                "Interview Status": "Scheduled",
                "Overall Stage": "Interview",
            },
        )

        # Notify candidate
        self._mailer.send_interview_invite(candidate, event_details)

        # Notify slack
        self._mailer.notify_slack(
            f":calendar: Interview scheduled for *{candidate.get('Name')}* "
            f"({candidate.get('Position')}) on {event_details['date']} at {event_details['time']}."
        )

        return event_details

    def handle_calendly_booking(self, payload: dict[str, Any]) -> bool:
        """Process a Calendly booking webhook and sync to pipeline.

        Returns True if successfully processed.
        """
        event = payload.get("payload", {})
        invitee = event.get("invitee", {})
        email = invitee.get("email", "")

        if not email:
            logger.error("No email in Calendly booking payload.")
            return False

        # Find candidate in sheets by email
        all_candidates = self._sheets.get_candidates_by_stage("Interview Scheduling")
        candidate = next(
            (c for c in all_candidates if c.get("Email", "").lower() == email.lower()),
            None,
        )
        if not candidate:
            logger.warning("No candidate found for Calendly booking from %s.", email)
            return False

        start_time = event.get("scheduled_event", {}).get("start_time", "")
        end_time = event.get("scheduled_event", {}).get("end_time", "")

        start_dt = dateutil_parser.parse(start_time) if start_time else None

        event_details = {
            "date": start_dt.strftime("%A, %d %B %Y") if start_dt else "TBD",
            "time": start_dt.strftime("%H:%M %Z") if start_dt else "TBD",
            "meet_link": event.get("scheduled_event", {}).get("location", {}).get(
                "join_url", ""
            ),
            "calendar_link": "",
        }

        self._sheets.update_fields(
            candidate["Candidate ID"],
            {
                "Interview Date": (
                    start_dt.strftime("%Y-%m-%d %H:%M") if start_dt else ""
                ),
                "Interview Status": "Scheduled",
                "Overall Stage": "Interview",
            },
        )
        self._mailer.send_interview_invite(candidate, event_details)
        self._mailer.notify_slack(
            f":calendar: Calendly interview booked by *{candidate.get('Name')}* "
            f"({candidate.get('Position')}) on {event_details['date']}."
        )
        return True

    def send_reminder(self, candidate: dict[str, str]) -> bool:
        """Send a 24-hour reminder. Called by a scheduled job or Cloud Function."""
        interview_date_str = candidate.get("Interview Date", "")
        if not interview_date_str:
            return False
        try:
            interview_dt = dateutil_parser.parse(interview_date_str)
        except ValueError:
            return False

        now = datetime.now(timezone.utc)
        if interview_dt.tzinfo is None:
            interview_dt = self._tz.localize(interview_dt)
        delta = interview_dt - now
        if timedelta(hours=0) <= delta <= timedelta(hours=26):
            event_details = {
                "date": interview_dt.strftime("%A, %d %B %Y"),
                "time": interview_dt.strftime("%H:%M"),
                "meet_link": "",
            }
            return self._mailer.send_reminder(candidate, event_details)
        return False

    def verify_calendly_signature(
        self, payload_bytes: bytes, signature_header: str
    ) -> bool:
        if not self._calendly_secret:
            return True
        expected = hmac.HMAC(
            self._calendly_secret.encode(), payload_bytes, hashlib.sha256
        ).hexdigest()
        provided = signature_header.replace("sha256=", "")
        return hmac.compare_digest(expected, provided)

    # ── Private helpers ───────────────────────────────────────────────────

    def _send_calendly_invite(self, candidate: dict[str, str]) -> bool:
        event_url = self._calendly_event_url
        if not event_url:
            logger.error("Calendly event URL not configured.")
            return False

        import urllib.parse
        link = (
            f"{event_url}?name={urllib.parse.quote(candidate.get('Name', ''))}"
            f"&email={urllib.parse.quote(candidate.get('Email', ''))}"
        )
        self._sheets.update_fields(
            candidate["Candidate ID"],
            {"Overall Stage": "Interview Scheduling"},
        )
        return self._mailer.send_stage_update(
            candidate,
            "Interview Scheduling",
            extra_context={"scheduling_link": link, "use_calendly": True},
        )

    def _send_custom_slots_email(self, candidate: dict[str, str]) -> bool:
        slots = self.get_available_slots()
        if not slots:
            logger.error("No available interview slots found in the next 7 days.")
            return False
        self._sheets.update_fields(
            candidate["Candidate ID"],
            {"Overall Stage": "Interview Scheduling"},
        )
        base_url = self._confirm_base_url
        return self._mailer.send_stage_update(
            candidate,
            "Interview Scheduling",
            extra_context={
                "slots": slots,
                "use_calendly": False,
                "confirm_base_url": base_url,
                "candidate_id": candidate.get("Candidate ID", ""),
                "timezone": self._timezone,
            },
        )

    def _fetch_busy_times(self, days_ahead: int) -> list[tuple[datetime, datetime]]:
        now = datetime.now(self._tz)
        time_max = now + timedelta(days=days_ahead)
        body = {
            "timeMin": now.isoformat(),
            "timeMax": time_max.isoformat(),
            "timeZone": self._timezone,
            "items": [{"id": self._calendar_id}],
        }
        try:
            result = self._service.freebusy().query(body=body).execute()
        except Exception as exc:
            logger.error("freebusy query failed: %s", exc)
            return []

        busy_raw = (
            result.get("calendars", {}).get(self._calendar_id, {}).get("busy", [])
        )
        busy: list[tuple[datetime, datetime]] = []
        for period in busy_raw:
            start = dateutil_parser.parse(period["start"]).astimezone(self._tz)
            end = dateutil_parser.parse(period["end"]).astimezone(self._tz)
            busy.append((start, end))
        return busy

    def _generate_candidate_slots(self, days_ahead: int) -> list[datetime]:
        """Generate 1-hour slots within working hours over the coming days."""
        now = datetime.now(self._tz)
        slots: list[datetime] = []
        h_start = int(self._working_hours_start.split(":")[0])
        m_start = int(self._working_hours_start.split(":")[1])
        h_end = int(self._working_hours_end.split(":")[0])
        m_end = int(self._working_hours_end.split(":")[1])

        for day_offset in range(1, days_ahead + 1):
            day = now + timedelta(days=day_offset)
            if day.weekday() not in self._working_days:
                continue
            current = day.replace(
                hour=h_start, minute=m_start, second=0, microsecond=0
            )
            end_of_day = day.replace(
                hour=h_end, minute=m_end, second=0, microsecond=0
            )
            while current + timedelta(minutes=self._duration) <= end_of_day:
                slots.append(current)
                current += timedelta(minutes=self._duration + self._buffer)

        return slots

    @staticmethod
    def _overlaps_busy(
        slot_start: datetime,
        slot_end: datetime,
        busy: list[tuple[datetime, datetime]],
    ) -> bool:
        for busy_start, busy_end in busy:
            if slot_start < busy_end and slot_end > busy_start:
                return True
        return False

    @staticmethod
    def _build_service(credentials_file: str):
        creds = service_account.Credentials.from_service_account_file(
            credentials_file, scopes=CalendarManager.SCOPES
        )
        return build("calendar", "v3", credentials=creds)
