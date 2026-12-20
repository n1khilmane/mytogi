"""Rollout 04 phase 2: dedup of listed Gmail / Calendar ids is ONE query.

Unit test uses a MagicMock session to assert query shape; the DB-backed test
(skips without the test Postgres) checks the helper against real rows.
"""
from unittest.mock import MagicMock

import pytest


def test_already_processed_ids_empty_list_skips_query():
    from app.services.gmail.gmail import _already_processed_ids

    db = MagicMock()
    assert _already_processed_ids(db, []) == set()
    db.query.assert_not_called()


def test_already_processed_ids_single_query():
    from app.services.gmail.gmail import _already_processed_ids

    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = [("m2",), ("m3",)]
    result = _already_processed_ids(db, ["m1", "m2", "m3"])

    assert result == {"m2", "m3"}
    assert db.query.call_count == 1
    assert db.query.return_value.filter.return_value.all.call_count == 1


@pytest.mark.usefixtures("db_session")
def test_already_processed_ids_against_db(db_session, test_user):
    from app.services.gmail.gmail import _already_processed_ids
    from tests.factories import make_email_processed

    make_email_processed(db_session, test_user, email_id="gm-1")
    make_email_processed(db_session, test_user, email_id="gm-2")
    db_session.commit()

    assert _already_processed_ids(db_session, ["gm-1", "gm-2", "gm-9"]) == {"gm-1", "gm-2"}
