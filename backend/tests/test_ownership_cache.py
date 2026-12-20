"""Pure tests (no DB) for the per-card ownership payload, the user-correction override and
the project/owner fields on the display response."""
from types import SimpleNamespace

from app.services.detection.ownership_cache import (
    ownership_cache_key,
    ownership_for_commitment,
    ownership_tag_for_atomic,
    record_user_ownership_correction,
)
from app.services.intelligence.commitment_response import to_display_response
from tests.test_commitment_response import _make_commitment


def _ctx(ra):
    return SimpleNamespace(name="Acme deal", responsibilityAssessment=ra)


def _cp(email=None, name=None, thread="thread_x"):
    return SimpleNamespace(
        counterpartyEmailOrDomain=email, counterpartyName=name, sourceThreadId=thread, ownership=None,
    )


SLOT = {
    "project_label": "Roadmap", "project_owner": "Bob", "user_is_owner": False,
    "confidence": 0.8, "reasoning": "bob runs it", "evaluatedAt": "2026-09-01T00:00:00+00:00",
}


class TestOwnershipCache:
    def test_key_prefers_email_then_name_lowercased(self):
        assert ownership_cache_key(" Bob@Acme.com ", "Bob") == "bob@acme.com"
        assert ownership_cache_key(None, " Bob ") == "bob"
        assert ownership_cache_key("", "") is None

    def test_card_value_only_never_the_counterparty_slot(self):
        c = _cp("bob@acme.com")
        # Legacy row: not assessed — even though the counterparty has a slot and Gate A a verdict.
        assert ownership_for_commitment(c) is None
        c.ownership = dict(SLOT, source="detection")
        assert ownership_for_commitment(c) == dict(SLOT, source="detection")
        assert ownership_for_commitment(SimpleNamespace(ownership="junk")) is None
        assert ownership_for_commitment(SimpleNamespace()) is None

    def test_tag_for_atomic(self):
        assert ownership_tag_for_atomic(SimpleNamespace(user_is_owner=None, project_label=None)) is None
        a = SimpleNamespace(
            project_label="Roadmap", project_owner="Bob", user_is_owner=False, ownership_confidence=0.8,
            ownership_reasoning=None, ownership_source=None,
        )
        assert ownership_tag_for_atomic(a) == {
            "project_label": "Roadmap", "project_owner": "Bob", "user_is_owner": False,
            "confidence": 0.8, "reasoning": None, "source": "detection",
        }
        a.ownership_reasoning, a.ownership_source = "bob runs it", "llm"
        assert ownership_tag_for_atomic(a)["reasoning"] == "bob runs it"
        assert ownership_tag_for_atomic(a)["source"] == "llm"
        # A label with the owner unanswered still counts as assessed.
        assert ownership_tag_for_atomic(SimpleNamespace(user_is_owner=None, project_label="X"))["user_is_owner"] is None

    def test_correction_writes_card_and_thread_scoped_override_keeps_other_slots(self):
        ctx = _ctx({"decision": "user", "ownership": {"bob@acme.com": SLOT}})
        c = _cp("carol@acme.com", "Carol", thread="t-42")
        written = record_user_ownership_correction(
            ctx, c, project_label="Migration", project_owner="Carol", user_is_owner=False, reason="fix",
        )
        assert written["override"] == "user"
        assert written["confidence"] == 1.0
        assert written["thread_id"] == "t-42"
        assert c.ownership == written                         # the card carries the correction
        ra = ctx.responsibilityAssessment
        assert ra["decision"] == "user"                      # Gate A slot untouched
        assert ra["ownership"]["bob@acme.com"] == SLOT       # sibling slot untouched
        assert ra["ownership"]["carol@acme.com"]["project_label"] == "Migration"
        # No counterparty → nothing to key on, no write.
        assert record_user_ownership_correction(
            ctx, _cp(), project_label="x", project_owner="y", user_is_owner=None, reason="r",
        ) is None


class TestDisplayResponseOwnership:
    def test_fields_come_from_the_card(self):
        c = _make_commitment(
            counterpartyEmailOrDomain="bob@acme.com", counterpartyName="Bob",
            ownership=dict(SLOT, source="llm"),
        )
        # The counterparty's slot has moved on to another project — the card must not follow it.
        ctx = _ctx({"decision": "user", "ownership": {"bob@acme.com": dict(SLOT, project_label="Something newer")}})
        r = to_display_response(c, context=ctx)
        assert (r.contextName, r.projectLabel, r.projectOwner, r.userIsOwner, r.ownershipReasoning) == (
            "Acme deal", "Roadmap", "Bob", False, "bob runs it",
        )

    def test_legacy_row_is_not_assessed_even_with_a_slot(self):
        c = _make_commitment(counterpartyEmailOrDomain="bob@acme.com", counterpartyName="Bob")
        ctx = _ctx({"decision": "user", "ownership": {"bob@acme.com": SLOT}})
        r = to_display_response(c, context=ctx)
        assert r.contextName == "Acme deal"
        assert (r.projectLabel, r.projectOwner, r.userIsOwner, r.ownershipReasoning) == (None, None, None, None)

    def test_no_context_means_no_context_name(self):
        r = to_display_response(_make_commitment())
        assert r.contextName is None
        assert r.projectLabel is None
        assert r.projectOwner is None
        assert r.userIsOwner is None
