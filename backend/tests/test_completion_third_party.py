"""Completion by someone else in the thread (Oct 24 bug round, ticket 1).

Ch3 admits a same-thread sender who is neither the user nor a listed holder as a
`third_party` candidate (flag-gated, capped), the prompt gets the third-party block, routing
never auto-closes such a hit, the prompt listing / confirm carry `completed_by_other`, and the
WOO evaluator never auto-closes a delivery by someone who is not a listed holder.
"""
import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.config import settings
from app.models import ClosureChannel, CommitmentEventLog, CommitmentEventType, CommitmentStatus
from app.services.ai.invocation_capture import CaptureContext
from app.services.detection import completion_caller as cc
from app.services.detection import counterparty_evaluator as ev
from app.services.detection.completion_detector import (
    COMPLETION_DETECTION_PROMPT_VERSION,
    CompletionDetectionResult,
    completion_prompt_version,
    detect_completion,
)
from tests.factories import auth_headers, make_commitment, make_user

THREAD = "thr-ff-contest"


def _user_commitment(db, user, **kw):
    kw.setdefault("title", "Send Nikolay the revised quote")
    return make_commitment(
        db, user, counterpartyName="Nikolay",
        counterpartyEmailOrDomain="nikolay@partner.example", sourceThreadId=THREAD,
        acceptedAt=datetime.now(timezone.utc), **kw,
    )


def _scan(db, user, *, from_address, thread_id=THREAD, user_emails=None, body="Hi Nikolay, attached is the revised quote."):
    seen = {}

    async def fake_pool(candidates, **kw):
        seen["candidates"] = candidates
        seen["roles"] = kw.get("roles") or {}
        seen["identity"] = kw.get("user_identity")
        return []

    with patch.object(cc, "_run_classifier_pool", fake_pool):
        asyncio.run(cc.scan_inbound_for_completion(
            db, user_id=user.id, message_id="m-1", thread_id=thread_id, subject="Re: quote",
            from_address=from_address, to_address=user.email, body=body, prior_turn=None,
            capture=CaptureContext(db=db, user_id=user.id),
            org_domains=["lumen.test"], user_emails=user_emails or [user.email], user_name="Maya Patel",
        ))
    return seen


class TestAdmission:
    def test_flag_off_keeps_the_old_gate(self, db_session):
        user = make_user(db_session, email="maya@lumen.test")
        _user_commitment(db_session, user)
        db_session.commit()
        with patch.object(settings, "ENABLE_COMPLETION_THIRD_PARTY", False):
            seen = _scan(db_session, user, from_address="Lena <lena@lumen.test>")
        assert seen == {}  # no candidate → the pool is never called

    def test_same_thread_third_party_is_admitted_with_its_role(self, db_session):
        user = make_user(db_session, email="maya@lumen.test")
        c = _user_commitment(db_session, user)
        db_session.commit()
        with patch.object(settings, "ENABLE_COMPLETION_THIRD_PARTY", True):
            seen = _scan(db_session, user, from_address="Lena <lena@lumen.test>")
        assert [x[0].id for x in seen["candidates"]] == [c.id]
        assert seen["roles"][c.id] == "third_party"
        assert seen["identity"] == "Maya Patel <maya@lumen.test>"

    def test_counterparty_keeps_its_role(self, db_session):
        user = make_user(db_session, email="maya@lumen.test")
        c = _user_commitment(db_session, user)
        db_session.commit()
        with patch.object(settings, "ENABLE_COMPLETION_THIRD_PARTY", True):
            seen = _scan(db_session, user, from_address="nikolay@partner.example")
        assert seen["roles"][c.id] == "counterparty"

    def test_out_of_thread_user_alias_and_automated_senders_are_not_third_parties(self, db_session):
        user = make_user(db_session, email="maya@lumen.test")
        _user_commitment(db_session, user)
        db_session.commit()
        with patch.object(settings, "ENABLE_COMPLETION_THIRD_PARTY", True):
            assert _scan(db_session, user, from_address="lena@lumen.test", thread_id="other-thread") == {}
            assert _scan(db_session, user, from_address="m.patel@lumen.test",
                         user_emails=["maya@lumen.test", "m.patel@lumen.test"]) == {}
            assert _scan(db_session, user, from_address="noreply@calendar.example") == {}
            assert _scan(db_session, user, from_address="drive-shares-dm-noreply@google.com") == {}

    def test_cap_bounds_the_classifier_calls(self, db_session):
        user = make_user(db_session, email="maya@lumen.test")
        for i in range(7):
            _user_commitment(db_session, user, title=f"Deliverable {i}")
        db_session.commit()
        with patch.object(settings, "ENABLE_COMPLETION_THIRD_PARTY", True), \
             patch.object(settings, "COMPLETION_THIRD_PARTY_MAX_CANDIDATES", 5):
            seen = _scan(db_session, user, from_address="lena@lumen.test")
        assert len(seen["candidates"]) == 5


def _cand(*, role="third_party", match=0.95, coverage="full", cancel=0.0):
    commitment = MagicMock()
    commitment.id = "c1"
    commitment.userId = "u1"
    commitment.sourceThreadId = "t1"
    result = CompletionDetectionResult(match_confidence=match, coverage=coverage, reasoning="r",
                                       cancellation_confidence=cancel)
    return cc._Candidate(commitment=commitment, result=result, matched_recipient="lena@lumen.test",
                         sender_role=role, sender_relation="same_org_as_user")


@pytest.fixture
def routing(monkeypatch):
    monkeypatch.setattr(cc, "threshold_for", lambda commitment, *, level: 0.85 if level == "high" else 0.65)
    applied = MagicMock(return_value=(None, datetime(2026, 10, 25, tzinfo=timezone.utc)))
    monkeypatch.setattr(cc, "apply_completion", applied)
    return applied


class TestRouting:
    def test_third_party_never_auto_closes_only_prompts(self, routing, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
        db = MagicMock()
        decision, _ = cc._route_one(db, _cand(cancel=0.95), channel=ClosureChannel.inbound_implicit, artifact_id="m1", thread_id="t1")
        assert decision == "confirm_prompted"
        routing.assert_not_called()
        payload = db.add.call_args[0][0].payload
        assert payload["sender_role"] == "third_party" and payload["sender"] == "lena@lumen.test"
        assert payload["closure_reason"] == "completed_by_other" and payload["surfaced"] is True

    def test_counterparty_still_auto_closes(self, routing):
        db = MagicMock()
        decision, _ = cc._route_one(db, _cand(role="counterparty"), channel=ClosureChannel.inbound_implicit, artifact_id="m1", thread_id="t1")
        assert decision == "auto_closed"
        routing.assert_called_once()

    def test_below_threshold_third_party_logs_the_role(self, routing):
        db = MagicMock()
        decision, _ = cc._route_one(db, _cand(match=0.3, coverage="none"), channel=ClosureChannel.inbound_implicit, artifact_id="m1", thread_id="t1")
        assert decision == "below_threshold"
        payload = db.add.call_args[0][0].payload
        assert payload["sender_role"] == "third_party" and payload["surfaced"] is False


class TestPrompt:
    def test_block_and_version_only_for_third_parties(self, monkeypatch):
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_THIRD_PARTY", True)
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", False)
        seen = {}

        def fake_generate(prompt):
            seen["prompt"] = prompt
            r = MagicMock()
            r.text = json.dumps({"match_confidence": 0.9, "coverage": "full", "reasoning": "delivered"})
            r.model_name, r.latency_ms, r.prompt_tokens, r.response_tokens = "fake", 1, 1, 1
            return r

        with patch("app.services.detection.completion_detector._generate", fake_generate):
            base = dict(commitment_title="Send Nikolay the revised quote", commitment_description="d",
                        commitment_source_text=None, commitment_deadlines=None, commitment_counterparty_name="Nikolay",
                        commitment_counterparty_id="nikolay@partner.example", commitment_is_vague=False,
                        email_subject="Re", email_from="lena@lumen.test", email_to="maya@lumen.test",
                        email_body="attached is the revised quote", prior_turn=None, channel="inbound_implicit")
            asyncio.run(detect_completion(**base, sender_role="third_party", sender_relation="same_org_as_user",
                                          user_identity="Maya Patel <maya@lumen.test>"))
            assert "THIRD-PARTY SENDER" in seen["prompt"]
            assert "relation to the user: same_org_as_user" in seen["prompt"]
            assert "Maya Patel <maya@lumen.test>" in seen["prompt"]
            asyncio.run(detect_completion(**base))
            assert "THIRD-PARTY SENDER" not in seen["prompt"]
        assert completion_prompt_version(channel="inbound_implicit", sender_role="third_party") == COMPLETION_DETECTION_PROMPT_VERSION + "_thirdparty"
        assert completion_prompt_version(channel="inbound_implicit") == COMPLETION_DETECTION_PROMPT_VERSION
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", True)
        # a third-party call never carries the cancellation block; a counterparty call does
        assert completion_prompt_version(channel="inbound_implicit", sender_role="third_party") == COMPLETION_DETECTION_PROMPT_VERSION + "_thirdparty"
        assert completion_prompt_version(channel="inbound_implicit") == COMPLETION_DETECTION_PROMPT_VERSION + "_cancel"
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_CANCELLATION", False)
        assert completion_prompt_version(channel="outbound_match", sender_role="third_party") == COMPLETION_DETECTION_PROMPT_VERSION
        monkeypatch.setattr(settings, "ENABLE_COMPLETION_THIRD_PARTY", False)
        assert completion_prompt_version(channel="inbound_implicit", sender_role="third_party") == COMPLETION_DETECTION_PROMPT_VERSION


class TestApi:
    def test_prompt_listing_and_confirm_carry_completed_by_other(self, client, db_session, test_user):
        c = _user_commitment(db_session, test_user)
        db_session.add(CommitmentEventLog(
            commitmentId=c.id, userId=test_user.id, eventType=CommitmentEventType.completion_confirm_prompted,
            actor="system", payload={
                "channel": "inbound_implicit", "confidence": 0.9, "coverage": "full", "reasoning": "Lena sent it",
                "artifact_id": "m-1", "thread_id": THREAD, "surfaced": True,
                "sender_role": "third_party", "sender": "lena@lumen.test", "closure_reason": "completed_by_other",
            },
        ))
        db_session.commit()
        h = auth_headers(test_user)
        rows = client.get("/api/gmail/completion-prompts-all", headers=h).json()
        row = next(r for r in rows if r["commitmentId"] == str(c.id))
        assert (row["senderRole"], row["completedBy"], row["closureReason"]) == ("third_party", "lena@lumen.test", "completed_by_other")

        # The extension's confirm body (no closureReason): the server reads it off the prompt event.
        resp = client.post(f"/api/commitments/{c.id}/complete", headers=h,
                           json={"channel": "inbound_implicit", "confidence": 0.9, "artifactId": "m-1", "coverage": "full"})
        assert resp.status_code == 200, resp.text
        db_session.refresh(c)
        assert c.status == CommitmentStatus.completed
        close = (db_session.query(CommitmentEventLog).filter(CommitmentEventLog.commitmentId == c.id)
                 .order_by(CommitmentEventLog.createdAt.desc()).first())
        assert close.payload.get("closure_reason") == "completed_by_other"

    def test_unknown_closure_reason_is_dropped(self, client, db_session, test_user):
        c = _user_commitment(db_session, test_user)
        db_session.commit()
        resp = client.post(f"/api/commitments/{c.id}/complete", headers=auth_headers(test_user), json={"closureReason": "made_up"})
        assert resp.status_code == 200, resp.text
        close = (db_session.query(CommitmentEventLog).filter(CommitmentEventLog.commitmentId == c.id)
                 .order_by(CommitmentEventLog.createdAt.desc()).first())
        assert close.payload.get("closure_reason") is None


class TestWaitingOnSide:
    def _rec(self, primary="tobias@partner.example", extras=None):
        r = MagicMock()
        r.counterpartyEmailOrDomain = primary
        r.extraHolders = extras
        return r

    def test_any_listed_holder_is_the_counterparty(self):
        r = self._rec(extras=[{"name": "Paul", "email": "paul@partner.example"}])
        assert ev._sender_is_counterparty("Paul <PAUL@partner.example>", r)
        assert ev._sender_is_counterparty("tobias@partner.example", r)
        assert not ev._sender_is_counterparty("lena@partner.example", r)
        assert ev._sender_is_counterparty("anyone@partner.example", self._rec(primary="partner.example"))

    def test_acting_for_never_clears_the_auto_close_bar(self, monkeypatch):
        r = self._rec(extras=[{"name": "Paul", "email": "paul@partner.example"}])
        monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_ACTING_FOR", True)
        assert ev._fulfillment_bar("assistant@partner.example", r, 0.85) == 2.0
        assert ev._fulfillment_bar("paul@partner.example", r, 0.85) == 0.85
        monkeypatch.setattr(settings, "ENABLE_COUNTERPARTY_ACTING_FOR", False)
        assert ev._fulfillment_bar("assistant@partner.example", r, 0.85) == 0.85


def test_sender_relation_never_calls_freemail_an_org():
    c = MagicMock()
    c.counterpartyEmailOrDomain = "nikolay@partner.example"
    assert cc._sender_relation("someone@gmail.com", c, ["gmail.com"]) == "other"
    assert cc._sender_relation("lena@lumen.test", c, ["lumen.test"]) == "same_org_as_user"
    assert cc._sender_relation("office@partner.example", c, ["lumen.test"]) == "same_domain_as_counterparty"
