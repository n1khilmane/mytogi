"""Cadence resolver — envisioned-timeline T2 (Prioritization v8 §3).

Resolves the business-day cadence for a counterparty dependency by walking the
priority chain:

  context-level override → account-level override → user-level type default → system default

The system defaults are pulled from `settings.CADENCE_DEFAULT_*` so they can be
tuned per deployment without a code change to this module.

Returns a CadenceResolution dataclass — both the resolved business-day count AND
the source tier, so the caller can stamp `dateSource` on
the commitment and the dashboard can render confidence visuals.

This module has no side effects. It only reads.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from uuid import UUID

import structlog
from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    CadenceDefault,
    CadenceScope,
    Context,
    ContextType,
)

logger = structlog.get_logger()


# System default lookup by context type. Keys are ContextType enum values.
SYSTEM_DEFAULT_BY_CONTEXT_TYPE = {
    ContextType.deal.value: lambda: settings.CADENCE_DEFAULT_DEAL,
    ContextType.project.value: lambda: settings.CADENCE_DEFAULT_PROJECT,
    ContextType.program.value: lambda: settings.CADENCE_DEFAULT_PROGRAM,
}

# Fallback when context type is unknown or doesn't map. 3bd is the spec's
# "active sales deal" default and a reasonable middle-of-the-road choice.
SYSTEM_DEFAULT_FALLBACK = 3


@dataclass
class CadenceResolution:
    """Result of resolving a cadence for a given (user, context, account) triple.

    `source` is one of:
      - "T1_explicit"        — caller already had an explicit signal; we returned it as-is
      - "T2_user_override"   — found a row in cadence_defaults at scope=user, account, or context
      - "T2_system_default"  — fell back to settings.CADENCE_DEFAULT_*
      - "T3_prompt"          — caller signalled the user has explicitly opted out of T2 too
    """
    cadence_days: int
    source: str
    cadence_row_id: Optional[UUID] = None     # set when source=T2_user_override


def resolve_cadence(
    db: Session,
    *,
    user_id: UUID,
    context: Optional[Context],
    account_id: Optional[UUID] = None,
    context_type: Optional[str] = None,
) -> CadenceResolution:
    """Resolve the cadence (business days) for a dependency.

    Walks the override chain in priority order. Returns the first hit.

    Args:
        user_id: scoping user
        context: the Context for which the dependency exists. Used for
                 scope='context' lookups, account inference, and type defaulting.
        account_id: optional override of the account to query; falls back to
                    context.accountId if not provided.
        context_type: optional override of the context type string used for
                      user-level type lookups; falls back to context.type.
    """
    effective_context_type = context_type
    if effective_context_type is None and context is not None and context.type is not None:
        effective_context_type = context.type.value

    effective_account_id = account_id
    if effective_account_id is None and context is not None:
        effective_account_id = context.accountId

    # === 1. Context-level override ===
    if context is not None:
        row = db.query(CadenceDefault).filter(
            and_(
                CadenceDefault.userId == user_id,
                CadenceDefault.scope == CadenceScope.context.value,
                CadenceDefault.scopeRefId == context.id,
            )
        ).first()
        if row:
            return CadenceResolution(
                cadence_days=row.cadenceDays,
                source="T2_user_override",
                cadence_row_id=row.id,
            )

    # === 2. Account-level override ===
    if effective_account_id is not None:
        row = db.query(CadenceDefault).filter(
            and_(
                CadenceDefault.userId == user_id,
                CadenceDefault.scope == CadenceScope.account.value,
                CadenceDefault.scopeRefId == effective_account_id,
            )
        ).first()
        if row:
            return CadenceResolution(
                cadence_days=row.cadenceDays,
                source="T2_user_override",
                cadence_row_id=row.id,
            )

    # === 3. User-level type default ===
    if effective_context_type:
        row = db.query(CadenceDefault).filter(
            and_(
                CadenceDefault.userId == user_id,
                CadenceDefault.scope == CadenceScope.user.value,
                CadenceDefault.contextType == effective_context_type,
            )
        ).first()
        if row:
            return CadenceResolution(
                cadence_days=row.cadenceDays,
                source="T2_user_override",
                cadence_row_id=row.id,
            )

    # === 4. System default ===
    if effective_context_type and effective_context_type in SYSTEM_DEFAULT_BY_CONTEXT_TYPE:
        days = SYSTEM_DEFAULT_BY_CONTEXT_TYPE[effective_context_type]()
    else:
        days = SYSTEM_DEFAULT_FALLBACK
    return CadenceResolution(cadence_days=days, source="T2_system_default")


def get_user_type_defaults(db: Session, user_id: UUID) -> dict[str, int]:
    """Return all user-level type defaults as a {contextType: cadenceDays} dict.

    Used by the Settings / onboarding UI to populate seeded values.
    """
    rows = db.query(CadenceDefault).filter(
        and_(
            CadenceDefault.userId == user_id,
            CadenceDefault.scope == CadenceScope.user.value,
            CadenceDefault.contextType.isnot(None),
        )
    ).all()
    return {r.contextType: r.cadenceDays for r in rows}


def system_default_seed() -> dict[str, int]:
    """Return the seeded {contextType: cadenceDays} the UI shows during onboarding."""
    return {
        ContextType.deal.value: settings.CADENCE_DEFAULT_DEAL,
        ContextType.project.value: settings.CADENCE_DEFAULT_PROJECT,
        ContextType.program.value: settings.CADENCE_DEFAULT_PROGRAM,
        "internal": settings.CADENCE_DEFAULT_INTERNAL,
    }
