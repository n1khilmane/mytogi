"""Person layer: organization membership, internal vs external, and seeding Person
fields (role title, team, reports-to, responsibilities) from the user's org chart and
one-time profile.

Facts from the org chart are written with actor "external"; a field a person has
ever corrected (History change by actor "person") is never overwritten by a sync.
Shadow-only: called from architecture jobs, never from the live pipeline.
"""
import re
from typing import Any

from sqlalchemy import and_, cast, exists
from sqlalchemy.dialects.postgresql import ARRAY, TEXT
from sqlalchemy.orm import Session

from app.models import (
    ArchitectureHistory,
    Organization,
    PersonEntity,
    User,
    UserOrgChart,
    UserResponsibilityProfile,
)
from app.services.architecture import history
from app.services.architecture.taxonomy import OTHER

# Shared consumer domains never identify a company: users on them get a solo org.
PERSONAL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "icloud.com", "me.com", "proton.me", "protonmail.com", "gmx.de", "web.de",
})

# Org-chart "dept" / title keywords → taxonomy.TEAMS. First match wins; order matters
# ("sales ops" before "sales").
_TEAM_KEYWORDS = (
    ("Sales Ops", ("sales ops", "sales operations", "revops", "revenue operations")),
    ("Sales", ("sales", "account exec", "tse", "technical sales", "business development")),
    ("Marketing", ("marketing", "demand gen", "communications")),
    ("Management", ("ceo", "cto", "cro", "coo", "founder", "managing director", "management")),
    ("Product", ("product", "r&d", "engineering", "research")),
    ("Finance", ("finance", "accounting", "controller")),
    ("Production", ("production", "manufacturing", "supply chain", "logistics", "operations")),
)
_TEAM_PATTERNS = tuple(
    (team, re.compile(r"\b(" + "|".join(re.escape(k) for k in keywords) + r")\b"))
    for team, keywords in _TEAM_KEYWORDS
)


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def email_domain(email: str | None) -> str:
    email = normalize_email(email)
    return email.split("@", 1)[1] if "@" in email else ""


def normalize_team(dept: str | None, title: str | None = None) -> str | None:
    """Map a free-text department (falling back to title) onto a fixed team.
    None when nothing is known; Other when there is text but no team fits."""
    texts = [t.strip().lower() for t in (dept, title) if t and t.strip()]
    for text in texts:
        for team, pattern in _TEAM_PATTERNS:
            if pattern.search(text):
                return team
    return OTHER if texts else None


def resolve_organization(db: Session, user: User) -> Organization:
    """The user's organization: existing link, else an org sharing one of the user's
    company domains, else a new one. Personal-domain users get a solo org."""
    if user.organizationId:
        org = db.get(Organization, user.organizationId)
        if org is not None:
            return org
    domains = [d.lower() for d in (user.organizationDomains or []) if d] or [email_domain(user.email)]
    domains = [d for d in domains if d and d not in PERSONAL_DOMAINS]
    org = None
    if domains:
        org = (
            db.query(Organization)
            .filter(Organization.domains.op("?|")(cast(domains, ARRAY(TEXT))))
            .order_by(Organization.createdAt)
            .first()
        )
    if org is None:
        org = Organization(name=domains[0] if domains else (user.name or user.email), domains=domains)
        db.add(org)
        db.flush()
    user.organizationId = org.id
    return org


def is_internal(email: str | None, org: Organization | None, person: PersonEntity | None = None) -> bool | None:
    """Domain allowlist decides; the Person record overrides. None = can't tell."""
    if person is not None and person.isInternal is not None:
        return person.isInternal
    email = normalize_email(email)
    if not email or org is None:
        return None
    if email in {normalize_email(e) for e in (org.internalEmails or [])}:
        return True
    return email_domain(email) in {d.lower() for d in (org.domains or [])}


def get_or_create_person(
    db: Session, user: User, email: str, name: str | None = None, org: Organization | None = None,
) -> PersonEntity:
    """Upsert on (userId, canonicalEmail). Never touches `identities`, which the live
    completion gate reads."""
    email = normalize_email(email)
    person = db.query(PersonEntity).filter(
        PersonEntity.userId == user.id, PersonEntity.canonicalEmail == email,
    ).first()
    if person is None:
        person = PersonEntity(userId=user.id, canonicalEmail=email, displayName=name)
        db.add(person)
        db.flush()
        history.record_event(
            db, user_id=user.id, entity_type="person", entity_id=person.id,
            event="created", actor_type="togi", actor_ref="people_sync",
        )
    elif name and not person.displayName:
        person.displayName = name
    if person.isInternal is None and org is not None:
        _set(db, user, person, "isInternal", is_internal(email, org), actor_type="togi", actor_ref="domain_allowlist")
    return person


def _person_corrected(db: Session, person: PersonEntity, field: str) -> bool:
    """A person ever corrected this field. Corrections are authoritative: automated
    sources (org chart, allowlist) never overwrite them; only another person can."""
    return db.query(
        exists().where(and_(
            ArchitectureHistory.entityType == "person",
            ArchitectureHistory.entityId == person.id,
            ArchitectureHistory.kind == "change",
            ArchitectureHistory.field == field,
            ArchitectureHistory.actorType == "person",
        ))
    ).scalar()


def _set(
    db: Session, user: User, person: PersonEntity, field: str, value: Any, *, actor_type: str, actor_ref: str,
) -> bool:
    """Set a Person field with History. Skipped when unchanged, or when a person
    corrected it and this write is not itself from a person."""
    old = getattr(person, field)
    if value is None or old == value:
        return False
    if actor_type != "person" and _person_corrected(db, person, field):
        return False
    history.record_change(
        db, user_id=user.id, entity_type="person", entity_id=person.id, field=field,
        old=str(old) if field == "reportsToPersonId" and old else old,
        new=str(value) if field == "reportsToPersonId" else value,
        actor_type=actor_type, actor_ref=actor_ref,
    )
    setattr(person, field, value)
    return True


def sync_self(db: Session, user: User, org: Organization) -> PersonEntity:
    """The user's own Person: internal, responsibilities from the one-time profile."""
    me = get_or_create_person(db, user, user.email, user.displayName or user.name, org)
    _set(db, user, me, "isInternal", True, actor_type="togi", actor_ref="self")
    profile = db.query(UserResponsibilityProfile).filter(UserResponsibilityProfile.userId == user.id).first()
    if profile is not None:
        lines = [profile.roleDescription or ""] + [f"- {area}" for area in (profile.coreAreas or [])]
        text = "\n".join(line for line in lines if line).strip() or None
        # The profile is a source of facts, not a correction of a Togi guess: actor "external",
        # so it doesn't pollute the correction/training-pair signal or lock the field.
        if _set(db, user, me, "responsibilities", text, actor_type="external", actor_ref="profile"):
            me.responsibilitiesSource = "profile"
    return me


def sync_org_chart(db: Session, user: User, org: Organization) -> int:
    """Seed internal Persons from the uploaded org chart. Returns persons touched."""
    chart = db.query(UserOrgChart).filter(UserOrgChart.userId == user.id).first()
    if chart is None or not chart.members:
        return 0
    by_email: dict[str, PersonEntity] = {}
    for member in chart.members:
        email = normalize_email(member.get("email"))
        if not email:
            continue
        person = get_or_create_person(db, user, email, member.get("name"), org)
        _set(db, user, person, "isInternal", True, actor_type="external", actor_ref="org_chart")
        _set(db, user, person, "roleTitle", member.get("title"), actor_type="external", actor_ref="org_chart")
        _set(db, user, person, "team", normalize_team(member.get("dept"), member.get("title")),
             actor_type="external", actor_ref="org_chart")
        by_email[email] = person
    for member in chart.members:
        person = by_email.get(normalize_email(member.get("email")))
        manager = by_email.get(normalize_email(member.get("managerEmail")))
        if person is not None and manager is not None and manager is not person:
            _set(db, user, person, "reportsToPersonId", manager.id, actor_type="external", actor_ref="org_chart")
    return len(by_email)


def sync_people(db: Session, user: User) -> dict:
    """Shadow entry point: org membership, own Person, org-chart Persons. Caller commits."""
    org = resolve_organization(db, user)
    sync_self(db, user, org)
    touched = sync_org_chart(db, user, org)
    db.flush()
    return {"organizationId": str(org.id), "orgChartPersons": touched}
