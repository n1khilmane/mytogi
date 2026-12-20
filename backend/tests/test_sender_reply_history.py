"""Tests for the Sent-folder backfill service that populates SenderReplyHistory.

The Gmail API call layer is mocked. We assert that domain extraction is correct
and that upserts deduplicate within a single backfill pass.
"""
import uuid

from app.services.gmail.sent_history import (
    _extract_domains,
    record_outbound,
)


class TestExtractDomains:
    def test_simple_to(self):
        assert _extract_domains("alice@example.com") == ["example.com"]

    def test_to_with_display_name(self):
        assert _extract_domains("Alice <alice@example.com>") == ["example.com"]

    def test_multiple_recipients(self):
        out = _extract_domains("a@x.com, b@y.com, c@x.com")
        assert out == ["x.com", "y.com", "x.com"]

    def test_empty_input(self):
        assert _extract_domains("") == []
        assert _extract_domains(None or "") == []

    def test_lowercases(self):
        assert _extract_domains("Alice@Example.Com") == ["example.com"]

    def test_skips_non_email_garbage(self):
        assert _extract_domains("totally not an email") == []


class TestRecordOutbound:
    def _make_db(self):
        """Build a minimal mock db that supports the upsert path we use."""

        class _Q:
            def __init__(self, _db):
                self._db = _db
                self._filters = []

            def filter(self, *args, **kwargs):
                # Inspect the filter expressions to find userId+senderDomain.
                # We don't introspect — instead we cooperate with the test by
                # using kwargs from the chain to look up the key.
                self._filters.append((args, kwargs))
                return self

            def first(self):
                # Pull the last-added domain from filter args by string-matching
                # against rows. Simpler: keep a side-channel.
                key = self._db._next_lookup
                return self._db._rows.get(key)

        class _DB:
            def __init__(self):
                self._rows = {}
                self._added = []
                self._next_lookup = None

            def query(self, _model):
                return _Q(self)

            def add(self, obj):
                self._added.append(obj)
                key = (obj.userId, obj.senderDomain)
                self._rows[key] = obj

            def flush(self):
                pass

        return _DB()

    def test_record_outbound_inserts_new_row(self, monkeypatch):
        """An unseen domain results in a new SenderReplyHistory row."""
        user_id = uuid.uuid4()

        # Use a simple in-memory store. Patch the SenderReplyHistory query path
        # by giving the db.query a lambda that returns rows from a dict keyed
        # by (user_id, domain).
        store = {}

        class FakeQuery:
            def __init__(self, model_name):
                self._uid = None
                self._domain = None

            def filter(self, *exprs):
                for expr in exprs:
                    s = str(expr)
                    if "senderDomain" in s:
                        self._domain = s.split("==")[-1].strip().strip("'\"")
                    elif "userId" in s:
                        self._uid = s.split("==")[-1].strip().strip("'\"")
                return self

            def first(self):
                # Return whatever the last `record_outbound` already inserted.
                for k, v in store.items():
                    if k[1] == self._domain:
                        return v
                return None

        class FakeDB:
            def __init__(self):
                self.added = []

            def query(self, model):
                return FakeQuery(model)

            def add(self, obj):
                key = (obj.userId, obj.senderDomain)
                store[key] = obj
                self.added.append(obj)

            def flush(self):
                pass

        db = FakeDB()
        touched = record_outbound(db, user_id, ["acme.com", "vector.com"])
        assert touched == 2
        assert len(db.added) == 2
        domains = sorted(o.senderDomain for o in db.added)
        assert domains == ["acme.com", "vector.com"]
        for obj in db.added:
            assert obj.replyCount == 1

    def test_record_outbound_dedupes_within_call(self):
        """A repeated domain in the same call only writes one row."""
        user_id = uuid.uuid4()

        added = []

        class FakeDB:
            def query(self, model):
                class Q:
                    def filter(self, *a, **kw): return self
                    def first(self_inner):
                        # Already inserted? Return it so the second pass takes the
                        # "increment replyCount" path.
                        return added[0] if added else None
                return Q()

            def add(self, obj):
                added.append(obj)

            def flush(self):
                pass

        db = FakeDB()
        touched = record_outbound(db, user_id, ["acme.com", "ACME.com", "acme.com"])
        # The function dedupes domains in-memory before the per-domain branch —
        # so only one row added regardless of incoming case/repetition.
        assert touched == 1
        assert len(added) == 1
        assert added[0].senderDomain == "acme.com"


def test_v22_flag_default_on():
    """v2.2 detection fixes default on — Rules 1h/1i and Gate 2 identity active in prod."""
    from app.config import settings
    assert settings.ENABLE_DETECTION_V22_FIXES is True
