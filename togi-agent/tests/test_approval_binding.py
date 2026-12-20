"""Approval executes exactly what the user approved (security audit lead 10)."""
import asyncio
from types import SimpleNamespace

import pytest

from app.agent import graph
from app.agent.approval import ApprovalError, merge_edits


def _collect(gen):
    async def run():
        return [e async for e in gen]
    return asyncio.run(run())


@pytest.fixture()
def checkpoint(monkeypatch):
    """Fake LangGraph checkpoint holding one pending action; records executions."""
    state = {"pending_action": {"tool_name": "draft_email", "tool_call_id": "c1",
                                "tool_args": {"to": ["a@x.com"], "subject": "Hi", "body": "B"}}}
    executed = []

    async def fake_execute(name, args, st):
        executed.append((name, dict(args)))
        return {"ok": True}

    async def no_events(*a, **kw):
        if False:
            yield None

    monkeypatch.setattr(graph.agent_graph, "get_state", lambda cfg: SimpleNamespace(values=state))
    monkeypatch.setattr(graph.agent_graph, "update_state", lambda cfg, upd: None)
    monkeypatch.setattr(graph.agent_graph, "astream_events", no_events)
    monkeypatch.setattr(graph, "_execute_tool", fake_execute)
    return state, executed


def _resume(name, args, edits=None):
    return graph.resume_after_approval(
        session_id="s1", tool_name=name, tool_args=args, decision="approved",
        user_id="u1", auth_token="t", edits=edits,
    )


def test_executes_matching_approved_action(checkpoint):
    state, executed = checkpoint
    _collect(_resume("draft_email", {"to": ["a@x.com"], "subject": "Hi", "body": "B"}))
    assert executed == [("draft_email", {"to": ["a@x.com"], "subject": "Hi", "body": "B"})]


def test_refuses_when_checkpoint_holds_a_different_action(checkpoint):
    """Approving an older card must not run a newer proposal."""
    state, executed = checkpoint
    events = _collect(_resume("draft_email", {"to": ["old@x.com"], "subject": "Old", "body": "B"}))
    assert executed == []
    assert events[0]["event"] == "error"


def test_merge_edits_only_existing_keys():
    proposed = {"deal_id": "d1", "stage_name": "won"}
    assert merge_edits("update_deal_stage", proposed, {"stage_name": "lost"}) == {"deal_id": "d1", "stage_name": "lost"}
    with pytest.raises(ApprovalError):
        merge_edits("update_deal_stage", proposed, {"properties": {"amount": 1}})


def test_merge_edits_rejects_header_injection_in_drafts():
    proposed = {"to": ["a@x.com"], "subject": "Hi", "body": "B"}
    with pytest.raises(ApprovalError):
        merge_edits("draft_email", proposed, {"subject": "Hi\r\nBcc: evil@x.com"})
    with pytest.raises(ApprovalError):
        merge_edits("draft_email", proposed, {"to": ["a@x.com\nBcc: evil@x.com"]})
    assert merge_edits("draft_email", proposed, {"body": "line1\nline2"})["body"] == "line1\nline2"


def test_merge_edits_type_must_match():
    with pytest.raises(ApprovalError):
        merge_edits("draft_email", {"to": ["a@x.com"], "subject": "s", "body": "b"}, {"to": "a@x.com"})


def test_targets_are_never_editable():
    with pytest.raises(ApprovalError):
        merge_edits("draft_email", {"to": ["a@x.com"], "subject": "s", "body": "b", "thread_id": "t1"}, {"thread_id": "t2"})
    with pytest.raises(ApprovalError):
        merge_edits("update_deal_stage", {"deal_id": "d1", "stage_name": "won"}, {"deal_id": "d2"})


def test_pending_matches(checkpoint):
    assert graph.pending_matches("s1", "draft_email", {"to": ["a@x.com"], "subject": "Hi", "body": "B"})
    assert not graph.pending_matches("s1", "draft_email", {"to": ["old@x.com"], "subject": "Hi", "body": "B"})


def test_draft_rejects_header_injection_before_gmail():
    from app.services import google_client
    out = asyncio.run(google_client.create_gmail_draft("u", ["a@x.com"], "Hi\r\nBcc: e@x.com", "b", None, db=None))
    assert "error" in out
