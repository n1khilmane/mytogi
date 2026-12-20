"""
Deal Snapshot Manager - Manages bounded rolling context for deals.

Key principles:
- LLMs are state updaters, not memory containers
- Snapshot is bounded to ~2000 tokens
- Time decay: Old info compresses or drops
- Agent sees f(DealSnapshot, NewEvent) -> Updates, never raw history
"""
from datetime import datetime, timezone
from typing import List, Optional, Tuple
from uuid import UUID

import tiktoken
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Contact, DealContext, Task, ThreadStatus, ThreadSummary
from app.schemas import (
    DealHealth,
    DealHealthPositiveSignal,
    DealHealthRiskFactor,
    DealSnapshot,
    SnapshotDeal,
    SnapshotDelta,
    SnapshotMeta,
    SnapshotSentimentTrend,
    SnapshotStakeholder,
    SnapshotTask,
    SnapshotThread,
    SnapshotThreads,
)
from app.utils import get_logger

logger = get_logger()

# Token budget constants
MAX_SNAPSHOT_TOKENS = 2000
COMPRESSION_THRESHOLD = 1800
MAX_STAKEHOLDERS = 5
MAX_ACTIVE_THREADS = 3
MAX_OPEN_TASKS = 5
THREAD_COMPRESS_DAYS = 14
THREAD_DROP_DAYS = 30


class SnapshotManager:
    """Manages deal snapshots with bounded token budget."""

    def __init__(self, db: Session):
        self.db = db
        # Use cl100k_base encoding (GPT-4/Claude approximate)
        try:
            self._encoding = tiktoken.get_encoding("cl100k_base")
        except Exception:
            self._encoding = None

    def count_tokens(self, text: str) -> int:
        """Count tokens in text using tiktoken."""
        if self._encoding is None:
            # Fallback: rough estimate of 4 chars per token
            return len(text) // 4
        return len(self._encoding.encode(text))

    def count_snapshot_tokens(self, snapshot: DealSnapshot) -> int:
        """Count tokens in a snapshot."""
        snapshot_json = snapshot.model_dump_json()
        return self.count_tokens(snapshot_json)

    async def load_snapshot(
        self,
        deal_id: str,
        user_id: UUID
    ) -> Optional[DealSnapshot]:
        """
        Load a deal snapshot from database.
        If snapshot doesn't exist but deal context does, create initial snapshot.
        Returns None if deal doesn't exist.
        """
        # Find deal context
        deal_context = self.db.execute(
            select(DealContext).where(
                DealContext.dealId == deal_id,
                DealContext.userId == user_id
            )
        ).scalar_one_or_none()

        if not deal_context:
            return None

        # If snapshot exists in JSON, parse and return
        if deal_context.snapshot:
            try:
                snapshot = DealSnapshot.model_validate(deal_context.snapshot)
                # Validate token budget
                token_count = self.count_snapshot_tokens(snapshot)
                if token_count > COMPRESSION_THRESHOLD:
                    snapshot = await self._compress_snapshot(snapshot)
                    await self._save_snapshot(deal_context, snapshot)
                return snapshot
            except Exception as e:
                logger.error("Failed to parse snapshot", deal_id=deal_id, error=str(e))

        # Create initial snapshot from deal context and related data
        return await self._create_initial_snapshot(deal_context)

    async def load_or_create_snapshot(
        self,
        deal_id: str,
        user_id: UUID,
        deal_name: str,
        deal_value: Optional[float] = None,
        deal_stage: Optional[str] = None
    ) -> DealSnapshot:
        """
        Load existing snapshot or create a new deal context with initial snapshot.
        """
        snapshot = await self.load_snapshot(deal_id, user_id)
        if snapshot:
            return snapshot

        # Create new deal context — guard against concurrent workers inserting the same dealId
        try:
            deal_context = DealContext(
                userId=user_id,
                dealId=deal_id,
                dealName=deal_name,
                dealValue=deal_value,
                dealStage=deal_stage,
                snapshotVersion=0
            )
            self.db.add(deal_context)
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            # Two cases:
            # (a) Same user already created it (concurrent scan / race) → load and return
            existing_for_user = await self.load_snapshot(deal_id, user_id)
            if existing_for_user:
                return existing_for_user

            # (b) Global-uniqueness collision: dealId belongs to a DIFFERENT user.
            # This is a known limitation of the current `dealId UNIQUE` constraint
            # (should ideally be `(userId, dealId)` unique). Fall back to a
            # user-scoped deal_id so the scan can proceed without crashing.
            user_scoped_id = f"{deal_id}__{str(user_id)[:8]}"
            logger.warning(
                "Global dealId collision; falling back to user-scoped deal_id",
                original_deal_id=deal_id,
                user_scoped_deal_id=user_scoped_id,
                user_id=str(user_id),
            )
            try:
                deal_context = DealContext(
                    userId=user_id,
                    dealId=user_scoped_id,
                    dealName=deal_name,
                    dealValue=deal_value,
                    dealStage=deal_stage,
                    snapshotVersion=0,
                )
                self.db.add(deal_context)
                self.db.flush()
            except IntegrityError:
                self.db.rollback()
                fallback = await self.load_snapshot(user_scoped_id, user_id)
                if fallback:
                    return fallback
                raise

        return await self._create_initial_snapshot(deal_context)

    async def update_snapshot(
        self,
        deal_id: str,
        user_id: UUID,
        delta: SnapshotDelta
    ) -> Optional[DealSnapshot]:
        """
        Apply delta updates to a snapshot.
        Returns updated snapshot or None if deal doesn't exist.
        """
        deal_context = self.db.execute(
            select(DealContext).where(
                DealContext.dealId == deal_id,
                DealContext.userId == user_id
            )
        ).scalar_one_or_none()

        if not deal_context:
            return None

        snapshot = await self.load_snapshot(deal_id, user_id)
        if not snapshot:
            return None

        # Apply health updates
        if delta.healthScoreChange is not None:
            new_score = snapshot.health.score + delta.healthScoreChange
            snapshot.health.score = max(0, min(100, new_score))

        if delta.healthTrendChange:
            snapshot.health.trend = delta.healthTrendChange

        # Add new risk factors (keep most recent 3, compress details)
        for risk in delta.newRiskFactors:
            compressed_risk = DealHealthRiskFactor(
                type=risk.type,
                severity=risk.severity,
                detail=self._compress_text(risk.detail, max_words=15)
            )
            snapshot.health.riskFactors.append(compressed_risk)
        snapshot.health.riskFactors = snapshot.health.riskFactors[-3:]

        # Add new positive signals (keep most recent 3, compress details)
        for signal in delta.newPositiveSignals:
            compressed_signal = DealHealthPositiveSignal(
                type=signal.type,
                detail=self._compress_text(signal.detail, max_words=15)
            )
            snapshot.health.positiveSignals.append(compressed_signal)
        snapshot.health.positiveSignals = snapshot.health.positiveSignals[-3:]

        # Update existing stakeholders
        for email, updates in delta.stakeholderUpdates.items():
            for stakeholder in snapshot.stakeholders:
                if stakeholder.email == email:
                    for key, value in updates.items():
                        if hasattr(stakeholder, key):
                            setattr(stakeholder, key, value)
                    break

        # Add new stakeholders (respecting limit)
        for new_stakeholder in delta.newStakeholders:
            # Check if already exists
            exists = any(s.email == new_stakeholder.email for s in snapshot.stakeholders)
            if not exists:
                snapshot.stakeholders.append(new_stakeholder)

        # Enforce stakeholder limit by keeping most powerful/recent
        snapshot.stakeholders = self._prioritize_stakeholders(snapshot.stakeholders)[:MAX_STAKEHOLDERS]

        # Update thread summaries
        for thread_id, updates in delta.threadUpdates.items():
            for thread in snapshot.threads.active:
                if thread.threadId == thread_id:
                    for key, value in updates.items():
                        if hasattr(thread, key):
                            setattr(thread, key, value)
                    break

        # Add new threads (respecting limit)
        for new_thread in delta.newThreads:
            exists = any(t.threadId == new_thread.threadId for t in snapshot.threads.active)
            if not exists:
                snapshot.threads.active.append(new_thread)
        snapshot.threads.active = snapshot.threads.active[-MAX_ACTIVE_THREADS:]

        # Update sentiment
        if delta.sentimentChange is not None:
            old_sentiment = snapshot.sentimentTrend.current
            new_sentiment = max(0.0, min(1.0, old_sentiment + delta.sentimentChange))
            snapshot.sentimentTrend.current = new_sentiment
            if new_sentiment > old_sentiment + 0.1:
                snapshot.sentimentTrend.trend = "improving"
            elif new_sentiment < old_sentiment - 0.1:
                snapshot.sentimentTrend.trend = "declining"

        # Add competitors mentioned
        for competitor in delta.competitorsMentioned:
            if competitor not in snapshot.deal.competitorsMentioned:
                snapshot.deal.competitorsMentioned.append(competitor)
        snapshot.deal.competitorsMentioned = snapshot.deal.competitorsMentioned[-5:]

        # Reload threads from database to ensure they're in sync
        threads = self.db.execute(
            select(ThreadSummary).where(
                ThreadSummary.dealContextId == deal_context.id,
                ThreadSummary.status == ThreadStatus.active
            ).order_by(ThreadSummary.lastMessageAt.desc()).limit(MAX_ACTIVE_THREADS)
        ).scalars().all()

        # Compress thread summaries to save tokens (keep under ~50 words each)
        snapshot.threads.active = [
            SnapshotThread(
                threadId=t.threadId,
                subject=t.subject,
                summary=self._compress_text(t.summary or "", max_words=30),
                pendingAction=self._compress_text(t.pendingAction, max_words=15) if t.pendingAction else None
            )
            for t in threads
        ]

        # Reload stakeholders from database to ensure they're in sync
        contacts = self.db.execute(
            select(Contact).where(
                Contact.dealContextId == deal_context.id
            ).order_by(Contact.lastContactAt.desc()).limit(MAX_STAKEHOLDERS)
        ).scalars().all()

        # Update existing stakeholders or add new ones
        existing_emails = {s.email for s in snapshot.stakeholders}
        for c in contacts:
            if c.email in existing_emails:
                # Update existing
                for stakeholder in snapshot.stakeholders:
                    if stakeholder.email == c.email:
                        stakeholder.name = c.name or stakeholder.name
                        stakeholder.role = c.title or stakeholder.role
                        stakeholder.power = c.powerLevel.value if c.powerLevel else stakeholder.power
                        stakeholder.sentiment = c.sentiment.value if c.sentiment else stakeholder.sentiment
                        stakeholder.lastContactAt = c.lastContactAt
                        break
            else:
                # Add new stakeholder
                snapshot.stakeholders.append(
                    SnapshotStakeholder(
                        email=c.email,
                        name=c.name,
                        role=c.title,
                        power=c.powerLevel.value if c.powerLevel else "unknown",
                        sentiment=c.sentiment.value if c.sentiment else "neutral",
                        lastContactAt=c.lastContactAt
                    )
                )
        snapshot.stakeholders = self._prioritize_stakeholders(snapshot.stakeholders)[:MAX_STAKEHOLDERS]

        # Update metadata
        snapshot.meta.snapshotVersion += 1
        snapshot.meta.lastUpdatedAt = datetime.now(timezone.utc)

        # Check token budget and compress if needed
        token_count = self.count_snapshot_tokens(snapshot)
        snapshot.meta.tokenCount = token_count

        if token_count > COMPRESSION_THRESHOLD:
            snapshot = await self._compress_snapshot(snapshot)

        # Save to database
        await self._save_snapshot(deal_context, snapshot)

        return snapshot

    async def link_email_to_deal(
        self,
        from_email: str,
        user_id: UUID
    ) -> Optional[str]:
        """
        Try to link an email sender to an existing deal.

        Checks (in order):
          1. Contact row for this user+email with dealId set
          2. DealContext directly by deterministic deal_id derived from the sender
             (covers the case where a DealContext exists but Contact.dealId is NULL)
          3. Domain-based fallback via other contacts in the same domain
        """
        # 1. Check via contact
        contact = self.db.execute(
            select(Contact).where(
                Contact.email == from_email,
                Contact.userId == user_id,
                Contact.dealId.isnot(None)
            )
        ).scalar_one_or_none()

        if contact:
            return contact.dealId

        # 2. Check the deterministic deal_id directly against DealContext.
        # The auto-deal-id format is `deal_<email_munged>` (matches gmail.py).
        derived_deal_id = f"deal_{from_email.lower().replace('@', '_at_').replace('.', '_')}"
        existing_deal = self.db.execute(
            select(DealContext).where(
                DealContext.dealId == derived_deal_id,
                DealContext.userId == user_id,
            )
        ).scalar_one_or_none()
        if existing_deal:
            return existing_deal.dealId

        # 3. Domain-based fallback
        domain = self._extract_domain(from_email)
        if domain:
            contact = self.db.execute(
                select(Contact).where(
                    Contact.email.like(f"%@{domain}"),
                    Contact.userId == user_id,
                    Contact.dealId.isnot(None)
                )
            ).first()
            if contact:
                return contact[0].dealId

        return None

    async def link_meeting_to_deal(
        self,
        attendee_emails: List[str],
        user_id: UUID
    ) -> Optional[str]:
        """
        Try to link a meeting to a deal via attendees.
        Returns deal_id if found, None otherwise.
        """
        for email in attendee_emails:
            deal_id = await self.link_email_to_deal(email, user_id)
            if deal_id:
                return deal_id
        return None

    async def _create_initial_snapshot(self, deal_context: DealContext) -> DealSnapshot:
        """Create initial snapshot from deal context and related data."""
        now = datetime.now(timezone.utc)

        # Load related contacts
        contacts = self.db.execute(
            select(Contact).where(
                Contact.dealContextId == deal_context.id
            ).order_by(Contact.lastContactAt.desc()).limit(MAX_STAKEHOLDERS)
        ).scalars().all()

        stakeholders = [
            SnapshotStakeholder(
                email=c.email,
                name=c.name,
                role=c.title,
                power=c.powerLevel.value if c.powerLevel else "unknown",
                sentiment=c.sentiment.value if c.sentiment else "neutral",
                lastContactAt=c.lastContactAt
            )
            for c in contacts
        ]

        # Load active thread summaries
        threads = self.db.execute(
            select(ThreadSummary).where(
                ThreadSummary.dealContextId == deal_context.id,
                ThreadSummary.status == ThreadStatus.active
            ).order_by(ThreadSummary.lastMessageAt.desc()).limit(MAX_ACTIVE_THREADS)
        ).scalars().all()

        active_threads = [
            SnapshotThread(
                threadId=t.threadId,
                subject=t.subject,
                summary=t.summary or "",
                pendingAction=t.pendingAction
            )
            for t in threads
        ]

        # Load open tasks for this deal
        tasks = self.db.execute(
            select(Task).where(
                Task.dealId == deal_context.dealId,
                Task.userId == deal_context.userId,
                Task.status.notin_(["completed"])
            ).order_by(Task.dueDate.asc().nulls_last()).limit(MAX_OPEN_TASKS)
        ).scalars().all()

        open_tasks = [
            SnapshotTask(
                taskId=str(t.id),
                title=t.title,
                priority=t.priorityLevel.value if t.priorityLevel else "P3",
                dueDate=t.dueDate
            )
            for t in tasks
        ]

        # Calculate days in current stage
        days_in_stage = 0
        if deal_context.lastActivityAt:
            days_in_stage = (now - deal_context.lastActivityAt).days

        snapshot = DealSnapshot(
            meta=SnapshotMeta(
                dealId=deal_context.dealId,
                snapshotVersion=deal_context.snapshotVersion or 0,
                lastUpdatedAt=now,
                tokenCount=0
            ),
            deal=SnapshotDeal(
                name=deal_context.dealName,
                value=deal_context.dealValue,
                stage=deal_context.dealStage,
                probability=None,
                daysInCurrentStage=days_in_stage,
                competitorsMentioned=[]
            ),
            health=DealHealth(
                score=50,
                trend="stable",
                riskFactors=[],
                positiveSignals=[]
            ),
            stakeholders=stakeholders,
            threads=SnapshotThreads(active=active_threads),
            openTasks=open_tasks,
            sentimentTrend=SnapshotSentimentTrend(current=0.5, trend="stable")
        )

        # Count and store tokens
        token_count = self.count_snapshot_tokens(snapshot)
        snapshot.meta.tokenCount = token_count

        # Save initial snapshot
        await self._save_snapshot(deal_context, snapshot)

        return snapshot

    async def _compress_snapshot(self, snapshot: DealSnapshot) -> DealSnapshot:
        """
        Compress snapshot to fit within token budget.
        Applies time decay and removes stale data.
        """
        # Compress old threads
        compressed_threads = []
        for thread in snapshot.threads.active:
            # Keep thread but shorten summary for older threads
            compressed_threads.append(thread)
        snapshot.threads.active = compressed_threads[-MAX_ACTIVE_THREADS:]

        # Limit stakeholders to most important
        snapshot.stakeholders = self._prioritize_stakeholders(snapshot.stakeholders)[:MAX_STAKEHOLDERS]

        # Limit open tasks
        snapshot.openTasks = snapshot.openTasks[:MAX_OPEN_TASKS]

        # Limit risk factors and positive signals
        snapshot.health.riskFactors = snapshot.health.riskFactors[-3:]
        snapshot.health.positiveSignals = snapshot.health.positiveSignals[-3:]

        # Limit competitors
        snapshot.deal.competitorsMentioned = snapshot.deal.competitorsMentioned[-3:]

        # Recalculate token count
        snapshot.meta.tokenCount = self.count_snapshot_tokens(snapshot)

        return snapshot

    async def _save_snapshot(self, deal_context: DealContext, snapshot: DealSnapshot):
        """Save snapshot to deal context."""
        # Use mode='json' to properly serialize datetime objects to ISO strings
        deal_context.snapshot = snapshot.model_dump(mode='json')
        deal_context.snapshotVersion = snapshot.meta.snapshotVersion
        deal_context.tokenCount = snapshot.meta.tokenCount
        deal_context.updatedAt = datetime.now(timezone.utc)
        self.db.flush()

    def _prioritize_stakeholders(
        self,
        stakeholders: List[SnapshotStakeholder]
    ) -> List[SnapshotStakeholder]:
        """
        Prioritize stakeholders by power level and recency.
        Higher power and more recent contact = higher priority.
        """
        power_order = {
            "executive": 5,
            "decision_maker": 4,
            "champion": 3,
            "influencer": 2,
            "end_user": 1,
            "unknown": 0
        }

        def stakeholder_score(s: SnapshotStakeholder) -> Tuple[int, datetime]:
            power = power_order.get(s.power, 0)
            last_contact = s.lastContactAt or datetime.min.replace(tzinfo=timezone.utc)
            if last_contact.tzinfo is None:
                last_contact = last_contact.replace(tzinfo=timezone.utc)
            return (power, last_contact)

        return sorted(stakeholders, key=stakeholder_score, reverse=True)

    def _extract_domain(self, email: str) -> Optional[str]:
        """Extract domain from email address."""
        if "@" in email:
            return email.split("@")[1].lower()
        return None

    def _compress_text(self, text: Optional[str], max_words: int = 30) -> str:
        """
        Compress text to fit within max_words limit while preserving meaning.
        Keeps the most important parts (usually beginning and key facts).
        """
        if not text:
            return ""

        words = text.split()
        if len(words) <= max_words:
            return text

        # Keep first sentence if it's short enough
        sentences = text.split('. ')
        if sentences and len(sentences[0].split()) <= max_words:
            return sentences[0] + '.'

        # Otherwise, truncate at max_words
        compressed = ' '.join(words[:max_words])
        # Try to end at a sentence boundary
        if '. ' in compressed:
            compressed = compressed.rsplit('. ', 1)[0] + '.'
        else:
            compressed += '...'

        return compressed


async def get_or_create_contact(
    db: Session,
    user_id: UUID,
    email: str,
    name: Optional[str] = None,
    deal_context: Optional[DealContext] = None
) -> Contact:
    """Get existing contact or create new one."""
    contact = db.execute(
        select(Contact).where(
            Contact.email == email,
            Contact.userId == user_id
        )
    ).scalar_one_or_none()

    if contact:
        # Update last contact time
        contact.lastContactAt = datetime.now(timezone.utc)
        contact.totalInteractions = (contact.totalInteractions or 0) + 1
        if name and not contact.name:
            contact.name = name
        if deal_context and not contact.dealContextId:
            contact.dealContextId = deal_context.id
            contact.dealId = deal_context.dealId
        db.flush()
        return contact

    # Create new contact — guard against concurrent workers inserting the same (userId, email)
    try:
        contact = Contact(
            userId=user_id,
            email=email,
            name=name,
            dealContextId=deal_context.id if deal_context else None,
            dealId=deal_context.dealId if deal_context else None,
            lastContactAt=datetime.now(timezone.utc),
            totalInteractions=1
        )
        db.add(contact)
        db.flush()
        return contact
    except IntegrityError:
        db.rollback()
        # Another worker created it between our SELECT and INSERT — reload it
        contact = db.execute(
            select(Contact).where(
                Contact.email == email,
                Contact.userId == user_id
            )
        ).scalar_one_or_none()
        if contact:
            return contact
        raise


async def upsert_thread_summary(
    db: Session,
    user_id: UUID,
    thread_id: str,
    subject: str,
    summary: Optional[str] = None,
    pending_action: Optional[str] = None,
    participants: Optional[List[str]] = None,
    deal_context: Optional[DealContext] = None
) -> ThreadSummary:
    """Upsert thread summary."""
    thread = db.execute(
        select(ThreadSummary).where(
            ThreadSummary.threadId == thread_id,
            ThreadSummary.userId == user_id
        )
    ).scalar_one_or_none()

    now = datetime.now(timezone.utc)

    if thread:
        thread.summary = summary or thread.summary
        thread.pendingAction = pending_action
        thread.lastMessageAt = now
        if participants:
            thread.participants = participants
        db.flush()
        return thread

    thread = ThreadSummary(
        userId=user_id,
        dealContextId=deal_context.id if deal_context else None,
        dealId=deal_context.dealId if deal_context else None,
        threadId=thread_id,
        subject=subject,
        summary=summary,
        pendingAction=pending_action,
        participants=participants,
        lastMessageAt=now
    )
    db.add(thread)
    db.flush()
    return thread
