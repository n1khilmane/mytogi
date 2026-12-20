"""Google Calendar/Meetings integration service with deal intelligence pipeline.

This service implements the new processing flow for meetings:
1. Meeting ends (Calendar scan)
2. Deal linking via attendees
3. Load deal snapshot (bounded context)
4. Signal extraction (Gemini AI)
5. Priority synthesis (deterministic Python)
6. Database transaction (snapshot, contacts, signals, suggestions)
7. Emit Socket.IO events
"""
from datetime import datetime, timedelta, timezone

import structlog
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Commitment,
    CommitmentStatus,
    DealContext,
    MeetingProcessed,
    User,
    UserResponsibilityProfile,
)
from app.realtime import MEETING_SCANNED, emit_to_user
from app.services.ai.invocation_capture import CaptureContext, link_invocation_to_meeting
from app.services.deals.snapshot_manager import SnapshotManager, get_or_create_contact

# Commitment architecture imports
from app.services.detection.commitment_detector import detect_commitments
from app.services.detection.post_processor import process_detected_commitments
from app.services.intelligence.state_extractor import extract_state_updates

logger = structlog.get_logger()


async def get_calendar_service(user: User, db: Session):
    """
    Get Google Calendar API service with refreshed credentials.

    Args:
        user: User object with Google tokens
        db: Database session

    Returns:
        Calendar API service

    Raises:
        Exception: If Calendar not connected
    """
    if not user.googleAccessToken:
        raise Exception("Google Calendar not connected")

    # Create credentials
    credentials = Credentials(
        token=user.googleAccessToken,
        refresh_token=user.googleRefreshToken,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=settings.GOOGLE_CLIENT_ID,
        client_secret=settings.GOOGLE_CLIENT_SECRET
    )

    # Refresh token if expired
    token_expiry = user.googleTokenExpiry
    if token_expiry and token_expiry.tzinfo is None:
        token_expiry = token_expiry.replace(tzinfo=timezone.utc)
    if token_expiry and token_expiry < datetime.now(timezone.utc):
        try:
            credentials.refresh(Request())
        except Exception as e:
            error_str = str(e)
            if "invalid_grant" in error_str or "revoked" in error_str:
                logger.warning(
                    "Google token revoked — clearing tokens so user must re-authenticate",
                    user_id=str(user.id),
                )
                user.googleAccessToken = None
                user.googleRefreshToken = None
                user.googleTokenExpiry = None
                db.commit()
                raise Exception("Google token revoked. User must re-authenticate.")
            raise

        # Update tokens in database
        user.googleAccessToken = credentials.token
        if credentials.refresh_token:
            user.googleRefreshToken = credentials.refresh_token
        user.googleTokenExpiry = credentials.expiry

        db.commit()

    return build('calendar', 'v3', credentials=credentials)


async def scan_meetings_for_user(user_id: str, db: Session) -> dict:
    """
    Scan user's calendar meetings for action items using the new deal intelligence pipeline.

    Pipeline:
    1. Get meetings from last 24 hours
    2. For each meeting:
       a. Link to deal via attendees
       b. Load deal snapshot
       c. Extract signals with AI
       d. Compute priority deterministically
       e. Update snapshot, create suggestions
       f. Log signals for audit

    Args:
        user_id: User ID
        db: Database session

    Returns:
        Dictionary with processing stats

    Raises:
        Exception: If scanning fails
    """
    try:
        # Get user
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise Exception(f"User not found: {user_id}")

        # Initialize services
        snapshot_manager = SnapshotManager(db)

        # Get Calendar service
        calendar = await get_calendar_service(user, db)

        # Get meetings from last 24 hours, but never before user signup
        now = datetime.now(timezone.utc)
        yesterday = now - timedelta(days=1)
        signup_time = user.createdAt.replace(tzinfo=timezone.utc) if user.createdAt.tzinfo is None else user.createdAt
        if yesterday < signup_time:
            yesterday = signup_time

        response = calendar.events().list(
            calendarId='primary',
            timeMin=yesterday.strftime('%Y-%m-%dT%H:%M:%SZ'),
            timeMax=now.strftime('%Y-%m-%dT%H:%M:%SZ'),
            maxResults=50,
            singleEvents=True,
            orderBy='startTime'
        ).execute()

        events = response.get('items', [])
        processed_count = 0
        commitments_created_count = 0
        deals_updated = 0

        # Dedup in ONE query against meetings_processed.meetingId (unique index)
        # instead of one SELECT per listed event.
        listed_ids = [e.get('id') for e in events if e.get('id')]
        already_processed = set()
        if listed_ids:
            already_processed = {
                row[0] for row in db.query(MeetingProcessed.meetingId).filter(
                    MeetingProcessed.meetingId.in_(listed_ids)
                ).all()
            }

        for event in events:
            event_id = event.get('id')
            event_summary = event.get('summary')

            if not event_id or not event_summary:
                continue

            if event_id in already_processed:
                continue

            # Extract attendees
            attendees = event.get('attendees', [])
            attendee_emails = [
                a.get('email', '').lower()
                for a in attendees
                if a.get('email') and not a.get('self', False)
            ]

            # For MVP, use event description as "transcript"
            # In production, integrate with Google Meet transcript API
            transcript = event.get('description', event_summary)

            # === NEW PIPELINE: Deal Intelligence ===

            # Step 1: Link to deal via attendees OR create new deal
            deal_id = await snapshot_manager.link_meeting_to_deal(attendee_emails, user.id)
            deal_context = None
            snapshot = None

            if not deal_id and attendee_emails:
                # Create new deal context for new attendees (unique per email, not domain)
                # Use first external attendee's email as deal identifier
                first_attendee = attendee_emails[0]
                deal_id = f"deal_{first_attendee.replace('@', '_at_').replace('.', '_')}"
                company = first_attendee.split('@')[1] if '@' in first_attendee else "Unknown"
                deal_name = f"{event_summary} - {company}"

                # Use load_or_create_snapshot which will create the DealContext if it doesn't exist
                snapshot = await snapshot_manager.load_or_create_snapshot(
                    deal_id, user.id, deal_name
                )
                deal_context = db.execute(
                    select(DealContext).where(
                        DealContext.dealId == deal_id,
                        DealContext.userId == user.id
                    )
                ).scalar_one_or_none()
            elif deal_id:
                # Step 2: Load deal snapshot
                snapshot = await snapshot_manager.load_snapshot(deal_id, user.id)
                deal_context = db.execute(
                    select(DealContext).where(
                        DealContext.dealId == deal_id,
                        DealContext.userId == user.id
                    )
                ).scalar_one_or_none()

            # Step 3: Extract rolling-state updates (snapshot delta, sentiment).
            # Owned by the new state extractor in the intelligence layer.
            organizer_email_for_state = (event.get('organizer') or {}).get('email') or ""
            state_result = await extract_state_updates(
                content=transcript or "",
                subject=event_summary,
                from_address=organizer_email_for_state,
                snapshot=snapshot,
                event_type="Meeting",
            )

            # Step 4: Update contacts for all attendees, applying sentiment from state delta
            from app.models import ContactSentiment
            for attendee in attendees:
                email = attendee.get('email', '').lower()
                name = attendee.get('displayName')
                if email and not attendee.get('self', False):
                    contact = await get_or_create_contact(
                        db, user.id, email, name, deal_context
                    )
                    if state_result.snapshotDelta.stakeholderUpdates:
                        updates = state_result.snapshotDelta.stakeholderUpdates.get(email, {})
                        if 'sentiment' in updates:
                            try:
                                contact.sentiment = ContactSentiment(updates['sentiment'])
                            except ValueError:
                                pass

            # Step 5: Update rolling deal snapshot
            if snapshot and deal_id:
                await snapshot_manager.update_snapshot(
                    deal_id, user.id, state_result.snapshotDelta
                )
                if deal_context:
                    deal_context.lastActivityAt = datetime.now(timezone.utc)
                    db.flush()
                deals_updated += 1

            # ============================================================
            # COMMITMENT PIPELINE (meetings skip kill filter)
            # ============================================================
            commitment_ids_created = []
            detection_result = None
            # Bare event (no description): the "transcript" is just the title —
            # nothing real to detect, only hallucinated Prepare/Attend cards.
            skip_bare_event = (
                not (event.get('description') or '').strip()
                and getattr(settings, "ENABLE_MEETING_BARE_EVENT_SKIP", True)
            )
            if skip_bare_event:
                logger.info(
                    "meeting_bare_event_skipped",
                    meeting_id=event_id,
                    summary=event_summary[:80],
                )
            try:
                # Build context summary from snapshot
                snapshot_context = "No prior context available."
                if snapshot:
                    from app.services.ai.gemini import _format_snapshot_for_prompt
                    snapshot_context = _format_snapshot_for_prompt(snapshot)

                attendee_str = ", ".join(attendee_emails) if attendee_emails else ""

                # Fix 1: user identity (free-text role description preferred)
                user_role_str = user.role.value if user.role else "user"
                try:
                    profile = db.query(UserResponsibilityProfile).filter(
                        UserResponsibilityProfile.userId == user.id
                    ).first()
                    if profile and profile.roleDescription:
                        user_role_str = profile.roleDescription
                except Exception as e:
                    logger.warning("user_profile_lookup_failed", error=str(e))

                # Fix 3: existing open commitments on this deal (meetings have no thread)
                existing_open_str = None
                if deal_id:
                    try:
                        open_rows = db.query(Commitment).filter(
                            Commitment.userId == user.id,
                            Commitment.dealId == deal_id,
                            Commitment.status.in_([
                                CommitmentStatus.detected,
                                CommitmentStatus.pending,
                            ]),
                        ).order_by(Commitment.createdAt.desc()).limit(5).all()
                        if open_rows:
                            existing_open_str = "\n".join(
                                f"- {c.title or (c.description[:80] if c.description else '')} ({c.status.value})"
                                for c in open_rows
                            )
                    except Exception as e:
                        logger.warning("existing_commitments_lookup_failed", error=str(e))

                from app.auth import build_user_identity
                user_identity = build_user_identity(user, db=db)
                if not skip_bare_event:
                    detection_result = await detect_commitments(
                        content=transcript[:5000] if transcript else "",
                        source_type="Meeting",
                        subject=event_summary,
                        from_address=f"Attendees: {attendee_str}",
                        to_address=user.email,
                        context_summary=snapshot_context,
                        user_name=user.name or user.email.split('@')[0],
                        user_email=user.email,
                        user_role=user_role_str,
                        prior_turn=None,  # meetings have no thread
                        existing_commitments=existing_open_str,
                        capture=CaptureContext(db=db, user_id=user.id),
                        user_identity=user_identity,
                    )

                if detection_result is not None and detection_result.commitments:
                    organizer_email = (event.get('organizer') or {}).get('email')
                    created = await process_detected_commitments(
                        db=db,
                        user_id=user.id,
                        detected=detection_result.commitments,
                        source_type="meeting",
                        source_id=event_id,
                        deal_id=deal_id,
                        source_ref=event_summary,
                        source_thread_id=None,
                        source_sender=organizer_email,
                        user_name=user.name or user.email.split('@')[0],
                        user_email=user.email,
                    )
                    commitment_ids_created = [str(c.id) for c in created]
                    commitments_created_count += len(created)
            except Exception as commit_err:
                logger.warning(
                    "Commitment pipeline error, continuing",
                    meeting_id=event_id,
                    error=str(commit_err),
                )

            # Mark as processed
            meeting_processed = MeetingProcessed(
                userId=user.id,
                meetingId=event_id,
                meetingName=event_summary,
                transcript=transcript,
                actionItemsExtracted=len(commitment_ids_created),
            )
            db.add(meeting_processed)
            db.flush()
            if detection_result is not None:
                link_invocation_to_meeting(db, detection_result.invocation_id, meeting_processed.id)
            db.commit()
            processed_count += 1

        # Emit Socket.IO event
        await emit_to_user(
            str(user_id),
            MEETING_SCANNED,
            {
                "processed": processed_count,
                "commitmentsCreated": commitments_created_count,
                "dealsUpdated": deals_updated,
            }
        )

        logger.info(
            "Meeting scan completed",
            user_id=user_id,
            processed=processed_count,
            commitments=commitments_created_count,
            deals_updated=deals_updated,
        )

        return {
            "processed": processed_count,
            "commitmentsCreated": commitments_created_count,
            "dealsUpdated": deals_updated,
        }

    except Exception as e:
        logger.error("Error scanning meetings", user_id=user_id, error=str(e))
        raise


