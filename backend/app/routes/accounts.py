"""Account routes — top-level organization containers."""
from typing import List
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Account, Context, User
from app.schemas import (
    AccountResponse,
    ContextResponse,
    CreateAccountRequest,
    UpdateAccountRequest,
)

logger = structlog.get_logger()
router = APIRouter()


@router.get("/", response_model=List[AccountResponse])
async def get_accounts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all accounts for the current user."""
    accounts = db.query(Account).filter(
        Account.userId == current_user.id
    ).order_by(desc(Account.updatedAt)).all()
    return [AccountResponse.model_validate(a) for a in accounts]


@router.post("/", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
async def create_account(
    data: CreateAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a new account."""
    account = Account(
        userId=current_user.id,
        name=data.name,
        accountType=data.accountType,
        systemRefs=data.systemRefs,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return AccountResponse.model_validate(account)


@router.patch("/{account_id}", response_model=AccountResponse)
async def update_account(
    account_id: UUID,
    data: UpdateAccountRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update account fields."""
    account = db.query(Account).filter(
        Account.id == account_id,
        Account.userId == current_user.id,
    ).first()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    if data.name is not None:
        account.name = data.name
    if data.accountType is not None:
        account.accountType = data.accountType
    if data.systemRefs is not None:
        account.systemRefs = data.systemRefs
    if data.stakeholderMap is not None:
        account.stakeholderMap = data.stakeholderMap
    if data.communicationBaseline is not None:
        account.communicationBaseline = data.communicationBaseline

    db.commit()
    db.refresh(account)
    return AccountResponse.model_validate(account)


@router.get("/{account_id}/contexts", response_model=List[ContextResponse])
async def get_account_contexts(
    account_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Get all contexts for an account."""
    account = db.query(Account).filter(
        Account.id == account_id,
        Account.userId == current_user.id,
    ).first()
    if not account:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    contexts = db.query(Context).filter(
        Context.accountId == account_id,
        Context.userId == current_user.id,
    ).order_by(desc(Context.updatedAt)).all()
    return [ContextResponse.model_validate(c) for c in contexts]
