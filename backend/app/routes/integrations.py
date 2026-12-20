"""Integration trigger routes."""
from datetime import datetime, timedelta, timezone
from typing import Optional

import requests as http_requests
import structlog
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User
from app.schemas import SuccessResponse

logger = structlog.get_logger()
router = APIRouter()


@router.post("/gmail/scan", response_model=SuccessResponse)
async def trigger_email_scan(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Trigger an immediate email scan for the current user.

    Args:
        current_user: Authenticated user
        db: Database session

    Returns:
        Success response
    """
    from app.jobs.celery_app import celery_app

    # Queue email scan task for this user
    celery_app.send_task(
        'app.jobs.tasks.scan_emails_for_user',
        args=[str(current_user.id)]
    )

    logger.info("Email scan triggered", user_id=str(current_user.id))

    return SuccessResponse()


@router.post("/google/disconnect", response_model=SuccessResponse)
async def disconnect_google(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke Togi's Google grant and drop the stored tokens. Scheduled scans select users with
    a token, so they stop; existing Togi data stays (delete the account to erase it)."""
    from app.services import account as account_svc
    try:
        await run_in_threadpool(account_svc.disconnect_google, db, current_user)
    except account_svc.GoogleRevokeError:
        raise HTTPException(
            status_code=502,
            detail="Google did not confirm the disconnect. Try again, or remove Togi at "
                   "myaccount.google.com/permissions.",
        )
    return SuccessResponse()


@router.post("/meetings/scan", response_model=SuccessResponse)
async def trigger_meeting_scan(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Trigger an immediate meeting scan for the current user.

    Args:
        current_user: Authenticated user
        db: Database session

    Returns:
        Success response
    """
    from app.jobs.celery_app import celery_app

    # Queue meeting scan task for this user
    celery_app.send_task(
        'app.jobs.tasks.scan_meetings_for_user',
        args=[str(current_user.id)]
    )

    logger.info("Meeting scan triggered", user_id=str(current_user.id))

    return SuccessResponse()


@router.get("/meetings")
async def get_calendar_events(
    weekStart: Optional[str] = Query(None, description="ISO date for Monday of the week (defaults to current week)"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Fetch Google Calendar events for a given week.

    Returns events with start/end ISO datetimes so the frontend can
    position them on any week view without a fixed day index.
    """
    from app.services.meetings.meetings import get_calendar_service

    if not current_user.googleAccessToken:
        return []

    try:
        if weekStart:
            week_start_dt = datetime.fromisoformat(weekStart).replace(tzinfo=timezone.utc)
        else:
            now = datetime.now(timezone.utc)
            week_start_dt = now - timedelta(days=now.weekday())
            week_start_dt = week_start_dt.replace(hour=0, minute=0, second=0, microsecond=0)

        week_end_dt = week_start_dt + timedelta(days=7)

        calendar = await get_calendar_service(current_user, db)

        response = calendar.events().list(
            calendarId='primary',
            timeMin=week_start_dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
            timeMax=week_end_dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
            maxResults=100,
            singleEvents=True,
            orderBy='startTime'
        ).execute()

        result = []
        for event in response.get('items', []):
            start_raw = event.get('start', {})
            end_raw = event.get('end', {})

            # Skip all-day events (no dateTime field)
            if 'dateTime' not in start_raw:
                continue

            start_dt = datetime.fromisoformat(start_raw['dateTime'])
            end_dt = datetime.fromisoformat(end_raw['dateTime'])

            # Determine meeting type
            has_video = bool(event.get('hangoutLink') or event.get('conferenceData'))
            has_location = bool(event.get('location'))
            meeting_type = 'video' if has_video else ('in-person' if has_location else 'phone')

            # Attendee display names (skip self)
            attendees = [
                a.get('displayName') or a.get('email', '').split('@')[0]
                for a in event.get('attendees', [])
                if not a.get('self', False)
            ]

            result.append({
                'id': event.get('id'),
                'title': event.get('summary', 'Untitled'),
                'start': start_dt.isoformat(),
                'end': end_dt.isoformat(),
                'location': event.get('location'),
                'meetingUrl': event.get('hangoutLink'),
                'attendees': attendees,
                'type': meeting_type,
            })

        logger.info("Calendar events fetched", user_id=str(current_user.id), count=len(result))
        return result

    except Exception as e:
        logger.warning("Failed to fetch calendar events", user_id=str(current_user.id), error=str(e))
        return []


# --- HubSpot Integration ---


class HubSpotSettingsInput(BaseModel):
    apiKey: str


@router.post("/hubspot")
def save_hubspot_settings(
    payload: HubSpotSettingsInput,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Save HubSpot API key after validating it with a test API call."""
    api_key = payload.apiKey.strip()
    if not api_key:
        raise HTTPException(400, "API key is required")

    # Validate the key by calling HubSpot's account info endpoint
    try:
        resp = http_requests.get(
            "https://api.hubapi.com/account-info/v3/details",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=15,
        )
    except http_requests.RequestException:
        raise HTTPException(400, "Failed to reach HubSpot API")

    if resp.status_code == 401:
        raise HTTPException(400, "Invalid HubSpot API key")
    if resp.status_code != 200:
        raise HTTPException(400, f"HubSpot API error: {resp.status_code}")
    account_info = resp.json()

    current_user.hubspotApiKey = api_key
    current_user.hubspotPortalId = str(account_info.get("portalId", ""))
    db.commit()

    logger.info("HubSpot connected", user_id=str(current_user.id),
                portal_id=current_user.hubspotPortalId)

    return {"status": "ok", "portalId": current_user.hubspotPortalId}


@router.delete("/hubspot")
def disconnect_hubspot(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Disconnect HubSpot by clearing the API key."""
    current_user.hubspotApiKey = None
    current_user.hubspotPortalId = None
    db.commit()

    logger.info("HubSpot disconnected", user_id=str(current_user.id))

    return {"status": "ok"}


@router.get("/hubspot/status")
def get_hubspot_status(
    current_user: User = Depends(get_current_user),
):
    """Check whether HubSpot is connected."""
    return {
        "connected": bool(current_user.hubspotApiKey),
        "portalId": current_user.hubspotPortalId,
    }
