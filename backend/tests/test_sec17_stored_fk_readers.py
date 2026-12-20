"""SEC-17: readers that follow a stored foreign key (draft.leadCommitmentId,
draft.dependencyIds, draft.contextId, commitment.primaryContextId, initiative.contextId,
evaluation.commitmentId) must scope the lookup by
the row owner, so a row that already holds another user's id leaks nothing (#102 review)."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app.models import CommitmentStatus, FollowupDraft, FollowupDraftStatus, OutputClass
from app.routes.counterparty_followup import _serialize
from app.services.followup import followup_service as fs
from tests.factories import auth_headers, make_commitment, make_context, make_user


def _two_users(db):
    a, b = make_user(db), make_user(db)
    db.commit()
    return a, b


def _draft(db, owner, **kw):
    d = FollowupDraft(userId=owner.id, status=FollowupDraftStatus.ready, **kw)
    db.add(d)
    db.flush()
    return d


def test_load_deps_ignores_other_users_commitments(db_session):
    a, b = _two_users(db_session)
    mine = make_commitment(db_session, a, output_class=OutputClass.counterparty_commitment)
    theirs = make_commitment(db_session, b, output_class=OutputClass.counterparty_commitment)
    draft = _draft(db_session, a, dependencyIds=[str(mine.id), str(theirs.id)])
    assert [d.id for d in fs.load_deps(db_session, draft)] == [mine.id]


def test_active_drafts_not_hidden_by_another_users_closed_lead(db_session):
    a, b = _two_users(db_session)
    closed_foreign = make_commitment(db_session, b, status=CommitmentStatus.completed,
                                     output_class=OutputClass.counterparty_commitment)
    draft = _draft(db_session, a, leadCommitmentId=closed_foreign.id)
    # Before the fix the outer join borrowed B's closed lead and hid A's draft.
    assert draft.id in [d.id for d in fs.active_drafts_query(db_session, a.id).all()]


def test_active_drafts_still_hidden_when_own_lead_closed(db_session):
    a, _ = _two_users(db_session)
    closed = make_commitment(db_session, a, status=CommitmentStatus.completed,
                             output_class=OutputClass.counterparty_commitment)
    draft = _draft(db_session, a, leadCommitmentId=closed.id)
    assert draft.id not in [d.id for d in fs.active_drafts_query(db_session, a.id).all()]


def test_serialize_does_not_read_foreign_lead(db_session):
    a, b = _two_users(db_session)
    foreign = make_commitment(db_session, b, output_class=OutputClass.counterparty_commitment,
                              nextFollowUpAt=datetime.now(timezone.utc) + timedelta(days=2))
    draft = _draft(db_session, a, leadCommitmentId=foreign.id)
    out = _serialize(db_session, draft)
    assert out["next_follow_up_at"] is None and out["lead_summary"] is None
    assert out["actor_name"] is None and out["prior_follow_up_count"] is None


def test_regenerate_ignores_foreign_context(client, db_session):
    a, b = _two_users(db_session)
    foreign_ctx = make_context(db_session, b)
    dep = make_commitment(db_session, a, output_class=OutputClass.counterparty_commitment)
    draft = _draft(db_session, a, contextId=foreign_ctx.id, dependencyIds=[str(dep.id)])
    db_session.commit()
    r = client.post(f"/api/counterparty-followup/drafts/{draft.id}/regenerate", headers=auth_headers(a))
    assert r.status_code == 400  # foreign context is not loaded -> "No open dependencies"


def test_ball_transfer_suggestion_does_not_use_foreign_context(client, db_session):
    a, b = _two_users(db_session)
    foreign_ctx = make_context(db_session, b, name="B-secret-deal")
    rec = make_commitment(db_session, a, output_class=OutputClass.counterparty_commitment,
                          context=foreign_ctx)
    db_session.commit()
    with patch("app.routes.counterparty_closure.kit_service.suggest_ball_transfer_commitment",
               return_value="x") as m:
        r = client.get(f"/api/counterparty-closure/{rec.id}/ball-transfer/suggestion", headers=auth_headers(a))
    assert r.status_code == 200, r.text
    assert m.call_args.kwargs["context_name"] is None
    assert m.call_args.kwargs["context_type"] is None


def test_ball_transfer_suggestion_uses_own_context(client, db_session):
    a, _ = _two_users(db_session)
    ctx = make_context(db_session, a, name="Mine")
    rec = make_commitment(db_session, a, output_class=OutputClass.counterparty_commitment,
                          context=ctx)
    db_session.commit()
    with patch("app.routes.counterparty_closure.kit_service.suggest_ball_transfer_commitment",
               return_value="x") as m:
        client.get(f"/api/counterparty-closure/{rec.id}/ball-transfer/suggestion", headers=auth_headers(a))
    assert m.call_args.kwargs["context_name"] == "Mine"


# Review #157: stored-FK readers in the architecture classifier/projector and the closure undo cascade.

def test_classifier_prompt_ignores_other_users_context(db_session):
    from app.services.architecture.classifier import build_prompt
    a, b = _two_users(db_session)
    foreign_ctx = make_context(db_session, b, name="B-SECRET-CONTEXT")
    c = make_commitment(db_session, a, context=foreign_ctx)  # A row holding B's context id
    assert "B-SECRET-CONTEXT" not in build_prompt(db_session, c)
    own_ctx = make_context(db_session, a, name="A-OWN-CONTEXT")
    c.primaryContextId = own_ctx.id
    assert "A-OWN-CONTEXT" in build_prompt(db_session, c)


def test_projector_does_not_create_initiative_from_other_users_context(db_session):
    from app.services.architecture.projector import _Projection
    a, b = _two_users(db_session)
    foreign_ctx = make_context(db_session, b, name="B-SECRET-CONTEXT")
    c = make_commitment(db_session, a, context=foreign_ctx)  # A row holding B's context id
    assert _Projection(db_session, a)._create_from_context(c, None) is None


def test_undo_cascade_never_reverts_other_users_commitment(db_session):
    from app.models import CounterpartyRecordEvaluation
    from app.services.detection.completion_service import undo_counterparty_cascade
    a, b = _two_users(db_session)
    theirs = make_commitment(db_session, b, status=CommitmentStatus.completed,
                             output_class=OutputClass.counterparty_commitment)
    db_session.add(CounterpartyRecordEvaluation(
        userId=a.id, commitmentId=theirs.id, triggeringMessageId="msg-1",
        evaluationDecision="close_fulfilled",
    ))
    db_session.flush()
    assert undo_counterparty_cascade(db_session, user_id=a.id, triggering_message_id="msg-1") == 0
    db_session.refresh(theirs)
    assert theirs.status == CommitmentStatus.completed
