"""
Tests for Snapshot Manager - Deal Context Management.

These tests verify:
1. Token budget enforcement
2. Time decay and compression
3. Deal linking
4. Snapshot updates
"""
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest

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
from app.services.deals.snapshot_manager import (
    COMPRESSION_THRESHOLD,
    MAX_ACTIVE_THREADS,
    MAX_OPEN_TASKS,
    MAX_SNAPSHOT_TOKENS,
    MAX_STAKEHOLDERS,
    SnapshotManager,
)


@pytest.fixture
def mock_db():
    """Create a mock database session."""
    db = MagicMock()
    db.execute = MagicMock()
    db.add = MagicMock()
    db.flush = MagicMock()
    db.commit = MagicMock()
    return db


@pytest.fixture
def snapshot_manager(mock_db):
    """Create a snapshot manager with mocked database."""
    return SnapshotManager(mock_db)


@pytest.fixture
def sample_snapshot():
    """Create a sample snapshot for testing."""
    return DealSnapshot(
        meta=SnapshotMeta(
            dealId="deal_123",
            snapshotVersion=5,
            lastUpdatedAt=datetime.utcnow(),
            tokenCount=800
        ),
        deal=SnapshotDeal(
            name="Acme Corp - Enterprise",
            value=125000,
            stage="negotiation",
            probability=60,
            daysInCurrentStage=12,
            competitorsMentioned=["Competitor X"]
        ),
        health=DealHealth(
            score=72,
            trend="declining",
            riskFactors=[
                DealHealthRiskFactor(
                    type="engagement_drop",
                    severity="medium",
                    detail="No response in 5 days"
                )
            ],
            positiveSignals=[
                DealHealthPositiveSignal(
                    type="champion_engaged",
                    detail="VP Engineering replied positively"
                )
            ]
        ),
        stakeholders=[
            SnapshotStakeholder(
                email="john.smith@acme.com",
                name="John Smith",
                role="VP Engineering",
                power="decision_maker",
                sentiment="positive",
                lastContactAt=datetime.utcnow() - timedelta(days=5)
            )
        ],
        threads=SnapshotThreads(active=[
            SnapshotThread(
                threadId="thread_abc",
                subject="RE: Enterprise License Pricing",
                summary="Discussing pricing. Customer asked for volume discount.",
                pendingAction="Send updated pricing proposal"
            )
        ]),
        openTasks=[
            SnapshotTask(
                taskId="task_123",
                title="Send pricing proposal",
                priority="P1",
                dueDate=datetime.utcnow() + timedelta(days=2)
            )
        ],
        sentimentTrend=SnapshotSentimentTrend(current=0.65, trend="declining")
    )


class TestTokenCounting:
    """Test token counting functionality."""

    def test_count_tokens_basic(self, snapshot_manager):
        """Test basic token counting."""
        text = "Hello, this is a test."
        count = snapshot_manager.count_tokens(text)
        assert count > 0
        assert count < 50  # Short text should have few tokens

    def test_count_snapshot_tokens(self, snapshot_manager, sample_snapshot):
        """Test counting tokens in a full snapshot."""
        count = snapshot_manager.count_snapshot_tokens(sample_snapshot)
        assert count > 0
        assert count < MAX_SNAPSHOT_TOKENS  # Sample should be within budget


class TestSnapshotLimits:
    """Test that snapshot limits are enforced."""

    def test_max_stakeholders_constant(self):
        """Verify MAX_STAKEHOLDERS constant."""
        assert MAX_STAKEHOLDERS == 5

    def test_max_active_threads_constant(self):
        """Verify MAX_ACTIVE_THREADS constant."""
        assert MAX_ACTIVE_THREADS == 3

    def test_max_open_tasks_constant(self):
        """Verify MAX_OPEN_TASKS constant."""
        assert MAX_OPEN_TASKS == 5

    def test_compression_threshold(self):
        """Verify compression triggers before max."""
        assert COMPRESSION_THRESHOLD < MAX_SNAPSHOT_TOKENS


class TestSnapshotDelta:
    """Test applying deltas to snapshots."""

    @pytest.mark.asyncio
    async def test_health_score_change(self, snapshot_manager, sample_snapshot, mock_db):
        """Test health score changes are applied."""
        initial_score = sample_snapshot.health.score
        delta = SnapshotDelta(healthScoreChange=-10)

        # Mock the database to return our snapshot
        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = sample_snapshot.meta.snapshotVersion
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert updated is not None
        assert updated.health.score == initial_score - 10

    @pytest.mark.asyncio
    async def test_health_score_bounded(self, snapshot_manager, sample_snapshot, mock_db):
        """Test health score stays within 0-100."""
        # Set up snapshot with extreme value
        sample_snapshot.health.score = 95
        delta = SnapshotDelta(healthScoreChange=20)  # Would go to 115

        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = sample_snapshot.meta.snapshotVersion
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert updated.health.score <= 100
        assert updated.health.score >= 0

    @pytest.mark.asyncio
    async def test_add_new_stakeholder(self, snapshot_manager, sample_snapshot, mock_db):
        """Test adding a new stakeholder."""
        new_stakeholder = SnapshotStakeholder(
            email="jane@acme.com",
            name="Jane Doe",
            role="CFO",
            power="executive",
            sentiment="neutral"
        )
        delta = SnapshotDelta(newStakeholders=[new_stakeholder])

        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = sample_snapshot.meta.snapshotVersion
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert len(updated.stakeholders) == 2
        assert any(s.email == "jane@acme.com" for s in updated.stakeholders)

    @pytest.mark.asyncio
    async def test_stakeholder_limit_enforced(self, snapshot_manager, sample_snapshot, mock_db):
        """Test that stakeholder limit is enforced."""
        # Add more stakeholders than the limit
        new_stakeholders = [
            SnapshotStakeholder(
                email=f"person{i}@acme.com",
                name=f"Person {i}",
                power="end_user",
                sentiment="neutral"
            )
            for i in range(10)  # Add 10 new stakeholders
        ]
        delta = SnapshotDelta(newStakeholders=new_stakeholders)

        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = sample_snapshot.meta.snapshotVersion
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert len(updated.stakeholders) <= MAX_STAKEHOLDERS

    @pytest.mark.asyncio
    async def test_add_competitor_mention(self, snapshot_manager, sample_snapshot, mock_db):
        """Test adding competitors."""
        delta = SnapshotDelta(competitorsMentioned=["Competitor Y", "Competitor Z"])

        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = sample_snapshot.meta.snapshotVersion
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert "Competitor Y" in updated.deal.competitorsMentioned
        assert "Competitor Z" in updated.deal.competitorsMentioned

    @pytest.mark.asyncio
    async def test_version_increment(self, snapshot_manager, sample_snapshot, mock_db):
        """Test that snapshot version increments on update."""
        initial_version = sample_snapshot.meta.snapshotVersion
        delta = SnapshotDelta(healthScoreChange=5)

        mock_deal_context = MagicMock()
        mock_deal_context.snapshot = sample_snapshot.model_dump()
        mock_deal_context.snapshotVersion = initial_version
        mock_db.execute.return_value.scalar_one_or_none.return_value = mock_deal_context

        updated = await snapshot_manager.update_snapshot("deal_123", uuid4(), delta)

        assert updated.meta.snapshotVersion == initial_version + 1


class TestStakeholderPrioritization:
    """Test stakeholder prioritization logic."""

    def test_prioritize_by_power(self, snapshot_manager):
        """Test stakeholders are prioritized by power level."""
        stakeholders = [
            SnapshotStakeholder(
                email="user@co.com", name="User", power="end_user", sentiment="neutral"
            ),
            SnapshotStakeholder(
                email="exec@co.com", name="Exec", power="executive", sentiment="neutral"
            ),
            SnapshotStakeholder(
                email="dm@co.com", name="DM", power="decision_maker", sentiment="neutral"
            ),
        ]

        prioritized = snapshot_manager._prioritize_stakeholders(stakeholders)

        # Executive and decision_maker should come first
        assert prioritized[0].power in ["executive", "decision_maker"]
        assert prioritized[-1].power == "end_user"


class TestDomainExtraction:
    """Test email domain extraction."""

    def test_extract_domain_simple(self, snapshot_manager):
        """Test extracting domain from email."""
        domain = snapshot_manager._extract_domain("john@acme.com")
        assert domain == "acme.com"

    def test_extract_domain_subdomain(self, snapshot_manager):
        """Test extracting domain with subdomain."""
        domain = snapshot_manager._extract_domain("john@sales.acme.com")
        assert domain == "sales.acme.com"

    def test_extract_domain_invalid(self, snapshot_manager):
        """Test handling invalid email."""
        domain = snapshot_manager._extract_domain("invalid")
        assert domain is None


class TestSnapshotCompression:
    """Test snapshot compression logic."""

    @pytest.mark.asyncio
    async def test_compress_limits_stakeholders(self, snapshot_manager):
        """Test compression limits stakeholders."""
        # Create a snapshot with too many stakeholders. The schema now enforces
        # max_length=5 at construction, so bypass validation with model_construct
        # to verify _compress_snapshot still trims defensively.
        snapshot = DealSnapshot.model_construct(
            meta=SnapshotMeta(
                dealId="deal_123",
                snapshotVersion=1,
                lastUpdatedAt=datetime.utcnow(),
                tokenCount=2000
            ),
            deal=SnapshotDeal(name="Test Deal", value=100000),
            health=DealHealth(),
            stakeholders=[
                SnapshotStakeholder(
                    email=f"person{i}@co.com",
                    name=f"Person {i}",
                    power="end_user",
                    sentiment="neutral"
                )
                for i in range(10)
            ],
            threads=SnapshotThreads(active=[]),
            openTasks=[],
            sentimentTrend=SnapshotSentimentTrend()
        )

        compressed = await snapshot_manager._compress_snapshot(snapshot)

        assert len(compressed.stakeholders) <= MAX_STAKEHOLDERS

    @pytest.mark.asyncio
    async def test_compress_limits_threads(self, snapshot_manager):
        """Test compression limits active threads."""
        snapshot = DealSnapshot(
            meta=SnapshotMeta(
                dealId="deal_123",
                snapshotVersion=1,
                lastUpdatedAt=datetime.utcnow(),
                tokenCount=2000
            ),
            deal=SnapshotDeal(name="Test Deal", value=100000),
            health=DealHealth(),
            stakeholders=[],
            threads=SnapshotThreads(active=[
                SnapshotThread(
                    threadId=f"thread_{i}",
                    subject=f"Thread {i}",
                    summary="Summary"
                )
                for i in range(10)
            ]),
            openTasks=[],
            sentimentTrend=SnapshotSentimentTrend()
        )

        compressed = await snapshot_manager._compress_snapshot(snapshot)

        assert len(compressed.threads.active) <= MAX_ACTIVE_THREADS
