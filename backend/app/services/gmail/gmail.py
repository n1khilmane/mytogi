"""Gmail integration service with deal intelligence pipeline.

This service implements the new processing flow:
1. Email arrives (Gmail scan)
2. Deal linking via sender domain/contacts
3. Load deal snapshot (bounded context)
4. Signal extraction (Gemini AI)
5. Priority synthesis (deterministic Python)
6. Database transaction (snapshot, contacts, threads, signals, suggestions)
7. Emit Socket.IO events
"""
import base64
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import structlog
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    AISuggestion,
    Commitment,
    CommitmentStatus,
    DealContext,
    EmailProcessed,
    User,
    UserResponsibilityProfile,
)
from app.realtime import EMAIL_SCANNED, emit_to_user
from app.redis_client import get_redis
from app.services.ai.invocation_capture import CaptureContext, link_invocation_to_email
from app.services.architecture.capture import capture_message
from app.services.deals.snapshot_manager import SnapshotManager, get_or_create_contact, upsert_thread_summary
from app.services.detection.commitment_detector import detect_commitments
from app.services.detection.completion_caller import (
    emit_pending_routing_events,
    scan_inbound_for_completion,
    scan_outbound_for_completion,
)

# Commitment architecture imports
from app.services.detection.kill_filter import apply_kill_filter
from app.services.detection.post_processor import process_detected_commitments
from app.services.detection.thread_context import fetch_prior_turn
from app.services.gmail.detection_status import clear_detecting, mark_detecting
from app.services.intelligence.state_extractor import extract_state_updates

logger = structlog.get_logger()


async def get_gmail_service(user: User, db: Session):
    """
    Get Gmail API service with refreshed credentials.

    Args:
        user: User object with Google tokens
        db: Database session

    Returns:
        Gmail API service

    Raises:
        Exception: If Gmail not connected
    """
    if not user.googleAccessToken:
        raise Exception("Gmail not connected")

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

    return build('gmail', 'v1', credentials=credentials)


# Per-message Gemini attempt budget, inbox and sent alike. Counted in Redis BEFORE the
# first LLM call on a message, so a crash, an OOM kill and a rolled-back transaction all
# count — not only exceptions the loop catches. Past the budget the message is recorded
# as processed WITHOUT calling Gemini again. Sep 22-23 2026: one sent forward whose
# persist step failed on an FK error was re-detected every 30 s for 12 h (1437 billed
# calls) because the sent loop only rolled back and the old counter lived in the inbox
# loop's except handler. TTL matches the EmailProcessed dedup horizon.
_MAX_EMAIL_ATTEMPTS = 3
_ATTEMPT_KEY_TTL_SECONDS = 7 * 24 * 3600


def _attempt_key(user_id, message_id: str) -> str:
    return f"togi:email_attempt:{user_id}:{message_id}"


def _llm_budget_exhausted(r, user_id, message_id: str) -> Tuple[int, bool]:
    """Count one attempt on this message; True once more than _MAX_EMAIL_ATTEMPTS have
    started. Fail-open when Redis is unavailable (the scan lock needs Redis anyway)."""
    key = _attempt_key(user_id, message_id)
    try:
        attempts = int(r.incr(key))
        r.expire(key, _ATTEMPT_KEY_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001
        logger.warning("email_attempt_counter_unavailable", message_id=message_id, error=str(e))
        return 0, False
    return attempts, attempts > _MAX_EMAIL_ATTEMPTS


def _mark_processed_without_llm(
    db: Session, r, *, user_id, message_id: str, subject: Optional[str],
    from_address: Optional[str], thread_id: Optional[str], kind: str, attempts: int,
) -> None:
    """Record the message as processed so no later scan spends Gemini calls on it."""
    try:
        db.add(EmailProcessed(
            userId=user_id,
            emailId=message_id,
            threadId=thread_id,
            subject=subject or '',
            from_=from_address or '',
            kind=kind,
            actionItemsExtracted=0,
        ))
        db.commit()
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.error("email_skip_failed", message_id=message_id, kind=kind, error=str(e))
        return
    try:
        r.delete(_attempt_key(user_id, message_id))
    except Exception:  # noqa: BLE001
        pass
    logger.warning(
        "email_skipped_after_repeated_attempts",
        message_id=message_id, kind=kind, attempts=attempts,
    )


def _already_processed_ids(db: Session, message_ids: List[str]) -> set:
    """Return the subset of `message_ids` that already have an EmailProcessed row.

    One `WHERE emailId IN (...)` query instead of one SELECT per id.
    """
    if not message_ids:
        return set()
    rows = db.query(EmailProcessed.emailId).filter(
        EmailProcessed.emailId.in_(message_ids)
    ).all()
    return {row[0] for row in rows}


async def scan_emails_for_user(
    user_id: str,
    db: Session,
    target_message_id: Optional[str] = None,
) -> dict:
    """
    Scan user's Gmail for action items using the new deal intelligence pipeline.

    Pipeline:
    1. Get recent emails from Gmail
    2. For each email:
       a. Link to deal via sender/contacts
       b. Load deal snapshot
       c. Extract signals with AI
       d. Compute priority deterministically
       e. Update snapshot, create suggestions
       f. Log signals for audit

    Args:
        user_id: User ID
        db: Database session
        target_message_id: If set, only process this single Gmail message ID
            (skips the inbox list query and dedup check). Used by the per-email
            re-detect endpoint.

    Returns:
        Dictionary with processing stats

    Raises:
        Exception: If scanning fails
    """
    r = get_redis()
    try:
        # Get user
        user = db.query(User).filter(User.id == user_id).first()
        if not user:
            raise Exception(f"User not found: {user_id}")

        # Initialize services
        snapshot_manager = SnapshotManager(db)

        # Get Gmail service
        gmail = await get_gmail_service(user, db)

        if target_message_id:
            # Single-message mode: skip the inbox list and dedup check.
            messages = [{"id": target_message_id}]
        else:
            # Get recent emails from Primary inbox only.
            # Excludes: Promotions, Social, Updates, Spam, and Trash.
            # IMPORTANT: Use `after:` to never process emails sent before the user
            # signed up — prevents backfilling hundreds of old emails on first login.
            signup_epoch = int(user.createdAt.timestamp())
            query = f"(is:unread OR newer_than:1d) category:primary -is:spam -is:trash after:{signup_epoch}"
            response = gmail.users().messages().list(
                userId='me',
                q=query,
                maxResults=50
            ).execute()

            messages = response.get('messages', [])
        processed_count = 0
        commitments_created_count = 0
        deals_updated = 0

        # Dedup in ONE query: the listed ids vs emails_processed.emailId (unique
        # index). Previously one SELECT per listed message (up to 50 per tick
        # per user with zero new mail). Skipped for single-message re-detect.
        already_processed = _already_processed_ids(
            db, [m.get('id') for m in messages if m.get('id')],
        ) if not target_message_id else set()

        for message in messages:
            message_id = message.get('id')
            if not message_id:
                continue

            if message_id in already_processed:
                continue

            thread_id = None  # set once the message is fetched; read by the finally below
            marked = False    # only the iteration that set the marker may clear it
            try:
                # Get full message
                msg = gmail.users().messages().get(
                    userId='me',
                    id=message_id,
                    format='full'
                ).execute()

                # Extract headers
                headers = msg.get('payload', {}).get('headers', [])
                subject = next((h['value'] for h in headers if h['name'] == 'Subject'), '')
                from_address = next((h['value'] for h in headers if h['name'] == 'From'), '')
                thread_id = msg.get('threadId')

                # Parse sender email
                sender_email = _extract_email(from_address)

                # Skip messages the USER authored. Gmail's category:primary scan can
                # surface the user's own recent reply in an active thread, and the
                # per-message redetect path runs this same loop — running the INBOUND
                # detector on the user's own words mints spurious self-commitments from
                # their delegations/requests (e.g. "Looping in Sales & Marketing").
                # Do NOT write an EmailProcessed row here: the Channel-2 sent scan dedups
                # on emailId (see below) and must own this message (completion +
                # kind='sent'). Outbound completion is handled there; genuine outbound
                # self-commitments are out of scope for the inbound detector.
                if sender_email and sender_email == (user.email or "").lower():
                    logger.info(
                        "skip_user_authored_inbound",
                        message_id=message_id, user_id=str(user.id),
                    )
                    continue

                # Rollout 06: the sidebar's "Checking…" strip — marked only now that
                # this message will actually run through detection; cleared in finally.
                mark_detecting(user.id, thread_id)
                marked = True

                # Extract body
                body = _extract_email_body(msg)

                # === NEW PIPELINE: Deal Intelligence ===

                if not body:
                    logger.warning("Empty email body, skipping AI extraction", message_id=message_id, user_id=str(user.id))
                    email_processed = EmailProcessed(
                        userId=user.id,
                        emailId=message_id,
                        threadId=thread_id,
                        subject=subject,
                        from_=from_address,
                        actionItemsExtracted=0
                    )
                    db.add(email_processed)
                    db.commit()
                    processed_count += 1
                    continue

                # Step 1: Link to deal via sender/contacts OR create new deal
                deal_id = await snapshot_manager.link_email_to_deal(sender_email, user.id)
                deal_context = None
                snapshot = None

                if not deal_id:
                    # Create new deal context for new contact (unique per email, not domain)
                    # Use email as deal_id initially - can be merged later if needed
                    deal_id = f"deal_{sender_email.replace('@', '_at_').replace('.', '_')}"
                    sender_name = _extract_name(from_address) or sender_email
                    company = sender_email.split('@')[1] if '@' in sender_email else "Unknown"
                    deal_name = f"{sender_name or company}"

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
                else:
                    # Step 2: Load deal snapshot
                    snapshot = await snapshot_manager.load_snapshot(deal_id, user.id)
                    deal_context = db.execute(
                        select(DealContext).where(
                            DealContext.dealId == deal_id,
                            DealContext.userId == user.id
                        )
                    ).scalar_one_or_none()

                # Gemini attempt budget — counted BEFORE the first LLM call on this message.
                attempts, exhausted = _llm_budget_exhausted(r, user_id, message_id)
                if exhausted:
                    _mark_processed_without_llm(
                        db, r, user_id=user_id, message_id=message_id, subject=subject,
                        from_address=from_address, thread_id=thread_id, kind='inbox',
                        attempts=attempts,
                    )
                    continue

                # Step 3: Extract rolling-state updates (snapshot delta, thread summary,
                # contact sentiment). Owned by the new state extractor in the
                # intelligence layer. Replaces legacy extract_signals_from_email's
                # state-update side-effects.
                state_result = await extract_state_updates(
                    content=body,
                    subject=subject,
                    from_address=from_address,
                    snapshot=snapshot,
                    event_type="Email",
                )

                # Step 4: Update contact (always create/upsert; sentiment update is opt-in)
                sender_name = _extract_name(from_address)
                contact = await get_or_create_contact(
                    db, user.id, sender_email, sender_name, deal_context
                )
                if state_result.snapshotDelta.stakeholderUpdates:
                    updates = state_result.snapshotDelta.stakeholderUpdates.get(sender_email, {})
                    if 'sentiment' in updates:
                        from app.models import ContactSentiment
                        try:
                            contact.sentiment = ContactSentiment(updates['sentiment'])
                        except ValueError:
                            pass

                # Step 5: Update thread summary
                if thread_id:
                    participants = _extract_all_emails(headers)
                    await upsert_thread_summary(
                        db, user.id, thread_id, subject,
                        state_result.threadSummary,
                        state_result.pendingAction,
                        participants,
                        deal_context,
                    )

                # Step 6: Update rolling deal snapshot
                if snapshot and deal_id:
                    await snapshot_manager.update_snapshot(
                        deal_id, user.id, state_result.snapshotDelta
                    )
                    if deal_context:
                        from datetime import datetime, timezone
                        deal_context.lastActivityAt = datetime.now(timezone.utc)
                        db.flush()
                    deals_updated += 1

                # ============================================================
                # COMMITMENT PIPELINE (single source of detection)
                # ============================================================
                commitment_ids_created = []
                kill_filter_rule = None
                kill_filter_passed = True
                detection_result = None  # may stay None if kill filter trips or pipeline errors

                try:
                    # Convert Gmail headers list to dict for kill filter
                    headers_dict = {h['name']: h['value'] for h in headers}
                    # Extract all recipients (To + Cc)
                    to_addresses = _extract_all_emails(headers)
                    # User's ignore list from settings
                    user_ignore_list = (user.settings or {}).get("ignored_senders", [])
                    # User's domain
                    user_domain = user.email.split("@")[1] if "@" in user.email else ""
                    # v2.2: org_domains list (drives internal/external counterparty classification
                    # in the Composition Layer's R3). Seed from the user's own domain on first
                    # use so the feature works without a settings UI. Persisted back to
                    # user.settings only when first seeded so the seed is visible to admin tools.
                    org_domains = (user.settings or {}).get("org_domains")
                    if not org_domains:
                        org_domains = [user_domain] if user_domain else []
                        if user_domain:
                            new_settings = dict(user.settings or {})
                            new_settings["org_domains"] = org_domains
                            user.settings = new_settings
                            db.add(user)

                    # Step 10: Kill filter
                    filter_result = apply_kill_filter(
                        subject=subject,
                        from_address=from_address,
                        headers=headers_dict,
                        recipients=to_addresses,
                        body=body,
                        user_ignore_list=user_ignore_list,
                        user_domain=user_domain,
                        db=db,
                        user_id=user.id,
                        hubspot_api_key=user.hubspotApiKey,
                        gmail_message_id=message_id,
                        thread_id=thread_id,
                    )
                    kill_filter_rule = filter_result.rule
                    kill_filter_passed = not filter_result.killed

                    if not filter_result.killed:
                        # Step 11: Commitment detection
                        snapshot_context = "No prior context available."
                        if snapshot:
                            from app.services.ai.gemini import _format_snapshot_for_prompt
                            snapshot_context = _format_snapshot_for_prompt(snapshot)

                        # Fix 1: user identity (prefer free-text role description)
                        user_role_str = user.role.value if user.role else "user"
                        try:
                            profile = db.query(UserResponsibilityProfile).filter(
                                UserResponsibilityProfile.userId == user.id
                            ).first()
                            if profile and profile.roleDescription:
                                user_role_str = profile.roleDescription
                        except Exception as e:
                            logger.warning("user_profile_lookup_failed", error=str(e))

                        # Fix 2: prior turn from Gmail thread
                        prior_turn = None
                        if thread_id:
                            try:
                                prior_turn = await fetch_prior_turn(gmail, thread_id, message_id)
                            except Exception as e:
                                logger.warning(
                                    "prior_turn_fetch_failed",
                                    error=str(e),
                                    thread_id=thread_id,
                                )

                        # Fix 3: existing open commitments on this thread
                        existing_open_str = None
                        if thread_id:
                            try:
                                open_rows = db.query(Commitment).filter(
                                    Commitment.userId == user.id,
                                    Commitment.sourceThreadId == thread_id,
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
                        detection_result = await detect_commitments(
                            content=body[:3000],
                            source_type="Email",
                            subject=subject,
                            from_address=from_address,
                            # v2.7: real headers — Gate 2 / RULE D need actual To/Cc
                            # placement, not the user's own address.
                            to_address=_header(headers_dict, 'To') or user.email,
                            cc_address=_header(headers_dict, 'Cc'),
                            context_summary=snapshot_context,
                            user_name=user.name or user.email.split('@')[0],
                            user_email=user.email,
                            user_role=user_role_str,
                            prior_turn=prior_turn,
                            existing_commitments=existing_open_str,
                            capture=CaptureContext(db=db, user_id=user.id),
                            org_domains=org_domains,
                            channel="inbound",
                            user_identity=user_identity,
                            recipient_emails=to_addresses,  # v2.6 post-filter parties (To+Cc)
                        )

                        if detection_result.commitments:
                            # Step 12: Post-process and persist commitments
                            created = await process_detected_commitments(
                                db=db,
                                user_id=user.id,
                                detected=detection_result.commitments,
                                source_type="email",
                                source_id=message_id,
                                deal_id=deal_id,
                                source_ref=subject,
                                source_thread_id=thread_id,
                                source_sender=sender_email,
                                org_domains=org_domains,
                                source_message_id=message_id,
                                # Gate C inputs (project-ownership judgment)
                                triggering_message_body=body,
                                triggering_message_to=_header(headers_dict, 'To'),
                                triggering_message_cc=_header(headers_dict, 'Cc'),
                                user_name=user.name or user.email.split('@')[0],
                                user_email=user.email,
                            )
                            commitment_ids_created = [str(c.id) for c in created]
                            commitments_created_count += len(created)

                except Exception as commit_err:
                    # Never let detection errors prevent the email from being marked processed
                    logger.warning(
                        "Commitment pipeline error, continuing",
                        message_id=message_id,
                        error=str(commit_err),
                    )

                # Mark as processed and commit — doing this per-email ensures that if
                # a later email fails, already-processed emails are not re-processed
                # on the next scan run (avoids duplicate Gemini calls on retry).
                email_processed = EmailProcessed(
                    userId=user.id,
                    emailId=message_id,
                    threadId=thread_id,
                    subject=subject,
                    from_=from_address,
                    actionItemsExtracted=len(commitment_ids_created),
                    killFilterRule=kill_filter_rule,
                    killFilterPassed=kill_filter_passed,
                )
                db.add(email_processed)
                db.flush()
                # Project Architecture shadow: To/Cc capture (no-op when the flag is off;
                # savepointed + never raises).
                capture_message(db, user_id=user.id, message_id=message_id, thread_id=thread_id,
                                headers=headers, direction="inbound", internal_date_ms=msg.get('internalDate'))
                # Back-patch the detection invocation row with the EmailProcessed.id
                # now that we have it. No-op when detection was skipped (kill filter,
                # pipeline error) or capture was disabled.
                if detection_result is not None:
                    link_invocation_to_email(db, detection_result.invocation_id, email_processed.id)

                # === Counterparty Commitment Detection (Spec A) ===
                # Per-record evaluation + Coverage Gate + new-record evaluation.
                # Runs AFTER user-commitment detection so the evaluator sees the
                # final record state on the context. Gated by ENABLE_COUNTERPARTY_PIPELINE.
                if kill_filter_passed and body:
                    try:
                        from app.services.detection.context_state import (
                            find_or_create_for_inbound,
                        )
                        from app.services.detection.counterparty_evaluator import (
                            evaluate_counterparty_records,
                        )
                        # Determine the context this inbound message belongs to.
                        # Use the first created commitment's context, else fall back
                        # to deal-based context lookup via the post_processor helper.
                        _created = locals().get('created', []) or []
                        target_context = None
                        if _created:
                            target_context = next(
                                (c.primaryContext for c in _created if c.primaryContext is not None),
                                None,
                            )
                        # First-contact threads have no Context yet, so the counterparty
                        # pass would be skipped entirely. Auto-create a Context so "the
                        # other side promises X" becomes a waiting-on on the very first
                        # email. External senders always qualify; internal senders (same
                        # org domain — e.g. colleagues) qualify only when
                        # COUNTERPARTY_INCLUDE_INTERNAL is on (internal-heavy teams, and
                        # required for same-domain test accounts).
                        if target_context is None and sender_email and "@" in sender_email:
                            sender_domain = sender_email.rsplit("@", 1)[-1].lower()
                            org_set = {d.lower() for d in (org_domains or [])}
                            if sender_domain and (
                                sender_domain not in org_set
                                or settings.COUNTERPARTY_INCLUDE_INTERNAL
                            ):
                                from app.models import CommitmentType
                                from app.services.detection.commitment_detector import DetectedCommitment
                                from app.services.detection.post_processor import (
                                    _resolve_or_create_context_for_counterparty,
                                )
                                synthetic = DetectedCommitment(
                                    type=CommitmentType.standard.value,
                                    direction="received",
                                    explicit_or_implicit="explicit",
                                    description=subject or "Inbound thread",
                                    source_text=(body or "")[:200],
                                    counterparty_name=_extract_name(from_address),
                                    counterparty_email_or_domain=sender_email,
                                    confidence={"actor": "high"},
                                )
                                target_context = _resolve_or_create_context_for_counterparty(
                                    db, user.id, synthetic, message_id,
                                )
                        # Reactivation routing: closed contexts within window
                        # reactivate; beyond window spawn soft-linked successor.
                        if target_context is not None:
                            target_context = find_or_create_for_inbound(
                                db, user.id, target_context,
                            )
                        if target_context is not None:
                            await evaluate_counterparty_records(
                                db,
                                user_id=user.id,
                                context=target_context,
                                triggering_message_id=message_id,
                                triggering_thread_id=thread_id,
                                triggering_message_body=body,
                                triggering_message_from=from_address,
                                # Real To header, not just user.email — the new-record
                                # path builds its post-filter thread parties (and the
                                # gate prompts' To: line) from this.
                                triggering_message_to=_header(headers_dict, 'To') or user.email,
                                triggering_message_subject=subject,
                                triggering_message_sent_at=None,
                                user_name=user.name or user.email.split('@')[0],
                                user_email=user.email,
                                org_domains=org_domains,
                                capture=CaptureContext(
                                    db=db, user_id=user.id,
                                    email_processed_id=email_processed.id,
                                ),
                                triggering_message_cc=_header(headers_dict, 'Cc'),
                            )
                    except Exception as eval_err:
                        # Evaluator failures must not block the surrounding scan.
                        logger.warning(
                            "counterparty_evaluator_failed",
                            message_id=message_id,
                            error=str(eval_err),
                        )

                # Auto-compose: collapse the granular WOO rows this email produced into ONE
                # per counterparty (sub-actions become subtasks). Best-effort; never blocks.
                if settings.ENABLE_COUNTERPARTY_COMPOSITION:
                    try:
                        from app.services.detection.counterparty_composition import (
                            compose_counterparty_for_message,
                        )
                        compose_counterparty_for_message(db, user.id, message_id)
                    except Exception as comp_err:
                        logger.warning(
                            "counterparty_composition_failed",
                            message_id=message_id, error=str(comp_err),
                        )

                # === Channel 3 (inbound implicit closure) ===
                # An inbound email can BOTH create new commitments AND imply that
                # an open user-commitment to the same sender has been fulfilled
                # ("got the deck, thanks!"). Runs after EmailProcessed.flush()
                # so the classifier invocations link to it.
                # prior_turn is only defined inside the kill-filter-passed branch
                # above; fall back to None if the kill filter tripped (we still
                # check kill_filter_passed below before invoking).
                _prior_turn = locals().get('prior_turn')
                if kill_filter_passed and body:
                    try:
                        await scan_inbound_for_completion(
                            db,
                            user_id=user.id,
                            message_id=message_id,
                            thread_id=thread_id,
                            subject=subject,
                            from_address=from_address,
                            to_address=user.email,
                            body=body,
                            prior_turn=_prior_turn,
                            capture=CaptureContext(
                                db=db, user_id=user.id,
                                email_processed_id=email_processed.id,
                            ),
                            # Third-party completion needs to know who the user is (aliases too)
                            # and which domains are internal. `user_identity` exists only when
                            # detection ran on this message; fall back to the User row.
                            org_domains=org_domains,
                            user_emails=[user.email, *((locals().get('user_identity') or {}).get("email_aliases") or [])],
                            user_name=(locals().get('user_identity') or {}).get("display_name") or user.name,
                        )
                    except Exception as ch3_err:
                        # Ch3 failures must never block the parent email scan.
                        logger.warning(
                            "ch3_completion_scan_failed",
                            message_id=message_id,
                            error=str(ch3_err),
                        )

                db.commit()
                # Drain any auto-close / confirm-prompt emits queued by Ch3.
                # Done AFTER commit so clients re-fetching on the socket event
                # see the committed state, not a half-written transaction.
                try:
                    await emit_pending_routing_events(db)
                except Exception as emit_err:
                    logger.warning("ch3_emit_failed", error=str(emit_err))
                processed_count += 1

            except Exception as e:
                db.rollback()
                logger.error(
                    "Failed to process email, skipping",
                    message_id=message_id,
                    error=str(e),
                    exc_info=True
                )
                # Retried by the next scan until the attempt budget above is spent.
            finally:
                if marked:
                    clear_detecting(user.id, thread_id)

        # ============================================================
        # CHANNEL 2 — outbound match scan over the user's Sent folder.
        # Lightweight branch: no detection, no snapshot, no scoring. Just
        # judges each outbound against the user's open commitments and
        # routes auto-close / confirm-prompt via the completion service.
        # ============================================================
        if not target_message_id and settings.ENABLE_COMPLETION_DETECTION:
            try:
                # Resolve org_domains once; the inbox loop seeds it per-user
                # but we re-read in case it was populated mid-scan.
                org_domains = (user.settings or {}).get("org_domains") or []
                if not org_domains and "@" in user.email:
                    org_domains = [user.email.split("@")[1]]

                sent_query = f"in:sent newer_than:1d after:{signup_epoch}"
                sent_response = gmail.users().messages().list(
                    userId='me', q=sent_query, maxResults=50,
                ).execute()
                sent_messages = sent_response.get('messages', [])

                # Global dedup on emailId in one query — sent and inbox messages
                # have distinct Gmail IDs, so this is safe.
                sent_already_processed = _already_processed_ids(
                    db, [m.get('id') for m in sent_messages if m.get('id')],
                )

                for sent_msg_ref in sent_messages:
                    sent_message_id = sent_msg_ref.get('id')
                    if not sent_message_id:
                        continue

                    if sent_message_id in sent_already_processed:
                        continue

                    sent_thread = None
                    sent_marked = False
                    try:
                        sent_full = gmail.users().messages().get(
                            userId='me', id=sent_message_id, format='full',
                        ).execute()
                        sent_headers = sent_full.get('payload', {}).get('headers', [])
                        sent_subject = next(
                            (h['value'] for h in sent_headers if h['name'] == 'Subject'), ''
                        )
                        sent_from = next(
                            (h['value'] for h in sent_headers if h['name'] == 'From'), ''
                        )
                        sent_to = next(
                            (h['value'] for h in sent_headers if h['name'] == 'To'), ''
                        )
                        sent_thread = sent_full.get('threadId')
                        mark_detecting(user.id, sent_thread)  # rollout 06 "Checking… your last reply"
                        sent_marked = True
                        sent_body = _extract_email_body(sent_full)
                        sent_cc = next(
                            (h['value'] for h in sent_headers if h['name'].lower() == 'cc'), ''
                        )

                        # All recipients (To + Cc), excluding the user themselves
                        all_addrs = _extract_all_emails(sent_headers)
                        user_email_lower = (user.email or "").lower()
                        recipients = [
                            a for a in all_addrs
                            if a != user_email_lower
                        ]

                        # Gemini attempt budget — counted BEFORE the outbound LLM passes.
                        attempts, exhausted = _llm_budget_exhausted(r, user.id, sent_message_id)
                        if exhausted:
                            _mark_processed_without_llm(
                                db, r, user_id=user.id, message_id=sent_message_id,
                                subject=sent_subject, from_address=sent_from,
                                thread_id=sent_thread, kind='sent', attempts=attempts,
                            )
                            continue

                        # Create EmailProcessed FIRST so the classifier
                        # invocation rows can link to it. kind='sent'
                        # discriminator separates these from inbox dedup.
                        ep_sent = EmailProcessed(
                            userId=user.id,
                            emailId=sent_message_id,
                            threadId=sent_thread,
                            subject=sent_subject,
                            from_=sent_from,
                            kind='sent',
                            actionItemsExtracted=0,
                        )
                        db.add(ep_sent)
                        db.flush()
                        capture_message(db, user_id=user.id, message_id=sent_message_id,
                                        thread_id=sent_thread, headers=sent_headers, direction="sent",
                                        internal_date_ms=sent_full.get('internalDate'))

                        # Skip the classifier scan when there's no body to
                        # judge, but still keep the EmailProcessed row so
                        # we don't re-fetch the same empty message every poll.
                        if sent_body and recipients:
                            sent_prior_turn = None
                            if sent_thread:
                                try:
                                    sent_prior_turn = await fetch_prior_turn(
                                        gmail, sent_thread, sent_message_id,
                                    )
                                except Exception as pt_err:
                                    logger.warning(
                                        "sent_prior_turn_failed",
                                        thread_id=sent_thread, error=str(pt_err),
                                    )

                            await scan_outbound_for_completion(
                                db,
                                user_id=user.id,
                                user_org_domains=org_domains,
                                message_id=sent_message_id,
                                thread_id=sent_thread,
                                subject=sent_subject,
                                from_address=sent_from,
                                recipient_emails=recipients,
                                body=sent_body,
                                prior_turn=sent_prior_turn,
                                capture=CaptureContext(
                                    db=db, user_id=user.id,
                                    email_processed_id=ep_sent.id,
                                ),
                            )

                            # Outbound Delegation: detect work the user just handed off
                            # to others in this sent message → counterparty "waiting on
                            # others" records. Runs AFTER completion so the user's own
                            # part is closed first (thread_has_completed → the new WOO
                            # then surfaces in § Waiting On Others). No-op unless
                            # ENABLE_OUTBOUND_DELEGATION is set.
                            from app.services.detection.counterparty_evaluator import (
                                scan_outbound_for_delegation,
                            )
                            await scan_outbound_for_delegation(
                                db,
                                user_id=user.id,
                                message_id=sent_message_id,
                                thread_id=sent_thread,
                                subject=sent_subject,
                                from_address=sent_from,
                                recipient_emails=recipients,
                                body=sent_body,
                                prior_turn=sent_prior_turn,
                                user_name=user.name or user.email.split('@')[0],
                                user_email=user.email,
                                org_domains=org_domains,
                                capture=CaptureContext(
                                    db=db, user_id=user.id,
                                    email_processed_id=ep_sent.id,
                                ),
                                cc=sent_cc,
                            )

                            # Compose the delegated WOOs this sent message produced.
                            if settings.ENABLE_COUNTERPARTY_COMPOSITION:
                                try:
                                    from app.services.detection.counterparty_composition import (
                                        compose_counterparty_for_message,
                                    )
                                    compose_counterparty_for_message(db, user.id, sent_message_id)
                                except Exception as comp_err:
                                    logger.warning(
                                        "counterparty_composition_failed_outbound",
                                        error=str(comp_err),
                                    )

                        db.commit()
                        try:
                            await emit_pending_routing_events(db)
                        except Exception as emit_err:
                            logger.warning("ch2_emit_failed", error=str(emit_err))

                    except Exception as sent_err:
                        # Rolls back the EmailProcessed row too, so the next scan retries —
                        # bounded by the attempt budget above.
                        db.rollback()
                        logger.warning(
                            "sent_email_processing_failed",
                            message_id=sent_message_id,
                            error=str(sent_err),
                        )
                    finally:
                        if sent_marked:
                            clear_detecting(user.id, sent_thread)
            except Exception as sent_scan_err:
                # Outer sent-scan failure must not break the inbox-scan results.
                logger.warning("sent_scan_failed", error=str(sent_scan_err))

        # Emit Socket.IO event
        await emit_to_user(
            str(user_id),
            EMAIL_SCANNED,
            {
                "processed": processed_count,
                "commitmentsCreated": commitments_created_count,
                "dealsUpdated": deals_updated,
            }
        )

        logger.info(
            "Email scan completed",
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
        logger.error("Error scanning emails", user_id=user_id, error=str(e))
        raise


def _extract_email_body(msg: Dict[str, Any]) -> str:
    """Extract email body from message payload, falling back to HTML if no plain text."""
    import html as html_module

    body = ''
    html_body = ''
    payload = msg.get('payload', {})

    def _walk(part: Dict[str, Any]) -> None:
        # Recurse through every multipart level (mixed > related > alternative > text/plain).
        # A fixed two-level walk returned '' for replies with inline images/signatures, and
        # the Ch2 sent scan skips classification on an empty body (never retried).
        nonlocal body, html_body
        mime = part.get('mimeType', '')
        # Attachments and forwarded/attached messages are not this email's body.
        if mime == 'message/rfc822' or part.get('filename'):
            return
        data = part.get('body', {}).get('data')
        if mime == 'text/plain' and data:
            body += base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
        elif mime == 'text/html' and data:
            html_body += base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')
        for sub in part.get('parts') or []:
            _walk(sub)

    if payload.get('body', {}).get('data'):
        body = base64.urlsafe_b64decode(payload['body']['data']).decode('utf-8', errors='ignore')
    elif payload.get('parts'):
        for part in payload['parts']:
            _walk(part)

    # Fallback: strip tags from HTML if no plain text was found
    if not body and html_body:
        import re as _re
        # Remove script/style blocks
        cleaned = _re.sub(r'<(script|style)[^>]*>.*?</\1>', '', html_body, flags=_re.DOTALL | _re.IGNORECASE)
        # Block tags → newlines
        cleaned = _re.sub(r'<(br|p|div|h[1-6]|li|tr)[^>]*/?>', '\n', cleaned, flags=_re.IGNORECASE)
        # Strip remaining tags
        cleaned = _re.sub(r'<[^>]+>', '', cleaned)
        # Decode entities and collapse whitespace
        body = _re.sub(r'\n\s*\n', '\n\n', html_module.unescape(cleaned)).strip()

    return body


def _extract_email_html(msg: Dict[str, Any]) -> Optional[str]:
    """Return the raw text/html body of a Gmail message, or None if absent."""
    payload = msg.get('payload', {})
    mime = payload.get('mimeType', '')

    def _decode(data: str) -> str:
        return base64.urlsafe_b64decode(data).decode('utf-8', errors='ignore')

    if mime == 'text/html' and payload.get('body', {}).get('data'):
        return _decode(payload['body']['data'])

    stack: List[Dict[str, Any]] = list(payload.get('parts', []) or [])
    while stack:
        part = stack.pop(0)
        part_mime = part.get('mimeType', '')
        data = part.get('body', {}).get('data')
        if part_mime == 'text/html' and data:
            return _decode(data)
        if part.get('parts'):
            stack.extend(part['parts'])
    return None


def _extract_email(from_address: str) -> str:
    """Extract email address from 'Name <email>' format."""
    import re
    match = re.search(r'<([^>]+)>', from_address)
    if match:
        return match.group(1).lower()
    # If no angle brackets, assume the whole string is the email
    return from_address.strip().lower()


def _extract_name(from_address: str) -> Optional[str]:
    """Extract name from 'Name <email>' format."""
    import re
    match = re.match(r'^([^<]+)\s*<', from_address)
    if match:
        name = match.group(1).strip().strip('"\'')
        return name if name else None
    return None


def _header(headers_dict: Dict[str, str], name: str) -> str:
    """Case-insensitive header lookup ('Cc' vs 'CC' vs 'cc' — all RFC-legal)."""
    for k, v in headers_dict.items():
        if k.lower() == name.lower():
            return v
    return ''


def _extract_all_emails(headers: List[Dict[str, str]]) -> List[str]:
    """Extract all email addresses from headers (To, Cc, From)."""
    import re
    emails = set()
    for header in headers:
        if header['name'].lower() in ['from', 'to', 'cc']:
            value = header['value']
            # Find all email addresses
            found = re.findall(r'[\w\.-]+@[\w\.-]+\.\w+', value)
            emails.update(e.lower() for e in found)
    return list(emails)


# Read-state sync configuration
_READ_STATE_RECHECK_GAP = timedelta(minutes=25)  # skip if checked recently
_READ_STATE_MAX_PER_RUN = 100  # cap Gmail get() calls per user per tick


async def sync_read_state_for_user(user_id: str, db: Session) -> dict:
    """Update isRead/readAt on EmailProcessed for emails with active suggestions.

    Looks up Gmail label state for messages whose `sourceId` matches an active
    (un-accepted, un-dismissed) AISuggestion. Updates are throttled by
    `lastReadCheckAt` to limit Gmail quota usage.

    Returns:
        {"checked": int, "updated": int}
    """
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.googleAccessToken:
        return {"checked": 0, "updated": 0}

    now = datetime.now(timezone.utc)
    gap_threshold = now - _READ_STATE_RECHECK_GAP

    # EmailProcessed rows whose emailId is referenced by at least one active
    # suggestion OR active commitment. Both pipelines persist to EmailProcessed,
    # so the union covers legacy + new pipeline candidates.
    from app.models import Commitment, CommitmentStatus  # local import to avoid circular at module load

    suggestion_source_ids = (
        db.query(AISuggestion.sourceId)
        .filter(
            AISuggestion.userId == user.id,
            AISuggestion.sourceId.isnot(None),
            AISuggestion.acceptedAt.is_(None),
            AISuggestion.dismissedAt.is_(None),
        )
        .distinct()
    )
    commitment_source_ids = (
        db.query(Commitment.sourceId)
        .filter(
            Commitment.userId == user.id,
            Commitment.sourceId.isnot(None),
            Commitment.status == CommitmentStatus.detected,
            Commitment.acceptedAt.is_(None),
            Commitment.dismissedAt.is_(None),
            Commitment.expiredAt.is_(None),
        )
        .distinct()
    )
    active_source_ids = list({r[0] for r in suggestion_source_ids if r[0]} |
                             {r[0] for r in commitment_source_ids if r[0]})
    if not active_source_ids:
        return {"checked": 0, "updated": 0}

    candidates = (
        db.query(EmailProcessed)
        .filter(
            EmailProcessed.userId == user.id,
            EmailProcessed.emailId.in_(active_source_ids),
        )
        .all()
    )

    # Skip those checked recently
    pending = [
        e for e in candidates
        if e.lastReadCheckAt is None
        or (e.lastReadCheckAt.tzinfo and e.lastReadCheckAt < gap_threshold)
        or (not e.lastReadCheckAt.tzinfo and e.lastReadCheckAt.replace(tzinfo=timezone.utc) < gap_threshold)
    ][:_READ_STATE_MAX_PER_RUN]

    if not pending:
        return {"checked": 0, "updated": 0}

    gmail = await get_gmail_service(user, db)

    checked = 0
    updated = 0
    for row in pending:
        try:
            msg = gmail.users().messages().get(
                userId='me',
                id=row.emailId,
                fields='id,labelIds',
            ).execute()
        except Exception as e:
            err_str = str(e)
            if '404' in err_str or 'Not Found' in err_str:
                # Message no longer exists in Gmail (deleted/purged); skip.
                row.lastReadCheckAt = now
                checked += 1
                continue
            logger.warning(
                "Read-state sync: gmail.get failed",
                user_id=str(user.id),
                email_id=row.emailId,
                error=err_str,
            )
            continue

        label_ids = msg.get('labelIds') or []
        is_read_now = 'UNREAD' not in label_ids

        previous_is_read = row.isRead
        row.isRead = is_read_now
        if is_read_now and row.readAt is None:
            row.readAt = now
        row.lastReadCheckAt = now
        checked += 1
        if previous_is_read != is_read_now or (is_read_now and row.readAt == now):
            updated += 1

    db.commit()
    logger.info(
        "Read-state sync for user complete",
        user_id=str(user.id),
        checked=checked,
        updated=updated,
        candidates=len(candidates),
    )
    return {"checked": checked, "updated": updated}


async def get_thread_for_user(user: User, thread_id: str, db: Session) -> Dict[str, Any]:
    """
    Fetch a Gmail thread and return it shaped for the frontend EmailThread type.

    Body is not persisted in our DB, so this calls Gmail API live.
    """
    from email.utils import parsedate_to_datetime

    service = await get_gmail_service(user, db)
    thread = service.users().threads().get(
        userId='me', id=thread_id, format='full'
    ).execute()

    user_email = (user.email or '').lower()
    thread_subject = ''
    messages_out: List[Dict[str, Any]] = []

    def _parse_address_list(raw: str) -> List[Dict[str, str]]:
        import re
        if not raw:
            return []
        out: List[Dict[str, str]] = []
        for chunk in re.split(r',(?![^<]*>)', raw):
            chunk = chunk.strip()
            if not chunk:
                continue
            email_addr = _extract_email(chunk)
            name = _extract_name(chunk) or email_addr
            out.append({"name": name, "email": email_addr})
        return out

    for msg in thread.get('messages', []):
        headers = {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', [])}
        subject = headers.get('subject', '') or ''
        if not thread_subject and subject:
            thread_subject = subject

        from_raw = headers.get('from', '') or ''
        sender_email = _extract_email(from_raw) if from_raw else ''
        sender_name = _extract_name(from_raw) or sender_email

        to_list = _parse_address_list(headers.get('to', '') or '')

        date_raw = headers.get('date', '')
        try:
            date_parsed = parsedate_to_datetime(date_raw) if date_raw else datetime.fromtimestamp(
                int(msg.get('internalDate', '0')) / 1000, tz=timezone.utc
            )
        except (TypeError, ValueError):
            date_parsed = datetime.fromtimestamp(
                int(msg.get('internalDate', '0')) / 1000, tz=timezone.utc
            )

        messages_out.append({
            "id": msg.get('id', ''),
            "from": {"name": sender_name, "email": sender_email},
            "to": to_list,
            "date": date_parsed,
            "subject": subject,
            "body": _extract_email_body(msg),
            "html": _extract_email_html(msg),
            "isFromUser": bool(sender_email) and sender_email == user_email,
        })

    # Oldest → newest (Gmail already returns in this order; sort defensively)
    messages_out.sort(key=lambda m: m["date"])

    return {
        "id": thread.get('id', thread_id),
        "subject": thread_subject or '(no subject)',
        "messages": messages_out,
    }


async def list_thread_message_summaries(
    user: User, thread_id: str, db: Session
) -> List[Dict[str, Any]]:
    """
    Lightweight version of get_thread_for_user — returns per-message metadata
    only (no body), suitable for picker UIs. Uses Gmail API format=metadata,
    which is dramatically cheaper than format=full and includes the native
    `snippet` Gmail provides.

    Returns oldest-first list of:
        {id, sender_name, sender_email, subject, snippet, received_at,
         to_name, to_email, is_from_user}
    """
    from email.utils import parsedate_to_datetime

    service = await get_gmail_service(user, db)
    thread = service.users().threads().get(
        userId='me',
        id=thread_id,
        format='metadata',
        metadataHeaders=['From', 'To', 'Subject', 'Date'],
    ).execute()

    # Primary + send-as aliases: a message from an alias is still the user's own mail.
    from app.auth import build_user_identity  # local: auth imports this module's helpers
    _ident = build_user_identity(user, db)
    own_emails = {
        a.strip().lower() for a in [_ident["primary_email"], *_ident["email_aliases"]] if a and a.strip()
    }
    out: List[Dict[str, Any]] = []
    for msg in thread.get('messages', []):
        headers = {h['name'].lower(): h['value'] for h in msg.get('payload', {}).get('headers', [])}
        from_raw = headers.get('from', '') or ''
        sender_email = _extract_email(from_raw) if from_raw else ''
        sender_name = _extract_name(from_raw) or sender_email
        to_raw = headers.get('to', '') or ''
        to_email = _extract_email(to_raw) if to_raw else ''
        to_name = (_extract_name(to_raw) or to_email) if to_raw else ''

        date_raw = headers.get('date', '')
        try:
            date_parsed = parsedate_to_datetime(date_raw) if date_raw else datetime.fromtimestamp(
                int(msg.get('internalDate', '0')) / 1000, tz=timezone.utc
            )
        except (TypeError, ValueError):
            date_parsed = datetime.fromtimestamp(
                int(msg.get('internalDate', '0')) / 1000, tz=timezone.utc
            )

        out.append({
            "id": msg.get('id', ''),
            "sender_name": sender_name,
            "sender_email": sender_email,
            "subject": headers.get('subject', '') or '',
            "snippet": msg.get('snippet', '') or '',
            "received_at": date_parsed,
            "to_name": to_name,
            "to_email": to_email,
            "is_from_user": bool(sender_email) and sender_email.lower() in own_emails,
        })

    out.sort(key=lambda m: m["received_at"])
    return out
