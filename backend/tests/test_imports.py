"""Test that all modules import correctly."""
import pytest


def test_models_import():
    """Test that models import correctly."""
    from app.models import (
        AISuggestion,
        # New models
        Contact,
        ContactSentiment,
        DailyRecap,
        DealContext,
        EmailProcessed,
        ExecutionTelemetry,
        MeetingProcessed,
        # New enums
        PriorityLevel,
        SignalSourceType,
        StakeholderPower,
        SubTask,
        Task,
        ThreadStatus,
        ThreadSummary,
        User,
    )
    assert PriorityLevel.P0.value == "P0"
    assert StakeholderPower.decision_maker.value == "decision_maker"


def test_schemas_import():
    """Test that schemas import correctly."""
    from app.schemas import (
        AISuggestionResponse,
        ContactResponse,
        DealHealth,
        # Snapshot schemas
        DealSnapshot,
        ExtractedSignal,
        PriorityComputation,
        # Priority schemas
        PriorityFactors,
        SignalExtractionResult,
        # Signal types
        SignalType,
        SnapshotDeal,
        SnapshotDelta,
        SnapshotMeta,
        SnapshotStakeholder,
        SnapshotTask,
        SnapshotThread,
        # Task candidate
        TaskCandidate,
        # Response schemas
        TaskResponse,
        ThreadSummaryResponse,
    )
    assert SignalType.explicit_deadline.value == "explicit_deadline"


def test_snapshot_manager_import():
    """Test that snapshot manager imports correctly."""
    from app.services.deals.snapshot_manager import (
        MAX_SNAPSHOT_TOKENS,
        MAX_STAKEHOLDERS,
        SnapshotManager,
        get_or_create_contact,
        upsert_thread_summary,
    )
    assert MAX_SNAPSHOT_TOKENS == 2000
    assert MAX_STAKEHOLDERS == 5


def test_gemini_service_import():
    """Test that the shared Gemini plumbing imports correctly."""
    from app.services.ai.gemini import (
        DEFAULT_MODEL,
        _format_snapshot_for_prompt,
        _generate,
        _repair_json,
    )
    assert DEFAULT_MODEL
    assert callable(_generate) and callable(_repair_json) and callable(_format_snapshot_for_prompt)
