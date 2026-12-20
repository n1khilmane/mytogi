"""Who-strip edits (rollout 06 P5, behind ENABLE_UI_V14).

`PATCH /{id}/people {holder?, owner?}` is the ONE endpoint behind "Hand off",
"Back to me" and the people-select on the card header. The commitment row is
mutated in place — never swapped for a new row — so its history, Task and
feedback survive:

- holder me → someone else  = hand-off: the row becomes a counterparty
  commitment (waiting-on) and its Task an Awaiting task with a blocker, exactly
  the shape the manual waiting-on add writes. Ch2/Ch3 closure then tracks it.
- holder someone else → me  = take-back: the row becomes a user commitment and
  its Task goes back to Needs attention (unordered).
- holder someone → someone  = holder changed on a waiting-on.
- holders [a, b, c] (UI v4) = a is the primary and follows the rules above; b and c are
  stored on `extraHolders` (display, panel, follow-up Cc). Reply and completion
  detection stay keyed on the primary's counterpartyEmailOrDomain.
- owner change writes the same per-card ownership correction the WOO dismiss
  dialog writes (sticky user override on the context slot).

Neither holder nor owner being you means the card is not yours to show: a
detected card is hidden through the ownership gate (restorable from the
suppressed-WOO review path); an accepted card is refused (dismiss it instead).
Every change logs a `human_action` event and an edit-feedback diff.
"""
import uuid as uuid_mod
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.feedback_helpers import record_edit_diff, snapshot_commitment
from app.models import (
    Commitment,
    CommitmentDirection,
    CommitmentEventLog,
    CommitmentEventType,
    CommitmentStatus,
    Context,
    CounterpartyKind,
    OutputClass,
    Task,
    TaskStatus,
    User,
)
from app.realtime import emit_to_user
from app.routes.commitments._shared import (
    COMMITMENT_STATUS_CHANGED,
    TASK_UPDATED,
    counterparty_kind_for,
    require_ui_v14,
)
from app.routes.commitments.lifecycle import _owner_is_user
from app.schemas import (
    CommitmentDisplayResponse,
    PeopleRequest,
    PeopleResponse,
    PersonInput,
    TaskResponse,
)
from app.services.detection.ownership_cache import (
    ownership_for_commitment,
    record_user_ownership_correction,
)
from app.services.intelligence.commitment_response import to_display_list

logger = structlog.get_logger()

router = APIRouter(dependencies=[Depends(require_ui_v14)])


def _load(db: Session, commitment_id: UUID, user: User) -> Commitment:
    c = db.query(Commitment).filter(
        Commitment.id == commitment_id,
        Commitment.userId == user.id,
    ).first()
    if not c:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Commitment not found")
    return c


def _person_is_user(p: PersonInput, user: User, db: Session) -> bool:
    """Email wins (exact match against the user's addresses); else the name."""
    text = (p.email or "").strip() or (p.name or "").strip()
    return bool(_owner_is_user(text, user, db))


def _person_label(p: Optional[PersonInput]) -> Optional[str]:
    if p is None:
        return None
    return (p.name or "").strip() or (p.email or "").strip() or None


def _key(name: Optional[str], email: Optional[str]) -> str:
    """Identity of a person row: the address when there is one, else the name (case-insensitive).
    Takes raw strings so stored rows never go through the PersonInput validator."""
    return ((email or "").strip() or (name or "").strip()).lower()


def _person_key(p: PersonInput) -> str:
    return _key(p.name, p.email)


def _same_primary(c: Commitment, p: PersonInput) -> bool:
    """Is `p` the stored primary resent unchanged? The panel resends the primary from display data
    on every extras edit (name = stored name, the address, or the "Them" placeholder): that is a
    no-op. A real rename (same address, a new name) is not."""
    if _person_key(p) != _key(c.counterpartyName, c.counterpartyEmailOrDomain):
        return False
    name = (p.name or "").strip().lower()
    return name in ("", "them", (c.counterpartyName or "").strip().lower(), (c.counterpartyEmailOrDomain or "").strip().lower())


def _extra_holders(people: list[PersonInput], primary: PersonInput) -> list[dict]:
    """holders[1:] as stored rows: deduped (email, else name; case-insensitive), minus the primary."""
    seen, out = {_person_key(primary)}, []
    for p in people:
        k = _person_key(p)
        if k and k not in seen:
            seen.add(k)
            out.append({"name": (p.name or "").strip() or None, "email": (p.email or "").strip() or None})
    return out


def _holder_labels(rows: Optional[list]) -> Optional[str]:
    return ", ".join(h.get("name") or h.get("email") or "?" for h in (rows or [])) or None


def _task_flags(task: Task) -> dict:
    # Task.flags is a dict for awaiting metadata but a LIST when copied from the
    # commitment's detection flags on accept — never assume the dict shape.
    return dict(task.flags) if isinstance(task.flags, dict) else {}


def _mark_reclassified(c: Commitment) -> None:
    """A detected card the user re-homed must survive the sidebar's WOO gate."""
    if c.status == CommitmentStatus.detected:
        flags = [f for f in (c.flags or []) if f != "user_reclassified"]
        c.flags = [*flags, "user_reclassified"]


def _hand_off(c: Commitment, task: Optional[Task], to: PersonInput, user: User, now: datetime) -> None:
    who = (to.name or "").strip() or None
    cp_email = (to.email or "").strip() or None
    kind = counterparty_kind_for(cp_email, who, user)
    c.outputClass = OutputClass.counterparty_commitment
    c.direction = CommitmentDirection.received
    c.counterpartyName = who
    c.counterpartyEmailOrDomain = cp_email
    c.counterpartyKind = kind
    c.nextFollowUpAt = None
    c.snoozedUntil = None
    _mark_reclassified(c)
    if task is not None:
        initials = "".join(w[0] for w in who.split()).upper()[:2] if who else None
        task.status = TaskStatus.pending
        task.agendaOrder = None
        task.flags = {
            **_task_flags(task),
            "pendingSince": now.isoformat(),
            "blocker": {
                "text": c.title or (c.description or "")[:80],
                "personName": who,
                "personInitials": initials,
                "setAt": now.isoformat(),
            },
            "awaitingParty": "internal" if kind == CounterpartyKind.internal else "external",
        }


def _take_back(c: Commitment, task: Optional[Task]) -> None:
    c.outputClass = OutputClass.user_commitment
    c.direction = CommitmentDirection.made
    c.extraHolders = None
    _mark_reclassified(c)
    if task is not None:
        task.status = TaskStatus.needs_attention
        task.agendaOrder = None
        flags = _task_flags(task)
        for k in ("pendingSince", "blocker", "awaitingParty"):
            flags.pop(k, None)
        task.flags = flags


def _set_holder(c: Commitment, to: PersonInput, user: User) -> None:
    who = (to.name or "").strip() or None
    cp_email = (to.email or "").strip() or None
    c.counterpartyName = who
    c.counterpartyEmailOrDomain = cp_email
    c.counterpartyKind = counterparty_kind_for(cp_email, who, user)


def _log(db: Session, c: Commitment, user: User, action: str, before: Optional[str], after: Optional[str], **extra) -> None:
    db.add(CommitmentEventLog(
        id=uuid_mod.uuid4(),
        commitmentId=c.id,
        contextId=c.primaryContextId,
        userId=user.id,
        eventType=CommitmentEventType.human_action,
        actor=user.email,
        payload={"action": action, "from": before, "to": after, **extra},
    ))


@router.get("/{commitment_id}/display", response_model=CommitmentDisplayResponse)
async def get_commitment_display(
    commitment_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The sidebar's card shape for ONE commitment — the dashboard detail panels
    (rollout 06 P9) read holder / owner / project / subtasks from here."""
    c = _load(db, commitment_id, current_user)
    return to_display_list(db, current_user, [c])[0]


@router.patch("/{commitment_id}/people", response_model=PeopleResponse)
async def set_people(
    commitment_id: UUID,
    body: PeopleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    c = _load(db, commitment_id, current_user)
    if c.status == CommitmentStatus.completed:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Completed commitments are read-only")
    if body.holder is None and body.owner is None and body.owedTo is None and body.holders is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="holder, owner, owedTo or holders is required")
    # UI v4 multi-holder: holders[0] is the primary and goes through the hand-off / take-back /
    # holder-changed rules below; the rest are stored on extraHolders (waiting-on rows only).
    # When both `holder` and `holders` are sent, `holders` wins. The user is never an extra.
    extra: Optional[list] = None
    if body.holders is not None:
        if not body.holders:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="holders must not be empty")
        body = body.model_copy(update={"holder": body.holders[0]})
        # Only an address identifies the user here: a name-only extra that shares the user's
        # first name ("Anish" for "Anish Mane") is somebody else.
        extra = [h for h in _extra_holders(body.holders[1:], body.holders[0])
                 if not (h.get("email") and _person_is_user(PersonInput(**h), current_user, db))]

    task = db.query(Task).filter(
        Task.userId == current_user.id,
        Task.commitmentId == c.id,
    ).first()
    now = datetime.now(timezone.utc)
    currently_mine = c.outputClass != OutputClass.counterparty_commitment
    ownership = ownership_for_commitment(c) or {}
    # Feedback must describe the row BEFORE the flip: snapshot + pipeline up front.
    original = snapshot_commitment(c)
    pipeline = "commitment_v1" if currently_mine else "counterparty_v1"

    holder_me = _person_is_user(body.holder, current_user, db) if body.holder is not None else None
    owner_me = _person_is_user(body.owner, current_user, db) if body.owner is not None else None
    new_holder_me = holder_me if holder_me is not None else currently_mine
    new_owner_me = owner_me if owner_me is not None else (ownership.get("user_is_owner") is not False)
    hidden = not new_holder_me and not new_owner_me
    if hidden and task is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Neither the holder nor the owner is you — dismiss the commitment instead",
        )

    if body.holder is not None:
        before = "you" if currently_mine else (c.counterpartyName or c.counterpartyEmailOrDomain)
        after = "you" if holder_me else _person_label(body.holder)
        action: Optional[str] = None
        if holder_me and not currently_mine:
            _take_back(c, task)
            action = "take_back"
        elif not holder_me and currently_mine:
            _hand_off(c, task, body.holder, current_user, now)
            action = "hand_off"
        elif not holder_me and not currently_mine:
            # The panel resends the primary on every extras edit: unchanged is a no-op (no rewrite
            # of counterpartyName from display data, no event, no edit diff); a rename goes through.
            if not _same_primary(c, body.holder):
                _set_holder(c, body.holder, current_user)
                action = "holder_changed"
        if action:
            _log(db, c, current_user, action, before, after, task_id=str(task.id) if task else None)
            record_edit_diff(db, current_user, c, {"holder": {"before": before, "after": after}},
                             original_snapshot=original, pipeline=pipeline)
        if action in ("hand_off", "holder_changed") and extra is None and c.extraHolders:
            # `{holder}` alone (extension sidebar, panel "Waiting on" change): the new primary must
            # not stay in the extras — shown twice and Cc'd while also the To.
            k = _person_key(body.holder)
            kept = [h for h in c.extraHolders if _key(h.get("name"), h.get("email")) != k]
            c.extraHolders = kept or None

    if extra is not None:
        # Reply matching / closure treats every listed holder as the counterparty
        # (counterparty_evaluator._sender_is_counterparty): the item closes when any of them delivers.
        new = (extra or None) if c.outputClass == OutputClass.counterparty_commitment else None
        if (c.extraHolders or None) != new:
            before_rows, c.extraHolders = c.extraHolders, new
            _log(db, c, current_user, "holders_changed", _holder_labels(before_rows), _holder_labels(new),
                 task_id=str(task.id) if task else None)
            record_edit_diff(db, current_user, c, {"holders": {"before": before_rows, "after": new}},
                             original_snapshot=original, pipeline=pipeline)

    if body.owner is not None:
        before = "you" if ownership.get("user_is_owner") is not False else ownership.get("project_owner")
        after = "you" if owner_me else _person_label(body.owner)
        ctx = (
            db.query(Context).filter(Context.id == c.primaryContextId, Context.userId == c.userId).first()
            if c.primaryContextId else None
        )
        written = None
        if ctx is not None:
            written = record_user_ownership_correction(
                ctx, c,
                project_label=ownership.get("project_label"),
                project_owner=None if owner_me else _person_label(body.owner),
                user_is_owner=bool(owner_me),
                reason="Owner set by the user on the card",
            )
        if written is None:
            # No context slot (no counterparty key / no project): write the card alone.
            c.ownership = {
                **ownership,
                "project_owner": None if owner_me else _person_label(body.owner),
                "user_is_owner": bool(owner_me),
                "confidence": 1.0,
                "reasoning": "Owner set by the user on the card",
                "source": "user",
                "evaluatedAt": now.isoformat(),
            }
        _log(db, c, current_user, "owner_changed", before, after)
        record_edit_diff(db, current_user, c, {"owner": {"before": before, "after": after}},
                         original_snapshot=original, pipeline=pipeline)

    if body.owedTo is not None:
        # UI v4 "Owed to": who is waiting on this commitment of yours. Its own columns —
        # never the Gate C ownership verdict or the context's sticky slot (owed-to is not
        # project ownership). You = clear.
        if c.outputClass == OutputClass.counterparty_commitment:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Owed to applies to your own commitments only",
            )
        owed_me = _person_is_user(body.owedTo, current_user, db)
        before = c.owedToName or c.owedToEmail or "you"
        after = "you" if owed_me else _person_label(body.owedTo)
        c.owedToName = None if owed_me else ((body.owedTo.name or "").strip() or None)
        c.owedToEmail = None if owed_me else ((body.owedTo.email or "").strip() or None)
        _log(db, c, current_user, "owed_to_changed", before, after)
        record_edit_diff(db, current_user, c, {"owedTo": {"before": before, "after": after}},
                         original_snapshot=original, pipeline=pipeline)

    if hidden:
        c.suppressedByGate = "ownership"
        _log(db, c, current_user, "hidden", None, None, reason="neither holder nor owner is the user")
    elif c.suppressedByGate == "ownership":
        # The user is holder or owner again: the earlier hide no longer applies.
        c.suppressedByGate = None

    db.commit()
    db.refresh(c)
    if task is not None:
        db.refresh(task)

    await emit_to_user(str(current_user.id), COMMITMENT_STATUS_CHANGED, {
        "id": str(c.id), "status": c.status.value, "task_id": str(task.id) if task else None,
    })
    if task is not None:
        await emit_to_user(str(current_user.id), TASK_UPDATED, TaskResponse.model_validate(task).model_dump(mode="json"))

    logger.info(
        "commitment_people_updated",
        commitment_id=str(c.id),
        output_class=c.outputClass.value if c.outputClass else None,
        hidden=hidden,
    )
    return PeopleResponse(
        commitment=to_display_list(db, current_user, [c])[0],
        task=TaskResponse.model_validate(task) if task is not None else None,
        hidden=hidden,
    )
