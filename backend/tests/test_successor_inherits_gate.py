"""Pure tests (no DB, no Gemini) for the counterparty `close_with_successor` spawn path.

Reproduces prod Oct 12 2026 (jordan.hale@, thread "Great news on our Technical Sales
Engineer role!"): the user's outbound ask was correctly hidden by Gate C (owner = Ayla),
yet two evaluator-spawned successors ("Clarify with Nina…", "coordinate the hotel
bookings for Abhinav" → Tina) came back `high` with `ownership=NULL`, so the sidebar
showed them, attributed the project to the user, and the dismiss dialog pre-filled
"Project" with the person-named Context. Also covers the loader that let the hidden row
back into evaluation in the first place.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

from app.models import Commitment, CommitmentEventLog
from app.models.enums import CommitmentDirection, CommitmentType, RelevanceTier
from app.services.detection import counterparty_evaluator as ev

AYLIN_VERDICT = {
    "source": "detection", "reasoning": "detection-emitted ownership tag", "confidence": 0.85,
    "project_label": "Abhinav Onboarding", "project_owner": "ayla.brennan@lumen-instruments.example",
    "user_is_owner": False,
}


def _predecessor(**kw):
    base = dict(
        id=uuid4(), primaryContextId=uuid4(), type=CommitmentType.dependency,
        direction=CommitmentDirection.received, explicitOrImplicit=None,
        description="Clarify the latest reasonable deadline for Abhinav's travel decision",
        sourceText="What's the latest reasonable deadline for this decision?",
        sourceType=None, sourceId="1a13081aaad0e2c6", estimatedMinutes=15,
        sourceRef="Re: Great news on our Technical Sales Engineer role!",
        sourceThreadId="1a0e8ebeb0be5d23", sourceSender="Jordan Hale <jordan.hale@lumen-instruments.example>",
        dealId=None, counterpartyName="Ayla Brennan",
        counterpartyEmailOrDomain="ayla.brennan@lumen-instruments.example", counterpartyKind=None,
        lineageChainId=None, lineageGeneration=0,
        relevanceTier=RelevanceTier.low_relevance.value, suppressedByGate="ownership",
        ownership=dict(AYLIN_VERDICT),
        confidence={"actor": "high", "action": "high", "temporal": "medium", "composite": "medium"},
        flags=[], detectionReasoning="Jordan asked Ayla for the deadline.",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _spawn(predecessor, actor="Ayla Brennan", action="Clarify with Nina when she needs the travel info."):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = []  # no dedup hit
    new_id = ev._spawn_successor_record(
        db, user_id=uuid4(), predecessor=predecessor,
        successor={"actor": actor, "action": action, "due_date": None},
        triggering_event_id=uuid4(), triggering_thread_id="1a0e8ebeb0be5d23",
        triggering_source_id="1a130f05a795b1d4",
    )
    rows = [c.args[0] for c in db.add.call_args_list if isinstance(c.args[0], Commitment)]
    assert new_id is not None and len(rows) == 1
    assert any(isinstance(c.args[0], CommitmentEventLog) for c in db.add.call_args_list)
    return rows[0]


class TestSuccessorInheritsVerdict:
    def test_hidden_predecessor_spawns_hidden_successor_with_same_verdict(self):
        row = _spawn(_predecessor())
        assert row.relevanceTier == RelevanceTier.low_relevance.value
        assert row.suppressedByGate == "ownership"
        assert row.ownership == AYLIN_VERDICT and row.ownership is not AYLIN_VERDICT
        assert row.confidence["actor"] == "high" and row.flags == []
        assert row.detectionReasoning == "Jordan asked Ayla for the deadline."

    def test_two_generations_stay_hidden(self):
        """Prod chain: the gen-1 successor was itself the predecessor of the visible card."""
        gen1 = _spawn(_predecessor())
        gen2 = _spawn(gen1, actor="Tina", action="coordinate the hotel bookings for Abhinav")
        assert gen2.suppressedByGate == "ownership" and gen2.relevanceTier == RelevanceTier.low_relevance.value
        assert gen2.ownership["project_owner"] == AYLIN_VERDICT["project_owner"]
        assert gen2.ownership["user_is_owner"] is False

    def test_visible_predecessor_spawns_high_with_verdict_copied(self):
        pred = _predecessor(relevanceTier=RelevanceTier.high.value, suppressedByGate=None,
                            ownership={**AYLIN_VERDICT, "user_is_owner": True, "project_owner": "Jordan Hale"})
        row = _spawn(pred)
        assert row.relevanceTier == RelevanceTier.high.value and row.suppressedByGate is None
        assert row.ownership["user_is_owner"] is True

    def test_unassessed_predecessor_stays_unassessed(self):
        row = _spawn(_predecessor(suppressedByGate=None, relevanceTier=RelevanceTier.high.value,
                                  ownership=None, confidence=None, flags=None))
        assert row.ownership is None and row.confidence is None and row.flags is None
        assert row.relevanceTier == RelevanceTier.high.value


class TestSuccessorCounterpartyEmail:
    def test_same_person_keeps_address(self):
        p = _predecessor()
        for actor in ("Ayla Brennan", "ayla brennan", "Ayla", "Ayla U.",
                      "ayla.brennan@lumen-instruments.example"):
            assert ev._successor_counterparty_email(p, actor) == p.counterpartyEmailOrDomain, actor

    def test_handoff_to_another_person_keeps_domain_only(self):
        row = _spawn(_predecessor(), actor="Tina", action="coordinate the hotel bookings for Abhinav")
        assert row.counterpartyName == "Tina"
        assert row.counterpartyEmailOrDomain == "lumen-instruments.example"

    def test_actor_given_as_address_is_used(self):
        assert ev._successor_counterparty_email(_predecessor(), "tina@lumen-instruments.example") == "tina@lumen-instruments.example"

    def test_domain_only_predecessor_and_unknown_name_keep_value(self):
        assert ev._successor_counterparty_email(_predecessor(counterpartyEmailOrDomain="acme.com"), "Bob") == "acme.com"
        assert ev._successor_counterparty_email(_predecessor(counterpartyName=None), "Bob") == "ayla.brennan@lumen-instruments.example"
        assert ev._successor_counterparty_email(_predecessor(counterpartyEmailOrDomain="__internal__"), "Bob") == "__internal__"


class TestThreadUnionExcludesOwnContext:
    def _filter_sql(self, context_id):
        db = MagicMock()
        q = db.query.return_value.filter.return_value.order_by.return_value.limit.return_value
        q.all.return_value = []
        ev._load_thread_extra_records(db, uuid4(), "t1", exclude_ids=set(), context_id=context_id)
        clause = db.query.return_value.filter.call_args.args[0]
        return str(clause)

    def test_own_context_rows_are_excluded(self):
        sql = self._filter_sql(uuid4())
        assert '"primaryContextId" IS NULL' in sql and '"primaryContextId" !=' in sql

    def test_legacy_call_without_context_id_is_unchanged(self):
        sql = self._filter_sql(None)
        assert "primaryContextId" not in sql

    def test_no_thread_short_circuits(self):
        db = MagicMock()
        assert ev._load_thread_extra_records(db, uuid4(), None, exclude_ids=set(), context_id=uuid4()) == []
        db.query.assert_not_called()
