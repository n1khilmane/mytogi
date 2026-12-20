"""Read model: architecture rows → derived facts → the three views, initiative status
and the manager view. Everything here is computed per request; nothing is stored.

Fan-out parents are synthesized, not stored: waiting-on rows whose History "created"
payload carries `fanOut` and that share a source message form one parent
("fanout:<messageId>"), held by the requester, with one child per addressee.
"""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import Session

from app.models import ArchitectureHistory, Commitment, CommitmentStatus, Initiative, PersonEntity, User
from app.services.architecture import derived
from app.services.architecture.derived import CommitmentFacts, PersonInfo
from app.services.architecture.people import normalize_email

WINDOW_DAYS = 90


def _projected():
    return exists().where(and_(
        ArchitectureHistory.entityType == "commitment", ArchitectureHistory.entityId == Commitment.id,
        ArchitectureHistory.kind == "event", ArchitectureHistory.eventName == "created",
    ))


def _parse_due(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        due = datetime.fromisoformat(value)
    except ValueError:
        return None
    if due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
        if len(value) <= 10:  # a bare date ("2026-10-15") means end of that day
            due = due.replace(hour=23, minute=59)
    return due


class ReadModel:
    def __init__(self, db: Session, user: User):
        self.db, self.user = db, user
        persons = db.query(PersonEntity).filter(PersonEntity.userId == user.id).all()
        self.persons = {str(p.id): p for p in persons}
        self.people = {
            pid: PersonInfo(p.displayName or p.canonicalEmail, team=p.team, is_internal=p.isInternal)
            for pid, p in self.persons.items()
        }
        me = next((p for p in persons if p.canonicalEmail == normalize_email(user.email)), None)
        self.me = str(me.id) if me else None
        self.rows: dict[str, Commitment] = {}
        self.facts: list[CommitmentFacts] = self._load()

    def _load(self) -> list[CommitmentFacts]:
        """Projected commitments that are still open, or created / completed within the
        window — older closed work never reaches a view, so it isn't loaded."""
        since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
        rows = (
            self.db.query(Commitment).populate_existing()
            .filter(
                Commitment.userId == self.user.id,
                _projected(),
                or_(
                    Commitment.status.notin_((CommitmentStatus.completed, CommitmentStatus.dismissed)),
                    Commitment.createdAt >= since,
                    Commitment.completedAt >= since,
                ),
            )
            .all()
        )
        if not rows:
            return []
        events = defaultdict(list)
        created_payload = {}
        for entity_id, name, at, payload in (
            self.db.query(ArchitectureHistory.entityId, ArchitectureHistory.eventName,
                          ArchitectureHistory.occurredAt, ArchitectureHistory.payload)
            .filter(ArchitectureHistory.userId == self.user.id, ArchitectureHistory.entityType == "commitment",
                    ArchitectureHistory.kind == "event", ArchitectureHistory.entityId.in_([c.id for c in rows]))
        ):
            events[str(entity_id)].append((name, at, payload))
            if name == "created":
                created_payload[str(entity_id)] = payload or {}
        facts = []
        fanouts: dict[str, list[CommitmentFacts]] = defaultdict(list)
        for c in rows:
            cid = str(c.id)
            self.rows[cid] = c
            payload = created_payload[cid]
            f = derived.facts_from_history(
                cid, str(c.holderPersonId) if c.holderPersonId else None, c.createdAt,
                _parse_due(payload.get("due")), events[cid],
                initiative=str(c.initiativeId) if c.initiativeId else None, mode=c.mode,
            )
            f.waiting_on = str(c.waitingOnCommitmentId) if c.waitingOnCommitmentId else None
            if payload.get("fanOut") and c.sourceId:
                f.parent = f"fanout:{c.sourceId}"
                fanouts[f.parent].append(f)
            facts.append(f)
        for parent_id, children in fanouts.items():
            requester = self.rows[children[0].id].requestedByPersonId
            dones = [ch.done_at for ch in children]
            facts.append(CommitmentFacts(
                id=parent_id, holder=str(requester) if requester else None,
                created_at=min(ch.created_at for ch in children), initiative=children[0].initiative,
                is_fanout_parent=True, done_at=max(dones) if all(dones) else None,
            ))
            child_ids = {ch.id for ch in children}
            for f in facts:  # whoever waits on one addressee waits on the whole fan-out
                if f.waiting_on in child_ids:
                    f.waiting_on = parent_id
        return facts

    # --- serialisation -------------------------------------------------------

    def person(self, pid: str | None) -> dict | None:
        p = self.persons.get(pid) if pid else None
        return {"id": pid, "name": p.displayName or p.canonicalEmail, "email": p.canonicalEmail} if p else None

    def commitment(self, f: CommitmentFacts, now: datetime) -> dict:
        c = self.rows.get(f.id)
        due = derived.effective_due(f, now)
        return {
            "id": f.id,
            "title": (c.title or c.description[:120]) if c else "Waiting on several people",
            "holder": self.person(f.holder),
            "owedTo": self.person(str(c.owedToPersonId)) if c and c.owedToPersonId else (
                {"name": c.owedToOrg or c.owedToTeam} if c and (c.owedToOrg or c.owedToTeam) else None),
            "due": due.isoformat() if due else None,
            "status": derived.status(f, now),
            "initiativeId": f.initiative,
            "mode": f.mode,
            "domain": c.domain if c else None,
            "isFanOut": f.is_fanout_parent,
        }

    def initiative(self, initiative: Initiative, now: datetime) -> dict:
        mine = [f for f in self.facts if f.initiative == str(initiative.id)]
        owner = str(initiative.ownerPersonId) if initiative.ownerPersonId else None
        status = derived.initiative_status(mine, owner, self.people, now) if owner else None
        live = [f for f in mine if not derived.is_closed(f, now) and not f.is_fanout_parent]
        return {
            "id": str(initiative.id),
            "name": initiative.name,
            "type": initiative.initiativeType,
            "owner": self.person(owner),
            "ownerConfirmed": initiative.ownerConfirmedAt is not None,
            "isNew": initiative.seenAt is None,
            "status": status.value if status else None,
            "statusText": status.render(self.people) if status else None,
            "open": len(live),
            "slipped": sum(1 for f in live if derived.status(f, now) == derived.SLIPPED),
            "waiting": sum(1 for f in live if derived.is_blocked(f, now)),
            "productLine": initiative.productLine,
            "country": initiative.country,
        }

    # --- views ---------------------------------------------------------------

    def my_commitments(self, now: datetime) -> list[dict]:
        return [self.commitment(f, now) for f in derived.my_commitments(self.facts, self.me, now)] if self.me else []

    def waiting_on_others(self, now: datetime) -> list[dict]:
        if not self.me:
            return []
        return [
            {
                "waitingOn": self.commitment(item.waiting_on, now),
                "unlocks": self.commitment(item.unlocks, now) if item.unlocks else None,
                "progress": {"done": item.done, "total": item.total,
                             "outstanding": [self.person(h) for h in item.outstanding]} if item.total else None,
            }
            for item in derived.waiting_on_others(self.facts, self.me, now)
        ]

    def decide_queue(self, now: datetime) -> list[dict]:
        if not self.me:
            return []
        return [
            {"decide": self.commitment(c, now), "waitingBehind": [self.commitment(w, now) for w in behind]}
            for c, behind in derived.decide_queue(self.facts, self.me, now)
        ]

    def my_initiatives(self, now: datetime) -> list[dict]:
        if not self.me:
            return []
        owned = self.db.query(Initiative).filter(
            Initiative.userId == self.user.id, Initiative.ownerPersonId == self.me,
        ).order_by(Initiative.createdAt.desc()).all()
        return [self.initiative(i, now) for i in owned]

    def initiative_detail(self, initiative: Initiative, now: datetime) -> dict:
        mine = [f for f in self.facts if f.initiative == str(initiative.id)]
        return {
            **self.initiative(initiative, now),
            "commitments": [self.commitment(f, now) for f in sorted(mine, key=lambda f: f.created_at)],
        }


def _self_person(db: Session, user: User) -> PersonEntity | None:
    return db.query(PersonEntity).filter(
        PersonEntity.userId == user.id, PersonEntity.canonicalEmail == normalize_email(user.email),
    ).first()


def _managers_of(db: Session, user: User) -> set[str]:
    """Emails up the user's OWN reports-to chain, per their own org chart."""
    me = _self_person(db, user)
    emails, seen = set(), set()
    while me is not None and me.reportsToPersonId and me.reportsToPersonId not in seen:
        seen.add(me.reportsToPersonId)
        me = db.get(PersonEntity, me.reportsToPersonId)
        if me is not None:
            emails.add(me.canonicalEmail)
    return emails


def reports_of(db: Session, manager: User) -> list[User]:
    """Users in the manager's organization who report to them, directly or not.

    Both sides must agree: the manager's org chart lists the report under them, AND the
    report's own org chart puts the manager in their reports-to chain. One user's
    self-declared chart (or a claimed org domain) alone never exposes another user's
    initiatives. An org-admin role is the follow-up for orgs without per-user charts."""
    if manager.organizationId is None:
        return []
    persons = db.query(PersonEntity).filter(PersonEntity.userId == manager.id).all()
    me = next((p for p in persons if p.canonicalEmail == normalize_email(manager.email)), None)
    if me is None:
        return []
    children = defaultdict(list)
    for p in persons:
        if p.reportsToPersonId:
            children[p.reportsToPersonId].append(p)
    emails, stack, seen = set(), [me.id], {me.id}
    while stack:
        for p in children[stack.pop()]:
            if p.id not in seen:
                seen.add(p.id)
                emails.add(p.canonicalEmail)
                stack.append(p.id)
    if not emails:
        return []
    candidates = db.query(User).filter(User.organizationId == manager.organizationId, User.email.in_(emails)).all()
    manager_email = normalize_email(manager.email)
    return [u for u in candidates if manager_email in _managers_of(db, u)]


def manager_view(db: Session, manager: User, now: datetime) -> list[dict]:
    """Every open initiative owned by anyone who reports to the manager, with the same
    derived status the owner sees."""
    out = []
    for report in reports_of(db, manager):
        model = ReadModel(db, report)
        for item in model.my_initiatives(now):
            if item["open"]:
                out.append({**item, "ownerUser": {"id": str(report.id), "name": report.name or report.email}})
    return out


def shadow_stats(db: Session, user: User) -> dict:
    """How far the shadow has got for this user — the numbers to look at before turning
    any view on: coverage, unresolved initiatives, unclassified, CC-only disagreements.
    Aggregated in SQL."""
    def count_commitments(*conditions) -> int:
        return db.query(func.count(Commitment.id)).filter(Commitment.userId == user.id, *conditions).scalar()

    def count_created(key: str) -> int:
        return db.query(func.count(ArchitectureHistory.id)).filter(
            ArchitectureHistory.userId == user.id, ArchitectureHistory.entityType == "commitment",
            ArchitectureHistory.kind == "event", ArchitectureHistory.eventName == "created",
            ArchitectureHistory.payload.has_key(key),
        ).scalar()

    return {
        "commitments": count_commitments(),
        "projected": count_commitments(_projected()),
        "withInitiative": count_commitments(_projected(), Commitment.initiativeId.isnot(None)),
        "classified": count_commitments(Commitment.classifiedAt.isnot(None)),
        "ccOnly": count_created("ccOnly"),
        "fanOutAddressees": count_created("fanOut"),
        "waitingOnProposed": count_commitments(Commitment.waitingOnCommitmentId.isnot(None)),
        "initiatives": db.query(func.count(Initiative.id)).filter(Initiative.userId == user.id).scalar(),
    }
