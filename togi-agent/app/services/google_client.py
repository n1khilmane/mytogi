"""Google API client for Gmail drafts and Calendar."""
import structlog
from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import text

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google.auth.transport.requests import Request as GoogleRequest

from app.config import settings
from app.crypto import decrypt_secret, encrypt_secret

logger = structlog.get_logger()


def _get_google_credentials(user_id: str, db) -> Optional[Credentials]:
    """Build Google credentials from user's OAuth tokens in shared DB."""
    result = db.execute(
        text("""
            SELECT "googleAccessToken", "googleRefreshToken", "googleTokenExpiry"
            FROM users WHERE id = :user_id
        """),
        {"user_id": user_id},
    ).fetchone()

    if not result or not result[0]:
        return None

    access_token, refresh_token, token_expiry = result

    creds = Credentials(
        token=decrypt_secret(access_token),
        refresh_token=decrypt_secret(refresh_token),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.GOOGLE_CLIENT_ID,
        client_secret=settings.GOOGLE_CLIENT_SECRET,
    )
    # google-auth compares expiry as naive UTC; without it creds.expired is always False
    # and the refresh below never ran.
    if token_expiry is not None:
        creds.expiry = token_expiry.astimezone(timezone.utc).replace(tzinfo=None) if token_expiry.tzinfo else token_expiry

    # Refresh if expired
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(GoogleRequest())
            # Save refreshed tokens back to DB. Best effort: a read-only agent DB role
            # (AGENT_DATABASE_URL) cannot write, and the refresh token still works next time.
            try:
                db.execute(
                    text("""
                        UPDATE users
                        SET "googleAccessToken" = :token,
                            "googleTokenExpiry" = :expiry
                        WHERE id = :user_id
                    """),
                    {
                        "token": encrypt_secret(creds.token),
                        "expiry": creds.expiry,
                        "user_id": user_id,
                    },
                )
                db.commit()
            except Exception as write_err:
                db.rollback()
                logger.warning("google_token_writeback_skipped", error=str(write_err))
        except Exception as e:
            error_str = str(e)
            if "invalid_grant" in error_str:
                # Token has been revoked — clear it so the user is prompted to re-auth
                try:
                    db.execute(
                        text("""
                            UPDATE users
                            SET "googleAccessToken" = NULL,
                                "googleRefreshToken" = NULL,
                                "googleTokenExpiry" = NULL
                            WHERE id = :user_id
                        """),
                        {"user_id": user_id},
                    )
                    db.commit()
                except Exception as write_err:  # read-only agent DB role
                    db.rollback()
                    logger.warning("google_token_clear_skipped", error=str(write_err))
                logger.warning("google_token_revoked_cleared", user_id=user_id)
                raise ValueError("Google account authorization has expired. Please reconnect your Google account in Settings.")
            logger.error("google_token_refresh_failed", error=error_str)
            return None

    return creds


def _get_gmail_service(user_id: str, db):
    creds = _get_google_credentials(user_id, db)
    if not creds:
        return None
    return build("gmail", "v1", credentials=creds)


def _get_calendar_service(user_id: str, db):
    creds = _get_google_credentials(user_id, db)
    if not creds:
        return None
    return build("calendar", "v3", credentials=creds)


async def get_email_thread(user_id: str, thread_id: str, db) -> Optional[dict]:
    """Fetch full email thread from Gmail API."""
    # Gmail thread IDs are hex strings (no spaces, typically 16 chars)
    if not thread_id or " " in thread_id or len(thread_id) > 32:
        return {"error": f"Invalid thread ID '{thread_id}'. A Gmail thread ID is a short hex string, not a subject line."}

    service = _get_gmail_service(user_id, db)
    if not service:
        return {"error": "Google account not connected"}

    try:
        thread = service.users().threads().get(
            userId="me",
            id=thread_id,
            format="metadata",
            metadataHeaders=["From", "To", "Subject", "Date"],
        ).execute()

        messages = []
        for msg in thread.get("messages", []):
            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            messages.append({
                "id": msg["id"],
                "from": headers.get("From", ""),
                "to": headers.get("To", ""),
                "subject": headers.get("Subject", ""),
                "date": headers.get("Date", ""),
                "snippet": msg.get("snippet", ""),
            })

        return {
            "threadId": thread_id,
            "messages": messages,
            "messageCount": len(messages),
        }
    except Exception as e:
        error_str = str(e)
        if "invalid_grant" in error_str:
            return {"error": "Google account authorization has expired. Please reconnect your Google account in Settings → Integrations."}
        logger.error("gmail_thread_fetch_failed", thread_id=thread_id, error=error_str)
        return {"error": error_str}


async def create_gmail_draft(
    user_id: str,
    to: list[str],
    subject: str,
    body: str,
    thread_id: Optional[str],
    db,
) -> dict:
    """Create a Gmail draft (does NOT send)."""
    from app.agent.approval import has_newline
    if has_newline(to) or has_newline(subject):
        # CR/LF would add mail headers (e.g. Bcc); MIMEText only fails later, unhandled.
        return {"error": "Recipients and subject must be single-line"}
    service = _get_gmail_service(user_id, db)
    if not service:
        return {"error": "Google account not connected"}

    import base64
    from email.mime.text import MIMEText

    message = MIMEText(body)
    message["to"] = ", ".join(to)
    message["subject"] = subject

    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    draft_body = {"message": {"raw": raw}}

    if thread_id:
        draft_body["message"]["threadId"] = thread_id

    try:
        draft = service.users().drafts().create(
            userId="me",
            body=draft_body,
        ).execute()

        return {
            "draftId": draft["id"],
            "messageId": draft["message"]["id"],
            "threadId": thread_id,
            "to": to,
            "subject": subject,
        }
    except Exception as e:
        error_str = str(e)
        if "invalid_grant" in error_str:
            return {"error": "Google account authorization has expired. Please reconnect your Google account in Settings → Integrations."}
        logger.error("gmail_draft_creation_failed", error=error_str)
        return {"error": error_str}


async def get_calendar_availability(
    user_id: str,
    start_date: str,
    end_date: str,
    duration_minutes: int,
    db,
) -> list[dict]:
    """Check Google Calendar for free time slots."""
    service = _get_calendar_service(user_id, db)
    if not service:
        return [{"error": "Google account not connected"}]

    try:
        start_dt = datetime.fromisoformat(start_date)
        end_dt = datetime.fromisoformat(end_date)

        # If end_dt is same as or before start_dt (e.g. single date passed for both),
        # advance end_dt by one day so the range covers the full day
        if end_dt <= start_dt:
            end_dt = start_dt + timedelta(days=1)

        # Get busy periods
        body = {
            "timeMin": start_dt.isoformat() + "Z" if not start_dt.tzinfo else start_dt.isoformat(),
            "timeMax": end_dt.isoformat() + "Z" if not end_dt.tzinfo else end_dt.isoformat(),
            "items": [{"id": "primary"}],
        }
        freebusy = service.freebusy().query(body=body).execute()
        busy_periods = freebusy.get("calendars", {}).get("primary", {}).get("busy", [])

        # Parse busy periods once
        parsed_busy = []
        for busy in busy_periods:
            parsed_busy.append((
                datetime.fromisoformat(busy["start"].replace("Z", "+00:00")).replace(tzinfo=None),
                datetime.fromisoformat(busy["end"].replace("Z", "+00:00")).replace(tzinfo=None),
            ))

        # Build day-level free blocks (9am-5pm, weekdays only)
        daily_availability = []
        current = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        while current < end_dt:
            if current.weekday() < 5:  # weekdays only
                day_start = current.replace(hour=9)
                day_end = current.replace(hour=17)

                # Collect busy intervals that overlap this day's business hours
                day_busy = sorted(
                    [(max(bs, day_start), min(be, day_end)) for bs, be in parsed_busy
                     if bs < day_end and be > day_start],
                    key=lambda x: x[0],
                )

                # Merge overlapping busy intervals and invert to get free blocks
                free_blocks = []
                cursor = day_start
                for bs, be in day_busy:
                    if cursor < bs:
                        free_blocks.append((cursor, bs))
                    cursor = max(cursor, be)
                if cursor < day_end:
                    free_blocks.append((cursor, day_end))

                # Only include blocks long enough for the requested duration
                usable = [
                    {"from": s.strftime("%I:%M %p"), "to": e.strftime("%I:%M %p")}
                    for s, e in free_blocks
                    if (e - s).total_seconds() / 60 >= duration_minutes
                ]

                daily_availability.append({
                    "date": current.strftime("%Y-%m-%d"),
                    "day": current.strftime("%A"),
                    "free_blocks": usable,
                    "fully_free": len(usable) == 1 and usable[0]["from"] == "09:00 AM" and usable[0]["to"] == "05:00 PM",
                })

            current += timedelta(days=1)

        return daily_availability
    except Exception as e:
        logger.error("calendar_availability_failed", error=str(e))
        return [{"error": str(e)}]


async def list_upcoming_meetings(user_id: str, days: int, db) -> list[dict]:
    """List upcoming calendar events."""
    service = _get_calendar_service(user_id, db)
    if not service:
        return [{"error": "Google account not connected"}]

    try:
        now = datetime.utcnow()
        end = now + timedelta(days=days)

        events_result = service.events().list(
            calendarId="primary",
            timeMin=now.isoformat() + "Z",
            timeMax=end.isoformat() + "Z",
            maxResults=20,
            singleEvents=True,
            orderBy="startTime",
        ).execute()

        meetings = []
        for event in events_result.get("items", []):
            start = event.get("start", {}).get("dateTime", event.get("start", {}).get("date", ""))
            end_time = event.get("end", {}).get("dateTime", event.get("end", {}).get("date", ""))
            attendees = [
                {"email": a.get("email", ""), "name": a.get("displayName", ""), "status": a.get("responseStatus", "")}
                for a in event.get("attendees", [])
            ]
            meetings.append({
                "id": event["id"],
                "summary": event.get("summary", "No title"),
                "start": start,
                "end": end_time,
                "location": event.get("location", ""),
                "attendees": attendees,
                "hangoutLink": event.get("hangoutLink", ""),
            })

        return meetings
    except Exception as e:
        logger.error("calendar_list_failed", error=str(e))
        return [{"error": str(e)}]
