"""User responsibility profile routes."""
import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import User, UserResponsibilityProfile
from app.schemas import (
    UpdateUserResponsibilityProfileRequest,
    UserIdentityResponse,
    UserIdentityUpdate,
    UserResponsibilityProfileResponse,
)

logger = structlog.get_logger()
router = APIRouter()


@router.get("/responsibility", response_model=UserResponsibilityProfileResponse)
async def get_responsibility_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get the user's responsibility profile."""
    profile = db.query(UserResponsibilityProfile).filter(
        UserResponsibilityProfile.userId == current_user.id
    ).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile not found. Create one first.")
    return UserResponsibilityProfileResponse.model_validate(profile)


@router.put("/responsibility", response_model=UserResponsibilityProfileResponse)
async def update_responsibility_profile(
    data: UpdateUserResponsibilityProfileRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create or update the user's responsibility profile.

    Triggers re-scoring of all active commitments when profile changes.
    """
    profile = db.query(UserResponsibilityProfile).filter(
        UserResponsibilityProfile.userId == current_user.id
    ).first()

    if not profile:
        profile = UserResponsibilityProfile(userId=current_user.id)
        db.add(profile)

    if data.roleDescription is not None:
        profile.roleDescription = data.roleDescription
    if data.coreAreas is not None:
        profile.coreAreas = data.coreAreas
    if data.quarterlyPriorities is not None:
        profile.quarterlyPriorities = data.quarterlyPriorities
    if data.reportingStructure is not None:
        profile.reportingStructure = data.reportingStructure

    db.flush()
    db.commit()
    db.refresh(profile)

    logger.info("Responsibility profile updated", user_id=str(current_user.id))
    return UserResponsibilityProfileResponse.model_validate(profile)


# ============================================================================
# v2.2 Detection Fixes — User Identity (Gate 2 anchor)
# ============================================================================


def _user_to_identity_response(user: User) -> UserIdentityResponse:
    return UserIdentityResponse(
        displayName=user.displayName,
        nameVariations=list(user.nameVariations or []),
        emailAliases=list(user.emailAliases or []),
        organizationDomains=list(user.organizationDomains or []),
        primaryEmail=user.email,
        sentBackfillStatus=user.sentBackfillStatus,
    )


@router.get("/identity", response_model=UserIdentityResponse)
async def get_user_identity(
    current_user: User = Depends(get_current_user),
):
    """Return the five User Identity fields used by Gate 2 actor resolution."""
    return _user_to_identity_response(current_user)


@router.put("/identity", response_model=UserIdentityResponse)
async def update_user_identity(
    data: UserIdentityUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upsert User Identity. Each field is independently optional.

    Note: primaryEmail is sourced from `users.email` and not user-editable here;
    changing it is a separate account-merge flow we have not built yet.
    """
    user = db.query(User).filter(User.id == current_user.id).first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if data.displayName is not None:
        user.displayName = data.displayName.strip() or None
    if data.nameVariations is not None:
        user.nameVariations = [v.strip() for v in data.nameVariations if v and v.strip()]
    if data.emailAliases is not None:
        # Pydantic already validated each as EmailStr; lowercase for comparison parity.
        user.emailAliases = [str(a).lower() for a in data.emailAliases]
    if data.organizationDomains is not None:
        try:
            user.organizationDomains = data.normalized_organization_domains()
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    db.commit()
    db.refresh(user)
    logger.info("User identity updated", user_id=str(user.id))
    return _user_to_identity_response(user)
