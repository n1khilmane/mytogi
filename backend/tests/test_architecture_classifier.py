"""Project Architecture P6: classifier parsing, validation, shadow writes, eval harness.
The model is always faked — nothing here calls Gemini."""
import json
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.models import ArchitectureHistory, ContextType, Initiative, ModelInvocation
from app.services.ai.invocation_capture import GenerateResult
from app.services.architecture import classifier
from app.services.architecture.classifier_prompts import PROMPT
from app.services.architecture.projector import project_user
from tests.factories import make_commitment, make_context, make_task, make_user
from tests.run_architecture_classifier_eval import load_cases, score

T0 = datetime(2026, 10, 5, 9, tzinfo=timezone.utc)

GOOD = {
    "domain": "Opportunity Conversion", "subtype": "Quoting and pricing", "layer": "Execution",
    "mode": "Run", "initiative_type": "relationship", "initiative_name": "Fram Lab · second setup",
    "other_reasons": {}, "confidence": "high",
}


def _reply(text: str) -> GenerateResult:
    """What call_gemini returns on success; the model is never called in tests."""
    return GenerateResult(text=text, latency_ms=1, model_name="fake")


@pytest.fixture
def classifier_on():
    with patch.object(classifier.settings, "ARCHITECTURE_CLASSIFIER_ENABLED", True):
        yield


class TestParse:
    def test_valid(self):
        c = classifier.parse("```json\n" + json.dumps(GOOD) + "\n```")
        assert (c.domain, c.subtype, c.layer, c.mode, c.initiative_type) == (
            "Opportunity Conversion", "Quoting and pricing", "Execution", "Run", "relationship")

    def test_invalid_values_become_null_never_coerced(self):
        c = classifier.parse(json.dumps({**GOOD, "subtype": "Co-marketing", "layer": "Tactical", "mode": "run"}))
        assert c.domain == "Opportunity Conversion"
        assert (c.subtype, c.layer, c.mode) == (None, None, None)

    def test_garbage(self):
        assert classifier.parse("") is None
        assert classifier.parse("not json") is None

    def test_every_eval_case_renders(self):
        for case in load_cases(include_candidates=True):
            assert case["expected"]["subtype"] in PROMPT.format(**case["input"])


class TestClassifyUser:
    def _projected(self, db):
        user = make_user(db, email="jenna@lumen.test", org_domains=["lumen.test"])
        c = make_commitment(db, user, counterpartyEmailOrDomain="meier@fram-lab.de",
                            sourceSender="meier@fram-lab.de", createdAt=T0, updatedAt=T0)
        project_user(db, user)
        return user, c

    def test_off_by_default(self, db_session):
        user, _ = self._projected(db_session)
        with patch.object(classifier.settings, "ARCHITECTURE_CLASSIFIER_ENABLED", False):
            assert classifier.classify_user(db_session, user, call=lambda _: pytest.fail("called")) == {
                "skipped": "classifier_off"}

    def test_writes_fields_history_and_proposes_initiative(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        assert classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD))) == {"classified": 1, "unparsed": 0, "no_reply": 0}
        db_session.expire_all()
        assert (c.domain, c.domainSubtype, c.layer, c.mode) == ("Opportunity Conversion", "Quoting and pricing", "Execution", "Run")
        [invocation] = db_session.query(ModelInvocation).filter_by(commitmentId=c.id).all()  # spend is logged
        assert (invocation.callSite, invocation.promptVersion, invocation.success) == (classifier.CALL_SITE, classifier.PROMPT_VERSION, True)
        assert c.classifierVersion and c.classifiedAt
        assert c.updatedAt == T0  # live row untouched
        initiative = db_session.get(Initiative, c.initiativeId)
        assert (initiative.name, initiative.initiativeType) == ("Fram Lab · second setup", "relationship")
        changed = {r[0] for r in db_session.query(ArchitectureHistory.field).filter_by(entityId=c.id, kind="change")}
        assert changed == {"domain", "domainSubtype", "layer", "mode", "initiativeId"}
        # classified rows are not re-sent
        assert classifier.classify_user(db_session, user, call=lambda _: pytest.fail("called")) == {"classified": 0, "unparsed": 0, "no_reply": 0}

    def test_domain_becomes_the_task_area(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        task = make_task(db_session, user, commitment=c)
        db_session.commit()
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert task.category == "Opportunity Conversion"

    def test_user_set_area_wins_over_the_domain(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        task = make_task(db_session, user, commitment=c, category="People")
        db_session.commit()
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert task.category == "People"

    def test_domain_other_is_not_an_area(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        task = make_task(db_session, user, commitment=c)
        db_session.commit()
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps({**GOOD, "domain": "Other"})))
        db_session.expire_all()
        assert task.category is None

    def test_matches_existing_initiative_by_alias(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        existing = Initiative(userId=user.id, name="Fram Lab – TT Ultra", aliases=["fram lab · second setup"])
        db_session.add(existing)
        db_session.flush()
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert c.initiativeId == existing.id
        assert db_session.query(Initiative).filter_by(userId=user.id).count() == 1

    def test_context_initiative_kept_type_filled(self, db_session, classifier_on):
        user = make_user(db_session, email="jenna@lumen.test")
        ctx = make_context(db_session, user, name="Program X", type_=ContextType.program)
        c = make_commitment(db_session, user, context=ctx)
        project_user(db_session, user)
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps({**GOOD, "initiative_type": "project"})))
        db_session.expire_all()
        initiative = db_session.get(Initiative, c.initiativeId)
        assert (initiative.name, initiative.initiativeType) == ("Program X", "project")

    def test_no_reply_is_retried_next_run(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        assert classifier.classify_user(db_session, user, call=lambda _: None) == {"classified": 0, "unparsed": 0, "no_reply": 1}
        db_session.expire_all()
        assert c.classifiedAt is None and c.classifierVersion is None
        assert db_session.query(ModelInvocation).filter_by(commitmentId=c.id).one().success is False  # failure logged too
        assert classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))["classified"] == 1

    def test_unparsable_reply_is_not_retried_for_same_prompt_version(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        assert classifier.classify_user(db_session, user, call=lambda _: _reply("garbage"))["unparsed"] == 1
        db_session.expire_all()
        assert (c.classifiedAt, c.classifierVersion, c.updatedAt) == (None, classifier.UNPARSED, T0)
        assert classifier.classify_user(db_session, user, call=lambda _: pytest.fail("called"))["classified"] == 0

    def test_no_writes_while_model_calls_are_in_flight(self, db_session, classifier_on):
        user, c = self._projected(db_session)
        before = db_session.query(ArchitectureHistory).count()

        def call(_prompt):
            assert db_session.query(ArchitectureHistory).count() == before  # nothing written yet
            return _reply(json.dumps(GOOD))

        classifier.classify_user(db_session, user, call=call)
        assert db_session.query(ArchitectureHistory).count() > before


class TestEvalScoring:
    def test_precision_gate(self):
        exp = {"domain": "A", "subtype": "s", "layer": "L", "mode": "Run", "initiative_type": "project"}
        results = [(exp, dict(exp))] * 4 + [(exp, {**exp, "mode": "Build"})]
        report = score(results)
        assert report["domain"]["passes_gate"]
        assert report["mode"]["precision"] == {"Run": 1.0, "Build": 0.0}
        assert not report["mode"]["passes_gate"]


class TestPlaceholderInitiative:
    """The projector names the Initiative after a person-named auto-created context; the classifier's
    name replaces that placeholder, but never a real initiative."""

    def _on_context(self, db, *, name, auto_created):
        user = make_user(db, email="jenna@lumen.test", org_domains=["lumen.test"])
        ctx = make_context(db, user, name=name, autoCreated=auto_created)
        c = make_commitment(db, user, context=ctx, counterpartyName="Meier", counterpartyEmailOrDomain="meier@fram-lab.de",
                            sourceSender="meier@fram-lab.de", createdAt=T0, updatedAt=T0)
        project_user(db, user)
        db.expire_all()
        return user, c

    def test_person_placeholder_is_renamed_in_place(self, db_session, classifier_on):
        """No initiative of that name yet: the placeholder keeps its id and context link, gets the
        classified name (old name as alias) and type."""
        from app.models import Initiative

        user, c = self._on_context(db_session, name="Meier", auto_created=True)
        placeholder = db_session.get(Initiative, c.initiativeId)
        assert placeholder is not None and placeholder.name == "Meier"
        ctx_id = placeholder.contextId
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert c.initiativeId == placeholder.id
        assert (placeholder.name, placeholder.initiativeType, placeholder.contextId) == (GOOD["initiative_name"], "relationship", ctx_id)
        assert "Meier" in (placeholder.aliases or [])

    def test_placeholder_yields_to_an_existing_initiative(self, db_session, classifier_on):
        """The classified name already exists: the commitment moves there and that initiative takes
        over the context link, so the projector stops handing out the placeholder."""
        from app.models import Initiative

        user, c = self._on_context(db_session, name="Meier", auto_created=True)
        existing = Initiative(userId=user.id, name=GOOD["initiative_name"], initiativeType="relationship")
        db_session.add(existing)
        db_session.commit()
        placeholder = db_session.get(Initiative, c.initiativeId)
        ctx_id = placeholder.contextId
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert c.initiativeId == existing.id
        assert existing.contextId == ctx_id and placeholder.contextId is None

    def test_placeholder_without_a_classified_name_gets_its_type(self, db_session, classifier_on):
        from app.models import Initiative

        user, c = self._on_context(db_session, name="Meier", auto_created=True)
        placeholder = db_session.get(Initiative, c.initiativeId)
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps({**GOOD, "initiative_name": None})))
        db_session.expire_all()
        assert c.initiativeId == placeholder.id and placeholder.name == "Meier"
        assert placeholder.initiativeType == "relationship"

    def test_real_initiative_is_kept(self, db_session, classifier_on):
        from app.models import Initiative

        user, c = self._on_context(db_session, name="OptiCat launch", auto_created=False)
        before = c.initiativeId
        classifier.classify_user(db_session, user, call=lambda _: _reply(json.dumps(GOOD)))
        db_session.expire_all()
        assert c.initiativeId == before
        assert db_session.get(Initiative, before).name == "OptiCat launch"
