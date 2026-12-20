"""Per-user waiting-on default due offset resolution.

effective_default_due_days convention: NULL=unset→7, 0/negative=off→None, N>0→N.
"""
from types import SimpleNamespace as N

from app.routes.tasks import effective_default_due_days


def test_unset_defaults_to_7():
    assert effective_default_due_days(N(waitingOnDefaultDueDays=None)) == 7


def test_missing_attr_defaults_to_7():
    assert effective_default_due_days(N()) == 7


def test_zero_is_off():
    assert effective_default_due_days(N(waitingOnDefaultDueDays=0)) is None


def test_negative_is_off():
    assert effective_default_due_days(N(waitingOnDefaultDueDays=-5)) is None


def test_positive_passthrough():
    assert effective_default_due_days(N(waitingOnDefaultDueDays=14)) == 14
    assert effective_default_due_days(N(waitingOnDefaultDueDays=1)) == 1
