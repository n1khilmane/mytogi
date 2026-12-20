"""Lazy counterparty title/role inference (Spec 5 — for Follow-up tone progression).

Classifies a counterparty into a coarse role (executive / decision_maker / influencer /
end_user / unknown) from the thread + identity signals, so the follow-up tone progression
can detect senior-leadership relationships. Inferred lazily on the counterparty's FIRST
follow-up and cached on `PersonEntity.roleClassification` / `roleConfidence`.
"""
from __future__ import annotations

import json
import re
import threading
from typing import Optional, Tuple

import structlog
from sqlalchemy.orm import Session

from app.models import PersonEntity
from app.services.ai.gemini import _generate, _repair_json
from app.services.detection.role_inference_prompts import (
    _PROMPT,
)

logger = structlog.get_logger()
VALID_ROLES = {"executive", "decision_maker", "influencer", "end_user", "unknown"}
_TIMEOUT_SECONDS = 5.0


def _call(prompt: str) -> Optional[str]:
    box: dict = {}

    def _runner():
        try:
            box["text"] = _generate(prompt).text
        except Exception as exc:  # noqa: BLE001
            box["error"] = exc

    t = threading.Thread(target=_runner, daemon=True)
    t.start()
    t.join(timeout=_TIMEOUT_SECONDS)
    if t.is_alive() or "error" in box:
        return None
    return box.get("text")


def _parse(text: str) -> Tuple[Optional[str], str]:
    if not text:
        return None, "low"
    t = re.sub(r"```(?:json)?|```", "", text).strip()
    for cand in (t, _repair_json(t)):
        try:
            data = json.loads(cand)
            role = str(data.get("role", "")).lower()
            conf = str(data.get("confidence", "low")).lower()
            if role in VALID_ROLES:
                return role, (conf if conf in ("high", "medium", "low") else "low")
        except (json.JSONDecodeError, TypeError):
            continue
    return None, "low"


def _lookup_person(db: Session, user_id, email: Optional[str]) -> Optional[PersonEntity]:
    if not email or "@" not in email:
        return None  # only resolve specific people, not bare domains
    return db.query(PersonEntity).filter(
        PersonEntity.userId == user_id,
        PersonEntity.canonicalEmail == email,
    ).first()


def ensure_role(
    db: Session, *, user_id, counterparty_email: Optional[str], display_name: Optional[str],
    thread_excerpt: str,
) -> Tuple[Optional[str], Optional[str]]:
    """Return (role, confidence). Uses the cached PersonEntity classification if present;
    otherwise infers once and caches it (when a PersonEntity row exists). Caller commits."""
    pe = _lookup_person(db, user_id, counterparty_email)
    if pe is not None and pe.roleClassification:
        return pe.roleClassification, (pe.roleConfidence or "medium")

    raw = _call(_PROMPT.format(
        name=display_name or "(unknown)",
        email=counterparty_email or "(unknown)",
        thread=(thread_excerpt or "(no thread)")[:3000],
    ))
    role, conf = _parse(raw or "")
    if role and pe is not None:
        pe.roleClassification = role
        pe.roleConfidence = conf
    return role, conf
