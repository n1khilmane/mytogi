"""Awaiting view — soft "estimated" due date for dateless waiting-on rows.

Verifies the two reused building blocks the tasks-list hydration composes:
  resolve_cadence(deal, no overrides) → CADENCE_DEFAULT_DEAL (3), and
  add_business_days skips weekends. (The inline hydration wiring is exercised manually /
  via the route; these guard the contract that a deal WOO defaults to +3 business days.)
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock

from app.config import settings
from app.services.detection.inferred_dates import add_business_days
from app.services.intelligence.cadence_resolver import resolve_cadence


def test_deal_cadence_default_is_three():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None  # no overrides
    res = resolve_cadence(db, user_id=uuid.uuid4(), context=None, context_type="deal")
    assert settings.CADENCE_DEFAULT_DEAL == 3
    assert res.cadence_days == 3
    assert res.source == "T2_system_default"


def test_other_type_defaults():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    uid = uuid.uuid4()
    assert resolve_cadence(db, user_id=uid, context=None, context_type="project").cadence_days == settings.CADENCE_DEFAULT_PROJECT
    assert resolve_cadence(db, user_id=uid, context=None, context_type="program").cadence_days == settings.CADENCE_DEFAULT_PROGRAM


def test_inferred_date_skips_weekend():
    # Fri 2026-07-17 + 3 business days → Mon/Tue/Wed = 2026-07-22.
    created = datetime(2026, 7, 17, 15, 0, tzinfo=timezone.utc)
    due = add_business_days(created, settings.CADENCE_DEFAULT_DEAL)
    assert (due.year, due.month, due.day) == (2026, 7, 22)
