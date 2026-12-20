"""Seed a LOCAL database with every card state the v14 sidebar / panel can render.

Rollout 06 E2E without Gmail scanning or Gemini: one user, one project, and the
commitments / tasks / events behind each of the twelve card states, plus the
needs-attention feed rows. Point it at a throwaway DB, never at dev/prod:

    DATABASE_URL=postgresql://togi:test_password@localhost:15433/togi_e2e \\
    JWT_SECRET=... python scripts/seed_ui_v14_local.py --email you@gmail.com \\
        --message "msg-f:1850123456789012345" --thread "thread-f:1850123456789012345" \\
        [--checking] [--reset]

--message / --thread  the OPEN email's Gmail ids. Paste the "Show original" URL
                      values (permmsgid=msg-f:<dec>, permthid=thread-f:<dec>) or the
                      hex ids; decimal → hex is done here (same rule as the backend).
                      Without them the thread-bound cards get fake ids and only the
                      inbox-view feed is visible.
--checking            set the 180 s Redis "detecting" marker on the thread so the
                      "Checking…" strip shows, then "Nothing new" when it expires.
--reset               wipe the user's rows (user + token kept) before seeding, so re-runs are clean.

Prints the JWT for the extension popup and a what-you-should-see checklist.
"""
from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth import create_access_token  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import (  # noqa: E402
    Commitment,
    CommitmentDirection,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentExplicitness,
    CommitmentStatus,
    CommitmentType,
    Context,
    ContextType,
    CounterpartyKind,
    EmailProcessed,
    OutputClass,
    SignalSourceType,
    Task,
    TaskSource,
    TaskStatus,
    User,
)
from app.utils import normalize_gmail_id  # noqa: E402

NOW = datetime.now(timezone.utc)
SUBJECT = "Need Data Access for Sales Forecast"
THEM_NAME, THEM_EMAIL = "Jordan Hale", "jordan.hale@acme.com"
SENDER = f"{THEM_NAME} <{THEM_EMAIL}>"


def days(n: float) -> datetime:
    return NOW + timedelta(days=n)


def hours(n: float) -> datetime:
    return NOW + timedelta(hours=n)


def ymd(d: datetime) -> str:
    return d.date().isoformat()


def gmail_id(raw: str | None, fallback: str) -> str:
    """'…permmsgid=msg-f:123…' / 'msg-f:123' / '123' / hex → hex."""
    if not raw:
        return fallback
    m = re.search(r"((?:msg|thread)-[af]:[A-Za-z0-9]+|\d{12,})", raw)
    return normalize_gmail_id(m.group(1) if m else raw.strip())


def main() -> None:
    try:  # Windows consoles default to cp1252; the checklist uses a few symbols.
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--email", required=True, help="the Gmail account you will open the sidebar in")
    ap.add_argument("--name", default="Anish Mane")
    ap.add_argument("--message", help="open email's Gmail message id (permmsgid / msg-f: / hex)")
    ap.add_argument("--thread", help="open email's Gmail thread id (permthid / thread-f: / hex)")
    ap.add_argument("--checking", action="store_true", help="set the detecting marker on the thread")
    ap.add_argument("--reset", action="store_true", help="delete this user first")
    args = ap.parse_args()

    if "e2e" not in settings.DATABASE_URL and "test" not in settings.DATABASE_URL:
        sys.exit(f"refusing: DATABASE_URL does not look local/throwaway: {settings.DATABASE_URL.split('@')[-1]}")

    msg = gmail_id(args.message, "e2e00000000a0001")
    thread = gmail_id(args.thread, "e2e00000000a0000")
    real_ids = bool(args.message)
    thread_b, thread_c = "e2e00000000b0000", "e2e00000000c0000"

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email).first()
        if args.reset and user is not None:
            # Wipe the user's rows but KEEP the user, so the JWT pasted in the popup
            # stays valid across reseeds.
            for model in (Task, CommitmentEventLog, Commitment, EmailProcessed, Context):
                db.query(model).filter(model.userId == user.id).delete(synchronize_session=False)
            db.commit()
        if user is None:
            user = User(
                email=args.email, name=args.name, displayName=args.name,
                organizationDomains=["togi.example"],
                googleAccessToken="local-e2e-fake", googleRefreshToken="local-e2e-fake",
            )
            db.add(user)
            db.flush()

        ctx = Context(userId=user.id, type=ContextType.deal, name="Sales forecast · Acme", dueDate=days(20), stage="negotiation")
        db.add(ctx)
        db.flush()

        own_me = {"project_owner": None, "user_is_owner": True, "confidence": 0.9, "source": "gate_c", "reasoning": "You run this project."}
        src = dict(sourceType=SignalSourceType.email, sourceId=msg, sourceThreadId=thread, sourceRef=SUBJECT, sourceSender=SENDER)
        cp = dict(counterpartyName=THEM_NAME, counterpartyEmailOrDomain=THEM_EMAIL, counterpartyKind=CounterpartyKind.external)

        def commitment(**kw) -> Commitment:
            base = dict(userId=user.id, primaryContextId=ctx.id, type=CommitmentType.standard,
                        direction=CommitmentDirection.made, explicitOrImplicit=CommitmentExplicitness.explicit,
                        outputClass=OutputClass.user_commitment, status=CommitmentStatus.detected,
                        confidence={"composite": "high", "action": "high", "actor": "high", "temporal": "medium"},
                        flags=[], ownership=own_me, **src)
            base.update(kw)
            c = Commitment(**base)
            db.add(c)
            db.flush()
            return c

        def task(c: Commitment, **kw) -> Task:
            base = dict(userId=user.id, title=c.title, description=c.description, priority=50,
                        status=TaskStatus.needs_attention, source=TaskSource.email, sourceRef=c.sourceRef,
                        sourceId=c.sourceId, commitmentId=c.id, estimatedMinutes=c.estimatedMinutes, category=c.area)
            base.update(kw)
            t = Task(**base)
            db.add(t)
            db.flush()
            return t

        def event(c: Commitment, et: CommitmentEventType, at: datetime, payload: dict | None = None, actor: str | None = None) -> None:
            db.add(CommitmentEventLog(commitmentId=c.id, contextId=c.primaryContextId, userId=user.id,
                                      eventType=et, actor=actor, payload=payload, createdAt=at))

        # ── Thread A (the open email) ──────────────────────────────────────────
        # 1 · suggested, yours
        commitment(
            title="Send the updated pricing sheet",
            description="Jordan needs the revised pricing sheet before the board review on the 24th; you said you'd send it this week.",
            sourceText="Could you send over the updated pricing sheet before Thursday?",
            detectionReasoning="You committed to sending the sheet in your reply.",
            deadlines={"explicit_deadline": ymd(days(3))}, estimatedMinutes=20, area="Deals", **cp,
        )
        # 2 · suggested, waiting on others (visible because this thread has a completed user commitment — gate)
        commitment(
            title="Jordan to confirm the forecast numbers",
            description="Jordan said he'd confirm the Q4 forecast numbers by Friday so you can lock the deck.",
            sourceText="I'll confirm the Q4 numbers by Friday.",
            detectionReasoning="Jordan promised the confirmation; you're waiting on him.",
            type=CommitmentType.dependency, direction=CommitmentDirection.received,
            outputClass=OutputClass.counterparty_commitment,
            deadlines={"explicit_deadline": ymd(days(5))}, estimatedMinutes=5, **cp,
        )
        # 3 · accepted, yours, overdue (red bar), #2 on the agenda, with subtasks
        c3 = commitment(
            title="Provide data access for the sales forecast",
            description="Jordan needs data access to complete the sales forecast and is waiting on you to provide it.",
            status=CommitmentStatus.pending, acceptedAt=days(-2),
            deadlines={"explicit_deadline": ymd(days(-1))}, estimatedMinutes=45, area="Internal",
            link="https://docs.google.com/spreadsheets/d/forecast-access", **cp,
        )
        t3 = task(c3, agendaOrder=2, dueDate=days(-1), link=c3.link, linkLabel="Access sheet", notes="Check the SSO group first.")
        task(c3, title="Request the SSO group from IT", status=TaskStatus.not_categorized, commitmentId=None, parentId=t3.id, childPosition=0, category=None, estimatedMinutes=None)
        task(c3, title="Confirm the service account", status=TaskStatus.completed, completedAt=hours(-5), commitmentId=None, parentId=t3.id, childPosition=1, category=None, estimatedMinutes=None)
        # 3b · accepted, yours, #1, due in 2 days (grey bar) — carries a completion-confirm prompt
        c3b = commitment(
            title="Reply to legal about the DPA",
            description="Legal asked for your comments on the DPA draft; you said you'd reply this week.",
            status=CommitmentStatus.pending, acceptedAt=days(-1),
            deadlines={"explicit_deadline": ymd(days(2))}, estimatedMinutes=30, area="Deals", **cp,
        )
        task(c3b, agendaOrder=1, dueDate=days(2))
        event(c3b, CommitmentEventType.completion_confirm_prompted, hours(-0.5), {
            "surfaced": True, "artifact_id": msg, "thread_id": thread, "channel": "outbound_match",
            "confidence": 0.62, "coverage": "full", "reasoning": "Your reply says the DPA comments were sent.",
        })
        # 4 · accepted, waiting on others (amber bar), nudge date set, activity
        c4 = commitment(
            title="Confirm receipt of the sales forecast",
            description="You sent the forecast to Jordan and asked him to confirm receipt. Togi will close this when he replies on the thread.",
            type=CommitmentType.dependency, direction=CommitmentDirection.received,
            outputClass=OutputClass.counterparty_commitment,
            status=CommitmentStatus.pending, acceptedAt=days(-3),
            deadlines={"explicit_deadline": ymd(days(4))}, estimatedMinutes=5,
            nextFollowUpAt=days(2), lastFollowUpSentAt=days(-1), priorFollowUpCount=1, **cp,
        )
        # Once a Task exists it is the source of truth (ENABLE_UI_V14 overlay): the
        # expected-reply date must live on the Task too, or the card shows "Expected…".
        task(c4, status=TaskStatus.pending, dueDate=days(4), flags={
            "pendingSince": days(-3).isoformat(),
            "blocker": {"text": c4.title, "personName": THEM_NAME, "personInitials": "TH", "setAt": days(-3).isoformat()},
            "awaitingParty": "external",
        })
        event(c4, CommitmentEventType.counterparty_record_new, days(-3), {"source": "detection"}, "system")
        event(c4, CommitmentEventType.follow_up_sent, days(-1), {"subject": "Quick check: did the forecast land?"}, user.email)
        event(c4, CommitmentEventType.counterparty_record_updated, hours(-12), {"note": "Jordan: 'Got it, reviewing today.'"}, THEM_EMAIL)
        # 5 · completed, yours — closed from your reply (evidence line ↗ the open message)
        c5 = commitment(
            title="Share the Q3 pipeline export",
            description="Jordan asked for the Q3 pipeline export; you attached it in your reply.",
            status=CommitmentStatus.completed, acceptedAt=days(-5), completedAt=hours(-1),
            closureChannel="outbound_match", closureConfidence=0.92, closureArtifactId=msg,
            estimatedMinutes=15, area="Deals", **cp,
        )
        task(c5, status=TaskStatus.completed, completedAt=hours(-1), agendaOrder=None)
        # 6 · waiting-on fulfilled by their reply (CounterpartyClosureCard, green) + a closure suggestion
        commitment(
            title="Jordan to send the signed order form",
            description="Jordan committed to sending back the signed order form.",
            type=CommitmentType.dependency, direction=CommitmentDirection.received,
            outputClass=OutputClass.counterparty_commitment,
            status=CommitmentStatus.completed, acceptedAt=days(-6), completedAt=hours(-2),
            closureChannel="inbound_signal_match", closureConfidence=0.9, closureReason="fulfilled",
            closureArtifactId=msg, sourceText="Attached is the signed order form.", **cp,
        )
        commitment(
            title="Jordan to share the vendor security questionnaire",
            description="Jordan said he'd forward the completed security questionnaire.",
            type=CommitmentType.dependency, direction=CommitmentDirection.received,
            outputClass=OutputClass.counterparty_commitment,
            status=CommitmentStatus.closure_pending_review, acceptedAt=days(-4),
            closureChannel="inbound_signal_match", closureConfidence=0.55, closureArtifactId=msg,
            closureEngagementState="pending", sourceText="Here's the questionnaire, let me know if anything is missing.", **cp,
        )
        # processed messages in the thread → the "3" badge on the Source row + closureThreadId
        for i, eid in enumerate([msg, f"{thread[:12]}b001", f"{thread[:12]}b002"]):
            db.add(EmailProcessed(userId=user.id, emailId=eid, threadId=thread, subject=SUBJECT, from_=SENDER,
                                  actionItemsExtracted=1, processedAt=hours(-30 + i)))

        # ── Feed-only rows (other threads; visible from the inbox list view) ────
        # An older completed user commitment opens thread B's "finish your part first"
        # gate so the detected WOO below is allowed to surface in the feed.
        commitment(
            title="Send Priya the headcount",
            description="You sent the final headcount for the offsite.",
            status=CommitmentStatus.completed, acceptedAt=days(-8), completedAt=days(-3),
            closureChannel="manual", sourceId=f"{thread_b}0", sourceThreadId=thread_b,
            sourceRef="Vendor shortlist for the offsite", sourceSender="Priya Nair <priya@globex.com>", area="Events",
        )
        commitment(
            title="Priya to send the vendor shortlist",
            description="Priya said she'd send the vendor shortlist after Thursday's review.",
            type=CommitmentType.dependency, direction=CommitmentDirection.received,
            outputClass=OutputClass.counterparty_commitment,
            sourceId=f"{thread_b}1", sourceThreadId=thread_b, sourceRef="Vendor shortlist for the offsite",
            sourceSender="Priya Nair <priya@globex.com>", counterpartyName="Priya Nair",
            counterpartyEmailOrDomain="priya@globex.com", counterpartyKind=CounterpartyKind.external,
            deadlines={"explicit_deadline": ymd(days(6))},
        )
        c8 = commitment(
            title="Book the venue for the offsite",
            description="You said you'd book the venue once the headcount is final.",
            status=CommitmentStatus.pending, acceptedAt=days(-4), reminderDate=hours(-1),
            sourceId=f"{thread_c}1", sourceThreadId=thread_c, sourceRef="Offsite planning",
            sourceSender="Priya Nair <priya@globex.com>", area="Events", estimatedMinutes=30,
        )
        task(c8, agendaOrder=3, reminderDate=hours(-1))
        c9 = commitment(
            title="Send the offsite agenda",
            description="You attached the agenda in your reply to Priya.",
            status=CommitmentStatus.completed, acceptedAt=days(-3), completedAt=hours(-0.3),
            closureChannel="outbound_match", closureConfidence=0.88, closureArtifactId=f"{thread_c}2",
            sourceId=f"{thread_c}1", sourceThreadId=thread_c, sourceRef="Offsite planning",
            sourceSender="Priya Nair <priya@globex.com>", area="Events",
        )
        task(c9, status=TaskStatus.completed, completedAt=hours(-0.3))
        db.add(EmailProcessed(userId=user.id, emailId=f"{thread_c}2", threadId=thread_c, subject="Offsite planning",
                              from_=user.email, actionItemsExtracted=0, kind="sent"))

        db.commit()

        if args.checking:
            from app.services.gmail.detection_status import mark_detecting
            mark_detecting(user.id, thread)

        token = create_access_token(str(user.id))
        print("\n=== seeded ===")
        print(f"user     {user.email}  ({user.id})")
        print(f"message  {msg}   thread {thread}   {'(REAL — open that email)' if real_ids else '(FAKE — feed only; re-run with --message/--thread)'}")
        print(f"flags    ENABLE_UI_V14={settings.ENABLE_UI_V14}  ENABLE_DETECTION_STATUS={settings.ENABLE_DETECTION_STATUS}")
        print("\n=== paste in the extension popup (Backend URL http://localhost:3001) ===")
        print(token)
        print("\n=== expect, on the open email (flag togi_ui_v14 on) ===")
        print("§ Your commitments: suggested 'Send the updated pricing sheet' (dashed violet, Accept ▾ tray, Dismiss ▾, Edit)")
        print("                    accepted '#1 Reply to legal…' (grey bar, confirm strip 62%) · '#2 Provide data access…' (RED bar, due yesterday, Subtasks (2))")
        print("                    completed 'Share the Q3 pipeline export' — 'Closed from your reply' ↗")
        print("§ Waiting on others: suggested 'Jordan to confirm…' (plain Accept) · accepted 'Confirm receipt…' (amber, Awaiting, Nudge date, Back to me)")
        print("                    fulfilled 'signed order form' (green) · closure suggestion 'security questionnaire'")
        print("Source row badge = 3 · Area tiles D/I · who-strip: hand=you(indigo) → shield=you; WOO: hand=TH → shield=you")
        if args.checking:
            print("Strip: 'Checking…' for ≤180 s, then 'Nothing new' after the next poll.")
        print("\n=== inbox view (no email open) feed ===")
        print("WOO 'Priya to send the vendor shortlist' (v14 card) · reminder 'Book the venue' · auto-completed 'Send the offsite agenda'")
    finally:
        db.close()


if __name__ == "__main__":
    main()
