"""Shadow projector: maps what the live pipeline already stored onto the architecture
model — holder / owed to / requested by, lifecycle events in History, and the
initiative a commitment belongs to.

Reads live rows, writes only architecture fields and tables. Idempotent: a commitment
is projected once (its History "created" event is the marker); later passes only add
lifecycle events the live row has gained since (accepted, done). Dismissals are not
mapped: a dismissed suggestion was never accepted, and "dropped" (holder abandons) vs
"withdrawn" (requester cancels) can't be told apart from the live row.

Initiative resolution here is deterministic only (identify → match → create):
  1. the commitment's live context → the initiative linked to it (created on first use)
  2. a sibling commitment on the same thread that already has an initiative
Anything else stays unresolved (initiativeId NULL). Party / product matching and
naming new projects are judgments — they belong to the classifier, and per the overlay
principle "not yet resolved" is a valid state while a wrong merge is not.
"""
from datetime import datetime

from sqlalchemy import and_, exists, update
from sqlalchemy.orm import Session, aliased

from app.models import (
    ArchitectureHistory,
    ArchitectureMessage,
    Commitment,
    CommitmentStatus,
    Context,
    ContextType,
    CounterpartyKind,
    Initiative,
    OutputClass,
    PersonEntity,
    User,
)
from app.services.architecture import history
from app.services.architecture.people import (
    get_or_create_person,
    normalize_email,
    resolve_organization,
)
from app.utils import get_logger

logger = get_logger()
PROJECTED_CLASSES = (OutputClass.user_commitment, OutputClass.counterparty_commitment)
BATCH = 500
ACTOR = "projector"


def _has_event(event: str):
    h = aliased(ArchitectureHistory)
    return exists().where(and_(
        h.entityType == "commitment", h.entityId == Commitment.id,
        h.kind == "event", h.eventName == event,
    ))


def _sender_email(raw: str | None) -> str:
    """'Dr. Meier <meier@fram-lab.de>' → 'meier@fram-lab.de'."""
    raw = (raw or "").strip()
    if "<" in raw and ">" in raw:
        raw = raw[raw.index("<") + 1:raw.index(">")]
    return normalize_email(raw) if "@" in raw else ""


def _user_emails(user: User) -> set[str]:
    return {normalize_email(user.email), *(normalize_email(a) for a in (user.emailAliases or []))}


class _Projection:
    def __init__(self, db: Session, user: User):
        self.db, self.user = db, user
        self.org = resolve_organization(db, user)
        self.me = get_or_create_person(db, user, user.email, user.displayName or user.name, self.org)
        self.my_emails = _user_emails(user)

    def person(self, email: str) -> PersonEntity | None:
        if not email or "@" not in email:
            return None
        if email in self.my_emails:
            return self.me
        return get_or_create_person(self.db, self.user, email, org=self.org)

    def parties(self, c: Commitment) -> dict:
        """Holder / owed to / requested by, from fields the live pipeline set."""
        cp_value = normalize_email(c.counterpartyEmailOrDomain)
        sentinel = c.counterpartyKind == CounterpartyKind.sentinel or cp_value == "__internal__"
        counterparty = None if sentinel else self.person(cp_value)
        cp_org = None if sentinel or counterparty or not cp_value else cp_value
        sender = _sender_email(c.sourceSender)
        sent_by_me = sender in self.my_emails

        if c.outputClass == OutputClass.user_commitment:
            return {
                "holderPersonId": self.me.id,
                "owedToPersonId": counterparty.id if counterparty else None,
                "owedToOrg": cp_org,
                "requestedBySelf": sent_by_me,
                "requestedByPersonId": None if sent_by_me else getattr(self.person(sender), "id", None),
            }
        # Waiting on others: the counterparty holds it, owed to the user.
        return {
            "holderPersonId": counterparty.id if counterparty else None,
            "owedToPersonId": self.me.id,
            "owedToOrg": None,
            "requestedBySelf": bool(sender) and not sent_by_me and sender == cp_value,
            "requestedByPersonId": self.me.id if sent_by_me else None,
        }

    def initiative(self, c: Commitment, holder_id) -> Initiative | None:
        if c.primaryContextId:
            found = self.db.query(Initiative).filter(
                Initiative.userId == self.user.id, Initiative.contextId == c.primaryContextId,
            ).first()
            return found or self._create_from_context(c, holder_id)
        if c.sourceThreadId:
            sibling = self.db.query(Commitment.initiativeId).filter(
                Commitment.userId == self.user.id,
                Commitment.sourceThreadId == c.sourceThreadId,
                Commitment.initiativeId.isnot(None),
                Commitment.id != c.id,
            ).order_by(Commitment.createdAt).first()
            if sibling:
                return self.db.get(Initiative, sibling[0])
        return None

    def _create_from_context(self, c: Commitment, holder_id) -> Initiative | None:
        # SEC-17: primaryContextId is a stored FK; only the user's own context counts.
        ctx = self.db.query(Context).filter(
            Context.id == c.primaryContextId, Context.userId == self.user.id,
        ).first()
        if ctx is None:
            return None
        initiative_type = {ContextType.deal: "relationship", ContextType.project: "project"}.get(ctx.type)
        # Owner: whoever the request landed on — the holder when internal, else the user
        # (a waiting-on the user is chasing). Proposed until confirmed.
        holder = self.db.get(PersonEntity, holder_id) if holder_id else None
        owner = holder if holder is not None and holder.isInternal else self.me
        # An auto-created context is named after the counterparty; use the account name when there
        # is one. Otherwise the person name stays as a placeholder the classifier replaces.
        name = ctx.account.name if (ctx.autoCreated and ctx.account) else ctx.name
        initiative = Initiative(
            userId=self.user.id, name=name, initiativeType=initiative_type,
            ownerPersonId=owner.id, contextId=ctx.id, crmDealId=c.dealId,
            relCompany=ctx.account.name if initiative_type == "relationship" and ctx.account else None,
            relContact=c.counterpartyName if initiative_type == "relationship" else None,
            status="active" if initiative_type in ("project", "operation") else None,
        )
        self.db.add(initiative)
        self.db.flush()
        history.record_event(
            self.db, user_id=self.user.id, entity_type="initiative", entity_id=initiative.id,
            event="created", actor_type="togi", actor_ref=ACTOR,
            payload={"from": "context", "contextId": str(ctx.id), "ownerPersonId": str(owner.id)},
        )
        return initiative

    def addressing(self, c: Commitment) -> dict:
        """Shadow To-vs-CC rules from the captured headers (none captured → no verdict).
        ccOnly: the user was only CC'd on the ask — per spec CC gets nothing.
        fanOut: the user's own ask To several people — one subcommitment per addressee."""
        if not c.sourceId:
            return {}
        msg = self.db.query(ArchitectureMessage).filter(
            ArchitectureMessage.userId == self.user.id, ArchitectureMessage.messageId == c.sourceId,
        ).first()
        if msg is None:
            return {}
        to = [a for a in msg.toEmails or [] if a not in self.my_emails]
        if c.outputClass == OutputClass.user_commitment and msg.direction == "inbound":
            in_to = any(a in self.my_emails for a in msg.toEmails or [])
            in_cc = any(a in self.my_emails for a in msg.ccEmails or [])
            return {"ccOnly": True} if in_cc and not in_to else {}
        if c.outputClass == OutputClass.counterparty_commitment and msg.direction == "sent" and len(to) >= 2:
            return {"fanOut": to}
        return {}

    def project(self, c: Commitment) -> None:
        values = self.parties(c)
        initiative = self.initiative(c, values["holderPersonId"])
        values["initiativeId"] = initiative.id if initiative else None
        self._update(c.id, **values)
        history.record_event(
            self.db, user_id=self.user.id, entity_type="commitment", entity_id=c.id,
            event="created", actor_type="togi", actor_ref=ACTOR, occurred_at=c.createdAt,
            payload={**{k: _s(v) if k.endswith("Id") else v for k, v in values.items()},
                     "due": (c.deadlines or {}).get("explicit_deadline"), **self.addressing(c)},
        )
        # An unprompted promise is acknowledged at creation (worked example 6).
        if c.outputClass == OutputClass.user_commitment and values["requestedBySelf"]:
            self._event(c, "acknowledged", c.createdAt)
        if c.acceptedAt:
            self._event(c, "accepted", c.acceptedAt)
        if c.status == CommitmentStatus.completed and c.completedAt:
            self.close(c)

    def close(self, c: Commitment) -> None:
        """Done, and clear every waiting-on pointing at it (spec: closing a commitment
        clears any waiting-on pointing at it). A fan-out child is the exception: the
        requester's held commitment stays blocked while any addressee is still open
        (worked example 4), and whichever child closes last clears it."""
        self._event(c, "done", c.completedAt)
        targets = [c.id]
        if self._is_fan_out_child(c):
            siblings = self.db.query(Commitment.id, Commitment.status).filter(
                Commitment.userId == self.user.id, Commitment.sourceId == c.sourceId,
                Commitment.outputClass == OutputClass.counterparty_commitment, Commitment.id != c.id,
            ).all()
            if any(s.status not in (CommitmentStatus.completed, CommitmentStatus.dismissed) for s in siblings):
                return
            targets += [s.id for s in siblings]
        waiting = self.db.query(Commitment.id).filter(
            Commitment.userId == self.user.id, Commitment.waitingOnCommitmentId.in_(targets),
        ).all()
        for (waiting_id,) in waiting:
            self._update(waiting_id, waitingOnCommitmentId=None)
            history.record_event(
                self.db, user_id=self.user.id, entity_type="commitment", entity_id=waiting_id,
                event="unblocked", actor_type="togi", actor_ref=ACTOR, occurred_at=c.completedAt,
                payload={"waitingOn": str(c.id)},
            )

    def _is_fan_out_child(self, c: Commitment) -> bool:
        """One addressee's commitment out of an ask To several people (created payload
        carries the `fanOut` verdict from addressing())."""
        if not c.sourceId:
            return False
        payload = self.db.query(ArchitectureHistory.payload).filter(
            ArchitectureHistory.entityType == "commitment", ArchitectureHistory.entityId == c.id,
            ArchitectureHistory.kind == "event", ArchitectureHistory.eventName == "created",
        ).scalar()
        return bool((payload or {}).get("fanOut"))

    def propose_waiting_on(self, woo: Commitment) -> bool:
        """The user asked someone for something: if exactly one open commitment the user
        holds in the same initiative predates the ask, propose that it waits on it.
        Spec: inferred from context, confirmed by the holder — this is the proposal only;
        ambiguous cases (0 or 2+ candidates) propose nothing."""
        row = self.db.query(
            Commitment.initiativeId, Commitment.requestedByPersonId, Commitment.status,
        ).filter(Commitment.id == woo.id).one()
        if row.initiativeId is None or row.requestedByPersonId != self.me.id or row.status == CommitmentStatus.completed:
            return False
        candidates = self.db.query(Commitment.id).filter(
            Commitment.userId == self.user.id,
            Commitment.outputClass == OutputClass.user_commitment,
            Commitment.initiativeId == row.initiativeId,
            Commitment.holderPersonId == self.me.id,
            Commitment.waitingOnCommitmentId.is_(None),
            Commitment.createdAt <= woo.createdAt,
            Commitment.status.notin_((CommitmentStatus.completed, CommitmentStatus.dismissed)),
        ).limit(2).all()
        if len(candidates) != 1:
            return False
        (blocked_id,) = candidates[0]
        self._update(blocked_id, waitingOnCommitmentId=woo.id)
        history.record_event(
            self.db, user_id=self.user.id, entity_type="commitment", entity_id=blocked_id,
            event="blocked", actor_type="togi", actor_ref=ACTOR, occurred_at=woo.createdAt,
            payload={"waitingOn": str(woo.id), "proposed": True},
        )
        return True

    def _update(self, commitment_id, **values) -> None:
        """Core UPDATE of architecture columns only: the ORM row is never mutated, so no
        flush from this session can write live columns or bump updatedAt."""
        self.db.execute(
            update(Commitment).where(Commitment.id == commitment_id)
            .values(**values, updatedAt=Commitment.updatedAt)
            .execution_options(synchronize_session=False)
        )

    def _event(self, c: Commitment, event: str, at: datetime | None) -> None:
        history.record_event(
            self.db, user_id=self.user.id, entity_type="commitment", entity_id=c.id,
            event=event, actor_type="togi", actor_ref=ACTOR, occurred_at=at,
        )


def _s(value) -> str | None:
    return str(value) if value is not None else None


def project_user(db: Session, user: User) -> dict:
    """Shadow entry point. Caller commits."""
    base = db.query(Commitment).populate_existing().filter(
        Commitment.userId == user.id, Commitment.outputClass.in_(PROJECTED_CLASSES),
    )
    new = base.filter(~_has_event("created")).order_by(Commitment.createdAt).limit(BATCH).all()
    accepted = base.filter(Commitment.acceptedAt.isnot(None), _has_event("created"), ~_has_event("accepted")).limit(BATCH).all()
    done = base.filter(
        Commitment.status == CommitmentStatus.completed, Commitment.completedAt.isnot(None),
        _has_event("created"), ~_has_event("done"),
    ).limit(BATCH).all()
    if not (new or accepted or done):
        return {"projected": 0, "accepted": 0, "done": 0, "linked": 0}

    p = _Projection(db, user)
    projected = sum(_isolated(db, c, lambda c: p.project(c) or True) for c in new)
    woos = [c for c in new if c.outputClass == OutputClass.counterparty_commitment]
    linked = sum(_isolated(db, c, p.propose_waiting_on) for c in woos)
    accepted_n = sum(_isolated(db, c, lambda c: p._event(c, "accepted", c.acceptedAt) or True) for c in accepted)
    done_n = sum(_isolated(db, c, lambda c: p.close(c) or True) for c in done)
    return {"projected": projected, "accepted": accepted_n, "done": done_n, "linked": linked}


def _isolated(db: Session, c: Commitment, step) -> bool:
    """One commitment per SAVEPOINT: a row that fails is logged and skipped, so it can
    never roll back — or permanently stall — the rest of the user's projection.
    Returns the step's truthiness on success, False on failure."""
    try:
        with db.begin_nested():
            result = step(c)
            db.flush()  # thread siblings resolve against earlier rows in this batch
        return bool(result)
    except Exception as exc:  # noqa: BLE001 — shadow: log and move on
        logger.warning("architecture_projection_failed", commitment_id=str(c.id), error=str(exc))
        return False

