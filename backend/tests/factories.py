"""Plain-function factories for DB-backed tests.

Every factory adds the row to the session and flushes (so FKs/IDs resolve) but
does NOT commit — the db_session fixture's savepoint handles isolation. Override
any column via kwargs; only the handful of NOT NULL columns without defaults are
filled in here.
"""
import uuid
from typing import Optional

from sqlalchemy.orm import Session

from app.models import (
    Commitment,
    CommitmentDirection,
    CommitmentStatus,
    CommitmentType,
    Context,
    ContextType,
    EmailProcessed,
    ModelInvocation,
    OutputClass,
    Task,
    TaskSource,
    TaskStatus,
    User,
)


def make_user(
    db: Session,
    *,
    email: Optional[str] = None,
    name: str = "Test User",
    org_domains: Optional[list] = None,
    **overrides,
) -> User:
    # Factory users model internal users, who keep prompt capture on (SEC-6 migration);
    # pass promptCaptureOptIn=False for a new/customer user.
    overrides.setdefault("promptCaptureOptIn", True)
    user = User(
        email=email or f"user-{uuid.uuid4().hex[:10]}@example.com",
        name=name,
        organizationDomains=org_domains,
        googleAccessToken="fake-access-token",
        googleRefreshToken="fake-refresh-token",
        **overrides,
    )
    db.add(user)
    db.flush()
    if user.email.endswith("@example.com"):
        join_feedback_team(user)
    return user


def join_feedback_team(user: User) -> None:
    """Factory users with the default @example.com address are on the feedback team, as
    before the id allowlist. The conftest autouse fixture resets the list per test."""
    from app.config import settings
    settings.FEEDBACK_TEAM_USER_IDS = ",".join(filter(None, [settings.FEEDBACK_TEAM_USER_IDS, str(user.id)]))


def make_context(
    db: Session,
    user: User,
    *,
    type_: ContextType = ContextType.deal,
    name: str = "Test Deal",
    **overrides,
) -> Context:
    context = Context(userId=user.id, type=type_, name=name, **overrides)
    db.add(context)
    db.flush()
    return context


def make_commitment(
    db: Session,
    user: User,
    *,
    context: Optional[Context] = None,
    title: str = "Send the updated order form",
    description: str = "Send the updated order form to the customer",
    status: CommitmentStatus = CommitmentStatus.detected,
    output_class: OutputClass = OutputClass.user_commitment,
    type_: CommitmentType = CommitmentType.standard,
    direction: CommitmentDirection = CommitmentDirection.made,
    **overrides,
) -> Commitment:
    commitment = Commitment(
        userId=user.id,
        primaryContextId=context.id if context else None,
        title=title,
        description=description,
        status=status,
        outputClass=output_class,
        type=type_,
        direction=direction,
        **overrides,
    )
    db.add(commitment)
    db.flush()
    return commitment


def make_task(
    db: Session,
    user: User,
    *,
    title: str = "Test task",
    status: TaskStatus = TaskStatus.pending,
    priority: int = 50,
    source: TaskSource = TaskSource.email,
    commitment: Optional[Commitment] = None,
    **overrides,
) -> Task:
    task = Task(
        userId=user.id,
        title=title,
        status=status,
        priority=priority,
        source=source,
        commitmentId=commitment.id if commitment else None,
        **overrides,
    )
    db.add(task)
    db.flush()
    return task


def make_email_processed(
    db: Session,
    user: User,
    *,
    email_id: Optional[str] = None,
    thread_id: Optional[str] = None,
    subject: str = "Test subject",
    from_addr: str = "sender@acme.com",
    **overrides,
) -> EmailProcessed:
    email = EmailProcessed(
        userId=user.id,
        emailId=email_id or f"msg-{uuid.uuid4().hex[:12]}",
        threadId=thread_id or f"thread-{uuid.uuid4().hex[:12]}",
        subject=subject,
        from_=from_addr,
        actionItemsExtracted=0,
        **overrides,
    )
    db.add(email)
    db.flush()
    return email


def make_model_invocation(
    db: Session,
    user: User,
    *,
    call_site: str = "detect_commitments",
    prompt_version: str = "detect_v2_5_outbound_question",
    prompt_text: str = "PROMPT",
    response_text: str = "{}",
    **overrides,
) -> ModelInvocation:
    invocation = ModelInvocation(
        userId=user.id,
        callSite=call_site,
        promptVersion=prompt_version,
        promptText=prompt_text,
        responseText=response_text,
        **overrides,
    )
    db.add(invocation)
    db.flush()
    return invocation


def token_for(user: User, client: str = "web") -> str:
    """Access token backed by a real session (app/sessions.py), like a signed-in device."""
    from sqlalchemy.orm import object_session

    from app.sessions import create_session

    access, _ = create_session(object_session(user), user, client)
    return access


def auth_headers(user: User) -> dict:
    return {"Authorization": f"Bearer {token_for(user)}"}
