"""Project Architecture P1: taxonomy rules, new nullable columns, History write path.

The DB tests also pin the additive guarantee: a commitment/context created the way
today's pipeline creates them (no new fields) still persists, with every new field NULL.
"""
import pytest

from app.models import ArchitectureHistory, Initiative, PersonEntity
from app.services.architecture import history, taxonomy
from tests.factories import make_commitment, make_context


class TestTaxonomy:
    def test_every_domain_has_domain_wide_and_other(self):
        for domain in taxonomy.DOMAINS:
            subtypes = taxonomy.subtypes_for(domain)
            assert subtypes[-2:] == (taxonomy.DOMAIN_WIDE, taxonomy.OTHER)

    def test_validate(self):
        assert taxonomy.validate_classification(None, None, None, None) == []
        assert taxonomy.validate_classification("Opportunity Conversion", "Quoting and pricing", "Execution", "Run") == []
        assert taxonomy.validate_classification("Opportunity Conversion", "Domain-wide", "Design", "Run") == []
        assert taxonomy.validate_classification(taxonomy.OTHER, taxonomy.OTHER, None, None) == []
        assert taxonomy.validate_classification("Opportunity Conversion", "Co-marketing", None, None)
        assert taxonomy.validate_classification(None, "Quoting and pricing", None, None)
        assert taxonomy.validate_classification(None, None, "Tactical", "Ship")

    def test_region(self):
        assert taxonomy.region_for("Germany") == "EU"
        assert taxonomy.region_for("US") == "US"
        assert taxonomy.region_for("China") == "China"
        assert taxonomy.region_for("Switzerland") == taxonomy.OTHER
        assert taxonomy.region_for(None, "project") == "Global"
        assert taxonomy.region_for(None, "relationship") is None


class TestPersistence:
    def test_existing_pipeline_rows_unaffected(self, db_session, test_user):
        ctx = make_context(db_session, test_user)
        c = make_commitment(db_session, test_user, context=ctx)
        db_session.refresh(c)
        db_session.refresh(ctx)
        assert c.initiativeId is None and c.domain is None and c.holderPersonId is None

    def test_new_fields_round_trip(self, db_session, test_user):
        jordan = PersonEntity(userId=test_user.id, canonicalEmail="jordan@lumen.test", team="Management", isInternal=True)
        steffen = PersonEntity(userId=test_user.id, canonicalEmail="steffen@lumen.test", team="Finance", isInternal=True)
        db_session.add_all([jordan, steffen])
        db_session.flush()
        steffen.reportsToPersonId = jordan.id
        deal_ctx = make_context(db_session, test_user, name="OptiSupply")
        initiative = Initiative(
            userId=test_user.id, name="OptiSupply", initiativeType="relationship",
            ownerPersonId=jordan.id, productLine="Photon Counter", country="US",
            aliases=["OptiSupply OEM"], relCompany="OptiSupply", contextId=deal_ctx.id,
        )
        db_session.add(initiative)
        db_session.flush()
        ask = make_commitment(
            db_session, test_user, initiativeId=initiative.id, holderPersonId=jordan.id,
            requestedBySelf=False, domain="Channel and Partnerships",
            domainSubtype="Agreements and terms", layer="Execution", mode="Decide",
        )
        dep = make_commitment(
            db_session, test_user, initiativeId=initiative.id, holderPersonId=steffen.id,
            owedToPersonId=jordan.id, requestedByPersonId=jordan.id,
        )
        ask.waitingOnCommitmentId = dep.id
        db_session.flush()
        db_session.expire_all()
        assert ask.initiative.name == "OptiSupply"
        assert ask.initiative.context.name == "OptiSupply" and ask.initiative.owner.team == "Management"
        assert ask.waitingOnCommitmentId == dep.id
        assert ask.primaryContextId is None  # initiative never touches primaryContextId
        assert steffen.reportsToPersonId == jordan.id


class TestHistory:
    def test_change_noop_writes_nothing(self, db_session, test_user):
        c = make_commitment(db_session, test_user)
        assert history.record_change(
            db_session, user_id=test_user.id, entity_type="commitment", entity_id=c.id,
            field="mode", old="Run", new="Run", actor_type="togi",
        ) is None

    def test_correction_is_recorded_with_actor(self, db_session, test_user):
        c = make_commitment(db_session, test_user)
        history.record_change(
            db_session, user_id=test_user.id, entity_type="commitment", entity_id=c.id,
            field="mode", old="Run", new="Decide", actor_type="person", actor_ref="jordan@lumen.test",
        )
        db_session.flush()
        row = db_session.query(ArchitectureHistory).filter_by(entityId=c.id).one()
        assert (row.kind, row.field, row.oldValue, row.newValue, row.actorType) == ("change", "mode", "Run", "Decide", "person")

    def test_rejects_unknown_values(self, db_session, test_user):
        c = make_commitment(db_session, test_user)
        with pytest.raises(ValueError):
            history.record_event(db_session, user_id=test_user.id, entity_type="commitment",
                                 entity_id=c.id, event="completed", actor_type="togi")
        with pytest.raises(ValueError):
            history.record_event(db_session, user_id=test_user.id, entity_type="deal",
                                 entity_id=c.id, event="done", actor_type="togi")
