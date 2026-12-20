"""Org chart schemas (per-user directory used by detection Gate 2)."""


from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

from app.models import (
    TaskStatus,
)

from .api import (
    TaskResponse,
)

# ============================================================================
# Org Chart Schemas (per-user uploaded directory used by detection Gate 2)
# ============================================================================


class OrgMember(BaseModel):
    """One row of the canonical org-chart directory."""
    name: str
    email: EmailStr
    title: Optional[str] = None
    managerEmail: Optional[EmailStr] = None
    dept: Optional[str] = None

    class Config:
        from_attributes = True


class OrgChartResponse(BaseModel):
    """GET /api/orgchart response."""
    sourceFormat: str
    sourceFilename: Optional[str] = None
    memberCount: int
    parsedAt: datetime
    updatedAt: datetime
    members: List[OrgMember]

    class Config:
        from_attributes = True


class OrgChartUploadResponse(OrgChartResponse):
    """Same shape as OrgChartResponse; separate class lets us evolve later."""
    pass


# ============================================================================
# Email Thread Schemas (live Gmail fetch)
# ============================================================================

class EmailAddressSchema(BaseModel):
    name: str
    email: str


class EmailMessageResponse(BaseModel):
    id: str
    from_: EmailAddressSchema = Field(..., alias="from")
    to: List[EmailAddressSchema] = []
    date: datetime
    subject: str
    body: str
    html: Optional[str] = None
    isFromUser: bool = False

    class Config:
        populate_by_name = True


class EmailThreadResponse(BaseModel):
    id: str
    subject: str
    messages: List[EmailMessageResponse] = []


# ============================================================================
# Bulk Task Import (CSV migration)
# ============================================================================

class BulkImportRow(BaseModel):
    """One task row coming in from a CSV import."""
    title: str
    description: Optional[str] = None
    priority: Optional[int] = Field(50, ge=0, le=100)
    status: Optional[TaskStatus] = TaskStatus.not_categorized
    dueDate: Optional[datetime] = None
    notes: Optional[str] = None
    sourceRef: Optional[str] = None


class BulkImportRequest(BaseModel):
    rows: List[BulkImportRow] = Field(..., max_length=2000)
    sourcePlatform: Optional[str] = None


class BulkImportError(BaseModel):
    row: int
    error: str


class BulkImportResponse(BaseModel):
    imported: int
    skipped: int
    errors: List[BulkImportError] = []
    taskIds: List[str] = []


# ============================================================================
# Drafts
# ============================================================================

class DraftFilledFields(BaseModel):
    deal: Optional[Dict[str, str]] = None  # {label, value}
    deadline: Optional[str] = None
    context: Optional[str] = None


class DraftResponse(BaseModel):
    id: UUID
    userId: UUID
    title: str
    addedAt: datetime
    filledFields: Optional[Dict[str, Any]] = None
    missingFields: Optional[List[str]] = None
    isCustomerFacing: bool = False
    hasTemporalLanguage: bool = False
    hasExternalParty: bool = False
    snoozedUntil: Optional[datetime] = None
    dismissedAt: Optional[datetime] = None
    graduatedTaskId: Optional[UUID] = None
    createdAt: datetime
    updatedAt: datetime

    class Config:
        from_attributes = True


class CreateDraftRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    filledFields: Optional[Dict[str, Any]] = None
    missingFields: Optional[List[str]] = None
    isCustomerFacing: bool = False
    hasTemporalLanguage: bool = False
    hasExternalParty: bool = False


class GraduateDraftRequest(BaseModel):
    """Promote a draft into a Task."""
    score: int = Field(..., ge=0, le=100)
    fieldValues: Optional[Dict[str, str]] = None  # extra values supplied at graduation time


class GraduateDraftResponse(BaseModel):
    task: TaskResponse
    draft: DraftResponse


class SnoozeDraftRequest(BaseModel):
    until: Optional[datetime] = None  # default: tomorrow 8am UTC if absent
