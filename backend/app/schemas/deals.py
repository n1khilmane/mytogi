"""Contact, thread summary, signal log, deal context schemas."""


from datetime import datetime
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel

from app.models import (
    ContactSentiment,
    StakeholderPower,
    ThreadStatus,
)

from .intelligence import (
    DealSnapshot,
)

# ============================================================================
# Contact Schemas
# ============================================================================

class ContactResponse(BaseModel):
    """Contact response schema."""
    id: UUID
    userId: UUID
    dealContextId: Optional[UUID] = None
    dealId: Optional[str] = None
    email: str
    name: Optional[str] = None
    company: Optional[str] = None
    title: Optional[str] = None
    inferredRole: Optional[str] = None
    powerLevel: StakeholderPower
    sentiment: ContactSentiment
    lastContactAt: Optional[datetime] = None
    totalInteractions: int
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CreateContactRequest(BaseModel):
    """Create contact request."""
    email: str
    name: Optional[str] = None
    company: Optional[str] = None
    title: Optional[str] = None
    dealId: Optional[str] = None
    inferredRole: Optional[str] = None
    powerLevel: Optional[StakeholderPower] = StakeholderPower.unknown


class UpdateContactRequest(BaseModel):
    """Update contact request."""
    name: Optional[str] = None
    company: Optional[str] = None
    title: Optional[str] = None
    inferredRole: Optional[str] = None
    powerLevel: Optional[StakeholderPower] = None
    sentiment: Optional[ContactSentiment] = None


# ============================================================================
# Thread Summary Schemas
# ============================================================================

class ThreadSummaryResponse(BaseModel):
    """Thread summary response schema."""
    id: UUID
    userId: UUID
    dealContextId: Optional[UUID] = None
    dealId: Optional[str] = None
    threadId: str
    subject: str
    summary: Optional[str] = None
    pendingAction: Optional[str] = None
    status: ThreadStatus
    participants: Optional[List[str]] = None
    lastMessageAt: Optional[datetime] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


# ============================================================================
# Deal Context Schemas (Enhanced)
# ============================================================================

class DealContextResponse(BaseModel):
    """Deal context response schema with snapshot."""
    id: UUID
    userId: UUID
    dealId: str
    dealName: str
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
    lastActivityAt: Optional[datetime] = None
    createdAt: datetime
    updatedAt: datetime
    # Snapshot fields
    snapshot: Optional[DealSnapshot] = None
    snapshotVersion: int = 0
    tokenCount: Optional[int] = None
    lastCompressedAt: Optional[datetime] = None

    class Config:
        from_attributes = True


class CreateDealContextRequest(BaseModel):
    """Create deal context request."""
    dealId: str
    dealName: str
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None


class UpdateDealContextRequest(BaseModel):
    """Update deal context request."""
    dealName: Optional[str] = None
    dealValue: Optional[float] = None
    dealStage: Optional[str] = None
