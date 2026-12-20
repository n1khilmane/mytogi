"""Shadow classifier: the five judgment fields (domain, subtype, layer, mode, initiative).

Runs only on commitments the projector has already projected, at most
ARCHITECTURE_CLASSIFIER_BATCH per user per run (it shares Gemini quota with live
detection). Every value is validated against taxonomy.py; anything invalid is stored
as NULL ("not yet classified"), never coerced. All four fields are stored — the
precision gate (Domain and Mode first) governs which analytics switch on, not storage.
Each write lands in History with actor "togi", so later corrections become training pairs.
"""
import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import and_, exists, func, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ArchitectureHistory, Commitment, CommitmentStatus, Context, Initiative, PersonEntity, Task, User
from app.services.ai.gemini import _generate, _repair_json
from app.services.ai.invocation_capture import GenerateResult, write_invocation_row
from app.services.architecture import history, taxonomy
from app.services.architecture.classifier_prompts import PROMPT, PROMPT_VERSION
from app.services.intelligence.commitment_response import is_placeholder_label
from app.utils import get_logger

logger = get_logger()
_TIMEOUT_SECONDS = 20.0
CALL_SITE = "architecture_classifier"  # model_invocations.callSite: spend visible next to live detection
FIELDS = ("domain", "domainSubtype", "layer", "mode")


@dataclass
class Classification:
    domain: str | None = None
    subtype: str | None = None
    layer: str | None = None
    mode: str | None = None
    initiative_type: str | None = None
    initiative_name: str | None = None
    other_reasons: dict = field(default_factory=dict)
    confidence: str = "low"

    def columns(self) -> dict:
        return {"domain": self.domain, "domainSubtype": self.subtype, "layer": self.layer, "mode": self.mode}


def call_gemini(prompt: str) -> GenerateResult | None:
    """Bounded call: a slow or failing model returns None and the row is retried next run.
    Returns the full GenerateResult so the call can be logged to model_invocations."""
    box: dict = {}

    def _runner():
        try:
            box["result"] = _generate(prompt)
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=_TIMEOUT_SECONDS)
    return None if t.is_alive() or "error" in box else box.get("result")


def parse(text: str | None) -> Classification | None:
    """JSON → validated Classification. Invalid values become None, never coerced."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?|```", "", text).strip()
    data = None
    for candidate in (cleaned, _repair_json(cleaned)):
        try:
            data = json.loads(candidate)
            break
        except (json.JSONDecodeError, TypeError):
            continue
    if not isinstance(data, dict):
        return None

    def pick(key, allowed):
        value = data.get(key)
        return value if isinstance(value, str) and value in allowed else None

    domains = tuple(taxonomy.DOMAINS) + (taxonomy.OTHER,)
    c = Classification(
        domain=pick("domain", domains),
        layer=pick("layer", taxonomy.LAYERS),
        mode=pick("mode", taxonomy.MODES),
        initiative_type=pick("initiative_type", taxonomy.INITIATIVE_TYPES),
        confidence=pick("confidence", ("high", "medium", "low")) or "low",
    )
    subtype = data.get("subtype")
    if c.domain and isinstance(subtype, str) and not taxonomy.validate_classification(c.domain, subtype, None, None):
        c.subtype = subtype
    name = data.get("initiative_name")
    c.initiative_name = name.strip()[:200] if isinstance(name, str) and name.strip() else None
    reasons = data.get("other_reasons")
    if isinstance(reasons, dict):
        c.other_reasons = {k: str(v)[:300] for k, v in reasons.items() if isinstance(k, str)}
    return c


def _person_line(person: PersonEntity | None) -> str:
    if person is None:
        return "(unknown)"
    bits = [person.displayName or person.canonicalEmail, f"<{person.canonicalEmail}>"]
    if person.team:
        bits.append(f"team {person.team}")
    if person.isInternal is False:
        bits.append("external")
    return " ".join(bits)


def build_prompt(db: Session, c: Commitment) -> str:
    holder = db.get(PersonEntity, c.holderPersonId) if c.holderPersonId else None
    owed_to = db.get(PersonEntity, c.owedToPersonId) if c.owedToPersonId else None
    # SEC-17: primaryContextId is a stored FK; only the commitment owner's context counts.
    context = db.query(Context).filter(
        Context.id == c.primaryContextId, Context.userId == c.userId,
    ).first() if c.primaryContextId else None
    recurring = 0
    if c.sourceSender and c.sourceRef:
        recurring = db.query(func.count(Commitment.id)).filter(
            Commitment.userId == c.userId, Commitment.sourceSender == c.sourceSender,
            Commitment.sourceRef == c.sourceRef, Commitment.id != c.id,
        ).scalar() or 0
    profile = "\n".join(p for p in (holder.roleTitle, holder.responsibilities) if p) if holder else ""
    return PROMPT.format(
        sender=c.sourceSender or "(unknown)",
        holder=_person_line(holder),
        owed_to=_person_line(owed_to) if owed_to else (c.owedToOrg or c.owedToTeam or "(unknown)"),
        holder_profile=profile.strip() or "(none)",
        subject=c.sourceRef or "(none)",
        title=c.title or c.description[:200],
        source_text=(c.sourceText or c.description or "")[:2000],
        context=f"{context.type.value}: {context.name}" if context else "(none)",
        recurring=f"yes, {recurring} earlier asks with the same subject" if recurring else "no",
    )


def _initiative_index(db: Session, user: User) -> dict[str, Initiative]:
    """Lower-cased name and every alias → initiative, loaded once per run."""
    index: dict[str, Initiative] = {}
    for initiative in db.query(Initiative).filter(Initiative.userId == user.id).all():
        for name in [initiative.name] + list(initiative.aliases or []):
            if isinstance(name, str):
                index.setdefault(name.lower(), initiative)
    return index


def _initiative_for(
    db: Session, user: User, c: Commitment, result: Classification, index: dict[str, Initiative],
) -> Initiative | None:
    """Identify → match on name / aliases → create. Exact (case-insensitive) matches only;
    fuzzier matching is a later optimisation, and a missed match is cheaper than a wrong merge."""
    if not result.initiative_name:
        return None
    found = index.get(result.initiative_name.lower())
    if found is not None:
        return found
    holder = db.get(PersonEntity, c.holderPersonId) if c.holderPersonId else None
    owner_id = c.holderPersonId if holder is not None and holder.isInternal else (
        c.requestedByPersonId or c.owedToPersonId
    )
    initiative = Initiative(
        userId=user.id, name=result.initiative_name, initiativeType=result.initiative_type,
        ownerPersonId=owner_id,
        status="proposed" if result.initiative_type == "project" else ("active" if result.initiative_type == "operation" else None),
    )
    db.add(initiative)
    db.flush()
    index[result.initiative_name.lower()] = initiative
    history.record_event(
        db, user_id=user.id, entity_type="initiative", entity_id=initiative.id, event="created",
        actor_type="togi", actor_ref=PROMPT_VERSION, payload={"from": "classifier", "commitmentId": str(c.id)},
    )
    return initiative


def _is_placeholder(db: Session, initiative: Initiative, c: Commitment) -> bool:
    """The projector names an Initiative after its context, and an auto-created context is named
    after the counterparty — a person, not a project. Only an Initiative still linked to such an
    auto-created context counts as a placeholder (same label rule as the display,
    `is_placeholder_label`); anything the user or the classifier named is kept."""
    ctx = db.query(Context).filter(
        Context.id == initiative.contextId, Context.userId == initiative.userId,
    ).first() if initiative.contextId else None  # SEC-17: stored FK, owner-scoped
    if ctx is None or not ctx.autoCreated:
        return False
    return not (initiative.name or "").strip() or is_placeholder_label(initiative.name, c, ctx)


def _write(db: Session, user: User, c: Commitment, result: Classification, index: dict[str, Initiative]) -> None:
    values = result.columns()
    values.update(
        classificationOtherReasons=result.other_reasons or None,
        classifiedAt=datetime.now(timezone.utc),
        classifierVersion=PROMPT_VERSION,
    )
    current = db.get(Initiative, c.initiativeId) if c.initiativeId else None
    placeholder = current is not None and _is_placeholder(db, current, c)
    if result.initiative_name and (current is None or placeholder):
        found = index.get(result.initiative_name.lower())
        if current is not None and found is None:
            # Rename the placeholder in place: it keeps the context link (so the projector keeps
            # handing this context's commitments to it), the deal id and the account.
            old = current.name
            current.name = result.initiative_name
            current.initiativeType = result.initiative_type or current.initiativeType
            if old and old.strip().lower() != result.initiative_name.lower():
                current.aliases = [*(current.aliases or []), old]
            index[result.initiative_name.lower()] = current
            history.record_change(db, user_id=user.id, entity_type="initiative", entity_id=current.id,
                                  field="name", old=old, new=current.name, actor_type="togi", actor_ref=PROMPT_VERSION)
        else:
            initiative = found or _initiative_for(db, user, c, result, index)
            if initiative is not None and initiative.id != c.initiativeId:
                if current is not None and initiative.contextId is None and current.contextId is not None:
                    # The real initiative takes over the context link; the placeholder is left
                    # unlinked so the projector never hands it out again.
                    initiative.contextId, current.contextId = current.contextId, None
                values["initiativeId"] = initiative.id
                history.record_change(db, user_id=user.id, entity_type="commitment", entity_id=c.id,
                                      field="initiativeId", old=str(c.initiativeId) if c.initiativeId else None,
                                      new=str(initiative.id), actor_type="togi", actor_ref=PROMPT_VERSION)
    elif result.initiative_type and current is not None and current.initiativeType is None:
        current.initiativeType = result.initiative_type
        history.record_change(db, user_id=user.id, entity_type="initiative", entity_id=current.id,
                              field="initiativeType", old=None, new=result.initiative_type,
                              actor_type="togi", actor_ref=PROMPT_VERSION)
    for name in FIELDS:
        history.record_change(db, user_id=user.id, entity_type="commitment", entity_id=c.id, field=name,
                              old=getattr(c, name), new=values[name], actor_type="togi", actor_ref=PROMPT_VERSION)
    # Same rule as the projector: architecture columns only, updatedAt untouched.
    db.execute(
        update(Commitment).where(Commitment.id == c.id)
        .values(**values, updatedAt=Commitment.updatedAt)
        .execution_options(synchronize_session=False)
    )
    # UI v4 "Areas": the domain is the task's area unless the user already set one. "Other"
    # is not an area. Live read path: Task.category → dashboard `area` (rows, groups, chips).
    if result.domain and result.domain != taxonomy.OTHER:
        db.execute(
            update(Task).where(Task.commitmentId == c.id, Task.category.is_(None))
            .values(category=result.domain, updatedAt=Task.updatedAt)
            .execution_options(synchronize_session=False)
        )


def _projected():
    """Only rows the projector has seen (their History "created" event exists)."""
    return exists().where(and_(
        ArchitectureHistory.entityType == "commitment", ArchitectureHistory.entityId == Commitment.id,
        ArchitectureHistory.kind == "event", ArchitectureHistory.eventName == "created",
    ))


UNPARSED = f"{PROMPT_VERSION}:unparsed"


def classify_user(db: Session, user: User, call: Callable[[str], GenerateResult | None] = call_gemini) -> dict:
    """Shadow entry point. Caller commits.

    Two phases so no row is touched while a model call is in flight: (1) read + call the
    model for every row, (2) write all results in one short burst. A reply that can't be
    parsed marks the row UNPARSED for this prompt version (no endless retries crowding the
    batch); no reply at all (timeout / quota) is transient and retried next run."""
    if not settings.ARCHITECTURE_CLASSIFIER_ENABLED:
        return {"skipped": "classifier_off"}
    rows = (
        db.query(Commitment)
        .populate_existing()  # architecture columns are written by Core UPDATE; never trust the identity map
        .filter(
            Commitment.userId == user.id,
            Commitment.classifiedAt.is_(None),
            Commitment.classifierVersion.is_distinct_from(UNPARSED),
            Commitment.status != CommitmentStatus.dismissed,
            _projected(),
        )
        .order_by(Commitment.createdAt.desc())
        .limit(settings.ARCHITECTURE_CLASSIFIER_BATCH)
        .all()
    )
    prompts = [(c, build_prompt(db, c)) for c in rows]
    replies = [(c, prompt, call(prompt)) for c, prompt in prompts]  # phase 1: no writes

    index = _initiative_index(db, user)
    classified = unparsed = no_reply = 0
    for c, prompt, reply in replies:  # phase 2: writes
        # One model_invocations row per call (savepointed; skipped under MOCK_GEMINI), so the
        # classifier's Gemini spend and failures are visible next to live detection's.
        write_invocation_row(
            db, user_id=user.id, call_site=CALL_SITE, prompt_version=PROMPT_VERSION, prompt_text=prompt,
            response_text=reply.text if reply else None, model_name=reply.model_name if reply else None,
            latency_ms=reply.latency_ms if reply else None,
            prompt_tokens=reply.prompt_tokens if reply else None,
            response_tokens=reply.response_tokens if reply else None,
            success=reply is not None, error_message=None if reply else "no reply (timeout or error)",
            commitment_id=c.id,
        )
        text = reply.text if reply else None
        if text is None:
            no_reply += 1
            continue
        result = parse(text)
        if result is None:
            unparsed += 1
            db.execute(
                update(Commitment).where(Commitment.id == c.id)
                .values(classifierVersion=UNPARSED, updatedAt=Commitment.updatedAt)
                .execution_options(synchronize_session=False)
            )
            continue
        _write(db, user, c, result, index)
        classified += 1
    db.flush()
    if unparsed or no_reply:
        logger.info("architecture_classifier_incomplete", user_id=str(user.id), unparsed=unparsed, no_reply=no_reply)
    return {"classified": classified, "unparsed": unparsed, "no_reply": no_reply}
